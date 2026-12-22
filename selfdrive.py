"""Self-driving, step one: another computer looks through Bob's camera and SUGGESTS how to steer (manual 37).

It cannot move him. Nothing in this file knows the wheels, and nothing that moves them reads a suggestion: they are shown in the app and kept in
drive recordings, to see how well each model would have done. (A test checks that.)

The thinking happens in the `driver` program on a computer with more power than the Pi. It pairs as a "driving computer" (/pair driver), which can
fetch pictures while this is switched on, read the chosen route, and send suggestions; every other request from it is refused (appapi.py).

Two models can do the job and take the same pictures, so either can be picked while it runs: "gnm" (light and quick) or "vint" (slower, but better
around furniture in a 2026 test on other robots, arXiv 2603.25937)."""
from __future__ import annotations

import logging
import math
import threading
import time
from pathlib import Path

from driver import route as routes
from recorder import NAME

log = logging.getLogger("bob.selfdrive")

MODELS = {"gnm": "GNM", "vint": "ViNT"}
DRIVER_SEEN_S = 10.0       # a driving computer that asked for something this recently is connected


class SelfDrive:
    def __init__(self, cfg, recordings: Path, clock=time.monotonic):
        self.cfg, self.recordings, self._clock = cfg, Path(recordings), clock
        self._lock = threading.Lock()
        self.on = False                          # always off when Bob starts
        self.route, self._pictures = "", []
        self._last: dict | None = None
        self._driver, self._driver_at = "", float("-inf")
        self._listed, self._listed_at = [], float("-inf")

    @property
    def model(self) -> str:
        return self.cfg.model if self.cfg.model in MODELS else "gnm"

    # ---- the owner's side ------------------------------------------------------------------------------------------
    def start(self) -> str | None:
        """Begin. Returns why not, or None."""
        with self._lock:
            if not self.route:
                return "choose a route first: /selfdrive route NAME (any drive from /record)"
            self.on, self._last = True, None
        log.info("SELF-DRIVE suggestions on (%s, route %s): suggesting only, the wheels are not connected to it", MODELS[self.model], self.route)
        return None

    def stop(self) -> None:
        with self._lock:
            was, self.on, self._last = self.on, False, None
        if was:
            log.info("SELF-DRIVE suggestions off")

    def set_route(self, name: str) -> str | None:
        """Use a recorded drive as the route. Returns what is wrong with it, or None."""
        folder = self.recordings / name
        if not NAME.fullmatch(name) or folder.is_symlink() or not folder.is_dir():
            return f"there is no recording called {name} (/record lists them)"
        try:
            rows = routes.pick(routes.read_frames(folder))
        except (OSError, UnicodeDecodeError) as e:
            return f"couldn't read that recording: {e}"
        pictures = [folder / r["file"] for r in rows if (folder / r["file"]).is_file() and not (folder / r["file"]).is_symlink()]
        if len(pictures) < 3:
            return "that drive is too short for a route: a few seconds of driving forward are needed"
        if len(pictures) > routes.LONGEST:
            return f"that drive is too long for a route ({len(pictures)} pictures, the most is {routes.LONGEST})"
        with self._lock:
            self.route, self._pictures, self._last = name, pictures, None
        return None

    def forget_route(self) -> None:
        self.stop()
        with self._lock:
            self.route, self._pictures = "", []

    # ---- the driving computer's side -------------------------------------------------------------------------------
    def seen(self, device: str) -> None:
        self._driver, self._driver_at = device, self._clock()

    def connected(self) -> bool:
        return self._clock() - self._driver_at < DRIVER_SEEN_S

    def state(self) -> dict:
        """What the driving computer should be doing."""
        with self._lock:
            return {"on": self.on, "model": self.model, "route": self.route, "pictures": len(self._pictures)}

    def route_picture(self, name: str, n: int) -> bytes | None:
        with self._lock:
            if not self.on or name != self.route or not 0 <= n < len(self._pictures):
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
        """Take a suggestion. Returns why it was left out, or None."""
        try:
            left, right, taken = float(body["left"]), float(body["right"]), float(body["stamp"])
            at, distance, ms = int(body.get("at", 0)), float(body.get("distance", 0)), float(body.get("ms", 0))
        except (KeyError, TypeError, ValueError, OverflowError):
            return "bad request"
        if not all(map(math.isfinite, (left, right, taken, distance, ms))) or not (0 <= left <= 1 and 0 <= right <= 1):
            return "bad request"
        now = self._clock()
        with self._lock:
            if not self.on:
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

    def current(self) -> dict | None:
        """The suggestion that holds right now, or None: they go stale in a moment, so a lost connection leaves nothing behind."""
        with self._lock:
            s = self._last
            if not self.on or s is None or s["model"] != self.model or self._clock() - s["taken"] > self.cfg.expire_s:
                return None
            return {k: v for k, v in s.items() if k != "taken"}

    # ---- showing it ------------------------------------------------------------------------------------------------
    def recorded(self) -> list[str]:
        """The newest recordings, for the app's list of routes (looked up now and then: every app asks for this all the time)."""
        now = self._clock()
        if now - self._listed_at > 5:
            try:
                self._listed = sorted((p.name for p in self.recordings.iterdir() if NAME.fullmatch(p.name)), reverse=True)[:12]
            except OSError:
                self._listed = []
            self._listed_at = now
        return self._listed

    def status(self) -> dict:
        s = self.current()
        return {"on": self.on, "model": self.model, "models": MODELS, "route": self.route, "routes": self.recorded(), "connected": self.connected(),
                "suggestion": None if s is None else {**s, "words": words(s)}}

    def describe(self) -> str:
        driver = f"{self._driver} is connected" if self.connected() else "no driving computer is connected (manual 37)"
        s = self.current()
        now = ("OFF" if not self.on else "ON, suggesting only") + f"; model {MODELS[self.model]}; route {self.route or 'not chosen'}; {driver}"
        if s is not None:
            now += f"\n  {MODELS[s['model']]} suggests: {words(s)} (picture {s['at']} of {s['of']}, {s['ms']} ms)"
        return now + "\n  (/selfdrive on|off, /selfdrive model gnm|vint, /selfdrive route NAME|none). It can't move him."


def words(s: dict) -> str:
    if s["arrived"]:
        return "stop, this is the end of the route"
    if max(s["left"], s["right"]) < 0.05:
        return "stop"
    turn = routes.turn_of(s["left"], s["right"])
    side = "left" if turn > 0 else "right"
    return "straight on" if abs(turn) < 0.08 else f"a little {side}" if abs(turn) < 0.35 else f"turn {side}"
