"""Bob's battery: how full it is, a warning when it runs low, and a clean power-off before it is empty (manual 38).

For the Waveshare UPS HAT (E): four 21700 cells in series under the Pi, with their own protection chip, charger and gauge. It feeds the Pi and
is read over I2C (address 0x2D). It is off unless [battery] enabled = true.

What it may do, and when, is decided here and nowhere else:
  - It warns once when the battery is low, and again shortly before it switches off.
  - It switches the Pi off only when the weakest cell has stayed too low for a whole minute while nothing is charging it. The percentage never
    does that: the gauge has to learn it over several full charges, and is wrong until then.
  - A reading that fails, is old, or makes no sense is "don't know". Bob never switches off because of one.
Reading happens on its own thread, so a slow or stuck board can't hold up a stop. Claude is told how full the battery is, and has no tool for any
of this.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

log = logging.getLogger("bob.battery")

BOARD = 0x0A                    # what the board answers when asked who it is (register 0)
POWER_CUT = 0x55                # written to register 1: the board cuts the power after 30 s, then starts the Pi again once a charger is in
POLL_S = 2.0
FRESH_S = 15.0                  # an older reading than this counts as none
LOST_S = 60.0                   # nothing readable for this long: say so
LOW_S = 10.0                    # low must last this long before he says anything (a hard start of the motors pulls the voltage down for a moment)
DRAINING_A = 0.05               # less than this going into the battery is not charging, whatever is plugged in
UNEVEN_V = 0.15                 # cells further apart than this are not a healthy set
LIMITS = {"warn_percent": (5.0, 60.0), "warn_cell_v": (3.2, 3.8), "empty_cell_v": (3.0, 3.5), "empty_for_s": (20.0, 300.0)}


@dataclass(frozen=True)
class Reading:
    volts: float
    amps: float                 # + = into the battery, - = out of it
    percent: int
    minutes: int | None         # until empty (or until full while charging), as the gauge guesses
    cells: tuple
    plugged: bool               # power is coming in at the board's USB-C socket
    full: bool

    @property
    def weakest(self) -> float:
        return min(self.cells)

    @property
    def charging(self) -> bool:
        return self.amps >= DRAINING_A


def open_bus(number: int):
    from smbus2 import SMBus    # only on a Pi with the board (install.sh)
    return SMBus(number)


class Board:
    """The registers of the UPS HAT (E). Raises OSError when it doesn't answer, ValueError when the answer can't be true."""

    def __init__(self, bus: int = 1, address: int = 0x2D, open_bus=open_bus):
        self._number, self._address, self._open, self._bus = bus, address, open_bus, None

    def _read(self, register: int, count: int) -> bytes:
        data = bytes(self._bus.read_i2c_block_data(self._address, register, count))
        if len(data) != count:
            raise ValueError("the battery board sent half an answer")
        return data

    def _connect(self) -> None:
        if self._bus is None:
            self._bus = self._open(self._number)
            if (who := self._read(0x00, 1)[0]) != BOARD:
                self.close()
                raise ValueError(f"something else answers at 0x{self._address:02x} (it says 0x{who:02x})")

    def read(self) -> Reading:
        try:
            self._connect()
            state = self._read(0x02, 1)[0]
            pack = self._read(0x20, 12)
            cells = self._read(0x30, 8)
        except Exception:
            self.close()                        # start afresh next time
            raise
        word = lambda data, at: int.from_bytes(data[at:at + 2], "little")
        volts, amps = word(pack, 0) / 1000, int.from_bytes(pack[2:4], "little", signed=True) / 1000
        each = tuple(word(cells, at) / 1000 for at in (0, 2, 4, 6))
        percent, minutes = word(pack, 4), word(pack, 10 if amps >= DRAINING_A else 8)
        if not all(2.0 <= v <= 4.5 for v in each) or abs(sum(each) - volts) > 1.0 or abs(amps) > 20 or percent > 100:
            raise ValueError(f"the battery board's numbers can't be right ({volts:g} V, {amps:g} A, {percent}%, cells {each})")
        return Reading(volts, amps, percent, minutes if 0 < minutes < 6000 else None, each, bool(state & 0x20), state & 0x07 == 5)

    def cut_power(self) -> None:
        self._connect()
        self._bus.write_byte_data(self._address, 0x01, POWER_CUT)

    def close(self) -> None:
        bus, self._bus = self._bus, None
        try:
            if bus is not None:
                bus.close()
        except Exception:
            pass


def how_long(minutes: int) -> str:
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d} min"


class BatteryMonitor:
    """`tell(text, priority)` passes on a warning; `power_off(text)` starts a clean power-off and returns "", or why it can't."""

    def __init__(self, cfg, tell=lambda text, priority: None, power_off=lambda text: "", sim: bool = False, board=None, clock=time.monotonic):
        self.cfg, self.sim, self._tell, self._power_off, self._clock = cfg, sim, tell, power_off, clock
        self.limits = {}
        for key, (lo, hi) in LIMITS.items():
            asked = float(getattr(cfg, key))
            self.limits[key] = value = min(hi, max(lo, asked)) if asked == asked else lo
            if value != asked:
                log.warning("[battery] %s = %g is outside %g to %g: using %g", key, asked, lo, hi, value)
        self.board = None if sim else board or Board(cfg.bus, cfg.address)
        self._last: tuple[float, Reading] | None = None
        self._good_at = clock()                     # when a reading last worked (at the start: when we began trying)
        self._problem = ""
        self._lost = False
        self._low_since: float | None = None
        self._empty_since: float | None = None
        self._told_low = self._told_empty = self._asked_off = False
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- watching ----------------------------------------------------------------------------------------
    def start(self, poll: float = POLL_S) -> None:
        if self.board is None or self._thread is not None:
            return

        def loop():
            while not self._halt.wait(poll):
                try:
                    self.tick()
                except Exception:           # a slip here must not end the watching
                    log.exception("Watching the battery failed")

        self._good_at = self._clock()
        self._thread = threading.Thread(target=loop, name="battery", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._halt.set()

    def tick(self) -> None:
        try:
            r = self.board.read()
        except Exception as e:                      # not answering, not there, or nonsense: all "don't know"
            self._missed(f"{e}" or type(e).__name__)
            return
        now = self._clock()
        if self._lost:
            log.info("The battery board answers again")
        if now - self._good_at > FRESH_S:           # we didn't see what happened in between, so nothing has "lasted"
            self._low_since = self._empty_since = None
        self._last, self._good_at, self._problem, self._lost = (now, r), now, "", False
        self._judge(r, now)

    def _missed(self, why: str) -> None:
        now, self._problem = self._clock(), why
        if now - self._good_at > LOST_S and not self._lost:
            self._lost = True
            log.warning("Can't read the battery: %s", why)
            self._tell("I can't read my battery any more, so I can't warn you when it runs low.", "high")

    def _judge(self, r: Reading, now: float) -> None:
        lim = self.limits
        low = r.percent <= lim["warn_percent"] or r.weakest < lim["warn_cell_v"]
        if not low and r.percent >= lim["warn_percent"] + 5 and r.weakest >= lim["warn_cell_v"] + 0.05:
            self._told_low = False                  # well charged again: warn afresh next time
        self._low_since = (self._low_since if self._low_since is not None else now) if low and not r.charging else None
        empty = r.weakest < lim["empty_cell_v"] and not r.charging
        self._empty_since = (self._empty_since if self._empty_since is not None else now) if empty else None
        if r.charging:
            self._told_empty = self._asked_off = False
        if self._empty_since is not None and now - self._empty_since >= lim["empty_for_s"]:
            self._empty(r)
        elif self._empty_since is not None and now - self._empty_since >= LOW_S and not self._told_empty:
            self._told_low = self._told_empty = True
            left = max(5, round((lim["empty_for_s"] - (now - self._empty_since)) / 5) * 5)
            log.warning("The battery is empty (%s)", self._numbers(r))
            self._tell("My battery is empty. Please plug me in" + (f", or I'll switch off in about {left} seconds." if self.cfg.shutdown else " now."), "urgent")
        elif self._low_since is not None and now - self._low_since >= LOW_S and not self._told_low:
            self._told_low = True
            log.warning("The battery is low (%s)", self._numbers(r))
            self._tell(f"My battery is low ({r.percent}%). Please plug me in.", "high")

    def _empty(self, r: Reading) -> None:
        if self._asked_off or not self.cfg.shutdown:
            return
        self._asked_off = True                        # once: either it works, or trying again every two seconds won't help
        log.warning("The battery is empty and nothing is charging it: switching the Pi off (%s)", self._numbers(r))
        if why := self._power_off(f"The battery is empty ({r.weakest:.2f} V in the weakest cell), so I'm switching off. Plug in the charger to start me again."):
            log.error("Can't switch the Pi off: %s", why)
            self._tell(f"My battery is empty, and I can't switch the Pi off myself: {why}. Please plug me in now.", "urgent")

    # ---- the board's own power ------------------------------------------------------------------------------
    @property
    def plugged(self) -> bool:
        return self._last is not None and self._last[1].plugged

    def cut_power(self) -> bool:
        """Just before the Pi powers off: ask the board to cut the power half a minute later. Otherwise it would go on feeding a switched-off
        Pi, and the Pi wouldn't start again when the charger is plugged in. With the charger already in, the board would start him again a minute
        after somebody typed /shutdown, so then the power stays on (unless it is off because the battery is empty)."""
        self.stop()
        if self.plugged and not self._asked_off:
            return False
        if self._thread is not None:
            self._thread.join(3)                    # (two at once on the same board could mix up its answers)
        if self.board is None:
            return False
        try:
            self.board.cut_power()
            return True
        except Exception as e:
            log.warning("Couldn't ask the battery board to cut the power: %s", e)
            return False

    # ---- telling people ----------------------------------------------------------------------------------------
    def now(self) -> Reading | None:
        """The latest reading, or None when there is none to trust."""
        last = self._last
        return last[1] if last is not None and self._clock() - last[0] <= FRESH_S else None

    def low(self, r: Reading) -> bool:
        return not r.charging and (r.percent <= self.limits["warn_percent"] or r.weakest < self.limits["warn_cell_v"])

    @staticmethod
    def _numbers(r: Reading) -> str:
        return f"{r.percent}%, {r.volts:.1f} V, cells {min(r.cells):.2f} to {max(r.cells):.2f} V, {abs(r.amps):.1f} A {'in' if r.charging else 'out'}"

    def describe(self) -> str:
        if self.board is None:
            return "no battery board in a simulation"
        r = self.now()
        if r is None:
            return f"can't read the battery board ({self._problem or 'no answer yet'})"
        doing = "full" if r.full else "charging" if r.charging else "plugged in, but not charging" if r.plugged else "running on the battery"
        left = f", about {how_long(r.minutes)} {'until full' if r.charging else 'left'}" if r.minutes and not r.full else ""
        return f"{doing}{left} ({self._numbers(r)})"

    def check(self) -> tuple[str, str]:
        """A line for /check."""
        if self.board is None:
            return "off", self.describe()
        r = self.now()
        if r is None:
            return "fail", self.describe() + ": is I2C on, and the board under the Pi? (manual 38)"
        if max(r.cells) - r.weakest > UNEVEN_V:
            return "warn", f"one cell is weaker than the others: {', '.join(f'{v:.2f}' for v in r.cells)} V (manual 38)"
        return ("warn" if self.low(r) else "ok"), self.describe()

    def status(self) -> dict:
        """For the dashboard and the app. percent = None: he can't tell."""
        r = self.now()
        if r is None:
            return {"percent": None, "charging": False, "plugged": False, "full": False, "minutes": None, "low": False}
        return {"percent": r.percent, "charging": r.charging, "plugged": r.plugged, "full": r.full, "minutes": r.minutes, "low": self.low(r)}

    def line(self) -> str:
        """For Claude's status report. "" when there is nothing sure to say."""
        r = self.now()
        if r is None:
            return ""
        if r.plugged:
            return f"Battery: {r.percent}%, and a charging cable is plugged into you: don't drive, or you would pull it out."
        return f"Battery: {r.percent}%." + (" That is low: ask someone to plug you in, and don't go far." if self.low(r) else "")
