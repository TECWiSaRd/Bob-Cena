"""Nicknames: what the app calls a person (manual 34).

A person picks a nickname in the app (More, Your name). It is kept on Bob in nicknames.json, against the person's real name, so it follows
them to every device and to a shared tablet. It only changes what the app SHOWS: profiles, limits, Claude's keys, the log and /devices all
still use the real name, so a nickname can never make someone else of you. The owner can clear one with /nick NAME clear.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

log = logging.getLogger("bob.nicknames")

MAX_LENGTH = 30


def person_key(name: str) -> str:
    """The comparison form of a name: lower case, one space between words (the same as identity.py and pins.py)."""
    return " ".join(str(name).lower().split())


def clean(text: str) -> str:
    """A nickname as it will be kept: printable characters only, one space between words, at most 30 long. May be empty."""
    words = "".join(ch if ch.isprintable() else " " for ch in str(text)).split()
    return " ".join(words)[:MAX_LENGTH].strip()


class Nicknames:
    def __init__(self, path: Path | None):
        self.path = Path(path) if path else None             # no path = kept in memory (tests)
        self._lock = threading.Lock()
        self._memory: dict[str, str] = {}

    def _read(self) -> dict[str, str]:
        if self.path is None:
            return dict(self._memory)
        try:
            data = json.loads(self.path.read_text())
            return {str(k): str(v) for k, v in data.get("nicknames", {}).items()}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, AttributeError) as e:
            log.warning("nicknames.json is unreadable (%s): everyone is shown by their real name until it is fixed", e)
            return {}

    def _write(self, nicks: dict[str, str]) -> None:
        if self.path is None:
            self._memory = nicks
            return
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"nicknames": nicks}, f, indent=1)
        os.replace(tmp, self.path)

    def get(self, person: str) -> str | None:
        return self._read().get(person_key(person)) or None

    def set(self, person: str, nickname: str) -> str:
        """Keep this nickname for the person ("" clears it). Returns what was kept."""
        key, nick = person_key(person), clean(nickname)
        if not key:
            raise ValueError("whose nickname?")
        with self._lock:
            nicks = self._read()
            if nick:
                nicks[key] = nick
            else:
                nicks.pop(key, None)
            self._write(nicks)
        return nick

    def clear(self, person: str) -> bool:
        key = person_key(person)
        with self._lock:
            nicks = self._read()
            if key not in nicks:
                return False
            del nicks[key]
            self._write(nicks)
            return True

    def all(self) -> dict[str, str]:
        """person (comparison form) -> nickname"""
        return self._read()
