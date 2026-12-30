"""Bob's battery (battery.py, manual 38), with a pretend battery board. Nothing here touches a real one, or can switch a computer off."""
import logging
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import bob  # noqa: E402
import config  # noqa: E402
import stream  # noqa: E402
import wheelcheck  # noqa: E402
from battery import BatteryMonitor, Board  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Chip:
    """A pretend UPS HAT (E), register by register, as its maker describes it."""

    def __init__(self, cells=(3.8, 3.8, 3.81, 3.8), amps=-0.8, percent=63, plugged=False, state=0, minutes=190, who=0x0A):
        self.cells, self.amps, self.percent, self.plugged, self.state, self.minutes, self.who = list(cells), amps, percent, plugged, state, minutes, who
        self.volts = None                   # None = the cells added up
        self.dead, self.opened, self.closed, self.written = False, 0, 0, []

    def open(self, number):
        self.opened += 1
        return self

    def close(self):
        self.closed += 1

    def read_i2c_block_data(self, address, register, count):
        if self.dead or address != 0x2D:
            raise OSError(121, "Remote I/O error")
        two = lambda v: int(v).to_bytes(2, "little", signed=v < 0)
        volts = sum(self.cells) if self.volts is None else self.volts
        memory = {0x00: bytes([self.who]), 0x02: bytes([self.state | (0x20 if self.plugged else 0)]),
                  0x20: two(round(volts * 1000)) + two(round(self.amps * 1000)) + two(self.percent) + two(3000) + two(self.minutes) + two(45),
                  0x30: b"".join(two(round(v * 1000)) for v in self.cells)}
        return list(memory[register][:count])

    def write_byte_data(self, address, register, value):
        if self.dead:
            raise OSError(121, "Remote I/O error")
        self.written.append((address, register, value))


class Case(unittest.TestCase):
    def make(self, chip=None, why="", **cfg):
        self.chip, self.clock, self.told, self.offs, self.why = chip or Chip(), Clock(), [], [], why
        self.m = BatteryMonitor(config.BatteryConfig(enabled=True, **cfg), lambda text, priority: self.told.append((text, priority)),
                                lambda text: self.offs.append(text) or self.why, board=Board(open_bus=self.chip.open), clock=self.clock)
        return self.m

    def run_for(self, seconds, step=2.0):
        end = self.clock.t + seconds
        while self.clock.t < end:
            self.clock.t += step
            self.m.tick()

    def setUp(self):
        logging.getLogger("bob").setLevel(logging.CRITICAL)
        self.addCleanup(logging.getLogger("bob").setLevel, logging.NOTSET)


class Reading(Case):
    def test_the_numbers_are_read_as_the_maker_describes_them(self):
        r = Board(open_bus=Chip(amps=-1.234).open).read()
        self.assertEqual((r.percent, r.amps, r.cells, r.minutes, r.plugged, r.charging, r.full), (63, -1.234, (3.8, 3.8, 3.81, 3.8), 190, False, False, False))
        self.assertAlmostEqual(r.volts, 15.21)
        r = Board(open_bus=Chip(amps=1.5, plugged=True, state=0x82).open).read()
        self.assertEqual((r.minutes, r.plugged, r.charging), (45, True, True))                    # now it is the time until full
        self.assertTrue(Board(open_bus=Chip(amps=0, plugged=True, state=5, percent=100).open).read().full)

    def test_a_guess_of_no_time_at_all_is_no_guess(self):
        self.assertIsNone(Board(open_bus=Chip(minutes=65535).open).read().minutes)
        self.assertIsNone(Board(open_bus=Chip(minutes=0).open).read().minutes)

    def test_numbers_that_cant_be_true_are_refused(self):
        for bad in (dict(cells=(3.8, 0.0, 3.8, 3.8)), dict(cells=(3.8, 9.0, 3.8, 3.8)), dict(percent=200), dict(amps=-30), dict(who=0xFF)):
            with self.subTest(bad), self.assertRaises(ValueError):
                Board(open_bus=Chip(**bad).open).read()
        chip = Chip()
        chip.volts = 9.0
        with self.assertRaises(ValueError):
            Board(open_bus=chip.open).read()

    def test_a_board_that_went_away_is_opened_afresh(self):
        self.make()
        self.m.tick()
        self.chip.dead = True
        self.m.tick()
        self.chip.dead = False
        self.m.tick()
        self.assertEqual((self.chip.opened, self.chip.closed), (2, 1))


class Warnings(Case):
    def test_a_healthy_battery_says_nothing(self):
        self.make()
        self.run_for(600)
        self.assertEqual((self.told, self.offs), ([], []))
        self.assertEqual(self.m.check()[0], "ok")
        self.assertIn("63%", self.m.describe())
        self.assertIn("3 h 10 min left", self.m.describe())

    def test_low_is_said_once_and_again_only_after_a_real_charge(self):
        self.make(Chip(percent=20))
        self.run_for(8)
        self.assertEqual(self.told, [])                                     # not for a moment
        self.run_for(300)
        self.assertEqual(len(self.told), 1)
        self.assertIn("20%", self.told[0][0])
        for percent, amps, plugged in ((21, 1.0, True), (19, -0.8, False)):  # the plug wobbled
            self.chip.percent, self.chip.amps, self.chip.plugged = percent, amps, plugged
            self.run_for(60)
        self.assertEqual(len(self.told), 1)
        for percent, amps in ((80, 1.0), (19, -0.8)):
            self.chip.percent, self.chip.amps = percent, amps
            self.run_for(60)
        self.assertEqual((len(self.told), self.offs), (2, []))

    def test_a_weak_cell_counts_as_low_whatever_the_percentage_says(self):
        self.make(Chip(cells=(3.5, 3.5, 3.35, 3.5), percent=70))
        self.run_for(20)
        self.assertEqual(len(self.told), 1)
        self.assertTrue(self.m.status()["low"])

    def test_a_dip_when_the_motors_start_is_not_low(self):
        self.make()
        for _ in range(30):
            self.chip.cells = [3.1] * 4
            self.run_for(4)
            self.chip.cells = [3.7] * 4
            self.run_for(4)
        self.assertEqual((self.told, self.offs), ([], []))

    def test_cells_that_are_not_alike_show_in_the_check(self):
        self.make(Chip(cells=(3.8, 3.8, 3.6, 3.8)))
        self.m.tick()
        self.assertEqual(self.m.check()[0], "warn")
        self.assertIn("weaker", self.m.check()[1])


class SwitchingOff(Case):
    EMPTY = (3.2, 3.2, 3.1, 3.2)

    def test_empty_for_a_minute_switches_off_once_after_a_warning(self):
        self.make(Chip(cells=self.EMPTY, percent=2))
        self.run_for(56)
        self.assertEqual(self.offs, [])
        self.assertEqual([p for _, p in self.told], ["urgent"])             # one warning, with how long there is left
        self.assertIn("50 seconds", self.told[0][0])
        self.run_for(300)
        self.assertEqual((len(self.offs), len(self.told)), (1, 1))

    def test_nothing_switches_off_while_it_is_charging(self):
        self.make(Chip(cells=self.EMPTY, percent=0, amps=1.0, plugged=True))
        self.run_for(600)
        self.assertEqual((self.told, self.offs), ([], []))

    def test_plugging_in_at_the_last_moment_is_in_time(self):
        self.make(Chip(cells=self.EMPTY, percent=1))
        self.run_for(58)
        self.chip.amps, self.chip.plugged = 1.0, True
        self.run_for(300)
        self.assertEqual(self.offs, [])

    def test_a_plug_that_gives_no_power_doesnt_count_as_charging(self):
        self.make(Chip(cells=self.EMPTY, percent=1, amps=-0.4, plugged=True))
        self.run_for(80)
        self.assertEqual(len(self.offs), 1)

    def test_the_percentage_alone_never_switches_him_off(self):
        self.make(Chip(percent=0))                                          # the gauge hasn't learnt the battery yet
        self.run_for(1200)
        self.assertEqual((len(self.told), self.offs), (1, []))

    def test_nonsense_and_silence_never_switch_him_off(self):
        for bad in (dict(cells=(0, 0, 0, 0), percent=0), dict(cells=(3.1, 3.1, 1.0, 3.1), percent=0), dict(who=0)):
            with self.subTest(bad):
                self.make(Chip(**bad))
                self.run_for(1200)
                self.assertEqual(self.offs, [])
                self.assertEqual(len(self.told), 1)                         # only that he can't read it, once
                self.assertIn("can't read", self.told[0][0])

    def test_a_gap_starts_the_minute_again(self):
        self.make(Chip(cells=self.EMPTY, percent=2))
        self.run_for(50)
        self.chip.dead = True
        self.run_for(30)
        self.chip.dead = False
        self.run_for(50)
        self.assertEqual(self.offs, [])                                     # we didn't see what happened in between
        self.run_for(20)
        self.assertEqual(len(self.offs), 1)

    def test_one_missed_reading_doesnt_start_it_again(self):
        self.make(Chip(cells=self.EMPTY, percent=2))
        for _ in range(8):
            self.chip.dead = False
            self.run_for(6)
            self.chip.dead = True
            self.run_for(2)
        self.chip.dead = False
        self.run_for(4)
        self.assertEqual(len(self.offs), 1)

    def test_if_the_pi_cant_be_switched_off_he_says_so_once(self):
        self.make(Chip(cells=self.EMPTY, percent=1), why="no permission")
        self.run_for(300)
        self.assertEqual((len(self.offs), len(self.told)), (1, 2))
        self.assertIn("no permission", self.told[1][0])

    def test_with_shutdown_off_he_only_warns(self):
        self.make(Chip(cells=self.EMPTY, percent=1), shutdown=False)
        self.run_for(300)
        self.assertEqual((len(self.told), self.offs), (1, []))
        self.assertNotIn("switch off", self.told[0][0])

    def test_a_slip_in_the_settings_cant_drain_the_cells_or_switch_a_full_one_off(self):
        self.make(empty_cell_v=1.0, empty_for_s=0.0)
        self.assertEqual((self.m.limits["empty_cell_v"], self.m.limits["empty_for_s"]), (3.0, 20.0))
        self.make(empty_cell_v=4.2, empty_for_s=float("nan"))
        self.assertEqual((self.m.limits["empty_cell_v"], self.m.limits["empty_for_s"]), (3.5, 20.0))


class WhatHeSays(Case):
    def test_an_old_reading_is_not_shown_as_the_battery(self):
        self.make()
        self.m.tick()
        self.assertEqual(self.m.status()["percent"], 63)
        self.clock.t += 16
        self.assertEqual((self.m.status()["percent"], self.m.line(), self.m.check()[0]), (None, "", "fail"))

    def test_what_claude_is_told(self):
        self.make()
        self.m.tick()
        self.assertEqual(self.m.line(), "Battery: 63%.")
        self.chip.percent = 10
        self.m.tick()
        self.assertIn("low", self.m.line())
        self.chip.plugged, self.chip.amps = True, 1.0
        self.m.tick()
        self.assertIn("don't drive", self.m.line())

    def test_the_board_is_asked_to_cut_the_power_with_the_makers_word(self):
        self.make()
        self.assertTrue(self.m.cut_power())
        self.assertEqual(self.chip.written, [(0x2D, 0x01, 0x55)])
        self.chip.dead = True
        self.assertFalse(self.m.cut_power())

    def test_plugged_in_and_switched_off_by_a_person_he_stays_off(self):
        self.make(Chip(plugged=True, amps=1.0))                             # (the board would start him again a minute after the cut)
        self.m.tick()
        self.assertFalse(self.m.cut_power())
        self.assertEqual(self.chip.written, [])

    def test_empty_with_a_plug_that_gives_too_little_the_power_is_cut(self):
        self.make(Chip(cells=SwitchingOff.EMPTY, percent=1, amps=-0.4, plugged=True))
        self.run_for(80)
        self.assertTrue(self.m.cut_power())

    def test_something_else_at_that_address_is_never_written_to(self):
        self.make(Chip(who=0x42))
        self.assertFalse(self.m.cut_power())
        self.assertFalse(self.m.cut_power())                                # nor the second time
        self.assertEqual(self.chip.written, [])

    def test_a_slip_doesnt_end_the_watching(self):
        self.make()
        seen = []
        with mock.patch.object(self.m, "tick", side_effect=lambda: seen.append(1) or 1 / 0):
            self.m.start(poll=0.01)
            end = time.monotonic() + 3
            while len(seen) < 3 and time.monotonic() < end:
                time.sleep(0.01)
            self.m.stop()
            self.m._thread.join(2)
        self.assertGreaterEqual(len(seen), 3)


class InBob(Case):
    def controller(self, **power):
        cfg = config.Config()
        cfg.battery.enabled = True
        for key, value in power.items():
            setattr(cfg.power, key, value)
        c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(c.shutdown)
        self.said, self.sent = [], []
        c.audio.say = lambda text: self.said.append(text)
        c.alerts.notify = lambda kind, text, priority="default", force=False: self.sent.append((kind, priority, force))
        self.make(Chip())
        self.m._tell, self.m._power_off = c._battery_says, c._battery_empty
        c.battery = c.brain.battery = self.m
        return c

    def until(self, test):
        end = time.monotonic() + 3
        while not test() and time.monotonic() < end:
            time.sleep(0.01)
        return test()

    def test_off_unless_the_owner_switches_it_on(self):
        self.assertFalse(config.load(ROOT / "config.toml").battery.enabled if not (ROOT / "config.local.toml").exists() else config.Config().battery.enabled)
        c = bob.Controller(config.Config(), sim=True, paused=True)
        self.addCleanup(c.shutdown)
        self.assertIsNone(c.battery)
        self.assertIn("no battery board", c.handle("/battery"))

    def test_the_shipped_settings_are_the_built_in_ones(self):
        import tomllib
        shipped = tomllib.loads((ROOT / "config.toml").read_text())
        self.assertEqual(shipped["battery"], vars(config.BatteryConfig()))
        self.assertIn("battery", shipped["alerts"]["notify"])

    def test_an_empty_battery_stops_him_and_powers_off(self):
        c = self.controller()
        self.chip.cells, self.chip.percent = list(SwitchingOff.EMPTY), 1
        stops, stop = [], c.drive.stop
        c.drive.stop = lambda *a, **k: stops.append(c.quit.is_set()) or stop(*a, **k)
        self.run_for(80)
        self.assertTrue(self.until(c.quit.is_set))
        self.assertTrue(c.power.requested)
        self.assertFalse(stops[0])                                          # the wheels first, before anything else
        self.assertFalse(c.controls.auto)
        self.assertIn(("battery", "urgent", True), self.sent)
        self.assertTrue(any("Goodbye" in s for s in self.said))

    def test_a_speaker_that_hangs_doesnt_keep_him_on(self):
        c = self.controller()
        c.audio.say = lambda text: time.sleep(5)
        with mock.patch.object(bob.threading, "Timer", side_effect=lambda s, f: real(0.05, f)) as _:
            self.assertEqual(c._battery_empty("empty"), "")
        self.assertTrue(self.until(c.quit.is_set))

    def test_after_shutdown_he_says_how_to_start_him_again(self):
        for plugged, words in ((False, "Plug in the charger"), (True, "switch OFF and ON")):
            c = self.controller()
            self.chip.plugged = plugged
            self.m.tick()
            c.handle("/shutdown")
            self.assertIn(words, c.handle("/shutdown confirm"))

    def test_without_permission_he_stays_on(self):
        c = self.controller()
        c.power.capable = lambda: (False, "not allowed")
        self.assertEqual(c._battery_empty("empty"), "not allowed")
        self.assertFalse(c.quit.is_set() or c.power.requested)

    def test_he_is_quiet_in_sleep_mode_and_still_tells_the_phone(self):
        c = self.controller()
        c.sleep.asleep = lambda: True
        c._battery_says("My battery is low", "high")
        time.sleep(0.1)
        self.assertEqual((self.said, self.sent), ([], [("battery", "high", False)]))

    def test_an_urgent_message_is_never_held_back(self):
        c = self.controller()
        c._battery_says("My battery is empty", "urgent")                    # (there is a limit on how often each kind of alert is sent)
        self.assertEqual(self.sent, [("battery", "urgent", True)])

    def test_it_is_shown_and_claude_only_reads_it(self):
        c = self.controller()
        self.m.tick()
        self.assertIn("63%", c.handle("/battery"))
        self.assertIn("battery 63%", c.status_line())
        self.assertIn("Battery: 63%.", c.brain._status([], False))
        srv = stream.StreamServer(config.StreamConfig(), types.SimpleNamespace(capture_jpeg=lambda: b""))
        srv.attach(c, None)
        self.assertEqual(srv.status()["battery"]["percent"], 63)
        self.assertNotIn("battery", str([t["name"] for t in c.brain.tools]).lower())

    def test_the_laser_sensor_may_share_its_two_wires(self):
        cfg = config.Config()
        cfg.battery.enabled = cfg.sensor.enabled = cfg.sensor.tof = True
        self.assertEqual([p for p in wheelcheck.pin_problems(cfg) if "GPIO2 " in p or "GPIO3 " in p], [])
        self.assertIn("battery board SDA", wheelcheck.describe_pins(cfg))
        cfg.drive.estop_button_pin = 3
        self.assertTrue(any("GPIO3 " in p for p in wheelcheck.pin_problems(cfg)))


real = bob.threading.Timer


class TheLastStep(unittest.TestCase):
    """main(): the board is asked to cut the power before the Pi is told to switch off, and never when it isn't going to."""

    def order(self, capable=True, requested=True):
        did = []
        cfg = config.Config()
        cfg.battery.enabled = True

        class Ctrl:
            def __init__(self, *a, **k):
                self.quit, self.stream, self.restart_requested = types.SimpleNamespace(set=lambda: None), None, False
                self.alerts = types.SimpleNamespace(start=lambda: None, stop=lambda s: None, notify=lambda *a, **k: None)
                self.power = types.SimpleNamespace(requested=requested, capable=lambda: (capable, ""), execute=lambda: did.append("off") or (True, "off"))
                self.battery = types.SimpleNamespace(cut_power=lambda: did.append("cut"))

            def start(self): pass
            def shutdown(self): did.append("stopped")
        with mock.patch.multiple(bob, Controller=Ctrl, run_headless=lambda c: None, mark_running=lambda p: False, clear_running=lambda p: None), \
                mock.patch.object(bob.config if hasattr(bob, "config") else config, "load", lambda p: cfg), \
                mock.patch("remote.RemoteConsole", lambda *a: types.SimpleNamespace(start=lambda: None, stop=lambda: None)), \
                mock.patch.object(bob.signal, "signal"), mock.patch.object(sys, "argv", ["bob.py", "--headless"]), mock.patch.object(sys, "stderr"):
            bob.main()
        return did

    def test_the_order(self):
        self.assertEqual(self.order(), ["stopped", "cut", "off"])
        self.assertEqual(self.order(capable=False), ["stopped", "off"])     # it will fail: then the power must stay on
        self.assertEqual(self.order(requested=False), ["stopped"])


if __name__ == "__main__":
    unittest.main()
