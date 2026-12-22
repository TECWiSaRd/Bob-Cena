"""Activity history: what happened that you'd want to look back on (manual 36).

Always on, unlike the timeline (which records everything and is off by default). It keeps routine runs, profile changes, paired devices,
tablet PINs, owner commands, alerts and emergency stops: one JSON line each in logs/history/history.jsonl, in a few small files, so it can never
fill the card. Owner only: /history, and the History tab of the app's Manage Bob. It keeps names and what was done, never a secret, a PIN, a
pairing code or a key. Claude has no way to read it.

Anything can add a line with history.record(kind, text, who), which does nothing until Bob opens the store.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

log = logging.getLogger("bob.history")

KINDS = {"routine": "routines", "profile": "profiles", "device": "paired devices", "tablet": "shared tablets", "owner": "owner commands",
         "alert": "alerts sent", "safety": "emergency stops"}
MAX_BYTES = 512 * 1024         # one file; the newest four are kept (about 2 MB, many thousands of lines)
KEEP = 4


class History:
    def __init__(self, folder: Path, clock=time.time):
        self.folder, self._clock = Path(folder), clock
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self.folder / "history.jsonl"

    def record(self, kind: str, text: str, who: str | None = None) -> None:
        """Add a line. Never raises: a full card must not stop Bob."""
        row = {"t": datetime.fromtimestamp(self._clock()).isoformat(timespec="seconds"), "kind": kind if kind in KINDS else "owner",
               "text": " ".join(str(text).split())[:300]}
        if who:
            row["who"] = " ".join(str(who).split())[:60]
        try:
            with self._lock:
                self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                if self.path.exists() and self.path.stat().st_size > MAX_BYTES:
                    for n in range(KEEP - 1, 0, -1):
                        older = self.folder / f"history.{n}.jsonl"
                        if n == KEEP - 1:
                            older.unlink(missing_ok=True)
                        newer = self.path if n == 1 else self.folder / f"history.{n - 1}.jsonl"
                        if newer.exists():
                            newer.rename(older)
                with open(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a") as f:
                    f.write(json.dumps(row) + "\n")
        except OSError as e:
            log.warning("history write failed (%s)", e)

    def search(self, words: str = "", kind: str | None = None, since: float | None = None, limit: int = 50) -> list[dict]:
        """Newest first. `words` must all appear (in the text or who, any case); `since` is a timestamp."""
        terms = [w.lower() for w in str(words).split()]
        out = []
        files = [self.path] + [self.folder / f"history.{n}.jsonl" for n in range(1, KEEP)]
        with self._lock:
            for path in files:
                try:
                    lines = path.read_text(errors="replace").splitlines()
                except OSError:
                    continue
                for line in reversed(lines):
                    try:
                        row = json.loads(line)
                        when = datetime.fromisoformat(row["t"]).timestamp()
                    except (ValueError, KeyError, TypeError):
                        continue
                    if since is not None and when < since:
                        return out
                    if kind and row.get("kind") != kind:
                        continue
                    hay = f"{row.get('text', '')} {row.get('who', '')}".lower()
                    if all(t in hay for t in terms):
                        out.append(row)
                        if len(out) >= limit:
                            return out
        return out


def parse_query(raw: str, now: float) -> tuple[str, str | None, float | None]:
    """'/history kai kind:tablet since:2d' -> ("kai", "tablet", a timestamp two days ago)."""
    words, kind, since = [], None, None
    for word in str(raw).split():
        if word.startswith("kind:") and word[5:] in KINDS:
            kind = word[5:]
        elif word.startswith("since:") and (m := re.fullmatch(r"(\d+(?:\.\d+)?)([mhd])", word[6:])):
            since = now - float(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)]
        else:
            words.append(word)
    return " ".join(words), kind, since


def describe(row: dict) -> str:
    when = row.get("t", "").replace("T", " ")[:16]
    return f"{when}  {row.get('kind', ''):8s} {row['text']}" + (f"  ({row['who']})" if row.get("who") else "")


_active: History | None = None


def set_active(store: History | None) -> None:
    global _active
    _active = store


def record(kind: str, text: str, who: str | None = None) -> None:
    if _active is not None:
        _active.record(kind, text, who)
