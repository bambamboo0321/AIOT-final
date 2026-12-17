"""Offline E3 field plan and reconciliation. No network, DB or third-party dependencies."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime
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


def init(folder, mode):
    folder.mkdir(parents=True, exist_ok=False)
    (folder/"mode.txt").write_text(mode+"\n", encoding="utf-8")
    for name, rows in plan().items():
        export(folder/(name+".csv"), FIELDS[name].split(), rows)


def load(folder):
    data = {}
    for name, expected in plan().items():
        with (folder/(name+".csv")).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != FIELDS[name].split():
                raise ValueError(f"{name}.csv 欄位不符")
            rows = []
            for line, row in enumerate(reader, 2):
                if None in row or None in row.values():
                    raise ValueError(f"{name}.csv 第 {line} 列欄數不符")
                rows.append({k: v.strip() for k, v in row.items()})
            if expected:
                key = reader.fieldnames[0]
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
    if not row["requested_at"]:
        return "untested", None
    start = timestamp(row["requested_at"])
    if not row["request_id"]:
        return "incomplete", None
    if not row["water_at"] or not row["food_at"]:
        return "timeout", None
    elapsed = [(timestamp(row[d+"_at"])-start).total_seconds() * 1000 for d in DEVICES]
    if min(elapsed) < 0:
        raise ValueError(row["step"] + " 觀測早於請求")
    ms = max(elapsed)
    if ms > 10000:
        return "timeout", ms
    if not all(row[k] for k in ("previous_version", "water_session", "food_session",
                                "water_version", "food_version", "water_owner", "food_owner")):
        return "incomplete", ms
    ok = (row["water_owner"] == row["food_owner"] == row["to_user"]
          and row["water_session"] == row["food_session"]
          and int(row["water_version"]) == int(row["food_version"]) == int(row["previous_version"])+1)
    return ("success" if ok else "mismatch"), ms


def rate(num, total):
    return round(100*num/total, 3) if total else None


def analyze(data):
    issues, metrics, groups = [], [], []
    by_trial = {t["trial"]: t for t in data["trials"]}
    phase = {s["step"]: s["phase"] for s in data["switches"]}
    observed = defaultdict(list)
    seen, sources, requests = {}, {}, set()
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
        for row in data["switches"]:
            if row["phase"] != p:
                continue
            result, ms = assess(row)
            if row["request_id"]:
                if row["request_id"] in requests:
                    raise ValueError(row["step"]+" 重複 request_id，重試請另記")
                requests.add(row["request_id"])
            counts["planned"] += 1
            counts[result] += 1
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
                viewers = set(filter(None, r["visible_to"].split("|")))
                if viewers - {t["expected_owner"]}:
                    counts["leak"] += 1
                    issues.append(tid+" 非本人可見")
                if t["expected_owner"] not in viewers:
                    counts["visibility_unverified"] += 1
                if not r["source_id"] or r["source_id"] != t["source_id"] or r["actual_owner"] not in USERS:
                    counts["unmatched"] += 1
                    issues.append(tid+" 無法核對來源或歸屬")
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
        keys = ("planned success untested timeout mismatch incomplete notice_unverified unchecked "
                "missing duplicate unexpected unmatched leak visibility_unverified food_unfinished").split()
        metrics.append(dict(phase=p, **{k: counts[k] for k in keys},
                            success_pct=rate(counts["success"], counts["planned"]),
                            median_ms=median(delays) if delays else None,
                            p95_ms=sorted(delays)[ceil(.95*len(delays))-1] if delays else None))
    return dict(metrics=metrics, ownership=groups, issues=issues,
                orphan_records=sum(r["trial"] not in by_trial for r in seen.values()))


def report(folder):
    mode = (folder/"mode.txt").read_text(encoding="utf-8").strip()
    label = {"practice": "演練資料", "field": "實機輸入，待人工驗收"}[mode]
    result = analyze(load(folder))
    result["mode"] = mode
    for name in ("metrics", "ownership"):
        rows = result[name]
        export(folder/(name+".csv"), list(rows[0]), rows)
    (folder/"summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    html = ['<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>E3 雙秤驗收</title>',
            '<style>body{max-width:850px;margin:4% auto;font:16px/1.6 system-ui;color:#163c42;padding:1rem}'
            'meter{width:55%}table{width:100%;text-align:right;border-collapse:collapse}'
            'td,th{padding:.25rem;border-bottom:1px solid #ccc}td:first-child{text-align:left}'
            'li{color:#943c22}</style>', f'<h1>E3 雙秤驗收 · {label}</h1>']
    for m, title in zip(result["metrics"], ("主測", "換回情境")):
        html += [f'<h2>{title}</h2>', '<meter min="0" max="{planned}" value="{success}"></meter> '
                 '換人成功 {success} / {planned}（{success_pct}%）'.format(**m),
                 '<p>未測 {untested} · 逾時 {timeout} · 不一致 {mismatch} · 資料不足 {incomplete} · '
                 '通知未核 {notice_unverified}</p>'.format(**m),
                 '<p>成功延遲中位數 {} ms · P95 {} ms</p>'.format(
                     *(m[k] if m[k] is not None else "N/A" for k in ("median_ms", "p95_ms"))),
                 '<p>未核對試次 {unchecked} · 漏記 {missing} · 重複 {duplicate} · 多建 {unexpected} · '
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
    commands.add_parser("report").add_argument("folder", type=Path)
    args = parser.parse_args()
    if args.action == "init":
        init(args.folder, args.mode)
    else:
        print(json.dumps(report(args.folder), ensure_ascii=False, indent=2))
