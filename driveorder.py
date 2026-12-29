"""Driving over a network, in order and on time.

The app and the web dashboard send a small message a few times a second while someone drives. On a slow connection those messages can pile
up, overtake each other and arrive seconds late, and each one used to be obeyed: Bob could go on driving for ten seconds after the stick was
let go (it happened, on a phone using mobile data, in December 2026). So every move now says three things, and Bob checks them himself:

    s      which run of the app (or page) sent it: random, new each time it starts
    n      a number that goes up with every message, stops included
    sent   when it was sent, by BOB'S clock (the sender works that out from the "clock" in his replies and in /status)

A move is obeyed only if it is newer than everything already seen from that device and was sent less than MAX_AGE_S ago. A stop is always
obeyed, however old it is and whatever is wrong with it, and it also cancels every move sent before it that has yet to arrive.

A move can also say "self" instead of speeds: somebody is holding the button that lets Bob drive himself (selfdrive.py). It is a move like any
other here, so the same rules decide whether it counts, and it lasts just as short.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque

log = logging.getLogger("bob.drive")

MAX_AGE_S = 0.7        # a move older than this is not obeyed (each one drives for 0.4 seconds)
AHEAD_S = 0.25         # a move from the future by more than this means the sender has Bob's clock wrong
MOVE_S = 0.4           # how long one move lasts: the next one has to arrive before then, or he stops by himself
OLD_RUNS = 16          # how many earlier runs of the app to remember per device, so their leftovers stay refused
UPDATE = "Update the Bob app (or reload this page) to drive him: this older one can't drive safely over a slow connection."


class _Sender:
    def __init__(self) -> None:
        self.run = ""                                  # the run of the app being listened to
        self.n = -1                                    # the newest number seen from it
        self.ended: deque[str] = deque(maxlen=OLD_RUNS)
        self.told = False                              # an old app was mentioned in the log already


class DriveOrder:
    def __init__(self, clock=time.monotonic) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._senders: dict[str, _Sender] = {}

    def now(self) -> float:
        """Bob's clock, as the senders are told it."""
        return round(self.clock(), 3)

    def stop(self, who: str, body: dict, halt) -> dict:
        """A stop from `who`. `halt` stops the wheels."""
        halt()                                         # first, and without waiting for anything
        with self._lock:                               # a move from them is either finished being started here, or sees this stop's number
            self._note(self._sender(who), body)
            halt()
        return {"output": "", "clock": self.now()}

    def move(self, who: str, body: dict, go) -> dict:
        """A move from `who`: `go` starts the wheels, and is called only if the move is in order and on time. The reply says why not
        in "refused": "update" (no numbers: an old app), "restart" (another run of the app has taken over: begin a new one), "order"
        (something newer has already arrived), "clock" (the sender doesn't know Bob's time) or "late"."""
        with self._lock:                               # held while the wheels start, so a stop can't slip in between and be overtaken
            sender = self._sender(who)
            why = self._why_not(sender, body)
            if why is None:
                return {"output": go(), "clock": self.now()}
            if why == "update" and not sender.told:
                sender.told = True
                log.warning("%s tried to drive with an older app, which Bob no longer obeys: update it", who)
            reply = {"output": UPDATE if why == "update" else "", "refused": why, "clock": self.now()}
        return reply

    def _sender(self, who: str) -> _Sender:
        return self._senders.setdefault(who, _Sender())

    @staticmethod
    def _numbered(body: dict) -> bool:
        run, n = body.get("s"), body.get("n")
        return isinstance(run, str) and 0 < len(run) <= 40 and isinstance(n, int) and not isinstance(n, bool) and n >= 0

    def _note(self, sender: _Sender, body: dict) -> bool:
        """Take note of a message's number. False if it is not newer than what has been seen."""
        if not self._numbered(body):
            return False
        run, n = body["s"], body["n"]
        if run in sender.ended:
            return False
        if run != sender.run:                          # the app was started again
            if sender.run:
                sender.ended.append(sender.run)
            sender.run, sender.n = run, -1
        if n <= sender.n:
            return False
        sender.n = n
        return True

    def _why_not(self, sender: _Sender, body: dict) -> str | None:
        if not self._numbered(body):
            return "update"
        if body["s"] in sender.ended:
            return "restart"
        if not self._note(sender, body):
            return "order"
        sent = body.get("sent")
        if isinstance(sent, bool) or not isinstance(sent, (int, float)) or not math.isfinite(sent):
            return "clock"
        age = self.clock() - sent
        if age < -AHEAD_S:
            return "clock"
        return "late" if age > MAX_AGE_S else None


def wheels(body: dict) -> tuple[float, float] | None:
    """The two wheel speeds in a drive message, kept within -1 to 1. None if they aren't ordinary numbers (NaN and infinity are refused, not
    clamped to full speed)."""
    try:
        left, right = float(body.get("left", 0)), float(body.get("right", 0))
    except (ValueError, TypeError, OverflowError):     # (a number too big for a float is an OverflowError)
        return None
    if not (math.isfinite(left) and math.isfinite(right)):
        return None
    return max(-1.0, min(1.0, left)), max(-1.0, min(1.0, right))


def handle(order: DriveOrder, controller, who: str, by: str | None, body: dict) -> dict | None:
    """One drive message from the app or the dashboard: `who` is the device (or dashboard person) it came from and `by` is who is driving, for
    their profile. Returns the reply, or None for a message that makes no sense."""
    if body.get("self") is not None:
        return himself(order, controller, who, by, body)
    speeds = wheels(body)
    if speeds is None:
        return None
    if speeds == (0.0, 0.0):
        return order.stop(who, body, lambda: halt(controller, who))
    return order.move(who, body, lambda: controller.manual(*speeds, MOVE_S, by=by))


def halt(controller, who: str) -> None:
    """Stop the wheels, and let go of the button for everybody: he doesn't drive on by himself after a stop, whoever sent it."""
    controller.drive.stop()
    if (sd := getattr(controller, "selfdrive", None)) is not None:
        sd.let_go("somebody stopped him", who)


def himself(order: DriveOrder, controller, who: str, by: str | None, body: dict) -> dict | None:
    """The button "Hold to let him drive": {"self": which press it is}. If he stops by himself, the reply says why in "over", and that press doesn't
    count any more."""
    press, why = body["self"], []
    if isinstance(press, bool) or not isinstance(press, int) or press < 0:
        return None
    reply = order.move(who, body, lambda: why.append(controller.self_move(who, body["s"], press, MOVE_S, by=by)) or "")
    return {**reply, "over": why[0]} if why and why[0] else reply
