import os
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import hardware  # noqa: E402
import test_mecanum  # noqa: E402
import wheelcheck  # noqa: E402
from test_four_wheels import FakeDuty  # noqa: E402
from wheelcheck import WheelTest, describe_pins, pin_problems, wheel_list  # noqa: E402

# Four wheels, each on its own pins, both left wheels on board 1 (how the owner's Lyra chassis was first wired).
FOUR = dict(dc_wheels=4, dc_left_pwm=12, dc_left_in1=17, dc_left_in2=27, dc_right_pwm=13, dc_right_in1=22, dc_right_in2=23, dc_standby=5,
            dc_rear_left_pwm=18, dc_rear_left_in1=24, dc_rear_left_in2=25, dc_rear_right_pwm=19, dc_rear_right_in1=16, dc_rear_right_in2=26,
            dc_rear_standby=6, dc_left_wheels=["board1_a", "board1_b"], dc_right_wheels=["board2_a", "board2_b"], left_invert=False, right_invert=False)


def cfg(sensor=False, **drive):
    c = config.Config()
    c.drive = config.DriveConfig(**{"type": "dc", **drive})
    c.sensor.enabled = sensor
    return c


class ThePins(unittest.TestCase):
    def test_the_list_gives_the_place_on_the_header(self):
        text = describe_pins(cfg(sensor=True))
        for line in ("GPIO12  pin 32  motor board 1 PWMA", "GPIO5   pin 29  motor board 1 AIN1", "GPIO21  pin 40  motor board 1 STBY",
                     "GPIO24  pin 18  distance sensor ECHO", "no pin is used twice"):
            self.assertIn(line, text)

    def test_the_header_table_is_right(self):
        # every usable GPIO is there once, and no power or ground pin is
        self.assertEqual(sorted(wheelcheck.HEADER), list(range(28)))
        places = list(wheelcheck.HEADER.values())
        self.assertEqual(len(set(places)), 28)
        self.assertFalse(set(places) & {1, 2, 4, 6, 9, 14, 17, 20, 25, 30, 34, 39})

    def test_two_things_on_one_pin_are_found(self):
        self.assertEqual(pin_problems(cfg(**FOUR)), [])
        text = "; ".join(pin_problems(cfg(sensor=True, **FOUR)))                     # the distance sensor's usual pins are motor pins here
        self.assertIn("GPIO23 is set for 2 things: motor board 1 BIN2, distance sensor TRIG", text)
        self.assertIn("GPIO24", text)
        self.assertIn("GPIO12", "; ".join(pin_problems(cfg(estop_button_pin=12))))
        self.assertTrue(pin_problems(cfg(dc_left_pwm=40)))

    def test_boards_in_parallel_are_not_a_clash(self):
        c = cfg(dc_wheels=4)
        self.assertEqual(pin_problems(c), [])
        self.assertIn("join board 1's", describe_pins(c))

    def test_the_wheels_have_plain_names(self):
        self.assertEqual([n for _, n in wheel_list(cfg())], ["LEFT wheel", "RIGHT wheel"])
        self.assertEqual(len(wheel_list(cfg(dc_wheels=4))), 2)
        self.assertIn("front and rear together", wheel_list(cfg(dc_wheels=4))[0][1])
        own = {k: v for k, v in FOUR.items() if not k.endswith("_wheels") or k == "dc_wheels"}
        self.assertEqual([n for _, n in wheel_list(cfg(**own))], ["FRONT LEFT wheel", "FRONT RIGHT wheel", "REAR LEFT wheel", "REAR RIGHT wheel"])
        self.assertEqual(wheel_list(cfg(**FOUR))[3], ("board2_b", "RIGHT side, motor board 2 channel B"))
        self.assertEqual(len(wheel_list(cfg(type="servo"))), 2)


class OneWheelAtATime(test_mecanum.FakeGpioCase):
    def drive(self, ranger=None, **kw):
        d = hardware.Drive(config.DriveConfig(**{"type": "dc", **FOUR, **kw}), ranger=ranger)
        self.addCleanup(d.close)
        self.assertFalse(d.sim)
        return d

    def running(self):
        return {pwm for pwm in (12, 13, 18, 19) if FakeDuty.made[pwm].duty > 0}

    def test_only_the_named_motor_turns_and_stop_stops_it(self):
        d = self.drive()
        for name, pwm in (("board1_a", 12), ("board1_b", 13), ("board2_a", 18), ("board2_b", 19)):
            self.assertTrue(d.start_one(name, 0.5, 1.0))
            self.assertEqual(self.running(), {pwm}, name)                           # the one before has stopped by itself
        self.assertTrue(d.moving)
        d.stop()
        self.assertEqual(self.running(), set())

    def test_forward_and_backward_agree_with_an_ordinary_move_whatever_is_inverted(self):
        for extra in ({}, {"left_invert": True}, {"right_invert": True}, {"rear_left_invert": True}):
            d = self.drive(**extra)
            pins = self.pins.devices
            look = {"board1_a": (17, 27), "board1_b": (22, 23), "board2_a": (24, 25), "board2_b": (16, 26)}
            for sign in (1, -1):
                d.start(sign * 0.5, sign * 0.5, 1.0)
                whole = {n: (pins[a].value, pins[b].value) for n, (a, b) in look.items()}
                for n, (a, b) in look.items():
                    d.start_one(n, sign * 0.5, 1.0)
                    self.assertEqual((pins[a].value, pins[b].value), whole[n], (extra, n, sign))
            d.close()

    def test_the_usual_limits_apply(self):
        d = self.drive()
        d.speed_cap = 0.0
        d.start_one("board1_a", 1.0, 1.0)
        self.assertEqual(self.running(), set())
        d.speed_cap = 0.6
        self.assertFalse(d.start_one("board9_z", 0.5, 1.0))
        self.assertIn("no motor", d.stop_reason)
        d.emergency_stop()
        self.assertFalse(d.start_one("board1_a", 0.5, 1.0))
        self.assertEqual(self.running(), set())
        near = self.drive_near()
        self.assertFalse(near.start_one("board1_a", 0.5, 1.0))                       # the distance sensor refuses forward...
        self.assertTrue(near.start_one("board1_a", -0.5, 1.0))                      # ...but not backward

    def drive_near(self):
        self.doCleanups()
        self.setUp()
        return self.drive(ranger=SimpleNamespace(too_close=lambda: 5.0))

    def test_it_stops_by_itself_when_the_time_is_up(self):
        d = self.drive()
        d.start_one("board1_a", 0.5, 0.1)
        for _ in range(100):
            if not d.moving:
                break
            threading.Event().wait(0.02)
        self.assertEqual(self.running(), set())


class FakeDrive:
    def __init__(self):
        self.estop, self.calls, self.stop_reason, self.now = threading.Event(), [], "", None
        self.on_start = lambda: None

    def start_one(self, name, value, seconds):
        self.calls.append((name, value, seconds))
        self.now = name
        self.on_start()
        return True

    def stop(self):
        self.now = None


class TheTest(unittest.TestCase):
    def setUp(self):
        self.t, self.drive = 0.0, FakeDrive()

    def sleep(self, s):
        self.t += s

    def go(self, allowed=lambda: True, **kw):
        w = WheelTest(cfg(**(kw or FOUR)), self.drive, clock=lambda: self.t, sleep=self.sleep)
        self.err = w.start(allowed)
        self.assertTrue(w.wait(5))
        return w

    def test_each_wheel_goes_forward_then_back(self):
        w = self.go()
        self.assertEqual([(n, v > 0) for n, v, _ in self.drive.calls],
                         [(n, f) for n in ("board1_a", "board1_b", "board2_a", "board2_b") for f in (True, False)])
        self.assertIsNone(self.drive.now)
        self.assertIn("finished", w.result)

    def test_anything_that_should_end_it_does(self):
        def ended(how, text):
            self.setUp()
            w = WheelTest(cfg(**FOUR), self.drive, clock=lambda: self.t, sleep=self.sleep)
            state = {"ok": True}
            self.drive.on_start = lambda: len(self.drive.calls) == 3 and how(w, state)
            w.start(lambda: state["ok"])
            self.assertTrue(w.wait(5))
            self.assertEqual(len(self.drive.calls), 3)
            self.assertIsNone(self.drive.now)
            self.assertIn(text, w.result)
        ended(lambda w, s: w.stop("told to"), "told to")
        ended(lambda w, s: self.drive.estop.set(), "emergency stop")
        ended(lambda w, s: s.update(ok=False), "took over")

    def test_it_will_not_start_with_a_pin_clash(self):
        c = cfg(sensor=True, **FOUR)
        w = WheelTest(c, self.drive)
        self.assertIn("GPIO23", w.start())
        self.assertEqual(self.drive.calls, [])


class TheCommand(unittest.TestCase):
    def setUp(self):
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        c = config.Config()
        c.stream.enabled = False
        self.c = bob.Controller(c, sim=True, paused=True)
        self.addCleanup(self.c.shutdown)
        self.c.audio.say = lambda text: ""
        self.c.wheel_test._sleep = lambda s: threading.Event().wait(0.001)

    def test_it_explains_first_and_only_go_moves_anything(self):
        self.assertIn("GPIO12", self.c.handle("/wheels"))
        self.assertIn("PROP BOB UP", self.c.handle("/wheels test"))
        self.assertFalse(self.c.wheel_test.active)
        self.assertIn("usage", self.c.handle("/wheels test now"))
        self.c.drive.emergency_stop()
        self.assertIn("emergency stop", self.c.handle("/wheels test go"))

    def test_the_ai_is_paused_and_stop_ends_it(self):
        self.c.controls.auto = True
        self.assertIn("SIMULATED", self.c.handle("/wheels test go"))
        self.assertTrue(self.c.wheel_test.active)
        self.assertFalse(self.c.controls.auto)
        self.c.handle("/stop")
        self.assertTrue(self.c.wheel_test.wait(3))
        self.assertIn("emergency stop", self.c.wheel_test.result)

    def test_driving_by_hand_ends_it(self):
        self.c.handle("/wheels test go")
        self.c.manual(0.5, 0.5, 0.2)
        self.assertTrue(self.c.wheel_test.wait(3))
        self.assertIn("took over", self.c.wheel_test.result)

    def test_not_from_the_app_and_not_by_claude(self):
        import brain
        import stream
        self.assertNotIn("wheels", stream.DASH_COMMANDS)
        names = {t["name"] for t in brain.build_tools(3.0, colors=True, mecanum=True)}
        self.assertFalse({n for n in names if "test" in n or "record" in n}, names)


if __name__ == "__main__":
    unittest.main()
