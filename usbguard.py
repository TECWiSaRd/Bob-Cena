"""Getting the Pi 4's USB back when all of it drops out, without restarting Bob.

Sometimes, at a cold start, everything plugged into a Pi 4's USB (webcam, microphone, controller) disappears at once and stays away,
while the Pi itself runs on. Resetting the Pi's USB chip brings it all back. This watches for exactly that and does the reset.

How it knows: every Pi 4 Model B has a small USB hub soldered to its board, and all four sockets hang off it. Unplugging things never makes
that hub disappear; this fault does. So a missing hub is the fault, and a missing webcam is not.

Bob keeps running throughout. Restarting him would also bring the webcam back, but it would release an emergency stop.
The wheels are stopped first, he tries only a few times, and Claude has no tool for any of this. The reset needs root, so it is
one small program that takes no instructions (bob-usb-reset), put in place with one narrow permission by ./install_usb_reset.sh.
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from power import _run

log = logging.getLogger("bob.usb")

HELPER = "/usr/local/sbin/bob-usb-reset"
HUB = ("2109", "3431")          # the hub soldered to every Pi 4 Model B
MODEL = "Raspberry Pi 4 Model B"
WAIT_S = 60.0                   # Linux tries by itself for about 45 s first; a reset is only known to work after that
BACK_S = 20.0                   # how long the hub may take to return after a reset
NAMES_S = 3.0                   # Linux needs a moment to name everything again
SETTLE_S = 15.0                 # how long the webcam may take to give a picture after that
TRIES = 3                       # resets an hour


def pi_model(path: Path = Path("/proc/device-tree/model")) -> str:
    try:
        return path.read_text(errors="replace").strip("\0 \n")
    except OSError:
        return ""


def hub_present(root: Path = Path("/sys/bus/usb/devices")) -> bool:
    for vendor in root.glob("*/idVendor"):
        try:
            if (vendor.read_text().strip(), (vendor.parent / "idProduct").read_text().strip()) == HUB:
                return True
        except OSError:             # it went away while we looked
            continue
    return False


class UsbGuard:
    def __init__(self, enabled: bool, camera, stop_wheels, listener=None, on_event=lambda **kw: None, alert=lambda text, priority: None,
                 sim: bool = False, run=_run, model=pi_model, hub=hub_present, helper: str = HELPER, clock=time.monotonic):
        self.enabled, self.camera, self.listener = enabled, camera, listener
        self._stop_wheels, self._on_event, self._alert = stop_wheels, on_event, alert
        self._run, self._hub, self._helper, self._clock = run, hub, helper, clock
        self.right_pi = not sim and model().startswith(MODEL)
        self._missing_since: float | None = None
        self._tries: list[float] = []
        self._told = False              # said that he can't fix it (once per fault)
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- can it work here? ------------------------------------------------------------------------------
    def capable(self) -> tuple[bool, str]:
        if not Path(self._helper).exists():
            return False, "run ./install_usb_reset.sh on the Pi once"
        code, _ = self._run(["sudo", "-n", "-l", self._helper])
        return (True, "") if code == 0 else (False, "this account may not run it: run ./install_usb_reset.sh on the Pi once")

    def check(self) -> tuple[str, str]:
        """A line for /check."""
        if not self.right_pi:
            return "off", "not needed here (it is for a fault of the Pi 4 Model B)"
        gone = not self._hub()
        if not self.enabled:
            return ("fail", "everything on USB has dropped out, and [camera] usb_recover is off") if gone else ("off", "[camera] usb_recover = false")
        ok, why = self.capable()
        if gone:
            return "fail", "everything on USB has dropped out; " + ("Bob resets the USB chip after a minute" if ok else f"Bob can't reset it: {why}")
        return ("ok", "if everything on USB drops out, Bob resets the USB chip himself") if ok else ("warn", why)

    # ---- watching ----------------------------------------------------------------------------------------
    def start(self, poll: float = 5.0) -> None:
        if not self.enabled or not self.right_pi or self._thread is not None:
            return

        def loop():
            while not self._halt.wait(poll):
                try:
                    self.tick()
                except Exception:           # a slip here must not end the watching
                    log.exception("Watching USB failed")

        self._thread = threading.Thread(target=loop, name="usb-guard", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._halt.set()

    def tick(self) -> None:
        now = self._clock()
        if self._hub():
            if self._missing_since is not None:
                self._missing_since, self._told = None, False
                log.info("USB came back by itself")
                self._after()
            return
        if self._missing_since is None:
            self._missing_since = now
            log.warning("Everything on the Pi's USB has dropped out (webcam, microphone, controller). Giving it a minute to come back")
            return
        if now - self._missing_since >= WAIT_S:
            self.recover()

    # ---- the reset ----------------------------------------------------------------------------------------
    def recover(self) -> bool:
        now = self._clock()
        self._tries = [t for t in self._tries if now - t < 3600]
        if len(self._tries) >= TRIES:
            self._give_up(f"resetting the USB chip {TRIES} times didn't keep it working. Switch the Pi off, unplug it and check the USB plugs")
            return False
        ok, why = self.capable()
        if not ok:
            self._give_up(f"Bob can't reset the USB chip: {why}. Until then, try switching the Pi off and on")
            return False
        self._tries.append(now)
        log.warning("USB is still gone: resetting the Pi's USB chip (try %d of %d). Bob keeps running", len(self._tries), TRIES)
        try:
            self._stop_wheels()
        except Exception:
            log.exception("Couldn't stop the wheels")
        code, out = self._run(["sudo", "-n", self._helper], timeout=90)
        back = self._wait(self._hub, BACK_S)
        self._on_event(action="reset", worked=back, said=out[-200:] or None)
        if not back:
            log.error("The USB chip was reset, but nothing came back (%s)", out[-200:] or f"code {code}")
            self._missing_since = self._clock()         # a minute until the next try
            return False
        self._missing_since, self._told = None, False
        self._after()
        seeing = self._wait(self._seeing, SETTLE_S)
        log.info("USB is back%s", "" if seeing else ", but the camera isn't yet")
        self._alert("Everything on Bob's USB dropped out. He reset it and it is back" + ("." if seeing else ", but the camera isn't yet."), "default")
        return True

    def _after(self) -> None:
        """USB is back. A webcam that worked before finds itself (hardware._UsbSource); these are for what was given up on."""
        self._wait(lambda: False, NAMES_S)
        self.camera.find()
        if self.listener is not None:
            self.listener.recover()

    def _seeing(self) -> bool:
        return not self.camera.enabled or self.camera.capture_jpeg() is not None

    def _give_up(self, why: str) -> None:
        if not self._told:
            self._told = True
            log.error("Everything on USB is gone, and %s", why)
            self._on_event(action="gave up", why=why)
            self._alert(f"Everything on Bob's USB dropped out, so he can't see. {why[0].upper()}{why[1:]}.", "high")

    def _wait(self, done, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while not done():
            if time.monotonic() >= end or self._halt.wait(0.25):
                return False
        return True
