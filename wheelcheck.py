"""Is Bob wired the way he thinks he is? (manual 35)

/wheels lists every Pi pin he expects to use, with its place on the 40-pin header, and says if two things are set to share one. /wheels test go
turns one wheel (or one side) at a time, saying which, so a wire in the wrong place shows at once. The test only sends short commands to one motor
through the drive's own limits (speed cap, emergency stop, the distance sensor), so a wheel can't be left running.
"""
from __future__ import annotations

import logging
import threading
import time

from hardware import Tb6612, rear_pins

log = logging.getLogger("bob.wheels")

# GPIO number -> the pin's place on the Pi's 40-pin header
HEADER = {2: 3, 3: 5, 4: 7, 14: 8, 15: 10, 17: 11, 18: 12, 27: 13, 22: 15, 23: 16, 24: 18, 10: 19, 9: 21, 25: 22, 11: 23, 8: 24, 7: 26,
          0: 27, 1: 28, 5: 29, 6: 31, 12: 32, 13: 33, 19: 35, 16: 36, 26: 37, 20: 38, 21: 40}
TURN_S = 1.0           # how long each wheel turns each way
GAP_S = 0.5
SLICE_S = 0.05
SPEED = 0.5            # of the speed cap


def pin_uses(cfg) -> list[tuple[int, str]]:
    """(GPIO, what it is for) for everything the settings switch on, in the order you would wire it."""
    d, s, out = cfg.drive, cfg.sensor, []
    if d.type == "dc":
        boards = [("motor board 1", d.dc_left_pwm, d.dc_left_in1, d.dc_left_in2, d.dc_right_pwm, d.dc_right_in1, d.dc_right_in2, d.dc_standby)]
        if d.dc_wheels == 4:
            boards.append(("motor board 2", d.dc_rear_left_pwm, d.dc_rear_left_in1, d.dc_rear_left_in2,
                           d.dc_rear_right_pwm, d.dc_rear_right_in1, d.dc_rear_right_in2, d.dc_rear_standby))
        for board, *pins in boards:
            out += [(p, f"{board} {name}") for p, name in zip(pins, ("PWMA", "AIN1", "AIN2", "PWMB", "BIN1", "BIN2", "STBY")) if p >= 0]
    else:
        out += [(d.left_pin, "left servo signal"), (d.right_pin, "right servo signal")]
    if d.estop_button_pin >= 0:
        out.append((d.estop_button_pin, "emergency stop button"))
    if s.enabled and s.ultrasonic:
        out += [(s.trigger_pin, "distance sensor TRIG"), (s.echo_pin, "distance sensor ECHO (through the voltage divider)")]
    if s.enabled and s.tof and s.tof_bus == 1:
        out += [(2, "laser distance sensor SDA"), (3, "laser distance sensor SCL")]
    if cfg.battery.enabled and cfg.battery.bus == 1:
        out += [(2, "battery board SDA"), (3, "battery board SCL")]
    return out


def pin_problems(cfg) -> list[str]:
    uses, out = pin_uses(cfg), []
    for pin in sorted({p for p, _ in uses}):
        names = [n for p, n in uses if p == pin]
        if len(names) > 1 and not all(n.endswith((" SDA", " SCL")) for n in names):       # (I2C things are meant to share their two wires)
            out.append(f"GPIO{pin} is set for {len(names)} things: {', '.join(names)}")
        if pin not in HEADER:
            out.append(f"GPIO{pin} isn't on the Pi's header ({names[0]})")
    if cfg.drive.type == "dc":
        try:
            Tb6612.layout(cfg.drive, *((rear_pins(cfg.drive, s) if cfg.drive.dc_wheels == 4 else None) for s in ("left", "right")))
        except ValueError as e:
            out.append(str(e))
    return out


def describe_pins(cfg) -> str:
    lines = ["Pins he expects (GPIO number, then where it is on the 40-pin header; see manual 35):"]
    lines += [f"  GPIO{p:<3} pin {HEADER.get(p, '?'):<3} {what}" for p, what in pin_uses(cfg)]
    if cfg.drive.type == "dc" and cfg.drive.dc_wheels == 4 and cfg.drive.dc_rear_left_pwm < 0 and cfg.drive.dc_rear_right_pwm < 0:
        lines.append("  motor board 2: its control wires join board 1's, on the same pins")
    problems = pin_problems(cfg)
    lines += [f"  PROBLEM: {p}" for p in problems] or ["  no pin is used twice"]
    return "\n".join(lines)


def wheel_list(cfg) -> list[tuple[str, str]]:
    """(the drive's name for it, what to call it) for each motor that can be turned on its own."""
    d = cfg.drive
    if d.type != "dc":
        return [("left", "LEFT wheel"), ("right", "RIGHT wheel")]
    rear_l, rear_r = ((rear_pins(d, s) if d.dc_wheels == 4 else None) for s in ("left", "right"))
    if d.dc_left_wheels or d.dc_right_wheels:
        left, right = Tb6612.layout(d, rear_l, rear_r)
        return [(n, f"{side} side, motor board {n[5]} channel {n[-1].upper()}") for side, names in (("LEFT", left), ("RIGHT", right)) for n in names]
    both = " side (front and rear together)"
    front = "FRONT " if d.dc_wheels == 4 else ""
    out = [("board1_a", f"{front}LEFT wheel" if rear_l or d.dc_wheels == 2 else f"LEFT{both}"),
           ("board1_b", f"{front}RIGHT wheel" if rear_r or d.dc_wheels == 2 else f"RIGHT{both}")]
    return out + ([("board2_a", "REAR LEFT wheel")] if rear_l else []) + ([("board2_b", "REAR RIGHT wheel")] if rear_r else [])


class WheelTest:
    """Turns each wheel forward, then backward, one at a time."""

    def __init__(self, cfg, drive, say=None, clock=time.monotonic, sleep=time.sleep):
        self.cfg, self.drive, self.say = cfg, drive, say or (lambda text: None)
        self._clock, self._sleep = clock, sleep
        self.active, self.result, self._why = False, "", ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, allowed=lambda: True) -> str | None:
        """Begin. Returns why not, or None."""
        if self.active:
            return "the wheel test is already running"
        if self.drive.estop.is_set():
            return "the emergency stop is on (/clear first)"
        problems = pin_problems(self.cfg)
        if problems:
            return "fix the pins first: " + "; ".join(problems)
        self._stop.clear()
        self.active, self.result = True, ""
        self._thread = threading.Thread(target=self._run, args=(allowed,), name="wheel-test", daemon=True)
        self._thread.start()
        return None

    def stop(self, why: str = "stopped by the operator") -> None:
        if self.active:
            self._why = why
            self._stop.set()

    def wait(self, timeout: float | None = None) -> bool:
        if self._thread:
            self._thread.join(timeout)
        return not self.active

    def _hold(self, secs: float, allowed) -> str | None:
        end = self._clock() + secs
        while True:
            if self._stop.is_set():
                return self._why
            if self.drive.estop.is_set():
                return "emergency stop"
            if not allowed():
                return "someone took over the driving"
            if (left := end - self._clock()) <= 0:
                return None
            self._sleep(min(SLICE_S, left))

    def _run(self, allowed) -> None:
        done, ended = 0, None
        wheels = wheel_list(self.cfg)
        try:
            for name, label in wheels:
                log.info("WHEELS now the %s: forward, then backward", label)
                self.say(label.lower())
                ended = self._hold(GAP_S, allowed)
                for direction, word in ((1, "forward"), (-1, "backward")):
                    if ended:
                        break
                    if not self.drive.start_one(name, direction * SPEED, TURN_S):
                        ended = self.drive.stop_reason or "the drive refused the move"
                        break
                    log.info("WHEELS   %s %s", label, word)
                    ended = self._hold(TURN_S, allowed)
                    self.drive.stop()
                    ended = ended or self._hold(GAP_S, allowed)
                if ended:
                    break
                done += 1
        except Exception as e:
            log.exception("Wheel test crashed")
            ended = f"error: {e}"
        finally:
            self.drive.stop()
            self.result = (f"wheel test ended early after {done} of {len(wheels)}: {ended}" if ended else
                           "wheel test finished. A different wheel turned? Its wires are on the wrong channel (or set the sides, manual 35). "
                           "The right one turned backward first? Swap its two motor wires, or flip its invert setting. "
                           "One didn't turn? Check its PWM wire, then STBY, then the motor's own two wires")
            self.active = False
            log.info("WHEELS %s", self.result)
