"""PINs for a shared tablet (manual 34): who is using it right now.

A tablet paired with `/pair shared` belongs to nobody. It opens on a lock screen with a profile picker; a person taps their name
and types their PIN, and from then on the tablet acts as them (their profile, their Claude key) until it is locked again, by
hand or after a few idle minutes.

- PINs are 4 to 8 digits, kept in pins.json only as a salted scrypt hash (never in git, never copied by deploy.sh).
- Five wrong PINs for a person lock that person out of every tablet for five minutes.
- A person sets or changes their own PIN from their own phone or computer, or on the tablet once switched in (the old PIN is needed
  to change it). The owner can set anyone's on the Pi with `python3 pins.py set NAME`, and clear one with `/pin clear NAME`.
- A session lives in memory only: restarting Bob locks every tablet.
"""
from __future__ import annotations

import getpass
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("bob.pins")

PIN_RE = re.compile(r"^[0-9]{4,8}$")
MAX_WRONG = 5
LOCKOUT_SECONDS = 300
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}


def person_key(name: str) -> str:
    """How people are compared: lower case, one space between words (the same as identity.py)."""
    return " ".join(str(name).lower().split())


class PinStore:
    """Each person's PIN, hashed. The file is read again on every check, so `python3 pins.py set` works while Bob runs."""

    def __init__(self, path: Path | None, clock=time.monotonic):
        self.path, self._clock = (Path(path) if path else None), clock
        self._lock = threading.Lock()
        self._memory: dict[str, dict] = {}                    # no path = kept in memory (tests)
        self._wrong: dict[str, list[float]] = {}             # person -> times of recent wrong PINs

    def _read(self) -> dict[str, dict]:
        if self.path is None:
            return dict(self._memory)
        try:
            data = json.loads(self.path.read_text())
            return {str(k): dict(v) for k, v in data.get("people", {}).items() if isinstance(v, dict)}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, AttributeError) as e:
            log.warning("pins.json is unreadable (%s): nobody can switch in on a shared tablet until it is fixed", e)
            return {}

    def _write(self, people: dict[str, dict]) -> None:
        if self.path is None:
            self._memory = people
            return
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"people": people}, f, indent=1)
        os.replace(tmp, self.path)

    @staticmethod
    def _hash(pin: str, salt: bytes) -> str:
        return hashlib.scrypt(pin.encode(), salt=salt, dklen=32, maxmem=64 * 1024 * 1024, **SCRYPT).hex()

    def people(self) -> list[str]:
        """The names to show on the lock screen: everyone with a PIN, as they like their name written."""
        return sorted((v.get("display") or k for k, v in self._read().items()), key=str.lower)

    def has(self, person: str) -> bool:
        return person_key(person) in self._read()

    def display(self, person: str) -> str | None:
        entry = self._read().get(person_key(person))
        return (entry.get("display") or person_key(person)) if entry else None

    def set(self, person: str, pin: str, display: str | None = None) -> None:
        if not PIN_RE.match(pin or ""):
            raise ValueError("a PIN is 4 to 8 digits")
        key = person_key(person)
        if not key:
            raise ValueError("whose PIN?")
        salt = secrets.token_bytes(16)
        with self._lock:
            people = self._read()
            people[key] = {"display": display or people.get(key, {}).get("display") or person.strip(),
                           "salt": salt.hex(), "hash": self._hash(pin, salt), "set": time.time()}
            self._write(people)
            self._wrong.pop(key, None)

    def clear(self, person: str) -> bool:
        key = person_key(person)
        with self._lock:
            people = self._read()
            if key not in people:
                return False
            del people[key]
            self._write(people)
            self._wrong.pop(key, None)
            return True

    def locked_for(self, person: str) -> float:
        """Seconds until this person may try again (0 = they may)."""
        key = person_key(person)
        now = self._clock()
        with self._lock:
            recent = [t for t in self._wrong.get(key, []) if now - t < LOCKOUT_SECONDS]
            self._wrong[key] = recent
            return LOCKOUT_SECONDS - (now - recent[-MAX_WRONG]) if len(recent) >= MAX_WRONG else 0.0

    def check(self, person: str, pin: str) -> bool:
        """True when this is the person's PIN. A wrong one counts toward the lockout; a locked-out person is refused without checking."""
        key = person_key(person)
        now = self._clock()
        with self._lock:
            # Count the try before the (slow) check, so guesses sent in parallel can't all slip through before the first is recorded.
            recent = [t for t in self._wrong.get(key, []) if now - t < LOCKOUT_SECONDS]
            if len(recent) >= MAX_WRONG:
                self._wrong[key] = recent
                return False
            self._wrong[key] = recent + [now]
            if len(self._wrong) > 2000:                         # invented names must not grow this without end
                oldest = min(self._wrong, key=lambda k: self._wrong[k][-1] if self._wrong[k] else 0)
                self._wrong.pop(oldest, None)
        entry = self._read().get(key)
        ok = False
        if entry is not None and isinstance(pin, str) and PIN_RE.match(pin):
            try:
                ok = hmac.compare_digest(self._hash(pin, bytes.fromhex(entry["salt"])), entry["hash"])
            except (KeyError, ValueError, TypeError):
                ok = False
        else:
            self._hash("0000", b"\0" * 16)                    # the same time spent whether or not the person exists
        if ok:
            with self._lock:
                self._wrong.pop(key, None)
        return ok


class Sessions:
    """Who is switched in on each shared device. In memory only; one person per device; ends after `idle` seconds unused."""

    def __init__(self, idle_seconds: float = 300.0, clock=time.monotonic):
        self.idle, self._clock = float(idle_seconds), clock
        self._lock = threading.Lock()
        self._by_device: dict[str, dict] = {}

    def open(self, device: str, person: str) -> str:
        token = secrets.token_urlsafe(24)
        with self._lock:
            self._by_device[device] = {"token": token, "person": person, "seen": self._clock()}
        return token

    def check(self, device: str, token: str) -> str | None:
        """The person switched in on this device, if `token` is its current session and it hasn't gone idle. Using it keeps it alive."""
        if not token:
            return None
        with self._lock:
            s = self._by_device.get(device)
            if s is None or not hmac.compare_digest(s["token"], token):
                return None
            now = self._clock()
            if now - s["seen"] > self.idle:
                del self._by_device[device]
                return None
            s["seen"] = now
            return s["person"]

    def close(self, device: str) -> bool:
        with self._lock:
            return self._by_device.pop(device, None) is not None

    def close_person(self, person: str) -> int:
        """Lock every tablet this person is switched in on (their PIN was cleared or changed)."""
        key = person_key(person)
        with self._lock:
            gone = [d for d, s in self._by_device.items() if person_key(s["person"]) == key]
            for d in gone:
                del self._by_device[d]
            return len(gone)


def _cli(argv: list[str]) -> int:
    base = Path(__file__).resolve().parent
    store = PinStore(base / "pins.json")
    if len(argv) >= 2 and argv[0] == "set":
        name = " ".join(argv[1:])
        pin = getpass.getpass(f"New PIN for {name} (4 to 8 digits, not shown): ")
        if pin != getpass.getpass("Type it again: "):
            print("They didn't match; nothing changed.")
            return 1
        try:
            store.set(name, pin)
        except ValueError as e:
            print(f"Not changed: {e}")
            return 1
        print(f"PIN set for {name}. A tablet that has them switched in keeps going until it locks.")
        return 0
    if len(argv) >= 2 and argv[0] == "clear":
        name = " ".join(argv[1:])
        print(f"cleared {name}'s PIN" if store.clear(name) else f"{name} has no PIN")
        return 0
    if argv[:1] == ["list"]:
        print("\n".join(store.people()) or "nobody has a PIN yet")
        return 0
    print("usage: python3 pins.py set NAME | clear NAME | list   (manual 34)")
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
