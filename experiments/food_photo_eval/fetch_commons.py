"""Download candidate food photos from Wikimedia Commons with their licenses.

Run on a computer with internet (stdlib only), then shrink on macOS:
    python3 fetch_commons.py --plan photo_plan.csv --out candidates --per-food 2
    sips -Z 1024 candidates/*.jpg candidates/*.png

For each row of the plan, searches Commons files, keeps only freely licensed
JPEG/PNG (CC0, public domain, CC BY, CC BY-SA), skips files whose categories
suggest people, and downloads Commons' own thumbnail fitted inside 1024x1024.
Writes candidates/sources.csv with title, page, license, author.
The candidates are reviewed by eye before any is used (no faces, right food).
"""

import argparse
import csv
import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://commons.wikimedia.org/w/api.php"
UA = "SmartIntake-food-photo-eval/1.0 (university AIoT project; https://github.com/bambamboo0321/AIOT-final)"
FREE = re.compile(r"^(cc0|public domain|pd\b|cc by(-sa)?( \d(\.\d)?)?\b)", re.I)
PEOPLE = re.compile(r"\b(people|persons?|portraits?|women|men|children|girls|boys|selfies?|faces)\b", re.I)


def fetch(url, timeout=60):
    """GET with backoff: Commons answers 429/503 when asked too fast."""
    for wait in (0, 3, 8, 20, 40):
        if wait:
            time.sleep(wait)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504):
                raise
            last = exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last = exc
    raise last


def get(params):
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json", "formatversion": "2"})
    return json.loads(fetch(url, timeout=30))


def strip(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


def candidates(term, limit=40):
    # 960 px is one of Commons' standard thumbnail widths (cached, not rate-limited
    # like arbitrary sizes); resize to <= 1024 px on the long edge afterwards.
    data = get({"action": "query", "generator": "search", "gsrsearch": f"{term} filetype:bitmap",
                "gsrnamespace": 6, "gsrlimit": limit, "prop": "imageinfo",
                "iiprop": "url|mime|size|extmetadata", "iiurlwidth": 960,
                "iiextmetadatafilter": "LicenseShortName|LicenseUrl|Artist|Categories"})
    pages = sorted(data.get("query", {}).get("pages", []), key=lambda p: p.get("index", 0))
    for p in pages:
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = strip(meta.get("LicenseShortName", {}).get("value"))
        cats = strip(meta.get("Categories", {}).get("value"))
        if info.get("mime") not in ("image/jpeg", "image/png") or not FREE.match(lic):
            continue
        if PEOPLE.search(p["title"]) or PEOPLE.search(cats):
            continue
        yield {"title": p["title"], "page": info.get("descriptionurl", ""), "license": lic,
               "license_url": strip(meta.get("LicenseUrl", {}).get("value")),
               "artist": strip(meta.get("Artist", {}).get("value"))[:200],
               "thumb": info.get("thumburl") or info.get("url")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default="photo_plan.csv")
    ap.add_argument("--out", default="candidates")
    ap.add_argument("--per-food", type=int, default=2)
    ap.add_argument("--ids", help="only these plan ids, comma separated")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(exist_ok=True)
    rows = []
    only = set(args.ids.split(",")) if args.ids else None
    for item in csv.DictReader(open(args.plan, encoding="utf-8")):
        if only and item["id"] not in only:
            continue
        got, seen = 0, set()
        for term in [t for t in item["search"].split("|") if t] + [item["food"]]:   # alternatives, then Chinese
            if got >= args.per_food:
                break
            try:
                for c in candidates(term):
                    if c["title"] in seen:
                        continue
                    seen.add(c["title"])
                    ext = ".png" if c["thumb"].lower().endswith(".png") else ".jpg"
                    name = f"{item['id']}-{got + 1}{ext}"
                    (out / name).write_bytes(fetch(c["thumb"]))
                    rows.append({"candidate": name, "id": item["id"], "food": item["food"], **c})
                    got += 1
                    time.sleep(1.5)
                    if got >= args.per_food:
                        break
            except Exception as exc:
                print(f"{item['id']} {item['food']}: error {exc}")
            time.sleep(1.5)
        print(f"{item['id']} {item['food']}: {got}")
    with open(out / "sources.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["candidate", "id", "food", "title", "page", "license",
                                           "license_url", "artist", "thumb"])
        w.writeheader()
        w.writerows(rows)
    print(f"done: {len(rows)} files in {out}/")


if __name__ == "__main__":
    main()
