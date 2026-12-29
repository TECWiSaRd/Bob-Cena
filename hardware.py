"""Hardware layer: drive servos, camera and speaker.

Each part falls back to a simulated stand-in when its hardware or library is
missing (or with --sim), so Bob can be bench-tested without wheels touching
the ground.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import logging
import math
import os
import queue
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

log = logging.getLogger("bob.hw")


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


# Hardware PWM through the kernel's sysfs interface. GPIO12/13 (and 18/19) are the
# Pi's PWM0 pins, so pulses come from the PWM peripheral instead of software timing.
PWM_CHIP = Path("/sys/class/pwm/pwmchip0")
PWM_CHANNELS = {12: 0, 13: 1, 18: 0, 19: 1}
PWM_OVERLAY = "dtoverlay=pwm-2chan,pin=12,func=4,pin2=13,func2=4"


class _SysfsPwm:
    """One hardware PWM channel. Duty is set in nanoseconds."""

    def __init__(self, pin: int, period_ns: int):
        if pin not in PWM_CHANNELS:
            raise ValueError(f"GPIO{pin} has no hardware PWM (use 12/13 or 18/19)")
        if not PWM_CHIP.exists():
            raise FileNotFoundError(
                f"{PWM_CHIP} missing - add '{PWM_OVERLAY}' to /boot/firmware/config.txt and reboot")
        self.period_ns = int(period_ns)
        self._enabled = False
        channel = PWM_CHANNELS[pin]
        self._dir = PWM_CHIP / f"pwm{channel}"
        if not self._dir.exists():
            (PWM_CHIP / "export").write_text(str(channel))
        deadline = time.monotonic() + 3.0  # udev grants write access a moment after export
        while True:
            try:
                self._write("enable", 0)
                self._write("duty_cycle", 0)
                self._write("period", self.period_ns)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)

    def _write(self, name: str, value: int) -> None:
        (self._dir / name).write_text(str(int(value)))

    def set_duty_ns(self, ns: float) -> None:
        self._write("duty_cycle", min(max(ns, 0), self.period_ns))
        if not self._enabled:
            self._write("enable", 1)
            self._enabled = True

    def disable(self) -> None:
        if self._enabled:
            self._write("enable", 0)
            self._enabled = False

    def close(self) -> None:
        try:
            self.disable()
            (PWM_CHIP / "unexport").write_text(self._dir.name.removeprefix("pwm"))
        except OSError:
            pass


class SysfsServo(_SysfsPwm):
    """Minimal drop-in for gpiozero.Servo: .value in -1..1, or None to stop pulses."""

    def __init__(self, pin: int, min_ms: float, max_ms: float):
        super().__init__(pin, 20_000_000)  # 50 Hz
        self._min, self._max = int(min_ms * 1e6), int(max_ms * 1e6)
        self._value = 0.0

    @property
    def value(self):
        return self._value if self._enabled else None

    @value.setter
    def value(self, v):
        if v is None:
            self.disable()
            return
        self._value = clamp(v, -1.0, 1.0)
        self.set_duty_ns(self._min + (self._value + 1) / 2 * (self._max - self._min))


class _HwDuty:
    def __init__(self, pin: int, hz: int):
        self._ch = _SysfsPwm(pin, 1e9 / hz)

    def set(self, duty: float) -> None:
        self._ch.set_duty_ns(clamp(duty, 0.0, 1.0) * self._ch.period_ns)

    def close(self) -> None:
        self._ch.close()


class _SwDuty:
    """gpiozero software PWM, capped at 1 kHz. Fine for DC motors (no timing precision needed)."""

    def __init__(self, pin: int, hz: int):
        from gpiozero import PWMOutputDevice
        self._dev = PWMOutputDevice(pin, frequency=min(hz, 1000), initial_value=0)

    def set(self, duty: float) -> None:
        self._dev.value = clamp(duty, 0.0, 1.0)

    def close(self) -> None:
        self._dev.close()


def _make_duty(pin: int, hz: int):
    try:
        pwm = _HwDuty(pin, hz)
        log.info("Motor PWM on GPIO%d: hardware, %d Hz", pin, hz)
        return pwm
    except Exception as e:
        log.info("Motor PWM on GPIO%d: software 1 kHz (%s)", pin, e)
        return _SwDuty(pin, hz)


class DcMotor:
    """One TB6612FNG channel. .value in -1..1 (sign = direction); None or 0 stops.

    `trim_key` names the config field (left_trim / right_trim) that scales this
    motor's final power, so drift correction still works at low speeds.
    """

    def __init__(self, pwm_pin: int, in1_pin: int, in2_pin: int, cfg, trim_key: str, invert: bool = False):
        from gpiozero import DigitalOutputDevice
        self._cfg, self._trim_key = cfg, trim_key  # read live, so /minduty and /trim apply at once
        self._invert = invert                      # a wheel mounted the other way round (the rear wheels of a four-wheeler)
        self.back = False                          # set by the Drive just before each command: is this wheel being asked to go backward?
        self._devs: list = []
        self._value = None
        self._dir = 0
        try:
            self._pwm = _make_duty(pwm_pin, cfg.dc_pwm_hz)
            self._devs.append(self._pwm)
            self._in1 = DigitalOutputDevice(in1_pin, initial_value=bool(cfg.dc_brake))
            self._devs.append(self._in1)
            self._in2 = DigitalOutputDevice(in2_pin, initial_value=bool(cfg.dc_brake))
            self._devs.append(self._in2)
        except Exception:
            self._release()
            raise

    def _release(self) -> None:
        for dev in self._devs:
            try:
                dev.close()
            except Exception:
                pass
        self._devs = []

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, v):
        if not v:
            self._value, self._dir = None, 0
            self._pwm.set(0.0)
            self._in1.value = self._in2.value = bool(self._cfg.dc_brake)  # brake: both high; coast: both low
            return
        v = clamp(-v if self._invert else v, -1.0, 1.0)
        direction = 1 if v > 0 else -1
        if direction != self._dir:
            # IN1/IN2 change one at a time and pass through short-brake; with the PWM at zero that is harmless.
            self._pwm.set(0.0)
            self._in1.value, self._in2.value = (direction > 0), (direction < 0)
            self._dir = direction
        self._value = v
        # Motors don't turn below a minimum duty: map 0..1 onto min..1, then apply this wheel's trim.
        lo = self._cfg.dc_min_duty
        trim = getattr(self._cfg, ("back_" if self.back else "") + self._trim_key, 0.0)    # a separate fix for going backward
        duty = (lo + (1 - lo) * abs(v)) * (1 + trim)
        self._pwm.set(clamp(duty, 0.0, 1.0))

    def close(self) -> None:
        if self._devs:
            self.value = None
            self._release()


class MotorGroup:
    """Several motors on one side that always get the same command (the front and rear wheel of a four-wheeler)."""

    def __init__(self, motors):
        self.motors = list(motors)

    @property
    def value(self):
        return self.motors[0].value

    @value.setter
    def value(self, v):
        for motor in self.motors:
            motor.value = v

    @property
    def back(self):
        return self.motors[0].back

    @back.setter
    def back(self, flag):
        for motor in self.motors:
            motor.back = flag

    def close(self) -> None:
        for motor in self.motors:
            motor.close()


def rear_pins(cfg, side: str):
    """The rear wheel's (pwm, in1, in2) pins for 'left' or 'right', or None when it is wired in parallel with the front wheel."""
    pins = tuple(getattr(cfg, f"dc_rear_{side}_{name}") for name in ("pwm", "in1", "in2"))
    if all(p < 0 for p in pins):
        return None
    if any(p < 0 for p in pins):
        raise ValueError(f"the rear {side} wheel needs all three of dc_rear_{side}_pwm, _in1 and _in2 (or none of them, for a parallel wire)")
    return pins


class Tb6612:
    """TB6612FNG motor driver: two motors plus the standby pin that powers the outputs down.

    With dc_wheels = 4 a second board drives the rear wheels. If its control wires run in parallel with the first board's, nothing
    more is needed here; if a rear wheel has its own pins (dc_rear_*), it is driven together with the front wheel on its side.
    dc_left_wheels / dc_right_wheels can instead say exactly which channels are on which side."""

    CHANNELS = ("board1_a", "board1_b", "board2_a", "board2_b")

    @classmethod
    def layout(cls, cfg, rear_l, rear_r) -> tuple[list[str], list[str]]:
        """Which channels are on the left and right (names from CHANNELS). Raises ValueError for anything that can't work."""
        have = {"board1_a", "board1_b"} | ({"board2_a"} if rear_l else set()) | ({"board2_b"} if rear_r else set())
        left = [str(n).lower() for n in cfg.dc_left_wheels]
        right = [str(n).lower() for n in cfg.dc_right_wheels]
        if not left and not right:
            return ["board1_a"] + (["board2_a"] if rear_l else []), ["board1_b"] + (["board2_b"] if rear_r else [])
        if not left or not right:
            raise ValueError("dc_left_wheels and dc_right_wheels must both be set (or both left empty)")
        for name in left + right:
            if name not in cls.CHANNELS:
                raise ValueError(f"{name!r} isn't a motor channel (use: {', '.join(cls.CHANNELS)})")
            if name not in have:
                pins = "dc_rear_left_*" if name == "board2_a" else "dc_rear_right_*"
                raise ValueError(f"{name} needs dc_wheels = 4 and its own pins ({pins}): a board wired in parallel can't be told apart")
        if len(set(left + right)) != len(left + right):
            raise ValueError("a motor channel can only be on one side, once")
        return left, right

    def __init__(self, cfg):
        from gpiozero import DigitalOutputDevice
        if cfg.dc_wheels not in (2, 4):
            raise ValueError(f"dc_wheels must be 2 or 4, not {cfg.dc_wheels}")
        self._stby = self._rear_stby = self.left = self.right = None
        self.wheels = None          # mecanum only: (front left, front right, rear left, rear right), each on its own
        self._motors: list = []
        self.channels: dict[str, tuple] = {}      # name -> (its motor, "left" or "right"): for turning one wheel on its own (/wheels test)
        try:
            rear_l = rear_pins(cfg, "left") if cfg.dc_wheels == 4 else None
            rear_r = rear_pins(cfg, "right") if cfg.dc_wheels == 4 else None
            mecanum = cfg.drive_style == "mecanum"
            if mecanum and cfg.dc_wheels != 4:
                raise ValueError('drive_style = "mecanum" needs dc_wheels = 4')
            if mecanum and not (rear_l and rear_r):
                raise ValueError('drive_style = "mecanum" needs each rear wheel on its own pins (dc_rear_left_* and dc_rear_right_*): '
                                 'wheels wired in parallel cannot be driven separately')
            if mecanum and (cfg.dc_left_wheels or cfg.dc_right_wheels):
                raise ValueError('dc_left_wheels / dc_right_wheels are for tank style; mecanum drives all four wheels itself')
            lay = None if mecanum else self.layout(cfg, rear_l, rear_r)
            pins = {"board1_a": (cfg.dc_left_pwm, cfg.dc_left_in1, cfg.dc_left_in2),
                    "board1_b": (cfg.dc_right_pwm, cfg.dc_right_in1, cfg.dc_right_in2), "board2_a": rear_l, "board2_b": rear_r}
            flip = {"board2_a": cfg.rear_left_invert, "board2_b": cfg.rear_right_invert}
            self._stby = DigitalOutputDevice(cfg.dc_standby, initial_value=False)  # low = outputs off
            if cfg.dc_wheels == 4 and cfg.dc_rear_standby >= 0:
                self._rear_stby = DigitalOutputDevice(cfg.dc_rear_standby, initial_value=False)

            def motor(name: str, side: str):
                m = DcMotor(*pins[name], cfg, f"{side}_trim", invert=flip.get(name, False))
                self._motors.append(m)
                self.channels[name] = (m, side)
                return m

            if mecanum:
                self.wheels = (motor("board1_a", "left"), motor("board1_b", "right"), motor("board2_a", "left"), motor("board2_b", "right"))
            else:
                lefts = [motor(n, "left") for n in lay[0]]
                rights = [motor(n, "right") for n in lay[1]]
                self.left = MotorGroup(lefts) if len(lefts) > 1 else lefts[0]
                self.right = MotorGroup(rights) if len(rights) > 1 else rights[0]
            self.standby(True)
        except Exception:
            self.close()  # free whatever was claimed so a retry doesn't hit "pin in use"
            raise
        if self.wheels:
            log.info("TB6612FNG ready, MECANUM: four wheels each on its own pins (STBY GPIO%d)", cfg.dc_standby)
        elif cfg.dc_left_wheels:
            log.info("TB6612FNG ready: left = %s, right = %s (STBY GPIO%d)", "+".join(lay[0]), "+".join(lay[1]), cfg.dc_standby)
        elif cfg.dc_wheels == 4:
            how = "; rear boards on their own pins" if (rear_l or rear_r) else "; rear board wired in parallel with the front one"
            log.info("TB6612FNG ready, four wheels (left PWM GPIO%d, right PWM GPIO%d, STBY GPIO%d%s)",
                     cfg.dc_left_pwm, cfg.dc_right_pwm, cfg.dc_standby, how)
        else:
            log.info("TB6612FNG ready (left PWM GPIO%d, right PWM GPIO%d, STBY GPIO%d)",
                     cfg.dc_left_pwm, cfg.dc_right_pwm, cfg.dc_standby)

    def standby(self, on: bool) -> None:
        """on=True enables the outputs; False cuts power to every motor on every board."""
        for pin in (self._stby, self._rear_stby):
            if pin is not None:
                pin.value = bool(on)

    def close(self) -> None:
        for motor in self._motors:
            motor.close()
        self._motors = []
        for name in ("_stby", "_rear_stby"):
            pin = getattr(self, name)
            if pin is not None:
                pin.value = False
                pin.close()
                setattr(self, name, None)


class Drive:
    """Two drive motors, one per long side (tank steering): continuous-rotation
    servos (type = "servo") or DC motors on a TB6612FNG (type = "dc").

    Every motion has a deadline; a watchdog thread stops the wheels when it
    passes, so a crash or a hung call can never leave Bob driving.
    """

    def __init__(self, cfg, sim: bool = False, ranger=None):
        self.cfg = cfg
        self.sim = sim
        self.ranger = ranger        # distance sensor: forward moves stop short of obstacles
        self.stop_reason = ""       # why the last move was refused or cut short by the reflex
        self.on_event = None        # optional callback(reason) when the reflex refuses or stops a move (the timeline)
        self.moved_s = 0.0          # total seconds the wheels have run since Bob started (room tags use it to tell how far he has gone)
        self.stops = 0              # how often he was told to stop, by anything (a move that ran out doesn't count): each one ends self-driving
        self._move_t0 = 0.0
        self._forward = False
        self.command = (0.0, 0.0, 0.0)  # what the running move asked for: left, right, strafe (the drive recorder keeps it)
        self.speed_cap = cfg.max_speed
        self.estop = threading.Event()
        self.on_estop = None  # callback set by the controller
        self._lock = threading.Lock()
        self._deadline = 0.0
        self._moving = False
        self._left = self._right = self._button = self._board = None
        self._wheels = None         # mecanum: the four wheels, driven one by one
        # Can Bob strafe? Only with four DC wheels set up as mecanum (a bad setup is caught when the driver starts and he simulates).
        self.mecanum = cfg.drive_style == "mecanum" and cfg.type == "dc" and cfg.dc_wheels == 4
        if cfg.drive_style == "mecanum" and not self.mecanum:
            log.warning('drive_style = "mecanum" needs type = "dc" and dc_wheels = 4: driving as a tank instead')
        self._closed = False
        self._released = False
        if not sim:
            try:
                self._left, self._right = self._make_servos()
            except Exception as e:
                log.error("DRIVE UNAVAILABLE (%s) - the wheels will NOT move; simulating", e)
                self.sim = True
        if cfg.estop_button_pin >= 0 and not self.sim:
            try:
                from gpiozero import Button
                self._button = Button(cfg.estop_button_pin)
                self._button.when_pressed = lambda: self.on_estop and self.on_estop("button")
                log.info("Physical E-stop button on GPIO%d", cfg.estop_button_pin)
            except Exception as e:
                log.warning("E-stop button unavailable (%s)", e)
        threading.Thread(target=self._watchdog, name="drive-watchdog", daemon=True).start()

    def _make_servos(self):
        cfg = self.cfg
        if cfg.type == "dc":
            self._board = Tb6612(cfg)
            self._wheels = self._board.wheels
            return self._board.left, self._board.right
        mode = cfg.pwm  # auto | hardware | pigpio | software
        if mode in ("auto", "hardware"):
            left = None
            try:
                left = SysfsServo(cfg.left_pin, cfg.min_pulse_ms, cfg.max_pulse_ms)
                right = SysfsServo(cfg.right_pin, cfg.min_pulse_ms, cfg.max_pulse_ms)
                log.info("Using hardware PWM on GPIO%d/%d (steady pulses)", cfg.left_pin, cfg.right_pin)
                return left, right
            except Exception as e:
                if left:
                    left.close()
                if mode == "hardware":
                    raise
                log.warning("Hardware PWM not available (%s)", e)

        from gpiozero import Servo

        kw = dict(
            initial_value=None,  # detached = no pulses = no creep
            min_pulse_width=cfg.min_pulse_ms / 1000,
            max_pulse_width=cfg.max_pulse_ms / 1000,
        )
        if mode in ("auto", "pigpio"):
            try:
                from gpiozero.pins.pigpio import PiGPIOFactory
                kw["pin_factory"] = PiGPIOFactory()
                log.info("Using pigpio for jitter-free servo PWM")
            except Exception as e:
                log.warning("pigpio not available (%s); software PWM will make servos jitter", e)
        else:
            log.warning("Using software PWM: servos may jitter")
        return Servo(cfg.left_pin, **kw), Servo(cfg.right_pin, **kw)

    @staticmethod
    def mecanum_mix(left: float, right: float, strafe: float) -> tuple[float, float, float, float]:
        """Speeds for (front left, front right, rear left, rear right) from a tank command plus a sideways one (+ = right).

        The standard mecanum mix. If any wheel would need more than full speed, all four are scaled down together,
        so the direction of travel stays right instead of one wheel clipping."""
        left, right, strafe = clamp(left, -1, 1), clamp(right, -1, 1), clamp(strafe, -1, 1)
        wheels = (left + strafe, right - strafe, left - strafe, right + strafe)
        top = max(abs(w) for w in wheels)
        return tuple(w / top for w in wheels) if top > 1 else wheels

    def _apply_mecanum(self, left: float, right: float, strafe: float) -> None:
        cap, cfg = self.speed_cap, self.cfg
        fl, fr, rl, rr = (w * cap for w in self.mecanum_mix(left, right, strafe))
        backs = (fl < 0, fr < 0, rl < 0, rr < 0)        # which wheels are asked to go backward (judged before any invert)
        if cfg.left_invert:
            fl, rl = -fl, -rl
        if cfg.right_invert:
            fr, rr = -fr, -rr
        if self.sim:
            log.debug("[sim] mecanum FL=%+.2f FR=%+.2f RL=%+.2f RR=%+.2f", fl, fr, rl, rr)
            return
        for wheel, v, back in zip(self._wheels, (fl, fr, rl, rr), backs):
            wheel.back = back
            wheel.value = None if v == 0 else v         # (a rear wheel's own invert is applied inside the motor)

    def _apply(self, left: float, right: float, strafe: float = 0.0) -> None:
        if self._released:
            return
        if self.mecanum:
            return self._apply_mecanum(left, right, strafe)
        cap, cfg = self.speed_cap, self.cfg
        l, r = clamp(left, -1, 1) * cap, clamp(right, -1, 1) * cap
        dc = cfg.type == "dc"
        lb, rb = l < 0, r < 0               # which wheels are asked to go backward: judged before any invert, so the trims follow the command
        if cfg.left_invert:
            l = -l
        if cfg.right_invert:
            r = -r
        if self.sim:
            log.debug("[sim] wheels L=%+.2f R=%+.2f", l, r)
            return
        if not dc:  # servos: trim shifts the pulse (DC motors apply theirs inside DcMotor, after min-duty)
            l = clamp(l + (cfg.back_left_trim if lb else cfg.left_trim), -1, 1) if l else 0
            r = clamp(r + (cfg.back_right_trim if rb else cfg.right_trim), -1, 1) if r else 0
        else:
            self._left.back, self._right.back = lb, rb
        self._left.value = None if l == 0 else l
        self._right.value = None if r == 0 else r

    @property
    def moving(self) -> bool:
        return self._moving

    def start(self, left: float, right: float, seconds: float, strafe: float = 0.0) -> bool:
        """Run the wheels for up to `seconds` without blocking. False if E-stopped. `strafe` (+ = right) needs mecanum wheels."""
        if self.estop.is_set() or self._closed:
            return False
        if not all(math.isfinite(v) for v in (left, right, strafe, seconds)):
            self.stop_reason = "that move wasn't made of ordinary numbers"         # NaN would come out of every clamp as full speed
            return False
        seconds = clamp(seconds, 0.0, self.cfg.max_move_seconds)
        forward = left + right > 0.05
        with self._lock:
            self.stop_reason = ""
            if strafe and not self.mecanum:
                self.stop_reason = "this robot has no mecanum wheels set up (drive_style), so it cannot move sideways"
                return False
            if forward and (cm := self._obstacle()) is not None:
                self.stop_reason = f"obstacle {cm:.0f} cm ahead - refused to drive forward"
                self._halt_locked()
                self._emit(self.stop_reason)
                return False
            if seconds <= 0 or (left == 0 and right == 0 and strafe == 0):
                self._halt_locked()  # nothing to run: never energize without a deadline to stop at
                return True
            self._apply(left, right, strafe)
            self.command = (clamp(left, -1, 1), clamp(right, -1, 1), clamp(strafe, -1, 1))
            now = time.monotonic()
            if self._moving:
                self.moved_s += now - self._move_t0     # a new move replaced one still running
            self._move_t0 = now
            self._deadline = now + seconds
            self._moving = True
            self._forward = forward
        return True

    def start_one(self, name: str, value: float, seconds: float) -> bool:
        """Turn ONE motor on its own, for checking the wiring (wheelcheck.py): a channel name from Tb6612.CHANNELS, or "left"/"right" for servos.
        The same limits as any move: speed cap, emergency stop, the longest move, and the distance sensor when going forward."""
        if self.estop.is_set() or self._closed or not (math.isfinite(value) and math.isfinite(seconds)):
            return False
        seconds = clamp(seconds, 0.0, self.cfg.max_move_seconds)
        with self._lock:
            self.stop_reason = ""
            self._halt_locked()
            if value > 0 and (cm := self._obstacle()) is not None:
                self.stop_reason = f"obstacle {cm:.0f} cm ahead - refused to drive forward"
                return False
            if seconds <= 0 or value == 0 or self._released:
                return False
            if not self.sim:
                motors = self._board.channels if self._board else {"left": (self._left, "left"), "right": (self._right, "right")}
                if name not in motors:
                    self.stop_reason = f"there is no motor called {name}"
                    return False
                motor, side = motors[name]
                v = clamp(value, -1, 1) * self.speed_cap
                if self._board:
                    motor.back = v < 0
                motor.value = -v if getattr(self.cfg, f"{side}_invert") else v
            now = time.monotonic()
            self._move_t0, self._deadline = now, now + seconds
            self._moving, self._forward, self.command = True, value > 0, (0.0, 0.0, 0.0)
        return True

    def move(self, left: float, right: float, seconds: float, strafe: float = 0.0) -> float:
        """Blocking move. Returns how long the wheels actually ran."""
        t0 = time.monotonic()
        if not self.start(left, right, seconds, strafe):
            return 0.0
        while self._moving and not self.estop.is_set() and not self._closed:
            time.sleep(0.02)
        return time.monotonic() - t0

    def _obstacle(self):
        return self.ranger.too_close() if self.ranger else None

    def moved_total(self) -> float:
        """Seconds the wheels have run so far, including a move in progress."""
        return self.moved_s + (time.monotonic() - self._move_t0 if self._moving else 0.0)

    def _halt_locked(self) -> None:
        self._apply(0, 0)
        if self._moving:
            self.moved_s += time.monotonic() - self._move_t0
        self._moving = False
        self._deadline = 0.0

    def stop(self) -> None:
        with self._lock:
            self._halt_locked()
            self.stops += 1

    def emergency_stop(self) -> None:
        self.estop.set()
        self.stop()
        if self._board:
            self._board.standby(False)  # also cut the driver's outputs

    def clear_estop(self) -> None:
        if self._board:
            self._board.standby(True)
        self.estop.clear()

    def _watchdog(self) -> None:
        while True:
            time.sleep(0.02)
            with self._lock:  # check and act under one lock, so a newer move can't be cancelled by mistake
                if self._moving and (self.estop.is_set() or time.monotonic() >= self._deadline):
                    self._halt_locked()
                elif self._moving and self._forward and (cm := self._obstacle()) is not None:
                    self.stop_reason = f"obstacle {cm:.0f} cm ahead - stopped"
                    self._halt_locked()
                    self._emit(self.stop_reason)

    def _emit(self, reason: str) -> None:
        """Tell the timeline, from a helper thread so file writing can never delay the wheels."""
        cb = self.on_event
        if cb:
            threading.Thread(target=cb, args=(reason,), daemon=True).start()

    def close(self) -> None:
        self._closed = True  # refuse new moves before the hardware goes away
        self.stop()
        if self._board:  # closes both motors and drops STBY
            self._board.close()
            devices = (self._button,)
        else:
            devices = (self._left, self._right, self._button)
        for dev in devices:
            if dev is not None:
                dev.close()
        self._released = True


class _CsiSource:
    """Ribbon-cable Pi camera module via picamera2."""

    name = "Pi camera module"

    def __init__(self, cfg):
        from libcamera import Transform
        from picamera2 import Picamera2

        self._cam = Picamera2(self._ribbon_camera(Picamera2.global_camera_info()))
        flip = cfg.rotate_180
        self._cam.configure(self._cam.create_video_configuration(
            main={"size": (cfg.width, cfg.height), "format": "RGB888"},  # RGB888 is B,G,R in memory: what OpenCV expects
            transform=Transform(hflip=flip, vflip=flip),
        ))
        self._cam.options["quality"] = cfg.jpeg_quality
        self.start()
        time.sleep(1.0)  # let auto-exposure settle

    @staticmethod
    def _ribbon_camera(cameras: list[dict]) -> int:
        """The number of the first camera on a ribbon cable. libcamera lists USB webcams as well, but they can't give the picture format asked
        for here: those are for _UsbSource."""
        for i, cam in enumerate(cameras):
            if "/usb@" not in str(cam.get("Id", "")):
                return int(cam.get("Num", i))
        raise RuntimeError("no camera on the ribbon cable" + (" (only a USB one)" if cameras else ""))

    def start(self):
        self._cam.start()

    def stop(self):
        self._cam.stop()

    def jpeg(self) -> bytes | None:
        buf = io.BytesIO()
        self._cam.capture_file(buf, format="jpeg")
        return buf.getvalue()

    def frame(self):
        """Latest frame as a BGR numpy array."""
        return self._cam.capture_array("main")

    def close(self):
        self._cam.close()


class _UsbSource:
    """USB webcam via V4L2 + OpenCV. A reader thread keeps the newest frame so
    captures are never stale (V4L2 otherwise hands back old buffered frames).

    A webcam that stops sending pictures (unplugged, or the Pi's USB dropped out) is let go of, and the same thread looks
    for it until it is back. Letting go matters: Linux gives a webcam a new number while its old one is still in use."""

    name = "USB camera"
    LOST_S = 5.0        # no pictures for this long means the webcam is gone
    LOOK_S = 2.0        # how often to look for it then

    def __init__(self, cfg):
        import cv2  # apt: python3-opencv

        self._cv2, self.cfg = cv2, cfg
        self.lost = False
        self._cap = None
        self._frame = None
        self._ts = 0.0
        self._run = threading.Event()
        self._thread = None
        self._open()
        self.start()
        # Fail now, not later, if the device opens but never delivers frames.
        deadline = time.monotonic() + 3.0
        while self._frame is None and time.monotonic() < deadline:
            time.sleep(0.05)
        if self._frame is None:
            self.close()
            raise RuntimeError(f"/dev/video{cfg.device} opened but sent no frames")
        time.sleep(0.5)  # let auto-exposure settle

    DEV = Path("/dev")

    def _number(self) -> int | None:
        """Which /dev/videoN the webcam is now: the one in the settings, or, when that is gone and just one webcam is plugged in, that one."""
        if (self.DEV / f"video{self.cfg.device}").exists():
            return self.cfg.device
        cams = list(self.DEV.glob("v4l/by-id/usb-*-video-index0"))
        found = re.fullmatch(r"video(\d+)", cams[0].resolve().name) if len(cams) == 1 else None
        return int(found.group(1)) if found else None

    def _open(self):
        cv2, cfg = self._cv2, self.cfg
        number = self._number()
        if number is None:                       # (asking OpenCV for a webcam that isn't there fills the log)
            raise RuntimeError(f"there is no /dev/video{cfg.device}")
        cap = cv2.VideoCapture(number, cv2.CAP_V4L2)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"can't open /dev/video{number}")
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))  # raw YUYV is slow over USB
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.height)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self._cap = cap

    def _reader(self):
        good = time.monotonic()                  # when the last picture came, or the webcam was last opened
        while self._run.is_set():
            if self._cap is None:                # it went away: look for it now and then
                try:
                    self._open()
                    good = time.monotonic()
                except Exception:
                    self._pause(self.LOOK_S)
                continue
            try:
                ok, frame = self._cap.read()
            except Exception:                    # a webcam pulled out mid-picture must not end this thread
                ok, frame = False, None
            if ok:
                self._frame, self._ts = frame, time.monotonic()
                good = self._ts
                if self.lost:
                    self.lost = False
                    log.info("The webcam is back")
            elif time.monotonic() - good > self.LOST_S:
                if not self.lost:
                    self.lost = True
                    log.warning("The webcam stopped sending pictures (unplugged, or the Pi's USB dropped out). Looking for it...")
                self._cap.release()
                self._cap = None
                self._pause(self.LOOK_S)
            else:
                time.sleep(0.05)

    def _pause(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while self._run.is_set() and time.monotonic() < end:
            time.sleep(0.05)

    def start(self):
        if self._thread and self._thread.is_alive():  # a previous stop() timed out; let it finish first
            self._thread.join(3)
            if self._thread.is_alive():          # two readers on one webcam can crash
                raise RuntimeError("the webcam is still busy; try again in a few seconds")
        self.lost = False
        if self._cap is None:
            self._open()
        self._frame = None
        self._run.set()
        self._thread = threading.Thread(target=self._reader, name="usb-camera", daemon=True)
        self._thread.start()

    def stop(self):
        self._run.clear()
        if self._thread:
            self._thread.join(3)
            if self._thread.is_alive():  # releasing mid-read can crash; try again on the next stop/close
                log.warning("USB camera reader is still busy; leaving the device open for now")
                return
        if self._cap is not None:
            self._cap.release()  # releasing the device turns the camera (and its LED) off
            self._cap = None
        self._frame = None

    def frame(self):
        frame = self._frame
        if frame is None or time.monotonic() - self._ts > 2.0:
            return None
        return self._cv2.rotate(frame, self._cv2.ROTATE_180) if self.cfg.rotate_180 else frame

    def jpeg(self) -> bytes | None:
        frame = self._frame
        if frame is None or time.monotonic() - self._ts > 2.0:
            return None
        cv2 = self._cv2
        if self.cfg.rotate_180:
            frame = cv2.rotate(frame, cv2.ROTATE_180)
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, self.cfg.jpeg_quality])
        return buf.tobytes() if ok else None

    def close(self):
        self.stop()


class Camera:
    """Front camera. cfg.source: "auto" (module first, then USB), "csi" or "usb"."""

    def __init__(self, cfg, sim: bool = False):
        self.cfg = cfg
        self._src = None
        self._lock = threading.Lock()
        self._busy_since: float | None = None      # when the capture now in progress began (None = idle)
        self._warned_stall = False
        self._last_error = -1e9
        self.last_error = ""                      # why the latest picture failed, for /check
        self._closing = threading.Event()
        self.enabled = True
        self._sim = sim
        if sim:
            log.info("[sim] camera disabled - Bob is blind")
            return
        self._open_any()

    def _open_any(self) -> bool:
        cfg = self.cfg
        order = {"csi": [_CsiSource], "usb": [_UsbSource]}.get(cfg.source, [_CsiSource, _UsbSource])
        for factory in order:
            try:
                self._src = factory(cfg)
                log.info("Camera ready: %s (%dx%d)", self._src.name, cfg.width, cfg.height)
                return True
            except Exception as e:
                log.warning("%s unavailable (%s)", factory.name, e)
        log.warning("No working camera - Bob is blind")
        return False

    @property
    def available(self) -> bool:
        return self._src is not None

    @property
    def lost(self) -> bool:
        """Has a webcam that worked stopped sending pictures? (It is being looked for, and comes back by itself.)"""
        return bool(self.enabled and getattr(self._src, "lost", False))

    def find(self) -> bool:
        """Look again for a camera when none was found at the start. Leaves a camera that is there, or switched off, alone."""
        if self._src is not None or self._sim or not self.enabled or self._closing.is_set():
            return self._src is not None
        if not self._lock.acquire(timeout=1.0):
            return False
        try:
            return self._src is not None or self._open_any()
        finally:
            self._lock.release()

    def watch(self, restart_after: float, on_stuck, poll: float = 1.0) -> None:
        """Call `on_stuck(seconds)` once if one picture stays pending for `restart_after` seconds."""
        if restart_after <= 0 or (self._sim and self._src is None):
            return

        def loop():
            fired_for = None
            while not self._closing.wait(poll):
                since = self._busy_since
                if since is not None and since != fired_for and time.monotonic() - since >= restart_after:
                    fired_for = since                # once per stuck picture; a later hang can fire again
                    on_stuck(time.monotonic() - since)

        threading.Thread(target=loop, name="camera-watchdog", daemon=True).start()

    STALL_S = 4.0       # a picture that takes longer than this means the camera driver is stuck

    @property
    def stalled(self) -> bool:
        """Is a capture stuck right now? A hung driver must not freeze the console, the dashboard and the AI with it."""
        since = self._busy_since
        return since is not None and time.monotonic() - since > self.STALL_S

    def _take(self, grab):
        """Run one capture under the camera lock, but never queue up behind a stuck one."""
        if self._src is None or not self.enabled:
            return None
        if self.stalled or not self._lock.acquire(timeout=1.0):      # a short wait: stalls must not stack up behind each other
            if self.stalled and not self._warned_stall:
                self._warned_stall = True
                log.error("Camera is not responding (a picture has been pending for over %.0fs). Commands that need it "
                          "are skipped. Restart Bob, and reboot the Pi if it happens again", self.STALL_S)
            return None
        try:
            self._busy_since = time.monotonic()
            try:
                frame = grab()
                self.last_error = ""
                self._warned_stall = False
                return frame
            except Exception as e:                  # a driver error must give "no picture", not kill the caller's thread
                self.last_error = str(e)
                if time.monotonic() - self._last_error > 30:
                    self._last_error = time.monotonic()
                    log.warning("Camera capture failed: %s", e)
                return None
            finally:
                self._busy_since = None
        finally:
            self._lock.release()

    def set_enabled(self, on: bool) -> bool:
        """Operator switch. Off stops the sensor itself, not just frame capture.

        Returns False if the camera could not be switched on (it then stays off).
        """
        if self.stalled or not self._lock.acquire(timeout=self.STALL_S):
            log.error("Camera is not responding, so it can't be switched %s now", "on" if on else "off")
            return False
        try:
            if self._src is not None and on != self.enabled:
                try:
                    self._src.start() if on else self._src.stop()
                except Exception as e:
                    log.warning("Camera %s failed: %s", "start" if on else "stop", e)
                    if on:
                        return False
            elif self._src is None and on and not self._sim:
                self._open_any()                 # none was found at the start; perhaps it is plugged in now
            self.enabled = on
            return True
        finally:
            self._lock.release()

    def capture_jpeg(self) -> bytes | None:
        return self._take(lambda: self._src.jpeg())

    def grab_bgr(self):
        """A fresh frame as a BGR numpy array for local vision (following, calibration), or None."""
        return self._take(lambda: self._src.frame())

    def brightness(self) -> float | None:
        """How bright the camera's picture is, 0 (black) to 255 (white), or None without a picture."""
        frame = self.grab_bgr()
        return None if frame is None else float(frame.mean())

    def close(self) -> None:
        self._closing.set()
        if self._src is not None:
            if self.enabled:
                self._src.stop()
            self._src.close()


# name -> [(frequency Hz, seconds)]; 0 Hz = silence
SOUNDS = {
    "beep": [(880, 0.12)],
    "chirp": [(660, 0.05), (880, 0.05), (1320, 0.09)],
    "happy": [(523, 0.1), (659, 0.1), (784, 0.1), (1047, 0.22)],
    "sad": [(440, 0.2), (370, 0.2), (294, 0.4)],
    "question": [(500, 0.1), (800, 0.2)],
    "alert": [(1200, 0.1), (0, 0.06), (1200, 0.1), (0, 0.06), (1200, 0.1)],
    "startup": [(392, 0.08), (523, 0.08), (659, 0.08), (784, 0.25)],
}
_RATE = 22050


def _synth(path: Path, notes) -> None:
    frames = bytearray()
    for freq, dur in notes:
        n = int(_RATE * dur)
        for i in range(n):
            env = min(1.0, i / 200, (n - i) / 200)  # short fades avoid clicks
            v = 0.0 if freq == 0 else 0.4 * env * math.sin(2 * math.pi * freq * i / _RATE)
            frames += struct.pack("<h", int(v * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(_RATE)
        w.writeframes(bytes(frames))


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def split_sentences(text: str, min_chars: int = 25) -> list[str]:
    """Split speech into sentences so the first can play while the rest is generated.
    Very short pieces are merged into the next one to avoid choppy pauses."""
    pieces, buf = [], ""
    for part in _SENTENCE_END.split(text.strip()):
        buf = f"{buf} {part}".strip()
        if len(buf) >= min_chars:
            pieces.append(buf)
            buf = ""
    if buf:
        if pieces and len(buf) < min_chars:
            pieces[-1] = f"{pieces[-1]} {buf}"
        else:
            pieces.append(buf)
    return pieces or [text]


class Audio:
    """Speaker: sound effects via aplay; speech via Piper (natural) with espeak-ng as the fallback."""

    def __init__(self, cfg, sound_dir: Path, sim: bool = False, voice_dir: Path | None = None, warm_up: bool = True):
        self.cfg = cfg
        self.muted = False
        self.active = False   # True while sound is playing, so the microphone can ignore Bob himself
        self.duck = contextlib.nullcontext   # replaced by the music system: lowers the music while Bob speaks
        self.last_end = 0.0
        self._lock = threading.Lock()
        self._voice_lock = threading.Lock()
        self._voice = None  # Piper voice, loaded once and kept in memory
        self.voice_dir = voice_dir or sound_dir.parent / "voices"
        self.sim = sim or shutil.which("aplay") is None
        if self.sim and not sim:
            log.warning("aplay not found - audio simulated")
        sound_dir.mkdir(parents=True, exist_ok=True)
        self._sounds = {}
        for name, notes in SOUNDS.items():
            path = sound_dir / f"{name}.wav"
            if not path.exists():
                _synth(path, notes)
            self._sounds[name] = path
        self._engines = self._pick_engines()
        if warm_up:
            self.warm_up_async()

    def warm_up_async(self) -> None:
        """Load the Piper voice in the background (several seconds of CPU). The controller may delay this at boot."""
        if "piper" in self._engines and not self.sim and not getattr(self, "_warming", False):
            self._warming = True
            threading.Thread(target=self._warm_up, name="piper-warmup", daemon=True).start()

    def _piper_model(self) -> str | None:
        """The configured voice as something `piper -m` accepts, or None if its files are missing."""
        model = self.cfg.piper_model
        if not model:
            return None
        path = Path(model) if model.endswith(".onnx") else self.voice_dir / f"{model}.onnx"
        if path.exists():
            return str(path)
        log.warning("Piper voice %s not found - run: .venv/bin/python -m piper.download_voices "
                    "--data-dir %s %s", model, self.voice_dir, model)
        return None

    def _pick_engines(self) -> list[str]:
        engines = []
        if self.cfg.tts == "piper":
            if importlib.util.find_spec("piper") is None:
                log.info("Piper not installed - using espeak-ng for speech")
            elif self._piper_model():
                engines.append("piper")
        for engine in ("espeak-ng", "espeak"):
            if shutil.which(engine):
                engines.append(engine)
                break
        if not engines and not self.sim:
            log.warning("No TTS engine found (install espeak-ng) - speech is log-only")
        else:
            log.info("Speech engine: %s", engines[0] if engines else "none")
        return engines

    def _player(self) -> str:
        """pw-play plays through PipeWire, so Bob's voice mixes with Bluetooth/AirPlay music instead of fighting
        it for the device. aplay writes to the sound card directly (or through PipeWire's ALSA bridge)."""
        want = getattr(self.cfg, "player", "auto")
        if want in ("aplay", "pw-play"):
            return want
        now = time.monotonic()
        cached = getattr(self, "_player_cache", None)
        if cached and now - cached[0] < 30:
            return cached[1]
        choice = "aplay"
        if shutil.which("pw-play") and shutil.which("pw-cli"):
            try:
                if subprocess.run(["pw-cli", "info", "0"], capture_output=True, timeout=3).returncode == 0:
                    choice = "pw-play"   # PipeWire is running for this user
            except (OSError, subprocess.TimeoutExpired):
                pass
        self._player_cache = (now, choice)
        return choice

    def _play(self, path) -> None:
        if self._player() == "pw-play":
            cmd = ["pw-play", str(path)]
        else:
            cmd = ["aplay", "-q"] + (["-D", self.cfg.device] if self.cfg.device else []) + [str(path)]
        subprocess.run(cmd, timeout=60, capture_output=True, check=True)

    def play(self, name: str) -> str:
        if name not in self._sounds:
            raise ValueError(f"unknown sound {name!r}")
        if self.muted:
            return "speaker muted by operator; sound not played"
        if self.sim:
            return "played (simulated)"
        with self._lock:
            self.active = True
            try:
                self._play(self._sounds[name])
            finally:
                self.active, self.last_end = False, time.monotonic()
        return "played"

    def _get_voice(self):
        with self._voice_lock:
            if self._voice is None:
                from piper import PiperVoice
                model = self._piper_model()
                if not model:
                    raise RuntimeError("Piper voice files are missing")
                t0 = time.monotonic()
                self._voice = PiperVoice.load(model)
                log.info("Piper voice loaded in %.1fs", time.monotonic() - t0)
            return self._voice

    def _warm_up(self) -> None:
        """Load the voice and run one throwaway sentence, so the first real one isn't slow."""
        try:
            with self._lock:
                voice = self._get_voice()
                with wave.open(io.BytesIO(), "wb") as w:
                    voice.synthesize_wav("Hello.", w)
        except Exception as e:
            log.warning("Piper unavailable (%s) - using espeak-ng", e)
            if "piper" in self._engines:
                self._engines.remove("piper")

    def _synthesize(self, engine: str, text: str, wav: str) -> None:
        if engine == "piper":
            with wave.open(wav, "wb") as w:
                self._get_voice().synthesize_wav(text, w)
        else:
            cmd = [engine, "-v", self.cfg.voice, "-s", str(self.cfg.speed_wpm), "-w", wav, "--stdin"]
            subprocess.run(cmd, input=text.encode(), timeout=60, capture_output=True, check=True)

    def _speak(self, engine: str, text: str) -> float:
        """Synthesize sentence by sentence while the previous one plays. Returns time to first audio."""
        pieces = split_sentences(text) if engine == "piper" else [text]
        paths: queue.Queue = queue.Queue(maxsize=2)
        failed: list[Exception] = []
        t0 = time.monotonic()
        first = []

        def player():
            while (path := paths.get()) is not None:
                try:
                    if not failed:
                        first or first.append(time.monotonic() - t0)
                        self._play(path)
                except Exception as e:
                    failed.append(e)
                finally:
                    Path(path).unlink(missing_ok=True)

        thread = threading.Thread(target=player, name="speaker", daemon=True)
        thread.start()
        try:
            for piece in pieces:
                if failed:
                    break
                fd, path = tempfile.mkstemp(suffix=".wav")
                os.close(fd)
                try:
                    self._synthesize(engine, piece, path)
                except BaseException:
                    Path(path).unlink(missing_ok=True)
                    raise
                paths.put(path)
        finally:
            paths.put(None)
            thread.join()
        if failed:
            raise failed[0]
        return first[0] if first else 0.0

    def say(self, text: str) -> str:
        text = " ".join(text.split())[:400]
        if self.muted:
            return "speaker muted by operator; words were logged only"
        if self.sim or not self._engines:
            return "spoken (simulated)"
        with self._lock, self.duck():   # the music falls while Bob speaks and returns afterwards
            self.active = True  # include synthesis time: a late echo isn't worth risking
            t0 = time.monotonic()
            try:
                for i, engine in enumerate(list(self._engines)):
                    try:
                        first = self._speak(engine, text)
                        log.info("Spoke with %s: first audio after %.1fs, done in %.1fs",
                                 engine, first, time.monotonic() - t0)
                        break
                    except Exception as e:
                        if i == len(self._engines) - 1:
                            raise
                        log.warning("%s failed (%s); falling back to %s", engine,
                                    getattr(e, "stderr", b"").decode(errors="replace")[-200:] or e,
                                    self._engines[i + 1])
            finally:
                self.active, self.last_end = False, time.monotonic()
        return "spoken"
