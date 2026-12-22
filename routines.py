"""Routines: things Bob does by himself at set times, such as "every weekday at 7:30 say good morning and play music" (manual 36).

Only safe actions: saying something, the music, sleep mode, pausing the AI, setting his goal and the lights. None of them moves him: going to
a room on a schedule waits for armed missions (Room Intelligence). Each action runs as the owner's own console command, so every usual limit
and check applies. Claude can't see or change routines.

Times are wall-clock times in [routines] timezone (empty = the Pi's own). A routine whose time has passed is never run late: after a restart, a
clock that jumped, or Bob being too busy for a couple of minutes, it is skipped and noted in the history. When the clocks go forward an hour, a
time that doesn't exist that night runs at the first moment that does.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import history

log = logging.getLogger("bob.routines")

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
SHORTHAND = {"daily": DAYS, "everyday": DAYS, "weekdays": DAYS[:5], "weekends": DAYS[5:]}
# what a routine may do: (what it is called, what it needs: None, "text", or a list of choices)
ACTIONS = {
    "say": ("Say something", "text"),
    "music": ("Music", ["play", "pause", "next", "previous"]),
    "sleep": ("Sleep mode", ["on", "off", "auto"]),
    "pause": ("Pause the AI", None),
    "goal": ("Set Bob's goal", "text"),
    "lights": ("Lights in his room", ["on", "off"]),
}
GRACE_S = 120.0                # a routine is run this late at most
JUMP_S = 300.0                 # the clock moved more than this between two looks: start again from now, running nothing in between
MAX_ROUTINES, MAX_ACTIONS, MAX_TEXT = 30, 8, 200


@dataclass
class Routine:
    name: str
    at: str                                    # "HH:MM", 24-hour
    days: tuple = DAYS
    actions: tuple = ()                        # ({"do": "say", "text": "..."}, {"do": "music", "arg": "play"}, ...)
    enabled: bool = True
    id: str = ""

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "at": self.at, "days": list(self.days), "actions": [dict(a) for a in self.actions],
                "enabled": self.enabled}


def tidy(text) -> str:
    return " ".join(str(text).split())


def check(data: dict) -> Routine:
    """A Routine from what the app or the console sent. Raises ValueError with a plain sentence."""
    if not isinstance(data, dict):
        raise ValueError("a routine should be a set of settings")
    name = tidy(data.get("name", ""))
    if not 1 <= len(name) <= 40 or not name.isprintable():
        raise ValueError("give the routine a name (up to 40 letters)")
    at = str(data.get("at", "")).strip()
    if not (m := re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", at)):
        raise ValueError(f"{name}: the time should look like 07:30 (24-hour)")
    at = f"{int(m.group(1)):02d}:{m.group(2)}"
    days = data.get("days", list(DAYS))
    if isinstance(days, str):
        days = SHORTHAND.get(days.lower(), days.lower().replace(" ", "").split(","))
    if not isinstance(days, (list, tuple)) or not days or any(str(d).lower()[:3] not in DAYS for d in days):
        raise ValueError(f"{name}: days should be some of {', '.join(DAYS)} (or daily, weekdays, weekends)")
    days = tuple(d for d in DAYS if d in {str(x).lower()[:3] for x in days})
    acts = data.get("actions", [])
    if not isinstance(acts, (list, tuple)) or not 1 <= len(acts) <= MAX_ACTIONS:
        raise ValueError(f"{name}: a routine does 1 to {MAX_ACTIONS} things")
    out = []
    for a in acts:
        do = str(a.get("do", "")).lower() if isinstance(a, dict) else ""
        if do not in ACTIONS:
            raise ValueError(f"{name}: '{do or a}' isn't something a routine can do (it can: {', '.join(ACTIONS)})")
        need = ACTIONS[do][1]
        if need == "text":
            text = tidy(a.get("text", ""))
            if not 1 <= len(text) <= MAX_TEXT or not text.isprintable():
                raise ValueError(f"{name}: '{do}' needs some text (up to {MAX_TEXT} letters)")
            out.append({"do": do, "text": text})
        elif need:
            arg = str(a.get("arg", "")).lower()
            if arg not in need:
                raise ValueError(f"{name}: '{do}' should be one of {', '.join(need)}")
            out.append({"do": do, "arg": arg})
        else:
            out.append({"do": do})
    enabled = data.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError(f"{name}: enabled should be true or false")
    return Routine(name, at, days, tuple(out), enabled, str(data.get("id", "")))


def command_for(action: dict) -> str:
    """The console command an action runs."""
    do = action["do"]
    if do in ("say", "goal"):
        return f"/{do} {action['text']}"
    if do == "music":
        return f"/music {'prev' if action['arg'] == 'previous' else action['arg']}"
    if do == "sleep":
        return f"/sleep {action['arg']}"
    if do == "lights":
        return f"/home {action['arg']}"
    return "/pause"


def parse_add(text: str) -> dict:
    """'/routine add Good morning at 7:30 weekdays do say good morning; music play' as a routine's settings. Raises ValueError."""
    m = re.fullmatch(r"\s*(.+?)\s+at\s+(\d{1,2}:\d{2})\s*(.*?)\s+do\s+(.+)", text, re.I)
    if not m:
        raise ValueError("usage: /routine add NAME at HH:MM [daily|weekdays|weekends|mon,tue,...] do ACTION; ACTION   "
                         f"(actions: {', '.join(ACTIONS)}, e.g. say good morning; music play)")
    name, at, days, rest = m.groups()
    acts = []
    for part in (p.strip() for p in rest.split(";") if p.strip()):
        do, _, arg = part.partition(" ")
        do = do.lower()
        need = ACTIONS.get(do, (None, None))[1]
        acts.append({"do": do, "text": arg} if need == "text" else {"do": do, "arg": arg.strip().lower()} if need else {"do": do})
    return {"name": name, "at": at, "days": days or "daily", "actions": acts}


class Routines:
    def __init__(self, cfg, path: Path, run_command, clock=time.time, sleep=time.sleep):
        self.cfg, self.path, self.run_command = cfg, Path(path), run_command
        self._clock, self._sleep = clock, sleep
        self._lock = threading.RLock()
        self.items: list[Routine] = []
        self._next: dict[str, datetime] = {}
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_look: float | None = None
        self.problem = ""
        self.tz = self._zone()
        self.load()

    # ---- time ----------------------------------------------------------------------------------------------------
    def _zone(self):
        name = (self.cfg.timezone or "").strip()
        if name:
            try:
                return ZoneInfo(name)
            except (ZoneInfoNotFoundError, ValueError):
                self.problem = f"[routines] timezone '{name}' isn't a time zone (like America/Los_Angeles): using the Pi's own"
                log.warning("%s", self.problem)
        return datetime.now().astimezone().tzinfo

    def now(self) -> datetime:
        return datetime.fromtimestamp(self._clock(), tz=self.tz)

    def next_after(self, r: Routine, after: datetime) -> datetime | None:
        """The first time after `after` that this routine is due, in its time zone."""
        hour, minute = (int(x) for x in r.at.split(":"))
        local = after.astimezone(self.tz)
        for ahead in range(0, 9):
            day = local.date() + timedelta(days=ahead)
            if DAYS[day.weekday()] not in r.days:
                continue
            due = datetime(day.year, day.month, day.day, hour, minute, tzinfo=self.tz)
            due = due.astimezone(timezone.utc).astimezone(self.tz)       # a time skipped when the clocks go forward becomes the next real one
            if due > after:
                return due
        return None

    # ---- the file ------------------------------------------------------------------------------------------------
    def load(self) -> str:
        with self._lock:
            try:
                data = json.loads(self.path.read_text()) if self.path.exists() else {"routines": []}
                items = [check(r) for r in data.get("routines", [])]
            except (OSError, ValueError, AttributeError) as e:
                self.problem = f"routines.json can't be used ({e}): no routines will run until it is fixed"
                log.error("%s", self.problem)
                self.items = []
                return self.problem
            self.items = self._with_ids(items)
            self._reschedule()
            return f"routines: {len(self.items)} ({sum(r.enabled for r in self.items)} on)"

    @staticmethod
    def _with_ids(items: list[Routine]) -> list[Routine]:
        seen = set()
        for r in items:
            base = r.id or re.sub(r"[^a-z0-9]+", "-", r.name.lower()).strip("-") or "routine"
            rid, n = base, 2
            while rid in seen:
                rid, n = f"{base}-{n}", n + 1
            r.id = rid
            seen.add(rid)
        return items

    def _save(self) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"routines": [r.as_dict() for r in self.items]}, f, indent=1)
        os.replace(tmp, self.path)

    def _reschedule(self) -> None:
        now = self.now()
        self._next = {r.id: due for r in self.items if r.enabled and (due := self.next_after(r, now))}

    def find(self, name_or_id: str) -> Routine | None:
        key = tidy(name_or_id).lower()
        with self._lock:
            return next((r for r in self.items if key in (r.id, r.name.lower())), None)

    def save(self, data: dict, who: str | None = None) -> Routine:
        """Add a routine, or replace the one with the same id. Raises ValueError."""
        r = check(data)
        with self._lock:
            others = [x for x in self.items if x.id != r.id or not r.id]
            if not r.id and any(x.name.lower() == r.name.lower() for x in others):
                raise ValueError(f"there is already a routine called {r.name}")
            if len(others) >= MAX_ROUTINES and not any(x.id == r.id for x in self.items):
                raise ValueError(f"Bob keeps up to {MAX_ROUTINES} routines")
            if r.id:
                self.items = [r if x.id == r.id else x for x in self.items] if any(x.id == r.id for x in self.items) else others + [r]
            else:
                self.items = self._with_ids(others + [r])
            self._save()
            self._reschedule()
        history.record("routine", f"saved {r.name}: {self.summary(r)}", who)
        return r

    def delete(self, name_or_id: str, who: str | None = None) -> bool:
        r = self.find(name_or_id)
        if r is None:
            return False
        with self._lock:
            self.items = [x for x in self.items if x.id != r.id]
            self._save()
            self._reschedule()
        history.record("routine", f"deleted {r.name}", who)
        return True

    def set_enabled(self, name_or_id: str, on: bool, who: str | None = None) -> Routine | None:
        r = self.find(name_or_id)
        if r is None:
            return None
        return self.save({**r.as_dict(), "enabled": on}, who)

    # ---- describing ----------------------------------------------------------------------------------------------
    def summary(self, r: Routine) -> str:
        days = next((k for k, v in SHORTHAND.items() if tuple(v) == r.days and k != "everyday"), ",".join(r.days))
        return f"{r.at} {days}: " + "; ".join(command_for(a)[1:] for a in r.actions)

    def next_time(self, r: Routine) -> datetime | None:
        with self._lock:
            return self._next.get(r.id)

    def describe(self) -> str:
        with self._lock:
            if not self.items:
                return ("no routines yet. /routine add NAME at HH:MM [weekdays] do say good morning; music play  (manual 36)"
                        + (f"\n{self.problem}" if self.problem else ""))
            rows = []
            for r in self.items:
                nxt = self._next.get(r.id)
                when = f"next {nxt:%a %H:%M}" if r.enabled and nxt else "OFF"
                rows.append(f"  {r.name}: {self.summary(r)}  ({when})")
        zone = getattr(self.tz, "key", None) or str(self.tz)
        return f"routines (times in {zone}):\n" + "\n".join(rows) + "\n  (/routine on|off|test|run|delete NAME)" + (f"\n{self.problem}" if self.problem else "")

    def dry_run(self, r: Routine) -> str:
        nxt = self.next_time(r)
        return (f"{r.name} would run: " + " | ".join(command_for(a) for a in r.actions)
                + (f"; next at {nxt:%a %d %b %H:%M}" if r.enabled and nxt else "; it is off"))

    # ---- running -------------------------------------------------------------------------------------------------
    def run(self, r: Routine, why: str = "on time") -> list[str]:
        """Run the routine's actions now, in order. Each one is checked again (the file may have been edited by hand)."""
        out = []
        for action in r.actions:
            cmd = f"/{action.get('do', '?')}"
            try:
                cmd = command_for(check({**r.as_dict(), "actions": [action]}).actions[0])
                said = self.run_command(cmd) or ""
            except Exception as e:                                        # one failed action doesn't stop the rest
                said = f"failed: {e}"
            out.append(f"{cmd} -> {tidy(said)[:80]}")
        log.info("ROUTINE %s (%s): %s", r.name, why, " | ".join(out))
        history.record("routine", f"ran {r.name} ({why}): " + " | ".join(out))
        return out

    def tick(self) -> list[str]:
        """Look once: run whatever is due. Returns the names it ran (for tests)."""
        ran = []
        wall = self._clock()
        with self._lock:
            moved = wall - self._last_look if self._last_look is not None else 0.0
            self._last_look = wall
            if abs(moved) > JUMP_S:
                self._reschedule()
                log.warning("ROUTINES: the clock moved by %.0f minutes; anything due meanwhile is skipped", moved / 60)
                history.record("routine", "the clock jumped: routines due in between were skipped, not run late")
                return ran
            now = self.now()
            due = [(r, self._next[r.id]) for r in self.items if r.enabled and r.id in self._next and self._next[r.id] <= now]
            for r, when in due:
                self._next[r.id] = self.next_after(r, now)
        for r, when in due:
            late = (now - when).total_seconds()
            if late <= GRACE_S:
                self.run(r)
                ran.append(r.name)
            else:
                log.warning("ROUTINE %s skipped: it was due at %s and Bob was %.0f minutes late", r.name, f"{when:%H:%M}", late / 60)
                history.record("routine", f"skipped {r.name}: due at {when:%H:%M}, {late / 60:.0f} min late")
        return ran

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="routines", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._halt.set()

    def _loop(self) -> None:
        while not self._halt.wait(5.0):
            try:
                self.tick()
            except Exception:
                log.exception("Routines failed")
