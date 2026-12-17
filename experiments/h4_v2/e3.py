"""Seeded, sequential H4 v0.2 experiment. Only opens a disposable local cluster."""
import argparse
import csv
import random
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal as D
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from .local_pg import private_cluster

HERE = Path(__file__).parent
USERS = ("T1", "T2", "T3")
UID = {u: f"00000000-0000-4000-8000-{i:012d}" for i, u in enumerate(USERS, 1)}
ALIAS = {v: k for k, v in UID.items()}
WATER, FOOD = "water_scale_01", "food_scale_01"


def food_button(db, meals, actor, key, grams, sample_at):
    """D3 stand-in only. Read current binding at click time, never auto-resume."""
    owner, since = db.execute("SELECT owner_id::text,started_at FROM h4.binding").fetchone()
    if UID[actor] != owner:
        return "NOT_SCALE_OWNER"
    if sample_at <= since:
        return "STALE_SAMPLE"
    if key not in meals:
        meals[key] = [actor, grams, None]
        return "before"
    row = meals[key]
    if row[0] != actor:
        return "NOT_YOURS"
    if row[2] is not None or grams > row[1]:
        return "INVALID"
    row[2] = grams
    return "after"


def round_run(db, rng, trial, steps):
    # Independent reference state is driven by intended actions, never RPC replies.
    current, version, baseline, lifted = None, 0, None, None
    paused, meals, open_food, expected, events = {}, {}, {}, {}, {}
    rows, previous, reminders = [], None, set()
    now = datetime.fromisoformat("2026-12-16T21:00:00+08:00")
    session = None
    incomplete = set()

    def call(sql, *params):
        return db.execute(sql, params).fetchone()[0]

    def status(device):
        return call("SELECT h4_status(%s,NULL,%s)", UID["T1"], device)

    def sensor(op, **body):
        return call("SELECT h4_sensor_write(%s,%s)", op,
                    Jsonb(dict(device_id=WATER, observed_at=now.isoformat(), **body)))

    for step in range(1, steps+1):
        key = str(UUID(int=rng.getrandbits(128), version=4))
        now += timedelta(seconds=rng.randint(5, 85))
        other = rng.choice([u for u in USERS if u != current])
        actor, old, event, before, after = current, current, "", None, None
        options = ["switch"] if not current else (
            ["switch"]*4 + ["stale_switch", "same", "retry", "status", "food_denied",
                           "food_stale"] + ["food"]*4)
        if current:
            if lifted:
                options += ["complete"]*10 + ["reminder"]*2 + ["switch"]*3
            elif baseline is None:
                options += ["resume" if current in paused else "baseline"]*18
            else:
                options += ["start"]*14
            if paused:
                options += ["late", "midnight"]
                if any(u != current for u in paused):
                    options += ["back"]*6
            if any(u != current for u in open_food):
                options.append("food_foreign")
        op = rng.choice(options)
        if op == "back":
            other = rng.choice([u for u in paused if u != current])
            op = "switch"
        if op == "midnight":
            # Advance the clock in the test-only copy. All other steps use the same day.
            now = (now + timedelta(days=1)).replace(hour=4, minute=1)
        if op == "reminder":
            now += timedelta(minutes=10)
        expired = [u for u, (_, _, day) in paused.items() if day < (now - timedelta(hours=4)).date()]
        if expired and op != "midnight":
            raise RuntimeError("increase the virtual-day margin")
        for u in expired:
            incomplete.add(paused.pop(u)[0])
        db.execute("SELECT set_config('e3.sim_time',%s,true)", (now.isoformat(),))
        db.execute("SET LOCAL ROLE service_role")
        suspended, notice_ok, reminder_ok, retry_ok = False, True, True, True
        req, expected_ml, returned_ml = key, None, None
        started = perf_counter_ns()
        if op in ("switch", "same", "stale_switch", "retry"):
            if op == "retry":
                actor, req, ver, last = previous
            else:
                actor = current if op == "same" else other
                ver = version - int(op == "stale_switch")
            reply = call("SELECT h4_switch(%s,NULL,%s,%s)", UID[actor], req, ver)
            actual = reply.get("error", reply.get("outcome"))
            if op == "retry":
                want = last.get("error", last.get("outcome"))
                retry_ok = reply == last
            else:
                previous = (actor, req, ver, reply)
                want = {"same": "unchanged", "stale_switch": "VERSION_CONFLICT"}.get(op, "changed")
                if op == "switch":
                    if lifted:
                        event, before = lifted
                        paused[current] = (event, before, (now - timedelta(hours=4)).date())
                        suspended = True
                    elif current in paused:
                        event = paused[current][0]
                    version += 1
                    current, baseline, lifted = actor, None, None
                    session = reply.get("session_id")
        elif op == "baseline":
            after = rng.randint(850, 1100)
            result = sensor("baseline", request_id=key, expected_version=version, weight_g=after)
            want, actual = "ready", "ready" if result == {"resumed": None} else "unexpected"
            baseline = after
        elif op == "start":
            event, before = key, baseline
            result = sensor("start", event_id=event, expected_version=version, expected_session_id=session,
                            event_type="drink_candidate", weight_before_g=before)
            want, actual = "collecting", result.get("state", result.get("error"))
            lifted, baseline = (event, before), None
            events[event] = (current, step, version, before)
        elif op in ("complete", "resume"):
            if op == "resume":
                event, before, _ = paused.pop(current)
            else:
                event, before = lifted
                lifted = None
            delta = rng.choice([-100, 0, 9.999, 10, 25, 50, 100, 150, 200, 600, 75, 125])
            if before <= delta:
                delta = -800
            after = float(D(str(before))-D(str(delta)))
            baseline = after
            if op == "resume":
                result = sensor("baseline", request_id=key, expected_version=version, weight_g=after)
                receipt = result.get("resumed")
                actual = ("pending" if receipt else "baseline_only") if "resumed" in result else "error"
                if receipt and receipt["event_id"] != event:
                    actual = "wrong_event"
            else:
                receipt = sensor("complete", event_id=event, weight_after_g=after)
                actual = receipt.get("reason", receipt.get("outcome", "error"))
            want = "pending" if delta >= 10 else ("baseline_only" if op == "resume" else
                                                 "refill" if delta <= 0 else "out_of_range")
            if delta >= 10:
                expected_ml = delta
                expected[event] = ("water", events[event][0], events[event][1], delta)
            returned_ml = (receipt or {}).get("amount_ml")
        elif op == "late":
            event = rng.choice(list(paused.values()))[0]
            after = rng.randint(100, 500)
            want = "suspended"
            actual = sensor("complete", event_id=event, weight_after_g=after).get("outcome")
        elif op in ("midnight", "reminder"):
            want = "checked"
            actual = call("SELECT h4_tick()").get("outcome")
            if lifted:
                event = lifted[0]
                reminders.add(event)
        elif op == "status":
            actor = rng.choice(USERS)
            want = "status"
            actual = call("SELECT h4_status(%s,NULL,%s)", UID[actor], rng.choice([WATER, FOOD]))["outcome"]
        else:
            stamp = now
            event = key
            before = rng.randint(250, 850)
            if op == "food_denied":
                actor, want = other, "NOT_SCALE_OWNER"
            elif op == "food_stale":
                stamp, want = now - timedelta(days=365), "STALE_SAMPLE"
            elif op == "food_foreign":
                event = rng.choice([e for u, e in open_food.items() if u != actor])
                want = "NOT_YOURS"
            elif actor in open_food:
                event, want = open_food.pop(actor), "after"
                before = expected[event][3]
                after = rng.randint(30, before)
                expected[event] = ("food", actor, expected[event][2], before-after)
            else:
                open_food[actor], want = event, "before"
                expected[event] = ("food", actor, step, before)
            actual = food_button(db, meals, actor, event, after if after is not None else before, stamp)
        elapsed = round((perf_counter_ns()-started)/1e6, 4)
        a, b = status(WATER), status(FOOD)
        def owner(s):
            return ALIAS.get((s["owner"] or {}).get("id"), "")
        synced = (owner(a) == owner(b) == current and a["version"] == b["version"] == version
                  and a["session_id"] == b["session_id"] == session and session is not None)
        db.execute("RESET ROLE")
        if op == "switch" and old:
            notice = db.execute("""SELECT recipient::text,new_owner::text,event_id::text FROM h4.outbox
                                  WHERE notice_key=%s""", ("switch:"+key,)).fetchall()
            notice_ok = notice == [(UID[old], UID[actor], event or None)]
        if op in ("midnight", "reminder"):
            reminder_ok = {str(t[0]) for t in db.execute(
                "SELECT event_id FROM h4.outbox WHERE kind='remind'")} == reminders
        states = {str(e): (ALIAS[u], state) for e, u, state in db.execute(
            "SELECT id,owner_id::text,state FROM h4.water_events WHERE state IN ('collecting','suspended')")}
        truth = {v[0]: (u, "suspended") for u, v in paused.items()}
        if lifted:
            truth[lifted[0]] = (current, "collecting")
        state_ok = states == truth and call("SELECT baseline_g FROM h4.binding") == (
            None if baseline is None else D(str(baseline)))
        if op == "midnight":
            state_ok &= {str(x[0]) for x in db.execute(
                "SELECT id FROM h4.water_events WHERE state='incomplete'")} == incomplete
        passed = all([want == actual, synced, state_ok, notice_ok, reminder_ok, retry_ok,
                      expected_ml == returned_ml])
        rows.append(dict(trial=trial, step=step, simulated_at=now.isoformat(), action=op,
                         actor=actor, previous_owner=old, expected_owner=current, water_owner=owner(a),
                         food_owner=owner(b), water_version=a["version"], food_version=b["version"],
                         session_id=session, request_id=req, event_id=event, before_g=before, after_g=after,
                         expected=want, actual=actual, expected_ml=expected_ml, returned_ml=returned_ml,
                         suspended=int(suspended), expired=len(expired), binding_ok=int(synced),
                         state_ok=int(state_ok), notice_ok=int(notice_ok), reminder_ok=int(reminder_ok),
                         retry_ok=int(retry_ok), passed=int(passed), latency_ms=elapsed))
    records = [(eid, "water", ALIAS[uid], ml, status, rid) for eid, uid, ml, status, rid in db.execute(
        """SELECT source_event_id::text,user_id::text,amount_ml,status,id::text
           FROM water_records WHERE source='sensor' ORDER BY created_at, source_event_id""")]
    records += [(eid, "food", u, before-after if after is not None else before,
                 "after" if after is not None else "before", eid) for eid, (u, before, after) in meals.items()]
    return rows, reconcile(trial, expected, records)


def reconcile(trial, expected, records):
    audit, seen = [], set()
    for eid, device, owner, amount, status, rid in records + [
            (eid, info[0], None, None, "missing", None) for eid, info in expected.items()
            if eid not in {r[0] for r in records}]:
        target, who, step, qty = expected.get(eid, (None, None, None, None))
        audit.append(dict(trial=trial, start_step=step, device=device, event_id=eid, record_id=rid,
                          expected_owner=who, actual_owner=owner, status=status,
                          expected_quantity=qty, actual_quantity=amount, unit="mL" if device=="water" else "g",
                          missing=int(owner is None), unexpected=int(who is None), duplicate=int(eid in seen),
                          wrong_device=int(bool(target and device != target)),
                          wrong_owner=int(bool(owner and who and owner != who)),
                          wrong_amount=int(qty is not None and amount is not None and D(str(amount)) != D(str(qty)))))
        seen.add(eid)
    return audit


def simulate(seed=20261215, rounds=20, steps=50):
    rng = random.Random(seed)
    rows, audit = [], []
    with private_cluster() as path, psycopg.connect(host=path, hostaddr="", port=5432, user="h4",
            dbname="postgres", autocommit=True) as db:
        db.execute((HERE/"legacy_fixture.sql").read_text())
        migrations = HERE.parents[1] / "database/migrations"
        migration = "\n".join((migrations / name).read_text() for name in (
            "20261216_h4_sessions.sql", "20261216_h4_food_binding_read.sql",
            "20261218_h4_binding_owner_day.sql"))
        # Application clock only, in the disposable cluster. Never edit the migration.
        for clock in ("clock_timestamp()", "statement_timestamp()"):
            migration = migration.replace(clock, "current_setting('e3.sim_time')::timestamptz")
        db.execute(migration)
        db.execute("INSERT INTO h4.members SELECT id FROM app_users ORDER BY id LIMIT 3")
        for trial in range(1, rounds+1):
            with db.transaction(force_rollback=True):
                ops, recs = round_run(db, rng, trial, steps)
                rows.extend(ops)
                audit.extend(recs)
    return rows, audit


def summarize(rows, audit, seed):
    actions = Counter(r["action"] for r in rows)
    times = sorted(r["latency_ms"] for r in rows)
    totals = {k: sum(a[k] for a in audit) for k in (
        "wrong_owner", "duplicate", "missing", "unexpected", "wrong_device", "wrong_amount")}
    matched = sum(not (a["missing"] or a["unexpected"]) for a in audit)
    count = sum(not a["missing"] for a in audit)
    return dict(seed=seed, operations=len(rows), failures=sum(1-r["passed"] for r in rows),
                initial=sum(r["step"]==1 for r in rows), switches=sum(
                    r["action"]=="switch" and r["step"]>1 and r["actual"]=="changed" for r in rows),
                binding_errors=sum(1-r["binding_ok"] for r in rows), stale=actions["stale_switch"],
                retries=actions["retry"], suspended=sum(r["suspended"] for r in rows),
                resume_attempts=actions["resume"], resume_ok=sum(
                    r["passed"] for r in rows if r["action"]=="resume"),
                resumed_pending=sum(r["action"]=="resume" and r["actual"]=="pending" for r in rows),
                open_end=sum(r["suspended"] for r in rows)-actions["resume"]-sum(r["expired"] for r in rows),
                incomplete=sum(r["expired"] for r in rows), records=count, comparable=matched,
                water=sum(a["device"]=="water" and not a["missing"] for a in audit),
                food=sum(a["device"]=="food" and not a["missing"] for a in audit),
                **totals, wrong_owner_pct=100*totals["wrong_owner"]/matched if matched else None,
                p50_ms=round(median(times),4), p95_ms=times[ceil(.95*len(times))-1])


def save(path, data):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument("--out", type=Path, default=HERE/"e3_results")
    args = parser.parse_args()
    rows, audit = simulate(args.seed)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    summary = summarize(rows, audit, args.seed)
    save(out/"operations.csv", rows)
    save(out/"records.csv", audit)
    save(out/"summary.csv", [summary])
    print(summary, flush=True)
    from .e3_plot import plot
    plot(out)
    return int(any(summary[k] for k in ("failures","wrong_owner","duplicate","missing","unexpected","wrong_device","wrong_amount")))


if __name__ == "__main__":
    raise SystemExit(main())
