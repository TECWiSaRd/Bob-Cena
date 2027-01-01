"""Is a recorded drive a good route? (driver/check.py, routecheck.py, manual 37) In made-up rooms with known faults, so what it calls a fault here is one;
how well it judges real rooms is for real drives to show."""
import contextlib
import io
import json
import math
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(BASE), str(BASE / "tests")]
import config  # noqa: E402
from driver import route as routes  # noqa: E402
from driver.__main__ import main as driver_main  # noqa: E402
from routecheck import FILE, RouteChecker  # noqa: E402

try:
    import cv2  # noqa: F401
    from driver import check as checking, retrace
    from pretend_room import FOV, LEAST, Robot, Room, drive_by_hand, off_the_way
    HAVE_CV2 = True
except ImportError:
    HAVE_CV2 = False
NAME = "2026-12-20_101500"


def spin(start, seconds):
    return lambda t: (-0.5, 0.5) if start <= t < start + seconds else None


@unittest.skipUnless(HAVE_CV2, "needs OpenCV")
class WhatItFinds(unittest.TestCase):
    def drive(self, plain=None, seed=11, **kw):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.room = Room(seed, plain=plain)
        self.went = drive_by_hand(self.room, Path(tmp.name), NAME, **{"seconds": 12, **kw})
        self.folder = Path(tmp.name) / NAME
        return self.folder

    def check(self, **kw):
        return checking.check(self.drive(**kw), FOV, LEAST)

    def kinds(self, result):
        return [f["kind"] for f in result["faults"]]

    def test_an_ordinary_drive_is_good(self):
        for kw in (dict(), dict(seed=12, light=0.3, noise=3), dict(seed=13, noise=3)):
            found = self.check(**kw)
            self.assertEqual((found["verdict"], found["faults"]), ("good", []), kw)
            self.assertIn("looks good", checking.words(found))

    def test_the_dark_and_bare_walls(self):
        self.assertEqual(self.kinds(self.check(light=0.05, noise=3)), ["dark"])
        found = self.check(plain=(150, 420), noise=2, seconds=16)             # it begins well, and then there is only wall
        self.assertEqual((found["verdict"], self.kinds(found)[-1]), ("again", "bare"))
        self.assertGreater(found["faults"][-1]["from"], 5)
        self.assertEqual(found["faults"][-1]["to"], found["of"])
        self.assertRegex(checking.words(found), r"places \d+ to \d+ \(\d+ s in\): there is only a bare wall")

    def test_going_so_fast_that_he_would_only_know_the_very_same_spot(self):
        # (The made-up room has none of the fine detail of a real one, so here he must know a place from further away.)
        with mock.patch("pretend_room.FAST", 36.0), mock.patch.object(checking, "QUICK_S", 2.0):
            found = self.check(seconds=6)
        self.assertEqual((found["verdict"], self.kinds(found)), ("watch", ["quick"]))       # (the real Bob drove such a way to its end)
        self.assertIn("changes quickly", checking.words(found))

    def test_turning_on_the_spot(self):
        late = lambda t: 10 * math.sin(t / 2.2) + (-88 if t > 5 else 0)
        found = self.check(wheels=lambda t: (0.5, -0.5) if 5 <= t < 7.6 else None, wanted=late)
        self.assertEqual((found["verdict"], self.kinds(found)[0]), ("again", "spin"))
        self.assertLessEqual(abs(found["faults"][0]["at"] - 5), 1)
        self.assertEqual(self.kinds(self.check(wheels=spin(5, 0.4), seed=12)), [])     # (a touch of it doesn't matter)

    def test_backing_up(self):
        back = lambda seconds: lambda t: (-0.6, -0.6) if 5 <= t < 5 + seconds else None
        found = self.check(wheels=back(1.5))
        self.assertEqual((found["verdict"], self.kinds(found)), ("watch", ["back"]))
        found = self.check(wheels=back(5), seconds=16)
        self.assertEqual((found["verdict"], self.kinds(found)), ("again", ["far back"]))
        self.assertEqual(self.kinds(self.check(wheels=back(100))), [])        # (backing away at the very end is no part of the way)

    def test_a_drive_that_can_be_no_route(self):
        with self.assertRaisesRegex(ValueError, "too short"):
            self.check(seconds=1)

    def test_a_picture_that_cant_be_read_is_mentioned(self):
        folder = self.drive()
        (folder / "000020.jpg").write_bytes(b"\xff\xd8 broken")
        self.assertEqual(self.kinds(checking.check(folder, FOV, LEAST)), ["lost pictures"])

    def test_the_program(self):
        folder, out, err = self.drive(), io.StringIO(), io.StringIO()
        (folder / "info.json").write_text(json.dumps({"fov_deg": FOV, "least_power": LEAST}))
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(driver_main(["check", str(folder)]), 0)
            self.assertEqual(driver_main(["check", str(folder / "nothing")]), 1)
        self.assertIn("looks good", out.getvalue())
        self.assertTrue(err.getvalue().strip())

    def test_beside_a_bare_wall_he_stops_and_doesnt_wander(self):
        """He used to feel quite sure there, and ended up to 116 cm beside the way."""
        folder = self.drive(plain=(20, 420), seed=12, seconds=16)
        eye = retrace.Eye(FOV)
        route = retrace.Route.read(eye, folder, routes.forward(routes.read_frames(folder)), LEAST)
        for aside in (-6, 0, 6):
            bob, guide, far = Robot(self.room, x=aside, heading=aside, pull=3), retrace.Retracer(eye, route, retrace.Wheels(LEAST, 0.8)), 0
            while bob.t < 25:
                guide.see(bob.picture(), bob.t, *(bob.wheels if bob.moving else (0, 0)))
                left, right = guide.steer(0.6)
                if left or right:
                    bob.drive(left, right, 0.4)
                bob.pass_time(0.2)
                far = max(far, off_the_way(self.went, bob.x, bob.z))
            self.assertEqual(guide.trouble, "bare", aside)
            self.assertLess(far, 10, aside)


GOOD = 'import json; print(json.dumps({"verdict": "good", "text": "fine", "faults": []}))'


class InTheBackground(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder, self.done = Path(tmp.name), []
        (self.folder / NAME).mkdir()

    def checker(self, program=GOOD, **kw):
        c = RouteChecker(self.folder, 87.0, on_done=lambda *a: self.done.append(a), command=[sys.executable, "-c", program], **kw)
        self.addCleanup(c.close)
        return c

    def test_it_answers_later_and_remembers(self):
        c = self.checker()
        self.assertIsNone(c.ask(NAME))
        self.assertTrue(c.checking(NAME))
        self.assertTrue(c.wait(10))
        self.assertEqual(c.answer(NAME), {"verdict": "good", "text": "fine"})
        self.assertEqual(self.done, [(NAME, c.answer(NAME))])
        self.assertEqual((self.folder / NAME / FILE).stat().st_mode & 0o777, 0o600)
        again = self.checker("raise SystemExit('should not run')")            # (after a restart)
        self.assertEqual(again.ask(NAME)["verdict"], "good")

    def test_another_camera_means_looking_again(self):
        c = self.checker()
        c.ask(NAME)
        c.wait(10)
        other = RouteChecker(self.folder, 60.0)
        self.assertIsNone(other.answer(NAME))

    def test_a_failure_is_said_and_not_kept(self):
        for program, words in (("raise SystemExit('that drive is too short')", "too short"), ("print('hello')", "couldn't be checked"),
                               ('print(\'{"verdict": "splendid", "text": ""}\')', "couldn't be checked")):
            c = self.checker(program)
            c.ask(NAME)
            self.assertTrue(c.wait(10))
            self.assertEqual(c.answer(NAME)["verdict"], "failed")
            self.assertIn(words, c.answer(NAME)["text"])
            self.assertFalse((self.folder / NAME / FILE).exists())
        self.assertIsNone(c.ask(NAME), "and it can be tried again")

    def test_a_recording_that_is_deleted_meanwhile(self):
        c = self.checker("import time; time.sleep(0.5); " + GOOD)
        c.ask(NAME)
        shutil.rmtree(self.folder / NAME)
        self.assertTrue(c.wait(10))
        self.assertFalse((self.folder / NAME).exists())

    def test_not_one_that_is_still_being_made(self):
        (self.folder / NAME / "info.json").write_text("{}")
        (self.folder / NAME / "frames.jsonl").write_text("")
        c = self.checker()
        c.ask(NAME)
        c.wait(10)
        self.assertIn("still recording", c.answer(NAME)["text"])
        (self.folder / NAME / "info.json").write_text('{"ended": "stopped"}')
        c.ask(NAME)
        c.wait(10)
        self.assertEqual(c.answer(NAME)["verdict"], "good")

    def test_when_bob_stops_it_stops_too(self):
        c = self.checker("import time; time.sleep(60)")
        c.ask(NAME)
        c.ask("2026-12-21_101500")
        while c._child is None:
            time.sleep(0.01)
        child, began = c._child, time.monotonic()
        c.close()
        self.assertLess(time.monotonic() - began, 4)
        self.assertIsNotNone(child.poll())
        self.assertEqual((self.done, c.ask(NAME)), ([], None))

    def test_it_gives_way_to_everything_else(self):
        c = self.checker('import json, os; print(json.dumps({"verdict": "good", "text": str(os.getpriority(os.PRIO_PROCESS, 0)), "faults": []}))')
        c.ask(NAME)
        c.wait(10)
        self.assertGreaterEqual(int(c.answer(NAME)["text"]), 15)


class TheCommand(unittest.TestCase):
    def setUp(self):
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        cfg = config.Config()
        cfg.stream.enabled, cfg.selfdrive.enabled = False, True
        self.c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(self.c.shutdown)
        self.c.selfdrive.memory.begin = lambda: None
        self.sd, self.checker = self.c.selfdrive, self.c.selfdrive.checker
        self.sd.recordings = self.checker.recordings = self.folder

    @unittest.skipUnless(HAVE_CV2, "needs OpenCV")
    def test_all_of_it_with_the_real_program(self):
        self.assertIn("no recording yet", self.c.handle("/selfdrive check"))
        drive_by_hand(Room(12, plain=(20, 420)), self.folder, NAME, seconds=8)
        self.assertIn("looking through", self.c.handle("/selfdrive check"))
        self.assertTrue(self.checker.wait(60))
        self.assertIn("bare wall", self.c.handle(f"/selfdrive check {NAME}"))
        self.c.handle(f"/selfdrive route {NAME}")                             # (it says so, and he can still use it)
        s = self.sd.status()
        self.assertEqual((s["route"], s["checks"], s["check"]["verdict"]), (NAME, {NAME: "again"}, "again"))
        self.assertIn("bare wall", s["check"]["text"])
        self.sd.cfg.model = "gnm"
        self.assertEqual((self.sd.status()["checks"], self.sd.status()["check"]), ({}, None))          # (it judges for Memory only)

    def test_after_a_recording_and_when_a_route_is_chosen(self):
        asked = []
        self.checker.ask = lambda name: asked.append(name)
        self.c.recorder.name, self.c.recorder.frames = NAME, 0
        self.c._recorded("nothing recorded")
        self.assertEqual(asked, [])
        self.c.recorder.frames = 50
        self.c._recorded("recorded 50 pictures")
        self.assertEqual(asked, [NAME])

    def test_only_the_owner_and_only_real_recordings(self):
        self.assertIn("only the owner", self.c.handle("/selfdrive check", by="app:Kai", role="dashboard"))
        (self.folder / "secret").mkdir()
        (self.folder / NAME).symlink_to(self.folder / "secret")
        for bad in ("../secret", "secret", NAME, "2026-01-01_000000"):
            self.assertIn("no recording called", self.c.handle(f"/selfdrive check {bad}"), bad)
        self.assertFalse(self.checker.checking(NAME))


if __name__ == "__main__":
    unittest.main()
