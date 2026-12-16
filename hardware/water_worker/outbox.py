"""Durable FIFO queue on disk; items survive a crash or power loss.

Items are sent strictly in order and the flush stops at the first
`Unavailable`, so a `complete` is never sent before its `start`. An item the
receiver refuses (`ApiError` or any other `Rejected`) moves to `dead/` and is
kept for analysis; the queue then continues.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple


class Rejected(Exception):
    """Permanent failure for one item (wraps the receiver's error)."""


class Outbox:
    def __init__(self, root, unavailable: Tuple[type, ...], rejected: Tuple[type, ...]):
        self.root = Path(root)
        self.pending = self.root / "pending"
        self.dead = self.root / "dead"
        for d in (self.root, self.pending, self.dead):
            d.mkdir(parents=True, exist_ok=True)
            os.chmod(d, 0o700)
        self.unavailable = unavailable
        self.rejected = rejected
        self._seq_file = self.root / "seq"
        existing = sorted(self.pending.glob("*.json")) + sorted(self.dead.glob("*.json"))
        saved = int(self._seq_file.read_text()) if self._seq_file.exists() else 0
        self._seq = max([saved] + [int(p.name.split("-", 1)[0]) for p in existing])

    def put(self, kind: str, item: dict) -> Path:
        self._seq += 1
        self._seq_file.write_text(str(self._seq))
        path = self.pending / f"{self._seq:012d}-{kind}.json"
        _write(path, {"kind": kind, "queued_at": time.time(), **item})
        return path

    def items(self) -> List[Path]:
        return sorted(self.pending.glob("*.json"))

    def __len__(self) -> int:
        return len(self.items())

    def flush(self, send: Callable[[dict], object],
              on_done: Optional[Callable[[dict, object], None]] = None,
              on_dead: Optional[Callable[[dict, Exception], None]] = None) -> int:
        """Send items in order; return how many left the queue."""
        moved = 0
        for path in self.items():
            item = json.loads(path.read_text(encoding="utf-8"))
            try:
                result = send(item)
            except self.unavailable:
                break
            except self.rejected as exc:
                item["error"] = str(exc)
                _write(self.dead / path.name, item)
                path.unlink()
                moved += 1
                if on_dead:
                    on_dead(item, exc)
                continue
            path.unlink()
            moved += 1
            if on_done:
                on_done(item, result)
        return moved


def _write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
