"""Offline E3 field plan and reconciliation. No network, DB or third-party dependencies."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from html import escape
from math import ceil
from pathlib import Path
from statistics import median

USERS = ("U1", "U2", "U3")
DEVICES = ("water", "food")
PHASES = ("main", "resume")
FIELDS = {
    "switches": "step phase from_user to_user request_id requested_at previous_version "
                "water_at food_at water_owner food_owner water_version food_version "
                "water_session food_session notice_at notes",
    "trials": "trial step device expected_owner target_return_g expected_records checked "
              "source_id before_g after_g start_version after_version evidence",
    "records": "trial record_id source_id actual_owner status visible_to",
}


def plan():
    switches, trials = [], []

    def step(key, phase, old, new):
        switches.append(dict(step=key, phase=phase, from_user=old, to_user=new))

    def pair(key, user, target=None):
        for device in DEVICES:
            grams = target if device == "water" else None
            trials.append(dict(trial=key+"-"+device, step=key, device=device, expected_owner=user,
                               target_return_g=str(grams or ""),
                               expected_records=str(int(grams is None or grams == 300))))

    route = ("U1", "U2", "U3", "U1", "U3", "U2", "U1")
    for n in range(5):
        for j, (old, new) in enumerate(zip(route, route[1:]), 1):
            key = f"M{6*n+j:02}"
            step(key, "main", old, new)
            pair(key, new)
    for i, user in enumerate(USERS):
        other = USERS[(i+1) % 3]
        for j, target in enumerate((300, 450, 500), 1):
            key = f"R{3*i+j:02}"
            step(key+"a", "resume", user, other)
            step(key+"b", "resume", other, user)
            pair(key+"b", user, target)
    return {"switches": switches, "trials": trials, "records": []}


def export(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


# The two field sheets use distinct IDs for planned events and observed records.
SWITCH = ("run_id phase round step_id from_user to_user request_id requested_at water_seen_at "
          "food_seen_at water_owner food_owner water_version food_version notice_at notice_event_id "
          "result latency_ms retry_of notes previous_version water_session food_session mode").split()
EVENT = ("run_id step_id trial_id device_id expected_owner cup_or_item start_at session_id "
         "start_version event_id before_g return_g new_baseline_g expected_records record_id "
         "source_event_id actual_owner status visible_to duplicate missing wrong_owner evidence "
         "after_version checked target_return_g mode").split()


def sheets(mode, run_id):
    data = plan()
    switches, events = [], []
    for i, row in enumerate(data["switches"]):
        switches.append(dict(run_id=run_id, mode=mode, step_id=row["step"], phase=row["phase"],
                             round=str(i//6+1 if i < 30 else (i-30)//2+1),
                             from_user=row["from_user"], to_user=row["to_user"]))
    for t in data["trials"]:
        events.append(dict(run_id=run_id, mode=mode, step_id=t["step"], trial_id=t["trial"],
                           device_id=t["device"]+"_scale_01", expected_owner=t["expected_owner"],
                           expected_records=t["expected_records"], target_return_g=t["target_return_g"]))
    return switches, events


def init(folder, mode, simulate=False):
    if simulate and mode != "practice":
        raise ValueError("合成資料只能用於演練")
    folder.mkdir(parents=True, exist_ok=False)
    switches, events = sheets(mode, folder.name)
    if simulate:
        simulate_run(switches, events)
    export(folder/"switches.csv", SWITCH, switches)
    export(folder/"events.csv", EVENT, events)


def simulate_run(switches, events):
    """Deterministic rehearsal using the H4 demo weights. Timings are artificial."""
    versions = {}
    for i, row in enumerate(switches, 1):
        # Extra positioning before a new original owner is outside the 18 measured changes.
        v = i + 1 + int(i > 36) + int(i > 42)
        versions[row["step_id"]] = v
        start = datetime(2026, 12, 20, 9, tzinfo=timezone(timedelta(hours=8))) + timedelta(minutes=2*i)
        def at(ms):
            return (start + timedelta(milliseconds=ms)).isoformat()
        row.update(request_id=f"sim-{i}", requested_at=at(0), previous_version=v-1,
                   water_seen_at=at(50*i), food_seen_at=at(100*i), notice_at=at(100*i+100),
                   water_owner=row["to_user"], food_owner=row["to_user"],
                   water_version=v, food_version=v, water_session=f"s{v}", food_session=f"s{v}")
    for i, row in enumerate(events, 1):
        v = versions[row["step_id"]]
        start_v = v-2 if row["step_id"].startswith("R") else v
        food = row["device_id"] == "food_scale_01"
        after = 212 if food else row["target_return_g"] or 300
        row.update(checked=1, event_id=f"event-{i}", before_g=612 if food else 450,
                   return_g=after, new_baseline_g="" if food else after, start_version=start_v,
                   after_version=v, session_id=f"s{start_v}", evidence=f"sim-{i}")
        if row["expected_records"] == "1":
            row.update(record_id=f"record-{i}", source_event_id=row["event_id"],
                       actual_owner=row["expected_owner"], visible_to=row["expected_owner"],
                       status="complete" if food else "confirmed")


def read_sheet(path, fields):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != fields:
            raise ValueError(f"{path.name} 欄位不符")
        for line, raw in enumerate(reader, 2):
            if None in raw or None in raw.values():
                raise ValueError(f"{path.name} 第 {line} 列欄數不符")
            yield {k: v.strip() for k, v in raw.items()}


def read_original(folder):
    """Import the original two headers conservatively. Missing evidence stays unverified."""
    old_switches = list(read_sheet(folder/"switches.csv", SWITCH[:20]))
    old_events = list(read_sheet(folder/"events.csv", EVENT[:23]))
    if not old_switches or not old_switches[0]["run_id"]:
        raise ValueError("缺少 run_id")
    run = old_switches[0]["run_id"]
    planned, trials = sheets("practice", run)
    by_id = {t["step_id"].upper(): t for t in planned}
    event_map = {(t["step_id"], t["device_id"]): t for t in trials}
    switches, events, used = [], [], set()
    for r in old_switches:
        step = by_id[r["step_id"].upper()]["step_id"]
        switches.append(dict(r, mode="practice", step_id=step, previous_version="",
                             water_session="", food_session="",
                             phase="resume" if r["phase"] == "suspend_resume" else r["phase"],
                             result=r["result"] if r["result"] in ("timeout", "failed") else ""))
    for r in old_events:
        step = by_id[r["step_id"].upper()]["step_id"]
        t = event_map[step, r["device_id"]]
        used.add(t["trial_id"])
        events.append(dict(r, step_id=step, mode="practice", trial_id=t["trial_id"],
                           target_return_g=t["target_return_g"], checked="", after_version=""))
    # The first schedule had only nine water trials in the extra phase.
    events.extend({k: t.get(k, "") for k in EVENT} for t in trials if t["trial_id"] not in used and t["step_id"].startswith("R")
                  and t["device_id"] == "food_scale_01")
    return switches, events


def load_pair(folder):
    with (folder/"switches.csv").open(encoding="utf-8-sig", newline="") as stream:
        original = next(csv.reader(stream), []) == SWITCH[:20]
    if original:
        switches, events = read_original(folder)
    else:
        switches = list(read_sheet(folder/"switches.csv", SWITCH))
        events = read_sheet(folder/"events.csv", EVENT)
    if not switches or not switches[0]["run_id"] or switches[0]["mode"] not in ("practice", "field"):
        raise ValueError("請指定單一批次與模式")
    mode, run_id = switches[0]["mode"], switches[0]["run_id"]
    planned, trials = sheets(mode, run_id)
    by_step = {s["step_id"]: s for s in planned}
    by_trial = {t["trial_id"]: t for t in trials}
    data = dict(switches=[], trials=[], records=[], mode=mode, run_id=run_id, retries=[])
    request_ids = set()
    for row in switches:
        if mode == "field" and row["request_id"].startswith("sim-"):
            raise ValueError("實機檔案含合成資料")
        if row["request_id"]:
            if row["request_id"] in request_ids:
                raise ValueError("重複 request_id")
            request_ids.add(row["request_id"])
        if row["retry_of"]:
            data["retries"].append(row)
            continue
        expected = by_step.pop(row["step_id"], None)
        if not expected or not expected.items() <= row.items():
            raise ValueError("換人表批次、順序或預期使用者有誤")
        data["switches"].append(dict(row, step=row["step_id"], water_at=row["water_seen_at"],
                                     food_at=row["food_seen_at"]))
    if by_step:
        raise ValueError("換人表缺少計畫列")
    originals = {r["request_id"]: r for r in data["switches"] if r["request_id"]}
    for retry in data["retries"]:
        first = originals.get(retry["retry_of"])
        if not first or not retry["request_id"] or any(
            retry[k] != first[k] for k in ("mode", "run_id", "step_id", "phase", "from_user", "to_user")
        ):
            raise ValueError("重試必須連回同批次、同試次的原始請求")
    truth = {}
    excluded = {line.split()[0].lower() for line in
                (Path(__file__).resolve().parents[1]/"excluded_sensor_events.txt").read_text().splitlines()
                if line.strip() and not line.startswith("#")}
    for row in events:
        tid = row["trial_id"]
        if (row["mode"], row["run_id"]) != (mode, run_id):
            raise ValueError("不得混合不同批次或演練與實機")
        if mode == "field":
            if row.get("actual_owner") in {"T1", "T2", "T3", "T4", "T5"}:
                raise ValueError("實機檔案不接受 T 測試帳號")
            if any(row[k].lower() in excluded for k in ("event_id", "source_event_id")):
                raise ValueError("請先排除模擬感測事件，保留原試次")
        if tid not in by_trial:
            if tid or not row["record_id"]:
                raise ValueError("未知試次，無法對照的額外紀錄請留空 trial_id")
        else:
            if not by_trial[tid].items() <= row.items():
                raise ValueError(tid+" 預期主人、裝置或計畫資料被改動")
            trial = dict(trial=tid, step=row["step_id"], device=row["device_id"].split("_")[0],
                         expected_owner=row["expected_owner"], expected_records=row["expected_records"],
                         checked=row["checked"], source_id=row["event_id"])
            if tid in truth and (truth[tid] != trial or not row["record_id"]):
                raise ValueError(tid+" 重複空列或真值互相矛盾")
            truth[tid] = trial
        if row["record_id"]:
            data["records"].append(dict(trial=tid, record_id=row["record_id"], source_id=row["source_event_id"],
                                        actual_owner=row["actual_owner"], status=row["status"],
                                        visible_to=row["visible_to"]))
        elif any(row[k] for k in ("actual_owner", "status", "visible_to", "source_event_id")):
            raise ValueError(tid+" 缺少 record_id")
    if truth.keys() != by_trial.keys():
        raise ValueError("事件表缺少計畫列，無紀錄也要保留")
    data["trials"] = list(truth.values())
    if original:
        data["warning"] = "舊雙表缺少版本、session 與核對欄位，僅供演練。請轉填新版後再驗收。"
    return data


def load(folder):
    if (folder/"mode.txt").exists() and not (folder/"events.csv").exists():
        return load_legacy(folder)
    return load_pair(folder)


def load_legacy(folder):
    """Read the earlier three-file PR #32 format without modifying the originals."""
    data = {"mode": (folder/"mode.txt").read_text(encoding="utf-8").strip()}
    for name, expected in plan().items():
        rows = list(read_sheet(folder/(name+".csv"), FIELDS[name].split()))
        if expected:
            key = next(iter(expected[0]))
            indexed = {r[key]: r for r in rows}
            if len(rows) != len(expected) or any(
                not item.items() <= indexed.get(item[key], {}).items() for item in expected
            ):
                raise ValueError(f"{name}.csv 試次遺漏、重複或計畫被修改")
        data[name] = rows
    return data


def timestamp(value):
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("時間須含時區")
    return dt


def assess(row):
    if row.get("result", "") not in ("", "timeout", "failed"):
        raise ValueError(row["step"]+" result 須留白或填 timeout、failed")
    if not row["requested_at"] and row.get("result"):
        return "incomplete", None
    if not row["requested_at"]:
        return ("incomplete" if any(row[k] for k in ("request_id", "water_at", "food_at")) else "untested"), None
    start = timestamp(row["requested_at"])
    if row["notice_at"] and timestamp(row["notice_at"]) < start:
        raise ValueError(row["step"]+" 通知早於請求")
    if row.get("result") == "failed":
        return "mismatch", None
    if row.get("result") == "timeout":
        return "timeout", None
    if not row["request_id"]:
        return "incomplete", None
    if not row["water_at"] or not row["food_at"]:
        return ("incomplete" if "result" in row else "timeout"), None
    elapsed = [(timestamp(row[d+"_at"])-start).total_seconds() * 1000 for d in DEVICES]
    if min(elapsed) < 0:
        raise ValueError(row["step"] + " 觀測早於請求")
    ms = max(elapsed)
    if ms > 10000:
        return "timeout", ms
    if not all(row[k] for k in ("previous_version", "water_session", "food_session",
                                "water_version", "food_version", "water_owner", "food_owner")):
        return "incomplete", ms
    if any(not row[k].isdecimal() for k in ("previous_version", "water_version", "food_version")):
        raise ValueError(row["step"]+" 版本須為非負整數")
    ok = (row["water_owner"] == row["food_owner"] == row["to_user"]
          and row["water_session"] == row["food_session"]
          and int(row["water_version"]) == int(row["food_version"]) == int(row["previous_version"])+1)
    return ("success" if ok else "mismatch"), ms


def rate(num, total):
    return round(100*num/total, 3) if total else None


def analyze(data):
    issues, metrics, groups = [], [], []
    if data.get("warning"):
        issues.append(data["warning"])
    by_trial = {t["trial"]: t for t in data["trials"]}
    phase = {s["step"]: s["phase"] for s in data["switches"]}
    observed = defaultdict(list)
    seen, sources, requests, sessions = {}, {}, set(), set()
    for t in by_trial.values():
        if t["checked"] not in ("", "0", "1"):
            raise ValueError(t["trial"]+" checked 必須留白、0 或 1")
        if t["source_id"]:
            key = (t["device"], t["source_id"])
            if key in sources:
                raise ValueError(t["trial"]+" 重複使用事件或吃前請求 ID")
            sources[key] = t["trial"]
    for line, raw in enumerate(data["records"], 2):
        r = raw.copy()
        rid = r["record_id"]
        if not rid:
            raise ValueError("實際紀錄缺 record_id")
        if rid in seen:
            old = seen[rid]
            if any(old[k] != r[k] for k in ("trial", "source_id", "actual_owner")):
                raise ValueError("同一 record_id 對應多個試次、來源或使用者")
            old["visible_to"] += "|" + r["visible_to"]
            old["status"] = r["status"]
            continue
        seen[rid] = r
        if r["trial"] not in by_trial:
            issues.append("無法對照試次的紀錄，資料列 " + str(line))
        else:
            observed[r["trial"]].append(r)

    for p in PHASES:
        counts, delays, buckets = Counter(), [], defaultdict(list)
        counts["retries"] = sum(r["phase"] == p for r in data.get("retries", []))
        for row in data["switches"]:
            if row["phase"] != p:
                continue
            result, ms = assess(row)
            if row["request_id"]:
                if row["request_id"] in requests:
                    raise ValueError(row["step"]+" 重複 request_id，重試請另記")
                requests.add(row["request_id"])
            if result == "success" and row["water_session"] in sessions:
                result = "mismatch"
            if result == "success":
                sessions.add(row["water_session"])
            counts["planned"] += 1
            counts[result] += 1
            if result != "untested":
                counts["executed"] += 1
            if result == "success":
                delays.append(ms)
            elif result != "untested":
                issues.append(row["step"]+" "+result)
            if row["requested_at"] and not row["notice_at"]:
                counts["notice_unverified"] += 1

        for tid, t in by_trial.items():
            if phase[t["step"]] != p:
                continue
            actual = observed[tid]
            expected = int(t["expected_records"])
            if t["checked"] != "1":
                counts["unchecked"] += 1
                if actual:
                    issues.append(tid+" 有紀錄但尚未核對")
            elif expected and not actual:
                counts["missing"] += 1
                issues.append(tid+" 漏記")
            if len(actual) > expected:
                flag = "duplicate" if expected else "unexpected"
                counts[flag] += len(actual)-expected
                issues.append(tid+" "+flag)
            for r in actual:
                if t["device"] == "food" and r["status"] != "complete":
                    counts["food_unfinished"] += 1
                    issues.append(tid+" 尚未完成吃後記錄")
                viewers = {v.strip() for v in r["visible_to"].split("|") if v.strip()}
                if viewers - {t["expected_owner"]}:
                    counts["leak"] += 1
                    issues.append(tid+" 非本人可見")
                if t["expected_owner"] not in viewers:
                    counts["visibility_unverified"] += 1
                if not r["source_id"] or r["source_id"] != t["source_id"] or r["actual_owner"] not in USERS:
                    counts["unmatched"] += 1
                    issues.append(tid+" 無法核對來源或歸屬")
                    continue
                if t["checked"] != "1":
                    counts["unverified_records"] += 1
                    continue
                wrong = r["actual_owner"] != t["expected_owner"]
                for group in ("all", t["device"], t["expected_owner"]):
                    buckets[group].append(wrong)
                if wrong:
                    issues.append(tid+" 錯誤歸屬")
        for group in ("all", *DEVICES, *USERS):
            values = buckets[group]
            groups.append(dict(phase=p, group=group, wrong=sum(values), records=len(values),
                               wrong_pct=rate(sum(values), len(values))))
        keys = ("planned executed retries unverified_records success untested timeout mismatch incomplete notice_unverified unchecked "
                "missing duplicate unexpected unmatched leak visibility_unverified food_unfinished").split()
        metrics.append(dict(phase=p, **{k: counts[k] for k in keys},
                            success_pct=rate(counts["success"], counts["planned"]),
                            median_ms=median(delays) if delays else None,
                            p95_ms=sorted(delays)[ceil(.95*len(delays))-1] if delays else None))
    return dict(metrics=metrics, ownership=groups, issues=issues,
                orphan_records=sum(r["trial"] not in by_trial for r in seen.values()))


def chart(result, label):
    """Self-contained SVG with one common scale for each pair of phase bars."""
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 820 528" role="img">',
             f'<title>E3 雙秤交接 · {label}</title>',
             '<rect width="820" height="528" fill="#f5f8fa" rx="14"/>',
             '<g font-family="system-ui, sans-serif" fill="#18354a" font-size="16">',
             f'<text x="26" y="40" font-size="21" font-weight="bold">雙秤交接　/　{label}</text>']
    metrics = result["metrics"]
    groups = [g for g in result["ownership"] if g["group"] == "all"]
    colors = ("#116e70", "#415ea5")
    for i, name in enumerate(("主測", "換回情境")):
        x = 555+i*110
        parts.append(f'<rect x="{x}" y="26" width="13" height="13" fill="{colors[i]}"/>')
        parts.append(f'<text x="{x+20}" y="39">{name}</text>')
    items = [("換人成功率", [m["success_pct"] for m in metrics], "%", 100),
             ("錯誤歸屬率", [g["wrong_pct"] for g in groups], "%", 100),
             ("延遲中位數", [m["median_ms"] for m in metrics], " ms", 10000),
             ("延遲 P95", [m["p95_ms"] for m in metrics], " ms", 10000)]
    for key, name in (("missing", "漏記"), ("duplicate", "重複"), ("leak", "越權可見")):
        items.append((name, [m[key] for m in metrics], " 筆", None))
    scale = max(1, *(v for _, values, _, _ in items[4:] for v in values))
    for j, (name, values, unit, limit) in enumerate(items):
        y = 70+j*60
        parts.append(f'<text x="26" y="{y+22}">{name}</text>')
        for i, v in enumerate(values):
            top = y+i*22
            text = "N/A" if v is None else f"{v:g}{unit}"
            width = 490*(v or 0)/(limit or scale)
            parts.append(f'<rect x="150" y="{top}" width="490" height="12" rx="3" fill="#e1e8ed"/>')
            parts.append(f'<rect x="150" y="{top}" width="{width:.3f}" height="12" rx="3" fill="{colors[i]}"/>')
            parts.append(f'<text x="790" y="{top+12}" text-anchor="end">{text}</text>')
    parts.append(f'<text x="26" y="510" font-size="14">滿刻度為 100%、10,000 ms 或 {scale} 筆。延遲只計成功試次，無分母標示 N/A。</text></g></svg>')
    return "\n".join(parts)


def report(folder):
    data = load(folder)
    mode = data["mode"]
    label = {"practice": "演練資料", "field": "實機輸入，待人工驗收"}[mode]
    result = analyze(data)
    result["mode"] = mode
    result["run_id"] = data.get("run_id", folder.name)
    figure = chart(result, label)
    (folder/"overview.svg").write_text(figure+"\n", encoding="utf-8")
    for name in ("metrics", "ownership"):
        rows = result[name]
        export(folder/(name+".csv"), list(rows[0]), rows)
    (folder/"summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    html = ['<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>E3 雙秤驗收</title>',
            '<style>body{max-width:850px;margin:4% auto;font:16px/1.6 system-ui;color:#163c42;padding:1rem}'
            'meter{width:55%}table{width:100%;text-align:right;border-collapse:collapse}'
            'svg{display:block;width:100%;height:auto}td,th{padding:.25rem;border-bottom:1px solid #ccc}td:first-child{text-align:left}'
            'li{color:#943c22}</style>', f'<h1>E3 雙秤驗收 · {label}</h1>']
    html.append(figure)
    for m, title in zip(result["metrics"], ("主測", "換回情境")):
        html += [f'<h2>{title}</h2>', '<meter min="0" max="{planned}" value="{success}"></meter> '
                 '換人成功 {success} / {planned}（{success_pct}%）'.format(**m),
                 '<p>已執行 {executed} · 重試 {retries} · 未測 {untested} · 逾時 {timeout} · 不一致 {mismatch} · 資料不足 {incomplete} · '
                 '通知未核 {notice_unverified}</p>'.format(**m),
                 '<p>成功延遲中位數 {} ms · P95 {} ms</p>'.format(
                     *(m[k] if m[k] is not None else "N/A" for k in ("median_ms", "p95_ms"))),
                 '<p>未核對試次 {unchecked} · 未核對紀錄 {unverified_records} · 漏記 {missing} · 重複 {duplicate} · 多建 {unexpected} · '
                 '無法對照 {unmatched} · 越權可見 {leak} · 本人可見性未核 {visibility_unverified} · 飲食未完成 {food_unfinished}</p>'.format(**m),
                 '<table><tr><th>分組</th><th>錯歸</th><th>可對照</th><th>錯歸率</th></tr>']
        for g in result["ownership"]:
            if g["phase"] == m["phase"]:
                pct = "N/A" if g["wrong_pct"] is None else str(g["wrong_pct"])+"%"
                html.append('<tr><td>{group}</td><td>{wrong}</td><td>{records}</td><td>'.format(**g)+pct+'</td></tr>')
        html.append('</table>')
    html.append('<h2>待檢查項目</h2><p>未歸入試次的紀錄 {} 筆。未測、未核對或無分母均不能判定通過。</p><ul>'.format(result["orphan_records"]))
    html.extend("<li>"+escape(issue)+"</li>" for issue in result["issues"])
    (folder/"report.html").write_text("\n".join(html)+"</ul></html>\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="action")
    create = commands.add_parser("init")
    create.add_argument("folder", type=Path)
    create.add_argument("--mode", choices=("practice", "field"), default="practice")
    commands.add_parser("simulate").add_argument("folder", type=Path)
    commands.add_parser("report").add_argument("folder", type=Path)
    args = parser.parse_args()
    if args.action == "init":
        init(args.folder, args.mode)
    else:
        if args.action == "simulate":
            init(args.folder, "practice", simulate=True)
        print(json.dumps(report(args.folder), ensure_ascii=False, indent=2))
