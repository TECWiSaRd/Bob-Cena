"""The loop: look through Bob's camera, ask the chosen model, send him the suggestion. About four times a second, and only while he has it on."""
from __future__ import annotations

import time

from .link import LinkError, Unpaired
from .models import NAMES, RATE, Navigator, prepare

IDLE_S = 1.0               # how often to ask whether it has been switched on
GAP_S = 1.0                # pictures further apart than this don't belong to one movement


class Driver:
    def __init__(self, link, models: dict, clock=time.monotonic, sleep=time.sleep, say=print):
        self.link, self.models = link, models
        self._clock, self._sleep, self._say = clock, sleep, say
        self.route, self.nav = "", None
        self._told, self._last = None, float("-inf")

    def _tell(self, text: str) -> None:
        if text != self._told:                         # only when it changes, not four times a second
            self._told = text
            self._say(text)

    def load_route(self, state: dict) -> None:
        name, n = str(state["route"]), int(state["pictures"])
        self._tell(f"fetching the route {name} ({n} pictures)...")
        self.nav = Navigator([prepare(self.link.route_picture(name, i)) for i in range(n)])      # kept in memory only
        self.route = name

    def step(self, state: dict) -> dict:
        """One look and one suggestion. Returns Bob's newest wishes."""
        if not state.get("on") or not state.get("route"):
            self.route, self.nav = "", None            # the pictures of the route are forgotten too
            self._tell("waiting: Bob finds the way by his own memory (pick GNM or ViNT in the app to use this computer)" if state.get("model") == "memory"
                       else "waiting: suggestions are off (/selfdrive on, or the switch in the app)")
            return self.link.state()
        if state["route"] != self.route or self.nav is None:
            self.load_route(state)
        model = self.models.get(state.get("model"))
        if model is None:
            self._tell(f"this computer has no model called {state.get('model')}")
            return self.link.state()
        got = self.link.picture()
        now = self._clock()
        if got is None:
            self.nav.forget()
            state = self.link.state()                  # no picture: was it just switched off, or is it the camera?
            if state.get("on"):
                self._tell("the camera is off")
            return state
        if now - self._last > GAP_S:
            self.nav.forget()
        self._last = now
        jpeg, stamp = got
        s = self.nav.see(prepare(jpeg), model)
        if s is None:
            return state
        self._tell(f"suggesting with {NAMES[model.name]} ({model.engine}), route {self.route}")
        return self.link.suggest({**s, "route": self.route, "stamp": stamp})

    def forever(self, stop=lambda: False) -> None:
        state, due = None, self._clock()
        while not stop():
            pause = 1.0 / RATE
            try:
                state = self.link.state() if state is None else self.step(state)
                if not state.get("on"):
                    pause = IDLE_S
            except Unpaired:
                raise
            except (LinkError, OSError, ValueError, KeyError) as e:
                self._tell(f"{e} (still trying)")
                state, pause = None, 2.0
            due = max(due + pause, self._clock())      # a steady beat, without rushing to catch up
            self._sleep(max(0.0, due - self._clock()))
