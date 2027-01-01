"""Self-driving: along a way Bob was driven once, which can be any drive from /record (manual 37).

Something looks at what the camera sees and says how to steer:

    memory      Bob himself, by comparing it with the pictures of that drive (driver/retrace.py). It needs no other computer.
    gnm, vint   neural models on another computer, which runs the `driver` program. It pairs as a "driving computer" (/pair driver): it can fetch
                pictures while one of these two is switched on, read the chosen route and send suggestions, and every other request from it is
                refused (appapi.py).

They only SAY how, and nothing in this file knows the wheels. The one place that listens is Controller.self_move in bob.py: only to memory, only if
the owner put `steer = true` under [selfdrive] in his settings, and only for as long as somebody holds the button in the app (SelfDrive.along). The
app shows what is said, and drive recordings keep it, so it can be compared with how a person drove. (Tests check all of that.)"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from driver import route as routes
from recorder import NAME

log = logging.getLogger("bob.selfdrive")

MODELS = {"memory": "Memory", "gnm": "GNM", "vint": "ViNT"}
WHY = {"lost": "he doesn't recognise this place", "bare": "he can't see enough here to know where he is: it is too dark, or there is only a bare wall",
       "end": "this is the end of the route", "stuck": "the wheels are on but he isn't getting anywhere",
       "blocked": "something ahead looks different from the drive he remembers"}
DRIVER_SEEN_S = 10.0       # a driving computer that asked for something this recently is connected
HELD_S = 1.5               # a press not heard of for this long is over, so a connection that comes back can't start him again


@dataclass
class Press:
    """Somebody's thumb on "Hold to let him drive"."""
    run: str               # which run of their app
    number: int            # goes up with every press
    heard: float
    over: str = ""         # why it doesn't count any more


class SelfDrive:
    """`picture` and `wheels` are for memory: the newest camera picture, and (left, right, least power, speed cap) of the wheels at this moment, to
    look at only. Without them there is just the driving computer."""

    def __init__(self, cfg, recordings: Path, clock=time.monotonic, picture=None, wheels=None, fov: float = 87.0, on_event=lambda **kw: None,
                 checker=None):
        self.cfg, self.recordings, self._clock, self._on_event = cfg, Path(recordings), clock, on_event
        self.checker = checker                   # says whether a drive is a good route for memory (routecheck.py)
        self._lock = threading.Lock()
        self.on = False                          # always off when Bob starts
        self.route, self._pictures, self._way = "", [], None
        self._last: dict | None = None
        self.note = ""                           # why memory has nothing to say, when it hasn't
        self._driver, self._driver_at = "", float("-inf")
        self._listed, self._listed_at = [], float("-inf")
        self._presses: dict[str, Press] = {}     # the newest press of each device: one that is over stays over
        self._holder = ""                        # the device whose press counts
        self._trail: deque[str] = deque(maxlen=60)      # how he steered in this press, for the log
        self._noted = None                       # when the picture was taken that was written there last
        self.stopped = ""                        # why he last stopped by himself
        self.drives = 0                          # memory knows the route from this many recordings (0 = it hasn't looked yet)
        self.memory = Memory(self, picture, wheels, fov, clock) if picture and wheels else None

    @property
    def model(self) -> str:
        return self.cfg.model if self.cfg.model in MODELS else "memory"

    # ---- the owner's side ------------------------------------------------------------------------------------------
    def start(self) -> str | None:
        """Begin. Returns why not, or None."""
        with self._lock:
            if not self.route:
                return "choose a route first: /selfdrive route NAME (any drive from /record)"
            self.on, self._last, self.note, self.stopped = True, None, "", ""
        if self.memory is not None:
            self.memory.begin()
        log.info("SELF-DRIVE on (%s, route %s): %s", MODELS[self.model], self.route,
                 "he drives while somebody holds the button in the app" if self.may_steer() else "it only suggests")
        return None

    def stop(self) -> None:
        self.let_go("self-driving was switched off")
        with self._lock:
            was, self.on, self._last = self.on, False, None
        if was:
            log.info("SELF-DRIVE off")

    def set_route(self, name: str) -> str | None:
        """Use a recorded drive as the route. Returns what is wrong with it, or None."""
        folder = self.recordings / name
        if not NAME.fullmatch(name) or folder.is_symlink() or not folder.is_dir():
            return f"there is no recording called {name} (/record lists them)"
        try:
            rows = routes.forward(routes.usable(folder))
        except (OSError, UnicodeDecodeError) as e:
            return f"couldn't read that recording: {e}"
        pictures = [folder / r["file"] for r in routes.pick(rows)]
        if len(pictures) < 3:
            return "that drive is too short for a route: a few seconds of driving forward are needed"
        if len(pictures) > routes.LONGEST:
            return f"that drive is too long for a route ({len(pictures)} pictures, the most is {routes.LONGEST})"
        self.let_go("the route was changed")
        with self._lock:
            self.route, self._pictures, self._way, self._last, self.stopped = name, pictures, (name, folder, rows), None, ""
            self.drives = 0
        if self.checker is not None and self.model == "memory":
            self.checker.ask(name)
        return None

    def check(self, name: str = "") -> str:
        """Is this drive (or the chosen route, or the newest drive) a good route for memory?"""
        if self.checker is None:
            return "checking a route needs the camera and memory"
        name = name or self.route or next(iter(sorted((n for n in self._names()), reverse=True)), "")
        if not name:
            return "there is no recording yet: /record on, and drive him along the way"
        if not NAME.fullmatch(name) or name not in self._names():
            return f"there is no recording called {name} (/record lists them)"
        known = self.checker.ask(name)
        return f"{name}: {known['text']}" if known else f"looking through {name}. It takes about a fifth of the time he drove; the answer comes here and in the app"

    def forget_route(self) -> None:
        self.stop()
        with self._lock:
            self.route, self._pictures, self._way = "", [], None

    # ---- the driving computer's side -------------------------------------------------------------------------------
    def seen(self, device: str) -> None:
        self._driver, self._driver_at = device, self._clock()

    def connected(self) -> bool:
        return self._clock() - self._driver_at < DRIVER_SEEN_S

    def wants_computer(self) -> bool:
        """Is the driving computer the one that looks? Otherwise it gets no pictures."""
        return self.on and self.model != "memory"

    def state(self) -> dict:
        """What the driving computer should be doing."""
        with self._lock:
            return {"on": self.wants_computer(), "model": self.model, "route": self.route, "pictures": len(self._pictures)}

    def route_picture(self, name: str, n: int) -> bytes | None:
        with self._lock:
            if not self.wants_computer() or name != self.route or not 0 <= n < len(self._pictures):
                return None
            path = self._pictures[n]
        try:
            return path.read_bytes()
        except OSError:
            return None

    def stamp(self) -> str:
        """Goes out with each picture and comes back with the suggestion, so its age is measured on Bob's own clock."""
        return f"{self._clock():.3f}"

    def suggest(self, body: dict) -> str | None:
        """Take a suggestion from the driving computer. Returns why it was left out, or None. It can never speak for memory, the only one that is
        listened to when he drives himself."""
        try:
            left, right, taken = float(body["left"]), float(body["right"]), float(body["stamp"])
            at, distance, ms = int(body.get("at", 0)), float(body.get("distance", 0)), float(body.get("ms", 0))
        except (KeyError, TypeError, ValueError, OverflowError):
            return "bad request"
        if not all(map(math.isfinite, (left, right, taken, distance, ms))) or not (0 <= left <= 1 and 0 <= right <= 1):
            return "bad request"
        now = self._clock()
        with self._lock:
            if not self.wants_computer():
                return "off"
            if body.get("model") != self.model or body.get("route") != self.route:
                return "that is not the model or route in use any more"
            if not 0 <= now - taken + 0.001 <= self.cfg.expire_s:                 # (the stamp is rounded to a thousandth)
                return "too late"
            if self._last is not None and taken < self._last["taken"]:
                return "a newer one came first"
            last = len(self._pictures) - 1
            self._last = {"model": self.model, "left": round(left, 3), "right": round(right, 3), "at": max(0, min(at, last)), "of": last,
                          "arrived": body.get("arrived") is True, "distance": round(distance, 1), "ms": round(ms), "taken": taken}
        return None

    # ---- memory's side ---------------------------------------------------------------------------------------------
    def way(self) -> tuple[str, Path, list[dict]] | None:
        """The route for memory to compare with, or None while it isn't wanted."""
        with self._lock:
            return self._way if self.on and self.model == "memory" else None

    def remember(self, name: str, said: dict | None, note: str = "") -> None:
        """What memory says about the newest picture, or (None) why it says nothing."""
        with self._lock:
            if self.on and self.model == "memory" and name == self.route:
                self._last, self.note = None if said is None else {"model": "memory", **said}, note

    def _fresh(self) -> dict | None:
        s = self._last
        return None if not self.on or s is None or s["model"] != self.model or self._clock() - s["taken"] > self.cfg.expire_s else s

    def current(self) -> dict | None:
        """The suggestion that holds right now, or None: they go stale in a moment, so a lost connection leaves nothing behind."""
        with self._lock:
            s = self._fresh()
            return None if s is None else {k: v for k, v in s.items() if k not in ("taken", "steer")}

    # ---- somebody holds the button -----------------------------------------------------------------------------------
    def may_steer(self) -> bool:
        return bool(self.cfg.steer) and self.model == "memory"

    def along(self, who: str, run: str, number: int, cap: float, refuse: str = "", by: str | None = None) -> tuple[tuple[float, float] | None, str]:
        """A message from somebody who is holding the button: (the wheel speeds to go on with for a moment, ""), or (None, why not).

        `who` is their device, `run` which run of the app, `number` goes up with every press, `cap` is the top speed for this person, and `refuse` a
        reason from outside. Once he has stopped, that press is over whatever happens next: he never sets off again because something got better while
        a thumb was still on the button. They let go, and press again."""
        with self._lock:
            now, p = self._clock(), self._presses.get(who)
            begins = p is None or p.run != run or number > p.number
            if begins:
                if self._holder == who:
                    self._end("pressed again")
                p = self._presses[who] = Press(run, number, now)
            elif not p.over and now - p.heard > HELD_S:
                self._end("the connection was gone for a moment", himself=True)
            if number < p.number or p.over:
                return None, p.over or "that press is over"
            p.heard, s = now, self._fresh()
            why = refuse or self._cannot(s)
            if why and begins:                   # (somebody else may be holding it too, and go on)
                p.over = why
                if not self._going():
                    self.stopped = why
                self._tell("not started", why=why, at=(s or {}).get("at", 0), of=(s or {}).get("of", 0))
            elif why:
                self._end(why, himself=True)
            elif begins:
                self._end("somebody else pressed the button")
                self._holder, self.stopped = who, ""
                self._trail.clear()
                self._tell("started", by=by, at=s["at"], of=s["of"])
            if why:
                return None, why
            speeds = s["steer"](cap)
            if s["taken"] != self._noted:                                     # numbers only, never pictures: to see afterwards why he went where he went
                self._noted = s["taken"]
                self._trail.append("%s:%.2f off%+.0f beside%+.0f grip%s pull%s L%.2f R%.2f%s" % (
                    s["at"], s.get("alike", 0), s.get("off", 0), s.get("beside", 0), s.get("grip", "?"), s.get("pull", "?"), *speeds,
                    "".join(f" T{n}" for n in s.get("marks", ()))))
            return speeds, ""

    def _cannot(self, s: dict | None) -> str:
        if not self.on:
            return "self-driving is off"
        if self.model != "memory":
            return "only Memory can drive him: GNM and ViNT just suggest"
        if not self.cfg.steer:
            return "driving himself is off in his settings ([selfdrive] steer, manual 37)"
        return (self.note or "he can't see anything at the moment") if s is None else WHY.get(s["why"], s["why"])

    def let_go(self, why: str, who: str = "") -> bool:
        """A stop (from the device `who`), or somebody took over: the press that counted doesn't any more. True if somebody was holding the button."""
        with self._lock:
            return self._end("the button was let go" if who and who == self._holder else why)

    def held(self, who: str, run: str, number: int) -> bool:
        """Is this very press going on already?"""
        with self._lock:
            p = self._presses.get(who)
            return p is not None and (p.run, p.number, p.over) == (run, number, "")

    def holding(self) -> bool:
        with self._lock:
            return self._going()

    def _going(self) -> bool:
        p = self._presses.get(self._holder)
        return p is not None and not p.over and self._clock() - p.heard < HELD_S

    def _end(self, why: str, himself: bool = False) -> bool:
        p, self._holder = self._presses.get(self._holder), ""
        if p is None or p.over:
            return False
        p.over = why
        if himself:
            self.stopped = why
        s, trail = self._last or {}, list(self._trail)
        self._trail.clear()
        self._tell("stopped", why=why, at=s.get("at", 0), of=s.get("of", 0))
        if trail:
            last = "%s:%.2f off%+.0f" % (s.get("at", 0), s.get("alike", 0), s.get("off", 0))
            threading.Thread(target=log.info, args=("SELF-DRIVE steered (place:alike): %s | then %s", "; ".join(trail), last), daemon=True).start()
        return True

    def _tell(self, what: str, **kw) -> None:
        """Into the log and the timeline, from a helper thread: writing a file must never hold up a stop."""
        log.info("SELF-DRIVE %s at picture %s of %s%s", what, kw["at"], kw["of"], f": {kw['why']}" if "why" in kw else "")
        threading.Thread(target=self._on_event, kwargs={"action": what, "route": self.route, **kw}, daemon=True).start()

    # ---- showing it ------------------------------------------------------------------------------------------------
    def recorded(self) -> list[str]:
        """The newest recordings, for the app's list of routes (looked up now and then: every app asks for this all the time)."""
        now = self._clock()
        if now - self._listed_at > 5:
            self._listed, self._listed_at = sorted(self._names(), reverse=True)[:12], now
        return self._listed

    def _names(self) -> list[str]:
        try:
            return [p.name for p in self.recordings.iterdir() if NAME.fullmatch(p.name) and p.is_dir() and not p.is_symlink()]
        except OSError:
            return []

    def others(self, route: str) -> list[str]:
        """Finished recordings that aren't this route."""
        def finished(name):
            try:
                return "ended" in json.loads((self.recordings / name / "info.json").read_text())
            except (OSError, ValueError, TypeError):
                return False
        return [n for n in self._names() if n != route and finished(n)]

    def _checks(self) -> dict:
        """For the app: which drives make a good route, and what is wrong with the chosen one."""
        c = self.checker
        if c is None or self.model != "memory":
            return {"checks": {}, "check": None}
        verdict = lambda n: "checking" if c.checking(n) else (c.answer(n) or {}).get("verdict")
        mine = verdict(self.route) if self.route else None
        return {"checks": {n: v for n in self.recorded() if (v := verdict(n))},
                "check": {"verdict": mine, "text": "" if mine == "checking" else (c.answer(self.route) or {}).get("text", "")} if mine else None}

    def status(self) -> dict:
        s = self.current()
        own = self.model == "memory"
        return {"on": self.on, "model": self.model, "models": MODELS, "route": self.route, "routes": self.recorded(),
                "connected": own or self.connected(), "steer": self.may_steer(), "drives": self.drives if own and self.on else 0, "holding": self.holding(), "stopped": self.stopped,
                "note": (self.note or "waiting for a picture") if own and s is None else "", **self._checks(),
                "suggestion": None if s is None else {**s, "words": words(s)}}

    def describe(self) -> str:
        own, s = self.model == "memory", self.current()
        driver = "" if own else f"; {self._driver} is connected" if self.connected() else "; no driving computer is connected (manual 37)"
        now = ("OFF" if not self.on else "ON") + f"; model {MODELS[self.model]}; route {self.route or 'not chosen'}{driver}"
        if own and self.on and self.drives > 1:
            now += f", which he knows from {self.drives} drives"
        if s is not None:
            now += f"\n  {MODELS[s['model']]} says: {words(s)} (picture {s['at']} of {s['of']}, {s['ms']} ms)"
        elif self.on and own:
            now += f"\n  Memory says nothing: {self.note or 'waiting for a picture'}"
        return (now + "\n  " + ("He drives while somebody holds the button in the app" if self.may_steer() else "It can't move him, it only suggests")
                + ". (/selfdrive on|off, /selfdrive model memory|gnm|vint, /selfdrive route NAME|none, /selfdrive check [NAME])")


class Memory:
    """Looks through Bob's own camera and compares it with the pictures of the route, five times a second while that is switched on."""
    RATE = 5.0
    LOOK_AT = 12                                 # so many of the newest other recordings are tried

    def __init__(self, sd: SelfDrive, picture, wheels, fov: float, clock=time.monotonic):
        self.sd, self._picture, self._wheels, self.fov, self._clock = sd, picture, wheels, fov, clock
        self.guide, self._name, self._seen = None, "", None
        self._told: set[int] = set()             # the moved route tags that are in the log already
        self._floor = None                       # what he has learned about how the floor turns him: good for any route
        self._wake, self._quit = threading.Event(), threading.Event()
        self._thread: threading.Thread | None = None

    def begin(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="self-drive", daemon=True)
            self._thread.start()
        self._wake.set()

    def close(self) -> None:
        self._quit.set()
        self._wake.set()

    def _run(self) -> None:
        due, said = 0.0, ""
        while not self._quit.is_set():
            pause = 1.0 / self.RATE
            try:
                if not self.step():
                    pause = 1.0
                    self._wake.wait(pause)       # (looks again by itself too: the model can be switched from several places)
                    self._wake.clear()
                    continue
            except Exception as e:
                if said != str(e):               # once, not every time
                    said = str(e)
                    (log.warning if isinstance(e, (OSError, ValueError)) else log.exception)("Self-driving by memory failed: %s", e)
                self.sd.remember(self.sd.route, None, f"it failed: {e}")
                self.guide, self._name, pause = None, "", 5.0
            due = max(due + pause, time.monotonic())
            self._quit.wait(max(0.0, due - time.monotonic()))

    def step(self) -> bool:
        """One look. False when there is nothing to do."""
        way = self.sd.way()
        if way is None:
            self.guide, self._name, self._seen = None, "", None          # the pictures of the route are forgotten too
            return False
        name, folder, rows = way
        from driver import retrace                                       # (OpenCV takes a moment to load, so only when it is needed)
        if retrace.np is None:
            self.sd.remember(name, None, "Memory needs OpenCV, which isn't installed (./install.sh)")
            return False
        left, right, least, cap = self._wheels()
        if self.guide is None or name != self._name:
            self.sd.remember(name, None, "he is learning the route")
            eye = retrace.Eye(self.fov, self.sd.cfg.tag_cm)
            route = retrace.Route.read(eye, folder, rows, least)
            self._floor = self._floor or retrace.Floor(route.floor)
            self.guide = retrace.Retracer(eye, route, retrace.Wheels(least, cap), self._floor)
            self._name, self.sd.drives = name, 1
            if self.sd.cfg.extra_drives > 0:
                threading.Thread(target=self._learn_more, args=(name, route, len(rows), least), name="self-drive-learn", daemon=True).start()
            return True
        guide, taken, began = self.guide, self._clock(), time.perf_counter()     # (the time from before the picture: never younger than it looks)
        jpeg = self._picture()
        if not jpeg:
            self.sd.remember(name, None, "there is no picture from the camera")
        elif jpeg is not self._seen:
            self._seen, guide.wheels = jpeg, retrace.Wheels(least, cap)
            if guide.see(jpeg, taken, left, right):
                pace = guide.pace(self.sd.cfg.pace)
                difference, why = guide.difference(pace), guide.trouble
                left, right = (0.0, 0.0) if why else guide.wheels.steer(pace, difference)
                for tag in guide.moved - self._told:
                    log.info("SELF-DRIVE route tag %d isn't where the recorded drive saw it, so he leaves it out", tag)
                self._told = set(guide.moved)
                self.sd.remember(name, {
                    "left": round(float(left), 3), "right": round(float(right), 3), "at": round(float(guide.at)), "of": len(guide.route) - 1,
                    "arrived": why == "end", "why": why, "alike": round(float(guide.alike), 2), "off": round(float(guide.off), 1),
                    "beside": round(float(guide.beside), 1), "grip": round(float(guide.floor.grip)), "pull": round(float(guide.floor.pull), 1),
                    "marks": sorted(guide.seen - guide.moved), "moved": sorted(guide.moved), "ms": round(1000 * (time.perf_counter() - began)), "taken": taken,
                    "steer": lambda cap: tuple(map(float, retrace.Wheels(least, cap).steer(pace, difference)))})
        return True

    def _learn_more(self, name: str, route, pictures: int, least: float) -> None:
        """Looks through his other recordings for drives along the same way, newest first: from those he knows the places from a little beside the line.
        Beside the real work, and not while somebody lets him drive: then every moment counts."""
        from driver import retrace
        eye = retrace.Eye(self.fov, self.sd.cfg.tag_cm)
        wanted = lambda: not self._quit.is_set() and self.guide is not None and self.guide.route is route

        def drive(folder, rows):
            for before, row in zip(rows[:1] + rows, rows):
                while wanted() and self.sd.holding():
                    self._quit.wait(0.2)
                if not wanted():
                    return
                yield (folder / row["file"]).read_bytes(), min(max(row["t"] - before["t"], 0.0), 0.5), row["left"], row["right"]
                self._quit.wait(0.01)
        used = []
        for other in sorted(self.sd.others(name), reverse=True)[:self.LOOK_AT]:
            if len(used) >= self.sd.cfg.extra_drives or not wanted():
                break
            folder = self.sd.recordings / other
            try:
                rows = routes.forward(routes.usable(folder))
                if not pictures / 2 <= len(rows) <= pictures * 2 or abs(routes.notes(folder).get("fov_deg", self.fov) - self.fov) > 0.5:
                    continue                                             # much shorter or longer, or another camera
                seen = route.learn_from(eye, drive(folder, rows), retrace.Wheels(least, rows[0]["cap"]))
            except (OSError, ValueError) as e:                           # (somebody may delete it meanwhile)
                log.info("SELF-DRIVE can't learn from %s: %s", other, e)
                continue
            if seen and wanted():
                route.more = route.more + seen                           # (a new list: step() may be reading the old one)
                used.append(other)
                self.sd.drives = 1 + len(used)
        if wanted():
            log.info("SELF-DRIVE knows this way from %d drive%s%s", 1 + len(used), "s" * bool(used), f" (also {', '.join(used)})" if used else "")


def words(s: dict) -> str:
    if s["arrived"]:
        return "stop, this is the end of the route"
    if s.get("why"):
        return f"stop, {WHY.get(s['why'], s['why'])}"
    if max(s["left"], s["right"]) < 0.05:
        return "stop"
    turn = routes.turn_of(s["left"], s["right"])
    side = "left" if turn > 0 else "right"
    return "straight on" if abs(turn) < 0.08 else f"a little {side}" if abs(turn) < 0.35 else f"turn {side}"
