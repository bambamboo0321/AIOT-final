"""Embed verified, synthetic demo snapshots in the same responsive, offline UI."""
import json
from pathlib import Path

root = Path(__file__).parent
frames = json.loads((root/"frames.json").read_text())
assert len(frames) == 11 and frames[-1]["meals"][0]["eaten_g"] == 400
page = (root.parent/"index.html").read_text()
assert page.count("const replay = null") == 1
payload = json.dumps(frames, separators=(",", ":")).replace("<", r"\u003c")
(root/"H4-Demo.html").write_text(page.replace("const replay = null", "const replay = "+payload))
