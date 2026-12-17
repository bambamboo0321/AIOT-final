"""Run the B4 rehearsal and print a shareable Markdown summary, never real identities."""
from collections import Counter
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
CASES = {
    "01": ("三人換人與雙秤綁定", 1),
    "02": ("暫停與原主人恢復", 1),
    "03": ("提醒、繼續及取消", 2),
    "04": ("身分驗證與跨人操作隔離", 1),
}


def summarize(xml):
    results = {key: Counter() for key in CASES}
    for case in ElementTree.parse(xml).iter("testcase"):
        name = case.get("name", "")
        group = name.removeprefix("test_b4_")[:2]
        if group not in results:
            raise ValueError(f"Unexpected test case: {name}")
        outcome = next((tag for tag in ("failure", "error", "skipped")
                        if case.find(tag) is not None), "passed")
        results[group][outcome] += 1
    print("# B4 本機演練結果\n")
    print("合成身分與重量，未驗證正式 Discord 註冊、私訊送達或實體雙秤。\n")
    print("| 組別 | 驗證項目 | 通過 / 預期 | 失敗或錯誤 | 跳過 |")
    print("|---|---|---:|---:|---:|")
    ok = True
    for key, (title, expected) in CASES.items():
        counts = results[key]
        passed = counts["passed"]
        failed = counts["failure"] + counts["error"]
        skipped = counts["skipped"]
        ok &= passed == expected and failed == skipped == 0
        print(f"| B4-{key} | {title} | {passed} / {expected} | {failed} | {skipped} |")
    return ok


def main():
    binary = os.environ.get("POSTGREST_BIN")
    if not binary or not Path(binary).is_absolute() or not os.access(binary, os.X_OK):
        sys.exit("請設定 POSTGREST_BIN 為本機 PostgREST 執行檔的絕對路徑。")
    with TemporaryDirectory() as tmp:
        xml = Path(tmp)/"results.xml"
        run = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short",
                              "experiments/h4_v2/test_b4_e2e.py", f"--junitxml={xml}"],
                             cwd=ROOT, stdout=sys.stderr)
        complete = xml.exists() and summarize(xml)
        return run.returncode or int(not complete)


if __name__ == "__main__":
    sys.exit(main())
