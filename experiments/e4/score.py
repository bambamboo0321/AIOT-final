"""Generate a blank crossover schedule or score one de-identified E4 run offline."""
import argparse
import csv
import math
from pathlib import Path
from statistics import median
from uuid import UUID

TASKS = ("W1", "F1", "W2", "F2")
METHODS = ("manual", "smart")
LIMIT = 180
TOLERANCE = 5
FIXED = ("person", "order", "task", "method")
FIELDS = (*FIXED, "status", "seconds", "steps", "corrections", "truth", "saved",
          "item_ok", "owner_ok", "sensor_event_id", "evidence")


def schedule():
    for i, person in enumerate("ABC"):
        tasks = TASKS[i:] + TASKS[:i]
        for block in range(2):
            for j, task in enumerate(tasks):
                # Each person starts twice with each method, once per task type.
                index = (i + TASKS.index(task)//2 + block) % 2
                yield dict(person=person, order=str(block*4+j+1), task=task, method=METHODS[index])


def template(path):
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(schedule())


def number(row, field, *, integer=False, minimum=0):
    value = (int if integer else float)(row[field])
    if not math.isfinite(value) or value < minimum:
        raise ValueError(field)
    return value


def load(path):
    excluded = {line.split()[0] for line in (Path(__file__).resolve().parents[1] /
                "excluded_sensor_events.txt").read_text().splitlines() if line.strip() and not line.startswith("#")}
    expected = {tuple(row[k] for k in FIXED) for row in schedule()}
    results, events = [], set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != list(FIELDS):
            raise ValueError("欄位與空白表不符")
        for line, raw in enumerate(reader, 2):
            if None in raw or None in raw.values():
                raise ValueError(f"第 {line} 列欄數不符")
            row = {k: v.strip() for k, v in raw.items()}
            key = tuple(row[k] for k in FIXED)
            if key not in expected:
                raise ValueError(f"第 {line} 列試次重複或排程已改動")
            expected.remove(key)
            status = row["status"]
            if not status and not any(row[k] for k in FIELDS[4:]):
                continue
            if status not in ("done", "missing", "timeout", "error"):
                raise ValueError(f"第 {line} 列 status 不符")
            try:
                seconds = number(row, "seconds", minimum=0.001)
                steps = number(row, "steps", integer=True)
                edits = number(row, "corrections", integer=True)
                truth = number(row, "truth", minimum=0.001)
                if seconds > LIMIT or (status == "timeout" and seconds != LIMIT) or edits > steps:
                    raise ValueError("時間或修正次數")
                if not row["evidence"]:
                    raise ValueError("缺少證據代號")
                event = str(UUID(row["sensor_event_id"])) if row["sensor_event_id"] else ""
                if event and not (row["task"].startswith("W") and row["method"] == "smart"):
                    raise ValueError("僅半自動飲水試次可填事件 ID")
                if event and (event in events or event in excluded):
                    raise ValueError("重複或排除的感測事件")
                if event:
                    events.add(event)
                if row["owner_ok"] == "0":
                    raise ValueError("疑似跨人歸屬，停止驗收並通知 pi")
                done = status == "done"
                if done:
                    if row["owner_ok"] != "1" or row["item_ok"] not in ("0", "1"):
                        raise ValueError("請核對主人及品項")
                    if row["task"].startswith("W") and row["method"] == "smart" and not event:
                        raise ValueError("缺少水秤事件 ID")
                    error = abs(number(row, "saved")-truth)
                    row["accurate"] = row["item_ok"] == "1" and error <= TOLERANCE
                    row["error"] = error
                elif row["saved"] or row["item_ok"] or row["owner_ok"]:
                    raise ValueError("未完成的最終欄位須留白")
                row.update(seconds=seconds, steps=steps, corrections=edits)
                results.append(row)
            except ValueError as exc:
                raise ValueError(f"第 {line} 列資料不符，請檢查 {exc}") from exc
    if expected:
        raise ValueError("請保留所有排程列，未測項目留白")
    return results


def ratio(n, d):
    return f"{n}/{d} ({n/d:.1%})" if d else "N/A"


def middle(rows, field):
    return f"{median(r[field] for r in rows):.2f}" if rows else "N/A"


def report(rows):
    lines = ["# E4 輸入資料統計", "", f"已執行 {len(rows)}/24，未測 {24-len(rows)}。需人工核對真值與證據。", "",
             "| 任務 | 方式 | 執行 | 完成率 | 漏記率 | 逾時 | 錯誤 | 秒 | 步驟 | 修正 | 準確率 | MAE |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for kind, unit in (("W", "水 mL"), ("F", "食物 g")):
        pairs = {}
        for method in METHODS:
            part = [r for r in rows if r["task"][0] == kind and r["method"] == method]
            done = [r for r in part if r["status"] == "done"]
            counts = [sum(r["status"] == code for r in part) for code in ("missing", "timeout", "error")]
            n = len(part)
            values = [unit, method, f"{n}/6", ratio(len(done), n), ratio(counts[0], n), *counts[1:],
                      *(middle(done, k) for k in ("seconds", "steps", "corrections")),
                      ratio(sum(r["accurate"] for r in done), len(done)),
                      f"{sum(r['error'] for r in done)/len(done):.2f}" if done else "N/A"]
            lines.append("| " + " | ".join(map(str, values)) + " |")
            for r in done:
                pairs.setdefault((r["person"], r["task"]), {})[method] = r["seconds"]
        savings = [p["manual"]-p["smart"] for p in pairs.values() if len(p) == 2]
        delta = f"{median(savings):+.2f} 秒" if savings else "N/A"
        lines.append(f"| {unit} | 配對節省 | {len(savings)}/6 | — | — | — | — | {delta} | — | — | — | — |")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "report"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if args.action == "init":
        args.path.parent.mkdir(parents=True, exist_ok=True)
        template(args.path)
    else:
        print(report(load(args.path)))
