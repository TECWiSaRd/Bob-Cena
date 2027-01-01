"""Printed tags beside a route (driver/marks.py, manual 37), in a made-up room: no camera, no wheels, no paper."""
import contextlib
import io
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
    from driver import check, marks
    from driver.marks import Finder, Mark, apart
    from driver.retrace import Eye, Retracer, Route, Wheels
    from pretend_room import FOV, LEAST, Robot, Room, drive_by_hand, off_the_way
    HAVE_CV2 = True
except ImportError:
    HAVE_CV2 = False
CM = 15.0


def on_furniture(seed, most=4):
    """Tags stuck on the front of the furniture, about every 50 cm."""
    out, last = [], -99.0
    for x, z, *_ in sorted(Room(seed).furniture, key=lambda f: f[1]):
        if z >= 70 and z - last >= 45 and len(out) < most:
            out.append((101 + len(out), float(x), float(z) - 1, CM))
            last = z
    return out


@unittest.skipUnless(HAVE_CV2, "needs OpenCV")
class Measuring(unittest.TestCase):
    def setUp(self):
        self.room, self.finder = Room(2, wide=640, tags=[(101, -40, 95, CM), (102, 45, 150, CM), (7, 0, 110, CM)]), Finder(FOV, CM)
        self.room.furniture = []                                              # (nothing hides them)

    def see(self, x, z, heading=0.0):
        return self.finder.see(self.room.picture(x, z, heading))

    def test_where_a_tag_is(self):
        seen = self.see(0, 0)
        self.assertEqual(set(seen), {101, 102})                               # (7 is a room tag: it may be of another size)
        self.assertAlmostEqual(seen[101].right, -40, delta=2)
        self.assertAlmostEqual(seen[101].ahead, 95, delta=4)
        self.assertAlmostEqual(seen[102].right, 45, delta=3)

    def test_how_far_apart_two_places_are(self):
        there = self.see(0, 0)
        for x, z in ((12, 0), (-12, 0), (0, 15), (-18, 10)):
            left, on = apart(there, self.see(x, z), 0.0)
            self.assertAlmostEqual(left, -x, delta=3, msg=(x, z))
            self.assertAlmostEqual(on, z, delta=5, msg=(x, z))

    def test_turning_on_the_spot_is_not_moving(self):
        there, eye = self.see(0, 0), Eye(FOV)
        for heading in (-12, 12):
            (off,), _ = eye.compare(eye.see(self.room.picture(0, 0, heading)), [eye.see(self.room.picture(0, 0, 0))])
            left, on = apart(there, self.see(0, 0, heading), float(off))
            self.assertLess(abs(left), 3, heading)
            self.assertLess(abs(on), 5, heading)

    def test_what_cant_be_measured_is_left_out(self):
        self.assertIsNone(apart({101: Mark(0, 90, 40)}, {102: Mark(0, 90, 40)}, 0.0))
        self.assertIsNone(apart({101: Mark(0, 90, 40)}, {101: Mark(0, 90, 40)}, 0.0, but={101}))
        self.assertEqual((self.finder.see(b""), self.finder.see(b"no picture")), ({}, {}))
        twice = Room(2, wide=640, tags=[(101, -40, 95, CM), (101, 45, 130, CM)])
        twice.furniture = []
        self.assertEqual(self.finder.see(twice.picture(0, 0, 0)), {})         # no telling which is which
        far = Room(2, wide=640, tags=[(101, 0, 95, 4)])
        far.furniture = []
        self.assertEqual(self.finder.see(far.picture(0, 0, 0)), {})

    def test_without_a_size_he_doesnt_look(self):
        self.assertEqual(Eye(FOV).see(self.room.picture(0, 0, 0)).marks, {})
        self.assertEqual(set(Eye(FOV, CM).see(self.room.picture(0, 0, 0)).marks), {101, 102})


@unittest.skipUnless(HAVE_CV2, "needs OpenCV")
class AlongAWayWithTags(unittest.TestCase):
    SEED = 1

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tags = on_furniture(cls.SEED)
        cls.room = Room(cls.SEED, wide=640, tags=cls.tags)
        cls.went = drive_by_hand(cls.room, tmp.name, "way", grip=100, seconds=10)
        cls.folder = Path(tmp.name) / "way"
        cls.eye = Eye(FOV, CM)
        cls.route = Route.read(cls.eye, cls.folder, routes.forward(routes.read_frames(cls.folder)), LEAST)

    def go(self, room=None, route=None, eye=None, **start):
        guide, bob = Retracer(eye or self.eye, route or self.route, Wheels(LEAST, 0.8)), Robot(room or self.room, grip=100, **start)
        for _ in range(110):
            guide.see(bob.picture(), bob.t, *(bob.wheels if bob.moving else (0.0, 0.0)))
            left, right = guide.steer(guide.pace(0.6))
            if left or right:
                bob.drive(left, right, 0.4)
            elif guide.found or bob.t > 4:
                break
            for _ in range(4):
                bob.pass_time(0.05)
        return guide, off_the_way(self.went, bob.x, bob.z), bob

    def test_from_beside_the_line_he_finds_back_to_it_better_than_without(self):
        plain = Eye(FOV)
        without = Route.read(plain, self.folder, routes.forward(routes.read_frames(self.folder)), LEAST)
        starts, ends = (-15, -12, 12, 15), {}
        for name, kw in (("with", {}), ("without", {"route": without, "eye": plain})):
            ends[name] = [self.go(x=x, **kw) for x in starts]
        good = {n: sum(g.trouble == "end" for g, _, _ in e) for n, e in ends.items()}
        self.assertGreater(good["with"], good["without"])
        self.assertTrue(all(far < 6 for g, far, _ in ends["with"] if g.trouble == "end"))

    def test_he_still_stops_for_something_in_his_way(self):
        room = Room(self.SEED, wide=640, tags=self.tags)
        x, z = self.went[28][0], self.went[28][1] + 20
        room.thing = (x, z, 20, 30, 220)
        for start in (-12, 0, 12):
            guide, _, bob = self.go(room, x=start)
            self.assertIn(guide.trouble, ("blocked", "lost"), start)
            self.assertLess(bob.z, z - 3, start)

    def test_a_tag_that_was_moved_is_left_out(self):
        moved = [(n, x + (35 if x < 0 else -35) * (n == 101), z, cm) for n, x, z, cm in self.tags]
        bob, guide = Robot(Room(self.SEED, wide=640, tags=moved)), Retracer(self.eye, self.route, Wheels(LEAST, 0.8))
        for _ in range(6):
            guide.see(bob.picture(), bob.t)
            bob.pass_time(0.2)
        self.assertEqual(guide.moved, {101})
        self.assertLess(abs(guide.beside), 15)
        bob.room = self.room                                                  # and put back
        for _ in range(12):
            guide.see(bob.picture(), bob.t)
            bob.pass_time(0.2)
        self.assertEqual(guide.moved, set())
        self.assertLess(abs(guide.beside), 2)

    def test_without_the_tags_he_manages_as_before(self):
        guide, far, _ = self.go(Room(self.SEED, wide=640))                    # (somebody took them all down)
        self.assertIn(guide.trouble, ("end", "blocked"))
        self.assertLess(far, 6)

    def test_another_drive_further_beside_the_line_helps_now(self):
        with tempfile.TemporaryDirectory() as tmp:
            drive_by_hand(self.room, tmp, "other", grip=100, seconds=10, x=12)
            rows = routes.forward(routes.read_frames(Path(tmp) / "other"))
            pictures = [((Path(tmp) / "other" / b["file"]).read_bytes(), b["t"] - a["t"], b["left"], b["right"]) for a, b in zip(rows[:1] + rows, rows)]
            seen = self.route.learn_from(self.eye, pictures, Wheels(LEAST, 0.8))
        self.assertTrue(any(s.beside < -5 for s in seen))

    def test_the_route_check_names_them(self):
        found = check.check(self.folder, FOV, LEAST, CM)
        self.assertEqual(found["marks"][0], 101)
        self.assertGreater(found["marked"], found["of"] / 3)
        self.assertIn("route tags: 101, in view at", check.words(found))
        self.assertNotIn("route tags", check.words(check.check(self.folder, FOV, LEAST)))


@unittest.skipUnless(HAVE_CV2, "needs OpenCV")
class OnPaper(unittest.TestCase):
    def make(self, *args):
        import tag_tools
        with contextlib.redirect_stdout(io.StringIO()) as said:
            return tag_tools.main(list(args)), said.getvalue()

    def test_the_printed_sheet_is_read_at_the_right_size(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.make("route", "100", "101", "--out", d)[0], 0)
            self.assertEqual(sorted(f.name for f in Path(d).iterdir()), ["route-tag-100.png", "route-tag-101.png"])
            page = cv2.imread(str(Path(d) / "route-tag-101.png"), cv2.IMREAD_GRAYSCALE)
            data = (Path(d) / "route-tag-101.png").read_bytes()
        self.assertEqual(data[33:54], b"\0\0\0\x09pHYs" + (11811).to_bytes(4, "big") * 2 + b"\1" + data[50:54])      # 300 dots per inch
        dark = np.flatnonzero((page[490:2290] < 50).sum(1) > 800)
        self.assertAlmostEqual((dark[-1] - dark[0] + 1) / 300 * 2.54, 15, delta=0.1)
        small = cv2.resize(page, None, fx=0.1, fy=0.1, interpolation=cv2.INTER_AREA)
        view = np.full((360, 640), 200, np.uint8)
        view[10:340, 200:455] = small
        self.assertEqual(set(Finder(FOV, CM).look(view)), {101})

    def test_room_tags_and_route_tags_keep_to_their_own_numbers(self):
        with tempfile.TemporaryDirectory() as d:
            for args in (("route", "5"), ("route", "9999"), ("route", "hall"), ("make", f"{marks.FIRST}=Kitchen")):
                self.assertEqual(self.make(*args, "--out", d)[0], 1, args)
            self.assertEqual(list(Path(d).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
