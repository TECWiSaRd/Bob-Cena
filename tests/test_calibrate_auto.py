"""Calibration against a pretend Bob that misbehaves like a real one: slow to get going, uneven wheels, shaky measurements, a wheel that slips."""
import json
import os
import random
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import calibrate  # noqa: E402
from calibrate import Calibrator, fit_turns  # noqa: E402


class Bot:
    """Works out where he faces from what his wheels did. The camera is replaced by `measure`, which adds noise to the true turn."""

    def __init__(self, seed=1, lag=0.07, left_rate=90.0, right_rate=80.0, drift=4.0, slope=45.0, back_drift=-2.5, noise=0.25, needs=(0.30, 0.42)):
        self.rng = random.Random(seed)
        self.lag, self.rates, self.noise, self.needs = lag, {"left": left_rate, "right": right_rate}, noise, needs
        self.drift, self.slope, self.back_drift = drift, slope, back_drift
        self.cfg = SimpleNamespace(left_trim=0.0, right_trim=0.0, back_left_trim=0.0, back_right_trim=0.0, dc_min_duty=0.25)
        self.estop, self.stop_reason = threading.Event(), ""
        self.yaw, self.moves, self.slips, self.biggest = 0.0, [], {}, 0.0

    def move(self, left, right, seconds):
        self.moves.append((left, right, seconds))
        go = max(0.0, seconds - self.lag)
        if abs(left) <= 0.05 and abs(right) <= 0.05:                       # the power test: one side, at about the lowest power
            side, sign = ("left", -left) if left else ("right", right)
            turns = self.cfg.dc_min_duty >= self.needs[side == "right"]
            turned = (12.0 * go if turns else 0.0) * (1 if sign > 0 else -1)
        elif left * right < 0:
            way = "left" if right > 0 else "right"
            turned = self.rates[way] * abs(left) * go * (1 if way == "left" else -1)
        elif left > 0:
            turned = (self.drift + self.slope * self.cfg.right_trim) * seconds
        else:
            turned = (self.back_drift - self.slope * self.cfg.back_right_trim) * seconds
        self.yaw += turned * self.slips.get(len(self.moves), 1.0)
        return seconds

    def grab_bgr(self):
        return self.yaw

    def measure(self, a, b, fov):
        self.biggest = max(self.biggest, abs(b - a))
        return {"yaw_deg": b - a + self.rng.gauss(0, self.noise), "scale": 1.0, "tracks": 50}, ""


class Case(unittest.TestCase):
    def cal(self, bot):
        old, calibrate.explain_motion = calibrate.explain_motion, bot.measure
        self.addCleanup(setattr, calibrate, "explain_motion", old)
        self.said = []
        return Calibrator(bot, bot, None, 62.0, say=self.said.append, sleep=lambda s: None)


class Turns(Case):
    def test_both_directions_and_the_slow_start_are_found(self):
        for seed in range(8):
            for lag, left, right in ((0.07, 90, 80), (0.0, 110, 110), (0.12, 60, 75), (0.05, 40, 40)):
                bot = Bot(seed, lag=lag, left_rate=left, right_rate=right)
                out = self.cal(bot).turn()
                # What matters is how well a 90 degree turn comes out when planned with the answer.
                for way, rates in (("left", out["turn"]), ("right", out["turn_right"])):
                    for speed, rate in rates.items():
                        seconds = 90 / rate + out["lag"]
                        got = bot.rates[way] * float(speed) * (seconds - lag)
                        self.assertAlmostEqual(got, 90, delta=9, msg=(seed, lag, way, speed, out))
                self.assertLess(abs(bot.yaw), 25)                             # and he ends up about where he started

    def test_it_beats_the_old_way_when_he_is_slow_to_start(self):
        bot = Bot(lag=0.08, left_rate=100, noise=0.0)
        out = self.cal(bot).turn()
        short = 0.15
        old_rate = 100 * 0.7 * (short - 0.08) / short                        # what a short spin alone suggests
        old_turn, new_turn = (100 * 0.7 * (t - 0.08) for t in (90 / old_rate, 90 / out["turn"]["0.7"] + out["lag"]))
        self.assertGreater(abs(old_turn - 90), 40)
        self.assertLess(abs(new_turn - 90), 4)

    def test_a_spin_that_turned_too_far_is_tried_again_smaller(self):
        bot = Bot(noise=0.0)
        bot.slips = {5: 2.5}                                                 # the third pair: whatever made him fly round
        out = self.cal(bot).turn()
        self.assertTrue([x for x in self.said if "smaller" in x])
        self.assertAlmostEqual(out["turn"]["1"], 90, delta=4)

    def test_one_wheel_slip_does_not_spoil_it(self):
        for slip in (5, 7, 9):
            bot = Bot(noise=0.1)
            bot.slips = {slip: 0.4}
            out = self.cal(bot).turn()
            self.assertAlmostEqual(out["turn"]["0.4"], 36, delta=4, msg=slip)

    def test_a_reversed_wheel_and_a_blank_view_are_reported(self):
        bot = Bot(left_rate=-90)
        with self.assertRaisesRegex(RuntimeError, "didn't turn left"):
            self.cal(bot).turn()
        bot = Bot()
        cal = self.cal(bot)
        calibrate.explain_motion = lambda a, b, f: (None, "too plain")
        with self.assertRaisesRegex(RuntimeError, "too plain"):
            cal.turn()
        self.assertAlmostEqual(bot.yaw, 0.0, delta=1.0)                      # brought back before giving up

    def test_the_fit_on_perfect_numbers(self):
        rows = [(s, w, t, r * s * (t - 0.06)) for s in (0.4, 1.0) for w, r in (("left", 100), ("right", 80)) for t in (0.15, 0.3, 0.5)]
        self.assertEqual(fit_turns(rows), {"turn": {"0.4": 40.0, "1": 100.0}, "turn_right": {"0.4": 32.0, "1": 80.0}, "lag": 0.06})
        same = [(1.0, "left", 0.15, 12.0), (1.0, "left", 0.15, 12.0)]
        self.assertEqual(fit_turns(same)["lag"], 0.0)                        # one length of spin can't show a delay: don't invent one


class Straight(Case):
    def test_he_really_goes_straighter_afterwards(self):
        for seed in range(12):
            bot = Bot(seed, noise=0.5)
            out = self.cal(bot).straight(repeats=2, verify=True)
            self.assertLess(abs(bot.drift + bot.slope * out["right_trim"]), 1.5, seed)
            self.assertLess(abs(bot.back_drift - bot.slope * out["back_right_trim"]), 1.5, seed)
            self.assertLessEqual(abs(out["drift_after"]), abs(out["drift_before"]))
            self.assertEqual((bot.cfg.right_trim, bot.cfg.back_right_trim), (0.0, 0.0))      # left for the caller to apply

    def test_when_he_is_already_straight_nothing_changes(self):
        bot = Bot(drift=0.1, noise=0.0)
        bot.cfg.right_trim = 0.0
        out = self.cal(bot).straight(repeats=2, verify=True, reverse=False)
        self.assertTrue(out["kept"])
        self.assertEqual((out["right_trim"], len(bot.moves)), (0.0, 4))

    def test_a_trim_that_makes_it_worse_is_not_kept(self):
        bot = Bot(noise=0.0)
        orig = bot.move

        def odd(left, right, seconds):                                       # the nudge looks helpful, but any lower trim makes him swerve
            bot.drift, bot.slope = (4.0, 45.0) if bot.cfg.right_trim >= 0 else (12.0, 0.0)
            return orig(left, right, seconds)
        bot.move = odd
        out = self.cal(bot).straight(repeats=2, verify=True, reverse=False)
        self.assertTrue(out["kept"])
        self.assertEqual(out["right_trim"], 0.0)

    def test_two_measurements_that_disagree_get_a_third(self):
        bot = Bot(noise=0.0)
        bot.slips = {3: 6.0}                                                 # his second run out
        out = self.cal(bot).straight(repeats=2, verify=True, reverse=False)
        self.assertTrue([x for x in self.said if "didn't agree" in x])
        self.assertAlmostEqual(out["drift_before"], 4.0, delta=0.1)

    def test_a_curve_that_is_not_a_straight_line_gets_a_second_try(self):
        bot = Bot(noise=0.0, drift=8.0)
        orig = bot.move

        def curved(left, right, seconds):
            t = bot.cfg.right_trim
            bot.slope = 45 + (60 if t > 0 else 0)
            return orig(left, right, seconds)
        bot.move = curved
        out = self.cal(bot).straight(repeats=2, verify=True, reverse=False)
        self.assertLess(abs(out["drift_after"]), 4.0)
        self.assertGreater(abs(out["drift_before"]), 7.9)


class Power(Case):
    def test_the_weaker_side_decides(self):
        bot = Bot()
        out = self.cal(bot).power()
        self.assertEqual((out["left"], out["right"], out["min_duty"]), (0.3, 0.45, 0.5))
        self.assertEqual(bot.cfg.dc_min_duty, 0.25)                          # left for the caller to apply
        self.assertAlmostEqual(bot.yaw, 0.0)
        self.assertTrue(all(abs(v) <= 0.02 for m in bot.moves for v in m[:2]))

    def test_a_side_that_never_turns_is_a_wiring_problem(self):
        bot = Bot(needs=(0.3, 9.9))
        with self.assertRaisesRegex(RuntimeError, "right side didn't turn.*wheels test"):
            self.cal(bot).power()
        self.assertEqual(bot.cfg.dc_min_duty, 0.25)

    def test_shaky_pictures_are_not_taken_for_movement(self):
        for seed in range(10):
            out = self.cal(Bot(seed, noise=0.3)).power()
            self.assertEqual((out["left"], out["right"]), (0.3, 0.45), seed)

    def test_the_emergency_stop_ends_it(self):
        bot = Bot()
        cal = self.cal(bot)
        orig = bot.move
        bot.move = lambda *a: (orig(*a), bot.estop.set())[0]
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            cal.power()
        self.assertEqual(bot.cfg.dc_min_duty, 0.25)


class TheCommand(unittest.TestCase):
    def setUp(self):
        import bob
        self.bob = bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tuning = Path(tmp.name) / "tuning.json"
        self.addCleanup(setattr, bob, "TUNING", bob.TUNING)
        bob.TUNING = self.tuning
        import config
        cfg = config.Config()
        cfg.stream.enabled = False
        cfg.drive.type = "dc"
        self.c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(self.c.shutdown)
        self.c.audio.say = lambda text: ""
        self.c.camera.grab_bgr = lambda: object()
        self.calls, self.fail = [], set()
        test = self

        class Fake:
            def __init__(self, *a, **k):
                self.cancel = False

            def part(self, name, value):
                test.calls.append(name)
                if name in test.fail:
                    raise RuntimeError(f"couldn't do {name}")
                return value

            def power(self):
                return self.part("power", {"min_duty": 0.5, "left": 0.3, "right": 0.45})

            def straight(self, **kw):
                test.kw = kw
                return self.part("straight", {"left_trim": 0.0, "right_trim": -0.07, "drift_before": 3.9, "drift_probe": 7.0, "drift_after": 0.2,
                                              "back_left_trim": 0.0, "back_right_trim": 0.05, "back_drift_before": 2.0, "back_drift_after": 0.1})

            def turn(self):
                return self.part("turn", {"turn": {"0.7": 60.0}, "turn_right": {"0.7": 55.0}, "lag": 0.06})
        self.addCleanup(setattr, bob, "Calibrator", bob.Calibrator)
        bob.Calibrator = Fake

    def go(self, line):
        out = self.c.handle(line)
        end = time.time() + 3
        while self.c.calibrating is not None and time.time() < end:
            time.sleep(0.01)
        return out

    def test_auto_runs_everything_in_order_and_undo_puts_it_back(self):
        d = self.c.cfg.drive
        d.right_trim, d.dc_min_duty = 0.03, 0.25
        self.assertIn("4 minutes", self.c.handle("/calibrate auto"))
        self.assertEqual(self.calls, [])
        self.go("/calibrate auto go")
        self.assertEqual(self.calls, ["power", "straight", "turn"])
        self.assertEqual((self.kw["repeats"], self.kw["verify"]), (2, True))
        self.assertEqual((d.right_trim, d.back_right_trim, d.dc_min_duty), (-0.07, 0.05, 0.5))
        saved = json.loads(self.tuning.read_text())
        self.assertEqual((saved["dc_min_duty"], saved["calibration"]["lag"]), (0.5, 0.06))
        self.assertEqual(self.bob.load_tuning(d), self.c.calibration)                      # and it all comes back after a restart
        show = self.c.handle("/calibrate show")
        for text in ("to the right 0.7: 55", "0.06s to get going", "lowest motor power 0.50"):
            self.assertIn(text, show)
        self.assertIn("put back", self.c.handle("/calibrate undo"))
        self.assertEqual((d.right_trim, d.back_right_trim, d.dc_min_duty, self.c.controls.calibration), (0.03, 0.0, 0.25, {}))
        self.assertEqual(json.loads(self.tuning.read_text())["right_trim"], 0.03)
        self.assertIn("nothing to undo", self.c.handle("/calibrate undo"))

    def test_a_drift_that_cannot_be_measured_does_not_stop_the_turns(self):
        self.fail = {"straight"}
        self.go("/calibrate auto go")
        self.assertEqual(self.calls, ["power", "straight", "turn"])
        self.assertEqual(self.c.cfg.drive.right_trim, 0.0)

    def test_no_power_means_nothing_else_is_tried(self):
        self.fail = {"power"}
        self.go("/calibrate auto go")
        self.assertEqual(self.calls, ["power"])
        self.assertFalse(self.tuning.exists())

    def test_claude_is_told_both_directions_and_the_delay(self):
        self.go("/calibrate turn go")
        text = self.c.brain._status([], False)
        self.assertIn("seconds = angle / rate + 0.06", text)
        self.assertIn("spin_right 0.7 -> 55", text)
        self.c.controls.calibration = {"turn": {"0.7": 60.0}, "cap": self.c.drive.speed_cap}      # saved by an older version
        self.assertIn("turn angle = rate x seconds", self.c.brain._status([], False))

    def test_servos_skip_the_power_part(self):
        self.c.cfg.drive.type = "servo"
        self.assertIn("DC motors only", self.c.handle("/calibrate power go"))
        self.go("/calibrate auto go")
        self.assertEqual(self.calls, ["straight", "turn"])


if __name__ == "__main__":
    unittest.main()
