"""Following a recorded drive by comparing pictures (driver/retrace.py, manual 37), in a made-up room with a pretend Bob: no camera and no wheels.
How well it works in a real house is for the real Bob to show."""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(BASE), str(BASE / "tests")]
from driver import route as routes  # noqa: E402

try:
    import cv2
    import numpy as np
    from driver import retrace
    from driver.retrace import Eye, Floor, Retracer, Route, Wheels
    from pretend_room import FOV, LEAST, Robot, Room, drive_by_hand, off_the_way
    HAVE_CV2 = True
except ImportError:
    HAVE_CV2 = False
NAME = "2026-12-20_101500"


@unittest.skipUnless(HAVE_CV2, "needs OpenCV")
class InTheRoom(unittest.TestCase):
    """One recorded drive along a bend, for all of these."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.room = Room()
        cls.went = drive_by_hand(cls.room, tmp.name, NAME)
        cls.folder = Path(tmp.name) / NAME
        cls.rows = routes.forward(routes.read_frames(cls.folder))
        cls.eye = Eye(FOV)
        cls.route = Route.read(cls.eye, cls.folder, cls.rows, LEAST)

    def setUp(self):
        self.room.thing = None

    def guide(self, **kw):
        return Retracer(self.eye, self.route, Wheels(LEAST, 0.8), **kw)

    def drive(self, bob, guide, seconds=40.0, each=lambda: None):
        """He steers as `guide` says until it stops him. Returns how far off the way he ever was."""
        far, until = 0.0, bob.t + seconds
        while bob.t < until:
            guide.see(bob.picture(), bob.t, *(bob.wheels if bob.moving else (0.0, 0.0)))
            left, right = guide.steer(0.6)
            if left or right:
                bob.drive(left, right, 0.4)
            elif guide.found:
                break
            for _ in range(4):
                bob.pass_time(0.05)
            far = max(far, off_the_way(self.went, bob.x, bob.z))
            each()
        return far

    # ---- where he is, and which way he faces
    def test_the_turn_between_two_pictures(self):
        there = self.eye.see(self.room.picture(0, 40, 0))
        for turned in (-25, -12, -3, 0, 4, 15, 25):
            for light in (0.6, 1.0, 1.4):
                (off,), (alike,) = self.eye.compare(self.eye.see(self.room.picture(0, 40, turned, light)), [there])
                self.assertAlmostEqual(off, turned, delta=1.0, msg=(turned, light))
                self.assertGreater(alike, 0.6)

    def test_he_finds_his_place_anywhere_on_the_way_and_nowhere_else(self):
        for i in (0, 15, 40, 60):
            guide, bob = self.guide(), Robot(self.room, *self.went[i], heading=10, light=0.7)
            for n in range(3):
                self.assertFalse(guide.found)                                 # (one look is not enough to be sure)
                self.assertEqual(guide.steer(0.6), (0.0, 0.0))
                guide.see(bob.picture(), n * 0.2)
            self.assertTrue(guide.found)
            self.assertAlmostEqual(guide.route.seconds[round(guide.at)], self.rows[i]["t"], delta=1.0)
        guide, elsewhere = self.guide(), Robot(Room(seed=2))
        for n in range(20):
            guide.see(elsewhere.picture(), n * 0.2)
        self.assertEqual((guide.found, guide.trouble, guide.steer(0.6)), (False, "lost", (0.0, 0.0)))

    def test_on_a_round_trip_he_begins_at_the_beginning(self):
        views, n = list(self.route.views), len(self.route)
        bob = Robot(self.room, x=-3, heading=2)                               # (he came back to a slightly different place, and that is where he is)
        views += views[:0:-1] + [self.eye.see(bob.picture())] * 2
        guide = Retracer(self.eye, Route(views, [0.0] * len(views), np.arange(len(views)) / 2, [0.7] * len(views)), Wheels(LEAST, 0.8))
        _, alike = self.eye.compare(views[-1], views)
        self.assertGreater(int(np.argmax(alike)), n)
        for i in range(3):
            guide.see(bob.picture(), i * 0.2)
        self.assertLess(guide.at, 3)
        self.assertEqual(guide.trouble, "")

    def test_he_knows_when_he_is_beside_the_way_and_steers_back_to_it(self):
        for aside in (-10, 10):                                               # cm to the right of it
            guide, bob = self.guide(), Robot(self.room, x=aside, z=20)
            for n in range(25):
                guide.see(bob.picture(), n * 0.2)
            self.assertLess(guide.beside * aside, -10, "to the left of it is more than 0")
            back, guide.beside = guide.difference(0.6), 0.0
            self.assertGreater((back - guide.difference(0.6)) * aside, 0)     # (more on the right wheel turns him left)
            bob, guide = Robot(self.room, x=aside), self.guide()
            self.drive(bob, guide, seconds=11)
            self.assertLess(off_the_way(self.went, bob.x, bob.z), 5)          # (7 without steering back)

    # ---- driving
    def test_he_drives_the_way_to_its_end(self):
        for start in (dict(), dict(x=7, heading=-8), dict(x=-7, heading=8), dict(grip=18, pull=-4), dict(grip=100, pull=5), dict(light=0.6),
                      dict(light=1.5, x=4)):
            bob, guide = Robot(self.room, **start), self.guide()
            far = self.drive(bob, guide)
            self.assertEqual(guide.trouble, "end", start)
            self.assertLess(far, abs(start.get("x", 0)) + (4 if "grip" in start else 3), start)       # (a floor much unlike the recorded one)
            self.assertLess(off_the_way(self.went[-8:], bob.x, bob.z), 8, start)

    def test_at_another_speed_than_the_person_drove(self):
        for cap in (0.4, 1.0):
            bob, guide = Robot(self.room, cap=cap), Retracer(self.eye, self.route, Wheels(LEAST, cap))
            self.assertLess(self.drive(bob, guide), 4, cap)
            self.assertEqual(guide.trouble, "end", cap)

    def test_he_learns_what_the_floor_does(self):
        floor = Floor()
        bob = Robot(self.room, grip=20, pull=5)
        self.drive(bob, self.guide(floor=floor))
        self.assertAlmostEqual(floor.pull, 5, delta=2.5)
        self.assertLess(floor.grip, 32)

    def test_the_recorded_drive_shows_how_hard_the_wheels_turn_him(self):
        """The real Bob, 2026-12-31: he thought 40 and it was 104, so he turned far too hard and lost his way after a second."""
        for grip, pull in ((104, -4), (45, 3), (25, 0)):
            with tempfile.TemporaryDirectory() as tmp:
                went = drive_by_hand(self.room, tmp, NAME, grip=grip, pull=pull, noise=3)
                folder = Path(tmp) / NAME
                route = Route.read(self.eye, folder, routes.forward(routes.read_frames(folder)), LEAST)
            self.assertAlmostEqual(route.floor[0], grip, delta=grip * 0.25)
            self.assertAlmostEqual(route.floor[1], pull, delta=2.5)
            # and with a picture that is 0.4 s old he still goes gently along the way
            guide, bob = Retracer(self.eye, route, Wheels(LEAST, 0.8)), Robot(self.room, x=4, heading=8, grip=grip, pull=pull)
            seen, far, turn = [bob.picture()] * 3, 0.0, 0.0
            while bob.t < 40 and not guide.arrived:
                guide.see(seen.pop(0), bob.t, *(bob.wheels if bob.moving else (0.0, 0.0)))
                left, right = guide.steer(guide.pace(0.6))
                if left or right:
                    bob.drive(left, right, 0.4)
                for _ in range(4):
                    bob.pass_time(0.05)
                    turn = max(turn, abs(bob._turning))
                seen.append(bob.picture())
                far = max(far, off_the_way(went, bob.x, bob.z))
            self.assertEqual(guide.trouble, "end", grip)
            self.assertLess(far, 9, grip)
            self.assertLess(turn, 45, grip)

    def test_never_faster_than_the_person_drove(self):
        guide = self.guide()
        self.assertAlmostEqual(guide.wheels.power(guide.pace(1.0)), self.route.usual, delta=0.01)
        self.assertEqual(guide.pace(0.3), 0.3)
        self.assertGreaterEqual(guide.pace(0.0), 0.2)

    # ---- more than one drive along the same way
    def lanes(self, thing=None, asides=(-7, 7)):
        """A route of its own, and what he learns from drives beside it. `thing` stood in the room during those."""
        with tempfile.TemporaryDirectory() as tmp:
            went = drive_by_hand(self.room, tmp, NAME, grip=100)
            folder = Path(tmp) / NAME
            route = Route.read(self.eye, folder, routes.forward(routes.read_frames(folder)), LEAST)
            self.room.thing = thing
            for i, x in enumerate(asides):
                drive_by_hand(self.room, tmp, f"other{i}", grip=100, x=x)
                route.more += route.learn_from(self.eye, self.pictures(Path(tmp) / f"other{i}"), Wheels(LEAST, 0.8))
            self.room.thing = None
        return went, route

    @staticmethod
    def pictures(folder):
        rows = routes.forward(routes.read_frames(folder))
        return [((folder / b["file"]).read_bytes(), b["t"] - a["t"], b["left"], b["right"]) for a, b in zip(rows[:1] + rows, rows)]

    def go(self, route, went, **start):
        """(why he stopped, how far from the way he is then, the robot)"""
        guide, bob = Retracer(self.eye, route, Wheels(LEAST, 0.8)), Robot(self.room, grip=100, **start)
        for _ in range(200):
            guide.see(bob.picture(), bob.t, *(bob.wheels if bob.moving else (0.0, 0.0)))
            left, right = guide.steer(guide.pace(0.6))
            if left or right:
                bob.drive(left, right, 0.4)
            elif guide.found or bob.t > 4:
                break
            for _ in range(4):
                bob.pass_time(0.05)
        return guide.trouble, off_the_way(went, bob.x, bob.z), bob

    def test_from_several_drives_he_knows_the_way_from_further_beside_it(self):
        went, route = self.lanes()
        self.assertGreater(len(route.more), len(route) // 2)
        self.assertLess(min(s.beside for s in route.more), -1)
        self.assertGreater(max(s.beside for s in route.more), 1)
        more, ends = route.more, {}
        for drives in (1, 3):
            route.more = more if drives == 3 else []
            ends[drives] = [self.go(route, went, x=x) for x in (-16, -12, 0, 12, 16)]
        good = {n: sum(why == "end" for why, _, _ in e) for n, e in ends.items()}
        self.assertGreater(good[3], good[1])
        self.assertLess(ends[3][2][1], 3)                                     # and he still follows the chosen drive, not the others

    def test_a_drive_is_not_taken_for_the_line_when_he_cant_tell_how_far_beside_it_was(self):
        """Or he would drive beside the line, sure that he is on it, and brush what stands next to it."""
        _, route = self.lanes(asides=(-14, 14))
        self.assertLess(len(route.more), len(route) / 2)

    def test_what_stood_there_in_another_drive_is_still_in_the_way(self):
        went = drive = None
        with tempfile.TemporaryDirectory() as tmp:
            went = drive_by_hand(self.room, tmp, NAME, grip=100)
        drive = (went[35][0], went[35][1] + 12, 18, 25, 220.0)
        went, route = self.lanes(thing=drive, asides=(-10, 10, 0))
        self.room.thing = drive
        for x in (-6, 0, 6):
            why, _, bob = self.go(route, went, x=x)
            self.assertIn(why, ("blocked", "lost"), x)
            self.assertLess(bob.z, drive[1] - 3, x)

    def test_a_drive_that_went_another_way_teaches_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            drive_by_hand(Room(seed=4), tmp, "elsewhere")
            drive_by_hand(self.room, tmp, "turned", wanted=lambda t: -40 * min(1.0, t / 3))
            drive_by_hand(self.room, tmp, "short", seconds=3)
            for name in ("elsewhere", "turned", "short"):
                self.assertEqual(self.route.learn_from(self.eye, self.pictures(Path(tmp) / name), Wheels(LEAST, 0.8)), [], name)
        self.assertEqual(self.route.more, [])

    # ---- stopping by himself
    def test_he_stops_before_something_new(self):
        for wide, tall, shade in ((14, 20, 220), (14, 40, 30), (30, 60, 40), (40, 120, 120), (90, 200, 200)):     # (cm; the last one is a closed door)
            self.room.thing = (-4, 110, wide, tall, shade)
            bob, guide = Robot(self.room), self.guide()
            self.drive(bob, guide)
            self.assertIn(guide.trouble, ("blocked", "lost"), (wide, tall))
            self.assertLess(bob.z, 85, (wide, tall))
            self.room.thing = None                                            # and goes on when it has been taken away
            for _ in range(8):
                bob.pass_time(0.2)
                guide.see(bob.picture(), bob.t)
            self.assertEqual(guide.trouble, "", (wide, tall))

    def test_what_has_been_covered_up_counts_as_new(self):
        """A wide plain thing close by shows nothing at all, but what was there is gone."""
        x, z = self.went[40]
        facing = float(np.interp(8, self.route.seconds, self.route.heading))
        here = self.eye.see(self.room.picture(x, z, facing))
        off, alike = self.eye.compare(here, self.route.views)
        k = int(np.argmax(alike))
        near = slice(max(0, k - 1), k + 4)
        plain = here.flat.copy()
        plain[20:, self.eye.columns // 2 - 30:self.eye.columns // 2 + 30] = 0.0
        news = lambda flat: self.eye.news(retrace.View(flat, here.waves, here.sums), self.route.views[near], off[near])
        self.assertLess(news(here.flat), Retracer.NEW / 2)
        self.assertGreater(news(plain), Retracer.NEW * 2)

    def test_he_stops_when_he_is_not_getting_anywhere(self):
        bob, guide = Robot(self.room, z=20), self.guide()
        for n in range(20):
            guide.see(bob.picture(), n * 0.2, 0.6, 0.6)                       # the wheels are on, but the picture stays the same
            if guide.stuck:
                break
        self.assertEqual(guide.trouble, "stuck")
        self.assertLessEqual(n * 0.2, 2.0)
        for n in range(n + 1, n + 12):
            guide.see(bob.picture(), n * 0.2)                                 # and standing still on purpose is fine
        self.assertEqual(guide.trouble, "")

    def test_carried_somewhere_else_he_is_lost_until_he_finds_himself(self):
        bob, guide = Robot(self.room), self.guide()
        for n in range(5):
            guide.see(bob.picture(), n * 0.2)
        self.assertLess(guide.at, 3)
        bob.x, bob.z = self.went[60]
        said = []
        for n in range(5, 20):
            guide.see(bob.picture(), n * 0.2)
            said.append(guide.trouble)
        self.assertIn("lost", said)
        self.assertEqual(guide.trouble, "")
        self.assertAlmostEqual(guide.route.seconds[round(guide.at)], self.rows[60]["t"], delta=1.5)

    def test_carried_off_the_way_he_stays_lost(self):
        for seed in range(2, 8):
            for room, heading in ((Room(seed=seed), 0), (self.room, 60 + 20 * seed)):       # another room, or facing away from the way
                bob, guide = Robot(self.room), self.guide()
                for n in range(5):
                    guide.see(bob.picture(), n * 0.2)
                self.assertEqual(guide.trouble, "")
                bob = Robot(room, *self.went[3 * seed], heading=heading)
                for n in range(5, 25):
                    guide.see(bob.picture(), n * 0.2)
                    if n > 10:
                        self.assertEqual((guide.trouble, guide.steer(0.6)), ("lost", (0.0, 0.0)), (seed, heading))

    def test_a_detailed_picture_is_known_from_a_little_further_on(self):
        """Bob's real pictures are larger and full of fine detail. On 2026-12-31 he only knew a place from the very same spot."""
        eye = Eye(FOV)

        def scene(seed, size=1.0, aside=0.0):
            rng = np.random.default_rng(seed)
            look = sum(cv2.resize(rng.normal(0, 1, (360 // s + 2, 640 // s + 2)).astype(np.float32), (640, 360), interpolation=cv2.INTER_CUBIC) * 22
                       for s in (3, 5, 40))
            move = cv2.getRotationMatrix2D((320, 180), 0, size)
            move[0, 2] += aside
            look = cv2.warpAffine(np.clip(128 + look, 0, 255).astype(np.uint8), move, (640, 360), borderMode=cv2.BORDER_REFLECT)
            return cv2.imencode(".jpg", look, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
        for seed in range(4):
            there = eye.see(scene(seed))
            for size in (0.9, 0.95, 1.0, 1.05, 1.12):
                _, alike, _ = eye.find(eye.see(scene(seed, size, 20), sizes=True), [there])
                self.assertGreater(alike[0], Retracer.FOUND, (seed, size))
            _, alike, _ = eye.find(eye.see(scene(seed + 50), sizes=True), [there])
            self.assertLess(alike[0], Retracer.SURE - 0.05)

    def test_a_long_route_is_searched_just_as_well(self):
        others = [self.eye.see(Room(seed=9).picture(0, z, 0)) for z in range(0, 200, 2)]
        view = self.eye.see(self.room.picture(*self.went[20], 0), sizes=True)
        off, alike, fits = self.eye.find(view, others + self.route.views)
        short = self.eye.find(view, self.route.views)
        self.assertEqual(len(fits), len(others) + len(self.route))
        self.assertEqual(int(np.argmax(alike)), len(others) + int(np.argmax(short[1])))
        self.assertAlmostEqual(alike.max(), short[1].max(), places=5)

    def test_one_bad_picture_is_no_reason_to_stop(self):
        bob, guide = Robot(self.room), self.guide()
        for n in range(4):
            guide.see(bob.picture(), n * 0.2)
        self.assertFalse(guide.see(b"not a picture", 0.8))
        self.assertFalse(guide.see(b"", 1.0))
        dark = cv2.imencode(".jpg", np.zeros((108, 192), np.uint8))[1].tobytes()
        self.assertTrue(guide.see(dark, 1.2))
        self.assertEqual(guide.trouble, "")
        for n in range(7, 12):
            guide.see(dark, n * 0.2)                                          # but a covered lens is
        self.assertEqual(guide.trouble, "bare")

    # ---- the route
    def test_a_pause_in_the_recorded_drive_is_no_part_of_the_way(self):
        rows = [dict(r, t=r["t"] + (60 if i > 30 else 0)) for i, r in enumerate(self.rows)]
        route = Route.read(self.eye, self.folder, rows, LEAST)
        self.assertLess(route.seconds[-1], 16)
        self.assertAlmostEqual(len(route), len(self.route), delta=1)

    def test_a_long_drive_is_remembered_with_fewer_pictures(self):
        most, retrace.MOST_VIEWS = retrace.MOST_VIEWS, 10
        try:
            self.assertLessEqual(len(Route.read(self.eye, self.folder, self.rows, LEAST)), 12)
        finally:
            retrace.MOST_VIEWS = most

    def test_too_short_to_follow(self):
        with self.assertRaisesRegex(ValueError, "too short"):
            Retracer(self.eye, Route.read(self.eye, self.folder, self.rows[:3], LEAST), Wheels(LEAST, 0.8))


@unittest.skipUnless(HAVE_CV2, "needs OpenCV")
class TheWheels(unittest.TestCase):
    def test_the_difference_asked_for_and_never_backward_or_too_fast(self):
        rng = np.random.default_rng(1)
        for _ in range(2000):
            w = Wheels(float(rng.uniform(0, 0.7)), float(rng.uniform(0.2, 1)))
            pace, asked = float(rng.uniform(0.2, 1)), float(rng.uniform(-1.5, 1.5))
            left, right = w.steer(pace, asked)
            self.assertTrue(0 <= left <= 1 and 0 <= right <= 1, (left, right))
            got, most = w.power(right) - w.power(left), w.power(1.0)
            if abs(asked) <= most - w.least:                                  # everything that can be had with both wheels turning
                self.assertAlmostEqual(got, asked, delta=0.02)
            self.assertGreaterEqual(got * asked, -1e-9)                       # and never the wrong way

    def test_it_is_the_power_bobs_motors_really_get(self):
        from types import SimpleNamespace
        import hardware
        for speed in (0.1, 0.5, 1.0):
            got = []
            motor = hardware.DcMotor.__new__(hardware.DcMotor)
            motor._cfg, motor._trim_key, motor._invert, motor.back, motor._value, motor._dir = SimpleNamespace(dc_min_duty=0.45, dc_brake=False), "x", False, False, None, 0
            motor._pwm, motor._in1, motor._in2 = SimpleNamespace(set=got.append), SimpleNamespace(value=0), SimpleNamespace(value=0)
            motor.value = speed * 0.8                                         # (Drive takes the speed cap off first)
            self.assertAlmostEqual(got[-1], Wheels(0.45, 0.8).power(speed))


class TheRows(unittest.TestCase):
    def test_the_speed_cap_of_the_recorded_drive_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            rows = [{"t": 0, "left": 1, "right": 1, "file": "000001.jpg", **cap} for cap in ({"cap": 0.5}, {}, {"cap": None}, {"cap": "x"})]
            (Path(d) / "frames.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            self.assertEqual([r["cap"] for r in routes.read_frames(Path(d))], [0.5, 1.0, 1.0])


if __name__ == "__main__":
    unittest.main()
