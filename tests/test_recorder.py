import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
import recorder  # noqa: E402
from recorder import DriveRecorder  # noqa: E402


class World:
    """A pretend Bob whose clock only moves when the recorder sleeps. `at` maps a time to something that happens then."""

    def __init__(self):
        self.t, self.n, self.at = 0.0, 0, []
        self.drive = SimpleNamespace(moving=False, command=(0.0, 0.0, 0.0), speed_cap=0.6)
        self.camera, self.by, self.free = True, "hand", 10 ** 12

    def sleep(self, s):
        self.t += s
        while self.at and self.at[0][0] <= self.t:
            self.at.pop(0)[1]()

    def picture(self):
        self.n += 1
        return b"\xff\xd8" + str(self.n).encode() * 50

    def go(self, left, right):
        self.drive.moving, self.drive.command = True, (left, right, 0.0)

    def halt(self):
        self.drive.moving = False


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "recordings"
        self.w = World()

    def make(self, **kw):
        w, ended = self.w, []
        self.ended = ended
        return DriveRecorder(config.RecordConfig(**kw), self.folder, w.drive, w.picture, lambda: w.camera, lambda: w.by, lambda: 42.0,
                             on_end=ended.append, clock=lambda: w.t, sleep=w.sleep, free=lambda p: w.free)

    def run_one(self, r, minutes=0.5):
        self.assertIsNone(r.start(minutes))
        self.assertTrue(r.wait(10))
        return [json.loads(x) for x in (self.folder / r.name / "frames.jsonl").read_text().splitlines()] if self.folder.joinpath(r.name).exists() else []


class Recording(Case):
    def test_each_picture_is_saved_with_the_steering_of_that_moment(self):
        r = self.make(fps=5)
        self.w.at = [(2.0, lambda: self.w.go(0.5, 0.5)), (4.0, lambda: self.w.go(0.5, -0.5)), (6.0, self.w.halt)]
        rows = self.run_one(r)
        self.assertGreater(len(rows), 20)
        for row in rows:
            data = (self.folder / r.name / row["file"]).read_bytes()
            self.assertTrue(data.startswith(b"\xff\xd8"))
            want = (0.5, 0.5) if row["t"] < 3.9 else (0.5, -0.5) if 4.1 < row["t"] < 5.9 else (0.0, 0.0) if row["t"] > 6.1 else None
            if want:
                self.assertEqual((row["left"], row["right"]), want, row)
        self.assertEqual((rows[0]["by"], rows[0]["cap"], rows[0]["dist"]), ("hand", 0.6, 42.0))
        self.assertEqual(rows[-1]["by"], "")                                          # rolling to a stop: nobody is steering
        info = json.loads((self.folder / r.name / "info.json").read_text())
        self.assertEqual((info["pictures"], info["ended"]), (len(rows), "the time was up"))
        self.assertEqual(len(self.ended), 1)

    def test_nothing_is_kept_while_he_stands_still(self):
        r = self.make()
        self.w.at = [(10.0, lambda: self.w.go(1, 1)), (11.0, self.w.halt)]
        rows = self.run_one(r)
        self.assertTrue(all(9.8 <= x["t"] <= 12.3 for x in rows), [x["t"] for x in rows])
        r2 = self.make()
        self.assertEqual(self.run_one(r2), [])                                        # he never moved: no folder is left either
        self.assertEqual(r2.names(), [r.name])
        self.assertIn("didn't move", r2.result)

    def test_the_same_picture_twice_is_kept_once(self):
        same = b"\xff\xd8same"
        self.w.picture = lambda: same
        self.w.go(1, 1)
        self.assertEqual(len(self.run_one(self.make())), 1)

    def test_files_are_private(self):
        self.w.go(1, 1)
        r = self.make()
        self.run_one(r)
        self.assertEqual(oct(self.folder.stat().st_mode)[-3:], "700")
        for f in (self.folder / r.name).iterdir():
            self.assertEqual(oct(f.stat().st_mode)[-3:], "600", f.name)


class Ending(Case):
    def test_stop_the_camera_the_limit_and_a_full_card_each_end_it(self):
        def ends(text, kw=None, **when):
            self.w = World()
            self.w.go(1, 1)
            r = self.make(**(kw or {}))
            self.w.at = [(3.0, lambda: when["then"](r))] if "then" in when else []
            self.run_one(r)
            self.assertIn(text, r.result)
            self.assertFalse(r.active)
            return r
        ends("told to", then=lambda r: r.stop("told to"))
        ends("camera was switched off", then=lambda r: setattr(self.w, "camera", False))
        ends("card is nearly full", then=lambda r: setattr(self.w, "free", 0))
        recorder_mb, recorder.MB = recorder.MB, 1000
        self.addCleanup(setattr, recorder, "MB", recorder_mb)
        for n in self.make().names():
            self.make().delete(n)
        r = ends("reached their limit", kw={"max_mb": 5, "keep_free_mb": 0})
        self.assertIn("reached their limit", r.start())                               # and no new one begins until there is room

    def test_a_crash_is_reported_and_does_not_leave_it_running(self):
        self.w.go(1, 1)
        r = self.make()
        self.w.at = [(2.0, lambda: setattr(r, "_picture", lambda: 1 / 0))]
        with self.assertLogs("bob.recorder", level="ERROR"):
            self.run_one(r)
        self.assertFalse(r.active)
        self.assertIn("error", r.result)

    def test_it_will_not_start_without_a_picture_or_twice(self):
        r = self.make()
        self.w.camera = False
        self.assertIn("camera is off", r.start())
        self.w.camera = True
        r._picture = lambda: None
        self.assertIn("no picture", r.start())
        r.active, r.name = True, "x"
        self.assertIn("already", r.start())


class Deleting(Case):
    def test_only_real_recordings_can_be_deleted(self):
        self.w.go(1, 1)
        r = self.make()
        self.run_one(r)
        name = r.name
        outside = self.folder.parent / "precious"
        outside.mkdir()
        (self.folder / "2026-01-01_000000").symlink_to(outside)
        (self.folder / "notes").mkdir()
        for bad in ("../precious", "precious", "notes", "", ".", "..", "/", "2026-01-01_000000", name + "/.."):
            self.assertIn("no recording", r.delete(bad), bad)
        self.assertTrue(outside.exists() and (self.folder / "notes").exists())
        self.assertIn("deleted 1", r.delete(name))
        self.assertEqual(r.names(), [])

    def test_not_the_one_being_made(self):
        r = self.make()
        r.active, r.name = True, "2026-01-01_000000"
        self.assertIn("off first", r.delete("all"))
        self.assertIn("off first", r.delete(r.name))


class TheCommand(unittest.TestCase):
    def setUp(self):
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = config.Config()
        cfg.stream.enabled = False
        self.c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(self.c.shutdown)
        self.c.audio.say = lambda text: self.said.append(text) or ""
        self.said = []
        self.c.recorder.folder = Path(tmp.name) / "r"
        self.n = 0
        self.c.recorder._picture = self.picture
        self.owner = self.c.identity.owner

    def picture(self):
        self.n += 1
        return b"\xff\xd8" + str(self.n).encode()

    def test_the_owner_starts_and_anyone_may_stop(self):
        for by, role in (("sam", "operator"), ("app:Kai", "dashboard")):
            self.assertIn("only the owner", self.c.handle("/record on", by=by, role=role))
            self.assertIn("only the owner", self.c.handle("/record delete all confirm", by=by, role=role))
        self.assertIn("recording for up to 2 min", self.c.handle("/record on 2"))
        self.assertTrue(self.c.recorder.active)
        self.assertIn("RECORDING", self.c.status_line())
        self.assertIn("RECORDING now", self.c.handle("/record", by="app:Kai", role="dashboard"))
        self.assertIn("stopped", self.c.handle("/record off", by="app:Kai", role="dashboard"))
        self.assertTrue(self.c.recorder.wait(3))
        self.assertIn("app:Kai", self.c.recorder.result)

    def test_a_profile_cannot_take_away_the_right_to_stop_it(self):
        self.assertFalse([p for p in (self.c.profiles.for_person("kai"),) if not p.allows("record")])
        import profiles
        self.assertTrue(profiles.Profile(commands=(), deny=("record",)).allows("record"))

    def test_the_owner_can_use_it_from_the_app(self):
        import stream
        self.assertIn("record", stream.DASH_COMMANDS)
        self.assertIn("recording for", self.c.handle("/record on", by=f"app:{self.owner}", role="dashboard"))

    def test_bad_lengths_and_deleting_everything_needs_confirming(self):
        for bad in ("0", "-1", "nan", "inf", "999", "soon"):
            self.assertIn("how many minutes", self.c.handle(f"/record on {bad}"), bad)
        self.assertFalse(self.c.recorder.active)
        self.assertIn("confirm", self.c.handle("/record delete all"))

    def test_it_notes_who_was_steering(self):
        self.assertEqual(self.c._steering(), "other")
        self.c.manual(0.5, 0.5, 0.2)
        self.assertEqual(self.c.drive.command, (0.5, 0.5, 0.0))
        self.assertEqual(self.c._steering(), "hand")
        self.c._last_manual = float("-inf")
        self.c.controls.auto = True
        self.assertEqual(self.c._steering(), "claude")


class KeptPrivate(unittest.TestCase):
    def test_recordings_never_reach_git_or_a_deploy(self):
        root = Path(__file__).resolve().parent.parent
        self.assertIn("recordings/", (root / ".gitignore").read_text().splitlines())
        self.assertIn("/recordings", (root / ".rsync-exclude").read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
