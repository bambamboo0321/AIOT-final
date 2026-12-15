"""Repeatable E3 workloads against a fresh, in-process H4 service per round."""
import argparse
import csv
import random
from collections import Counter
from datetime import timedelta
from pathlib import Path
from time import perf_counter_ns
from uuid import UUID

from .test_service import Lab, WATER, FOOD, T

USERS = ("U1", "U2", "U3")
DEV = {"water": WATER, "food": FOOD}


def write(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def trial(rng, number, rows, audit):
    lab = Lab()
    owner, version, session = "", 0, None
    active, expected, known = {}, {}, {}
    retry = None
    with lab.c:
        for step in range(50):
            gap = rng.randint(1, 8)
            lab.seconds += gap
            active = {k: v for k, v in active.items() if lab.seconds < v["deadline"]}
            user = rng.choice([u for u in USERS if u != owner])
            scale = rng.choice(list(DEV))
            eid = ""
            rid = ""
            before = owner
            old_version = version
            want = "changed"
            fault = "none"
            if retry:
                action, scale, data, grams, want = retry
                retry = None
                eid = data["event_id"]
                user = known[eid]
                fault = "retry_after_lost_response"
                call = lambda: lab.finish(data, grams)
            elif not owner or rng.random() < .30:
                action = "switch"
                scale = "both"
                rid = str(UUID(int=rng.getrandbits(128), version=4))
                stale = version > 0 and rng.random() < .12
                if stale:
                    want, fault = "VERSION_CONFLICT", "stale_version"
                elif active:
                    want = "MEASUREMENT_IN_PROGRESS"
                call = lambda: lab.switch(user, version-int(stale), rid)
            elif scale not in active:
                action = "start"
                user, want = owner, "collecting"
                eid = str(UUID(int=rng.getrandbits(128), version=4))
                data = dict(event_id=eid, device_id=DEV[scale],
                            event_type="drink_candidate" if scale == "water" else "food_weight",
                            expected_version=version, expected_session_id=session,
                            observed_at=(T+timedelta(seconds=lab.seconds)).isoformat())
                call = lambda: lab.start(data)
            else:
                job = active[scale]
                data, user = job["data"], job["owner"]
                eid = data["event_id"]
                grams = rng.randint(20, 450)
                roll = rng.random()
                action, want = "complete", "completed"
                if roll < .14:
                    action, grams, want = "cancel", None, "cancelled"
                elif roll < .34:
                    fault = "offline_timeout" if roll < .23 else "delayed_upload"
                    delay = job["deadline"]-lab.seconds if roll < .23 else rng.randint(10, 60)
                    lab.seconds += delay
                    gap += delay
                    active = {k: v for k, v in active.items() if lab.seconds < v["deadline"]}
                    if scale not in active:
                        want = "EVENT_STATE_CONFLICT"
                elif roll < .60 and step < 49:
                    fault = "lost_response"
                    retry = ("replay", scale, data, grams, want)
                call = lambda: lab.finish(data, grams)

            start = perf_counter_ns()
            response = call()
            elapsed = (perf_counter_ns()-start)/1e6
            body = response.json()
            got = body.get("outcome") or body.get("state") or body.get("error", {}).get("code")
            status = 409 if want.isupper() else 201 if action in ("start","complete") else 200
            ok = got == want and response.status_code == status
            if want == "changed":
                owner, version = user, version+1
                session = body.get("binding", {}).get("session_id")
                ok &= body.get("committed_version") == version and bool(session)
            elif want == "collecting":
                known[eid] = user
                active[scale] = dict(data=data, owner=user,
                                     deadline=lab.seconds+(120 if scale == "water" else 300))
            elif action in ("complete", "cancel"):
                active.pop(scale, None)
                if want == "completed":
                    expected[eid] = (user, scale, version, session, grams)
            if action != "switch" and not want.isupper():
                ok &= body.get("event_id") == eid and body.get("session_id") == session
                ok &= body.get("session_version") == version
            if action == "replay":
                ok &= bool(body.get("record_id")) and body.get("record_id") == rows[-1]["record_id"]

            # Read-only probes do not count towards the workload or latency.
            water, food = lab.binding(WATER), lab.binding(FOOD)
            current = lab.web("U1").json()
            actual = (current.get("active_user") or {}).get("display_name", "")
            synced = all((b["session_id"], b["session_version"], b["measurement_in_progress"])
                         == (session, version, bool(active)) for b in (water, food, current))
            rows.append(dict(operation=len(rows)+1, trial=number, simulated_s=lab.seconds,
                             gap_s=gap, actor=user, device=scale, action=action, fault=fault,
                             request_id=rid, event_id=eid, record_id=body.get("record_id", ""),
                             previous_owner=before, expected_owner=owner, actual_owner=actual,
                             previous_version=old_version, version=version, session_id=session,
                             expected=want, actual=got, http=response.status_code,
                             dual_busy=len(active)==2, binding_ok=synced and actual==owner,
                             passed=ok and synced and actual==owner, latency_ms=round(elapsed, 6)))
        seen = Counter()
        for actor in USERS:
            for record in lab.web(actor, "/records").json():
                eid = record["event_id"]
                seen[eid] += 1
                target = expected.get(eid, ("", "", None, None, None))
                match = (actor == record["owner"] == target[0] and
                         DEV.get(target[1]) == record["device_id"] and
                         target[2:] == (record["session_version"], record["session_id"], record["net_g"]))
                audit.append(dict(trial=number, event_id=eid, device=target[1],
                                  expected_owner=target[0], visible_to=actor, actual_owner=record["owner"],
                                  record_id=record["record_id"], duplicate=seen[eid]>1,
                                  missing=False, matched=match))
        for eid in expected.keys()-seen.keys():
            audit.append(dict(trial=number, event_id=eid, device=expected[eid][1],
                              expected_owner=expected[eid][0], visible_to="", actual_owner="",
                              record_id="", duplicate=False, missing=True, matched=False))


def report(out, rows, audit, seed):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    font = Path("/System/Library/Fonts/PingFang.ttc")
    if font.exists():
        font_manager.fontManager.addfont(font)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=font).get_name()
    switches = Counter(r["actual"] for r in rows if r["action"] == "switch")
    total = switches.total()
    times = sorted(r["latency_ms"] for r in rows)
    n = len(times)
    real = [a for a in audit if not a["missing"]]
    errors = sum(a["expected_owner"] != a["actual_owner"] or
                 a["visible_to"] != a["expected_owner"] for a in real)
    duplicates = sum(a["duplicate"] for a in real)
    failures = sum(not r["passed"] for r in rows)
    counts = Counter((a["expected_owner"],a["device"]) for a in real if a["matched"])
    metrics = dict(seed=seed, operations=n, unexpected=failures, switches=total,
                   changed=switches["changed"], busy=switches["MEASUREMENT_IN_PROGRESS"],
                   stale=switches["VERSION_CONFLICT"], switch_pct=100*switches["changed"]/total,
                   records=len(real), wrong_owner=errors, duplicate=duplicates,
                   missing=len(audit)-len(real), mismatched=sum(not a["matched"] for a in real),
                   wrong_owner_pct=100*errors/len(real) if real else None,
                   duplicate_pct=100*duplicates/len(real) if real else None,
                   dual_busy_steps=sum(r["dual_busy"] for r in rows),
                   binding_errors=sum(not r["binding_ok"] for r in rows),
                   mean_ms=sum(times)/n, p50_ms=times[(n-1)//2], p95_ms=times[(95*n-1)//100])
    write(out/"summary.csv", [metrics])
    print(metrics)
    fig, axs = plt.subplots(2,2,figsize=(12,8),layout="constrained")
    fig.suptitle(f"SmartIntake   /   E3     三人雙秤模擬  ·  {n:,} 次操作",fontsize=20)
    def bars(ax,title,names,values):
        ax.set_title(title,loc="left",pad=12)
        rect=ax.barh(names,values,color="#14796c")
        ax.bar_label(rect,padding=5)
        ax.set_xlim(0,max(values)*1.22+1)
        ax.invert_yaxis()
    actions=Counter(r["action"] for r in rows)
    bars(axs[0,0],"操作分布（次）",["切換","開始","完成請求","取消","重送"],
         [actions[k] for k in ("switch","start","complete","cancel","replay")])
    bars(axs[0,1],f"切換結果（共 {total} 次）",["成功","量測中拒絕","版本衝突"],
         [metrics[k] for k in ("changed","busy","stale")])
    ax=axs[1,0]
    ax.set_title(f"逐筆核對（共 {len(real)} 筆，錯歸 {errors}，重複 {duplicates}）",loc="left")
    for i,(k,label,color) in enumerate([("water","飲水秤","#246594"),("food","食物秤","#d99037")]):
        rect=ax.bar([j+i*.36-.18 for j in range(3)],[counts[u,k] for u in USERS],.35,label=label,color=color)
        ax.bar_label(rect)
    ax.set_xticks(range(3),USERS)
    ax.margins(y=.35)
    ax.legend(ncols=2,loc="upper right")
    ax=axs[1,1]
    ax.set_title("本機 API 耗時（毫秒，不含模擬等待）",loc="left")
    ax.hist(times,bins=35,color="#246594")
    ax.axvline(metrics["p95_ms"],color="#be502a",label=f'P95   {metrics["p95_ms"]:.2f} ms')
    ax.legend()
    ax.set_ylabel("操作次數")
    for ax in axs.flat:
        ax.spines[["top","right","left"]].set_visible(False)
        ax.tick_params(length=0)
    fig.savefig(out/"e3.png",dpi=180)
    return failures or duplicates or metrics["missing"] or metrics["mismatched"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed",type=int,default=20261215)
    parser.add_argument("--out",type=Path,default=Path("experiments/h4_mock/e3_results"))
    args=parser.parse_args()
    rng=random.Random(args.seed)
    rows,audit=[],[]
    for number in range(1,21):
        trial(rng, number, rows, audit)
    args.out.mkdir(parents=True,exist_ok=True)
    write(args.out/"operations.csv",rows)
    write(args.out/"records.csv",audit)
    raise SystemExit(int(bool(report(args.out,rows,audit,args.seed))))
