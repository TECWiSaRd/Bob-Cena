"""Self-driving (manual 37): Bob's side, the button that lets him drive himself, the driving computer's program, and the two talking over a real
encrypted connection. The models are pretend here, and so are the room, the camera and the wheels."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace

BASE = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(BASE), str(BASE / "tests")]
import appapi  # noqa: E402
import certs  # noqa: E402
import config  # noqa: E402
import driveorder  # noqa: E402
import selfdrive  # noqa: E402
from driver import route as routes  # noqa: E402
from driver.__main__ import main as driver_main  # noqa: E402
from driver.link import Link, LinkError, Unpaired, split_address  # noqa: E402
from selfdrive import SelfDrive  # noqa: E402

try:
    import numpy as np
    from PIL import Image
    from driver import compare as comparing, models
    from driver.run import Driver
    HAVE_PICTURES = True
except ImportError:
    HAVE_PICTURES = False
try:
    import cv2  # noqa: F401
    from pretend_room import FOV, LEAST, Robot, Room, drive_by_hand, off_the_way
    HAVE_CV2 = True
except ImportError:
    HAVE_CV2 = False
with tempfile.TemporaryDirectory() as folder:
    HAVE_OPENSSL = certs.ensure_cert(Path(folder), "testhost") is not None
ROUTE = "2026-12-20_101500"


def jpeg(shade: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 36), (shade, shade, shade)).save(out, "JPEG")
    return out.getvalue()


def record(folder: Path, name=ROUTE, seconds=6.0, fps=5, steer=lambda t: (0.5, 0.5), picture=lambda i: b"\xff\xd8" + str(i).encode()):
    """A pretend recording, as recorder.py writes them."""
    path = folder / name
    path.mkdir(parents=True)
    rows = []
    for i in range(int(seconds * fps)):
        left, right = steer(i / fps)
        rows.append({"t": round(i / fps, 3), "left": left, "right": right, "strafe": 0, "cap": 1, "by": "hand", "dist": None, "file": f"{i + 1:06d}.jpg"})
        (path / rows[-1]["file"]).write_bytes(picture(i))
    (path / "frames.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return path


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def until(done, seconds=2.0):
    end = time.monotonic() + seconds
    while not done() and time.monotonic() < end:
        time.sleep(0.01)


def memory_says(now, left=0.5, right=0.3, **kw):
    """What Memory.step passes on after a look."""
    return {"left": left, "right": right, "at": 3, "of": 20, "arrived": False, "why": "", "alike": 0.8, "off": 0.0, "beside": 0.0, "ms": 5, "taken": now,
            "steer": lambda cap: (left, right), **kw}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)


class TheRoute(Case):
    def pick(self, **kw):
        return routes.pick(routes.read_frames(record(self.folder, **kw)))

    def test_pictures_a_second_apart_with_the_first_and_the_last(self):
        self.assertEqual([r["t"] for r in self.pick(seconds=3.4)], [0.0, 1.0, 2.0, 3.0, 3.2])

    def test_backing_up_and_standing_still_are_no_part_of_the_way(self):
        rows = self.pick(steer=lambda t: (-0.5, -0.5) if 1 <= t < 3 else (0, 0) if 3 <= t < 4 else (0.5, 0.5))
        self.assertFalse([r["t"] for r in rows if 1 <= r["t"] < 4])

    def test_turning_on_the_spot_is_kept(self):
        self.assertGreater(len(self.pick(steer=lambda t: (-0.5, 0.5))), 4)

    def test_a_long_pause_is_not_driving(self):
        rows = [{"t": t, "left": .5, "right": .5, "file": "000001.jpg"} for t in (0, .2, 60, 60.2, 60.4, 60.6)]
        self.assertEqual([r["t"] for r in routes.pick(rows)], [0, 60.4, 60.6])

    def test_damaged_lines_and_strange_file_names_are_left_out(self):
        path = record(self.folder, seconds=1)
        with open(path / "frames.jsonl", "a") as f:
            for bad in ('{"t": 9, "left": 1, "right": 1, "file": "../../../etc/passwd"}', '{"t": NaN, "left": 1, "right": 1, "file": "000001.jpg"}',
                        '[1]', '{"t": 9}', '{"t": 9, "left": "x", "right": 1, "file": "000001.jpg"}', '{"t": 9, "le'):
                f.write(bad + "\n")
        self.assertEqual(len(routes.read_frames(path)), 5)

    def test_which_way_wheels_turn_him(self):
        self.assertEqual([routes.turn_of(*w) for w in ((.5, .5), (-1, 1), (1, -1), (0, 0), (0, .5))], [0, 1, -1, 0, 1])


class Suggestions(Case):
    def setUp(self):
        super().setUp()
        self.clock, self.cfg = Clock(), config.SelfDriveConfig(enabled=True, model="gnm")
        record(self.folder)
        self.sd = SelfDrive(self.cfg, self.folder, clock=self.clock)

    def started(self):
        self.assertIsNone(self.sd.set_route(ROUTE))
        self.assertIsNone(self.sd.start())
        return self.sd

    def say(self, **kw):
        return self.sd.suggest({"model": "gnm", "route": ROUTE, "left": 0.3, "right": 0.6, "at": 2, "distance": 4.0, "ms": 25, "stamp": self.sd.stamp(),
                                "arrived": False, **kw})

    def test_it_is_off_until_the_owner_picks_a_route_and_switches_it_on(self):
        self.assertFalse(self.sd.on)
        self.assertIn("route", self.sd.start())
        self.assertEqual(self.say(), "off")
        self.assertIsNone(self.sd.current())
        self.started()
        self.assertIsNone(self.say())
        self.assertEqual(self.sd.current(), {"model": "gnm", "left": .3, "right": .6, "at": 2, "of": 6, "arrived": False, "distance": 4.0, "ms": 25})
        self.assertEqual(self.sd.status()["suggestion"]["words"], "a little left")

    def test_a_suggestion_is_gone_in_a_moment_and_an_old_one_never_counts(self):
        self.started()
        self.say()
        self.clock.t += 0.7
        self.assertIsNotNone(self.sd.current())
        self.clock.t += 0.2
        self.assertIsNone(self.sd.current())
        old = self.sd.stamp()
        self.clock.t += 0.9
        self.assertEqual(self.say(stamp=old), "too late")
        self.assertEqual(self.say(stamp=str(self.clock.t + 5)), "too late")            # nor one from the future
        first = self.sd.stamp()
        self.clock.t += 0.2
        self.assertIsNone(self.say(left=0.1))
        self.assertEqual(self.say(stamp=first), "a newer one came first")
        self.assertEqual(self.sd.current()["left"], 0.1)

    def test_switching_the_model_works_while_it_runs_and_drops_the_old_ones_suggestion(self):
        self.started()
        self.say()
        self.cfg.model = "vint"
        self.assertIsNone(self.sd.current())
        self.assertEqual(self.sd.state()["model"], "vint")
        self.assertIn("not the model", self.say())
        self.assertIsNone(self.say(model="vint"))
        self.assertEqual(self.sd.current()["model"], "vint")

    def test_nonsense_is_refused(self):
        self.started()
        for bad in ({"left": float("nan")}, {"right": float("inf")}, {"left": -0.1}, {"right": 1.01}, {"left": "x"}, {"left": None}, {"stamp": "nan"},
                    {"stamp": None}, {"at": float("inf")}, {"at": "x"}, {"distance": float("nan")}, {"ms": []}, {"left": 10 ** 400}):
            self.assertEqual(self.say(**bad), "bad request", bad)
        self.assertEqual(self.sd.suggest({}), "bad request")
        self.assertIsNone(self.sd.current())
        self.say(at=999)
        self.assertEqual(self.sd.current()["at"], 6)

    def test_the_route_can_only_be_read_while_it_is_on(self):
        self.assertIsNone(self.sd.set_route(ROUTE))
        self.assertIsNone(self.sd.route_picture(ROUTE, 0))
        self.sd.start()
        self.assertEqual(self.sd.route_picture(ROUTE, 0), b"\xff\xd80")
        self.assertIsNone(self.sd.route_picture("2026-12-20_999999", 0))
        for n in (-1, 7, 10 ** 9):
            self.assertIsNone(self.sd.route_picture(ROUTE, n))
        self.sd.stop()
        self.assertIsNone(self.sd.route_picture(ROUTE, 0))

    def test_only_a_real_and_useful_recording_can_be_a_route(self):
        record(self.folder, "2026-12-20_111111", seconds=0.6)
        record(self.folder, "2026-12-20_121212", steer=lambda t: (-.5, -.5))
        (self.folder / "2026-12-20_131313").mkdir()
        (self.folder / "2026-12-20_141414").symlink_to(self.folder / ROUTE)
        for name in ("2026-12-20_111111", "2026-12-20_121212", "2026-12-20_131313", "2026-12-20_141414", "../" + ROUTE, "nope", ""):
            self.assertIsNotNone(self.sd.set_route(name), name)
        self.assertEqual(self.sd.route, "")

    def test_a_picture_that_is_really_a_link_to_something_else_is_left_out(self):
        secret = self.folder / "secret"
        secret.write_text("key")
        first = self.folder / ROUTE / "000001.jpg"
        first.unlink()
        first.symlink_to(secret)
        self.started()
        self.assertNotIn(b"key", [self.sd.route_picture(ROUTE, i) for i in range(self.sd.state()["pictures"])])

    def test_the_app_is_told_which_drives_could_be_routes(self):
        record(self.folder, "2026-12-21_090000", seconds=1)
        (self.folder / "notes").mkdir()
        self.assertEqual(self.sd.status()["routes"], ["2026-12-21_090000", ROUTE])
        json.dumps(self.sd.status())

    def test_words(self):
        say = lambda left, right, arrived=False: selfdrive.words({"left": left, "right": right, "arrived": arrived})
        self.assertEqual([say(.5, .5), say(.3, .6), say(0, .6), say(.6, .3), say(.6, 0), say(0, 0), say(0, 0, True)],
                         ["straight on", "a little left", "turn left", "a little right", "turn right", "stop", "stop, this is the end of the route"])


    def test_while_bob_uses_his_own_memory_the_driving_computer_gets_nothing_and_cant_speak_for_it(self):
        """Memory is the only one that is listened to when he drives himself, so this matters."""
        self.cfg.model, self.cfg.steer = "memory", True
        self.started()
        self.assertEqual(self.sd.state()["on"], False)
        self.assertIsNone(self.sd.route_picture(ROUTE, 0))
        for model in ("memory", "gnm"):
            self.assertEqual(self.say(model=model), "off")
        self.assertIsNone(self.sd.current())
        self.assertEqual(self.sd.along("device ThinkCentre", "a", 1, 0.8), (None, "he can't see anything at the moment"))


class TheCommand(Case):
    def setUp(self):
        super().setUp()
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        cfg = config.Config()
        cfg.stream.enabled, cfg.selfdrive.enabled = False, True
        self.c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(self.c.shutdown)
        self.c.local_config = self.folder / "config.local.toml"
        self.c.selfdrive.recordings = self.folder
        self.c.selfdrive.memory.begin = lambda: None                          # (these pretend pictures are not for looking at)
        self.c.selfdrive.checker = None
        record(self.folder)

    def test_the_owner_sets_it_up_and_anyone_may_switch_it_off(self):
        c = self.c
        for by, role in (("sam", "operator"), ("app:Kai", "dashboard"), ("x", "viewer")):
            for line in ("on", "model vint", f"route {ROUTE}"):
                self.assertIn("only the owner", c.handle(f"/selfdrive {line}", by=by, role=role))
        self.assertIn("choose a route", c.handle("/selfdrive on"))
        self.assertIn("7 pictures", c.handle(f"/selfdrive route {ROUTE}"))
        self.assertIn("can't move him", c.handle("/selfdrive on"))
        self.assertTrue(c.selfdrive.on)
        self.assertIn("can't move him", c.handle("/selfdrive"))
        c.handle("/selfdrive model gnm")
        self.assertIn("no driving computer is connected", c.handle("/selfdrive on"))
        self.assertIn("no driving computer is connected", c.handle("/selfdrive"))
        self.assertIn("off", c.handle("/selfdrive off", by="app:Kai", role="dashboard"))
        self.assertFalse(c.selfdrive.on)
        import profiles
        self.assertTrue(profiles.Profile(commands=(), deny=("selfdrive",)).allows("selfdrive"))

    def test_the_model_can_be_switched_and_is_remembered(self):
        self.assertIn("ViNT", self.c.handle("/selfdrive model vint"))
        self.assertEqual(self.c.selfdrive.model, "vint")
        self.assertEqual(tomllib.loads(self.c.local_config.read_text()), {"selfdrive": {"model": "vint"}})
        self.assertIn("pick one of", self.c.handle("/selfdrive model nomad"))
        self.assertIn("GNM", self.c.handle("/set selfdrive.model gnm") and self.c.handle("/selfdrive model"))

    def test_forgetting_the_route_switches_it_off(self):
        self.c.handle(f"/selfdrive route {ROUTE}")
        self.c.handle("/selfdrive on")
        self.c.handle("/selfdrive route none")
        self.assertEqual(self.c.selfdrive.state(), {"on": False, "model": "memory", "route": "", "pictures": 0})

    def test_a_suggestion_never_moves_the_wheels(self):
        """Whatever is suggested, in whatever mode, nothing reaches the motors while nobody holds the button, even where he may drive himself."""
        c = self.c
        c.cfg.selfdrive.steer, c.cfg.selfdrive.model, c.selfdrive.memory = True, "gnm", None
        moves = []
        for name in ("start", "start_one", "move"):
            setattr(c.drive, name, lambda *a, **k: moves.append(a))
        c.handle(f"/selfdrive route {ROUTE}")
        c.handle("/selfdrive on")
        for mode in ("/drive on", "/drive off", "/pause"):
            c.handle(mode)
            for _ in range(20):
                self.assertIsNone(c.selfdrive.suggest({"model": "gnm", "route": ROUTE, "left": 1, "right": 1, "stamp": c.selfdrive.stamp()}))
                self.assertIsNotNone(c.selfdrive.current())
                time.sleep(0.005)
        c.cfg.selfdrive.model = "memory"
        for _ in range(20):
            c.selfdrive.remember(ROUTE, memory_says(c.selfdrive._clock()))
            self.assertIsNotNone(c.selfdrive.current())
            time.sleep(0.005)
        self.assertEqual(moves, [])
        self.assertFalse(c.drive.moving)

    def test_there_is_one_way_from_self_driving_to_the_wheels(self):
        """Fails when somebody makes another one, so that it is decided on purpose: a numbered and timed message from somebody who holds the button
        (driveorder.py), then Controller.self_move, then the same manual() as for a hand."""
        sources = {p.name: p.read_text() for p in BASE.glob("*.py")}
        used = lambda pattern: {name: n for name, text in sources.items() if (n := len(re.findall(pattern, text)))}
        self.assertEqual(used(r"\.self_move\("), {"driveorder.py": 1})
        self.assertEqual(used(r"\.along\("), {"bob.py": 1})
        self.assertEqual(used(r"manual\(.*himself=True"), {"bob.py": 1})
        self.assertRegex(sources["driveorder.py"], r"order\.move\(who, body, lambda: .*controller\.self_move\(")
        for name in ("selfdrive.py", "driver/retrace.py", "driver/route.py"):
            self.assertNotRegex((BASE / name).read_text(), r"import (hardware|bob|brain)|\.manual\(|drive\.(start|move|stop)|self_move\(", name)

    def test_he_may_not_drive_himself_unless_the_owner_put_it_in_his_settings_file(self):
        self.assertFalse(config.Config().selfdrive.steer)
        self.assertFalse(tomllib.loads((BASE / "config.toml").read_text())["selfdrive"]["steer"])
        self.assertNotIn(("selfdrive", "steer"), config.LIVE_SETTINGS)
        self.assertFalse(self.c.cfg.selfdrive.steer)
        self.c.handle("/set selfdrive.steer true")
        self.assertFalse(self.c.cfg.selfdrive.steer)

    def test_only_the_recorder_and_the_screens_read_a_suggestion(self):
        """Fails when somebody connects suggestions to anything else, so that it is decided on purpose."""
        self.assertFalse([n for n, v in vars(self.c.selfdrive).items() if v is self.c.drive or v is self.c])
        self.assertFalse([n for n, v in vars(self.c.selfdrive.memory).items() if v is self.c.drive or v is self.c])
        uses = {}
        for path in BASE.glob("*.py"):
            for line in path.read_text().splitlines():
                if re.search(r"selfdrive\.(current|status|suggest)\(|sd\.suggest\(", line):
                    uses.setdefault(path.name, []).append(line.strip())
        self.assertEqual({k: len(v) for k, v in uses.items()}, {"bob.py": 1, "stream.py": 1, "appapi.py": 1}, uses)
        self.assertTrue(uses["bob.py"][0].startswith("suggestion=lambda"))

    def test_claude_has_no_tool_for_it(self):
        self.assertNotIn("selfdrive", (BASE / "brain.py").read_text().lower())
        self.assertNotIn("selfdrive", json.dumps([t.get("name", "") for t in self.c.brain.tools] if hasattr(self.c.brain, "tools") else []))

    def test_what_was_suggested_is_kept_with_what_was_done(self):
        c = self.c
        n = [0]

        def picture():
            n[0] += 1
            return b"\xff\xd8" + str(n[0]).encode()
        c.recorder.folder, c.recorder._picture, c.recorder.cfg.fps = self.folder / "new", picture, 20
        c.audio.say = lambda text: ""
        c.cfg.selfdrive.model = "gnm"
        c.handle(f"/selfdrive route {ROUTE}")
        c.handle("/selfdrive on")
        c.handle("/record on 1")
        c.drive.start(0.5, 0.5, 1.0)
        c.selfdrive.suggest({"model": "gnm", "route": ROUTE, "left": 0.2, "right": 0.4, "stamp": c.selfdrive.stamp()})
        time.sleep(0.3)
        c.handle("/record off")
        self.assertTrue(c.recorder.wait(3))
        rows = [json.loads(line) for line in (c.recorder.folder / c.recorder.name / "frames.jsonl").read_text().splitlines()]
        self.assertIn({"model": "gnm", "left": 0.2, "right": 0.4, "at": 0}, [r.get("suggested") for r in rows])

    def test_off_in_the_settings_means_off(self):
        self.assertFalse(config.Config().selfdrive.enabled)
        self.c.selfdrive = None
        self.assertIn("off", self.c.handle("/selfdrive on"))


class HoldingTheButton(Case):
    """Somebody holds "Hold to let him drive" in the app. This is the real Controller with pretend wheels; what memory says is put in by hand."""

    def setUp(self):
        super().setUp()
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        cfg = config.Config()
        cfg.stream.enabled, cfg.selfdrive.enabled, cfg.selfdrive.steer = False, True, True
        self.c = c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(c.shutdown)
        c.local_config = self.folder / "config.local.toml"
        self.events = []
        c.timeline = SimpleNamespace(record=lambda kind, **kw: self.events.append(kw) if kind == "self_drive" else None)
        self.clock, self.sd = Clock(), c.selfdrive
        self.sd.recordings, self.sd._clock, self.sd.memory, self.sd.checker = self.folder, self.clock, None, None
        record(self.folder)
        self.order, self.n, self.moves = driveorder.DriveOrder(self.clock), 0, []
        start = c.drive.start
        c.drive.start = lambda *a: self.moves.append(a) or start(*a)
        c.handle(f"/selfdrive route {ROUTE}")
        self.assertIn("hold the button", c.handle("/selfdrive on"))
        self.says()

    def says(self, **kw):
        self.sd.remember(ROUTE, memory_says(self.clock.t, **kw))

    def sends(self, body, who="device Pixel", by="app:adam", run="a", age=0.0):
        self.n += 1
        return driveorder.handle(self.order, self.c, who, by, {"left": 0, "right": 0, "s": f"{who} {run}", "n": self.n, "sent": self.clock.t - age, **body})

    def hold(self, press=1, **kw):
        """One message from a phone with a thumb on the button. Returns why he stopped ("" = he drives)."""
        moves = len(self.moves)
        reply = self.sends({"self": press}, **kw)
        why = reply.get("over") or reply.get("refused") or ""
        self.assertEqual((len(self.moves) > moves, self.c.drive.moving), (not why, not why), why)          # he moves only when nothing is wrong
        return why

    def test_he_drives_as_memory_says_and_only_for_a_moment(self):
        self.assertEqual(self.hold(), "")
        self.assertEqual(self.moves, [(0.5, 0.3, driveorder.MOVE_S)])
        time.sleep(driveorder.MOVE_S + 0.1)
        self.assertFalse(self.c.drive.moving)                                 # nothing more came: he stands still
        self.says(left=0.2, right=0.6)
        self.assertEqual(self.hold(), "")
        self.assertEqual(self.moves[-1][:2], (0.2, 0.6))

    def test_not_unless_the_owner_allowed_it(self):
        self.c.cfg.selfdrive.steer = False
        self.assertIn("steer", self.hold())
        self.c.cfg.selfdrive.steer = True
        self.assertNotEqual(self.hold(), "")                                  # that press is over
        self.assertEqual(self.hold(2), "")

    def test_letting_go_stops_him_and_a_message_that_comes_later_cant_start_him(self):
        self.hold()
        late = {"self": 1, "n": self.n + 1}
        self.n += 1
        self.assertEqual(self.sends({})["output"], "")                        # the stop
        self.assertFalse(self.c.drive.moving)
        self.assertEqual(self.sends(late)["refused"], "order")
        self.assertNotEqual(self.hold(), "")                                  # nor one with a newer number, for the same press
        self.assertFalse(self.c.drive.moving)
        self.assertEqual(self.hold(2), "")
        self.assertEqual(self.sd.stopped, "")

    def test_a_late_message_or_one_without_numbers_moves_nothing(self):
        for body, why in (({"self": 1, "s": None}, "update"), ({"self": 1, "n": -1}, "update"), ({"self": 1, "sent": None}, "clock")):
            self.assertEqual(self.sends(body)["refused"], why)
        self.assertEqual(self.sends({"self": 1}, age=1.0)["refused"], "late")
        for press in (True, -1, 1.5, "1", [1], {}):
            self.assertIsNone(self.sends({"self": press}), press)
        self.assertEqual(self.moves, [])
        self.assertEqual(self.sends({"self": None})["output"], "")            # (no press at all, and no speeds: a stop)

    def test_once_he_stops_by_himself_that_press_is_over(self):
        for i, why in enumerate(("lost", "end", "stuck", "blocked"), 1):
            self.says()
            self.assertEqual(self.hold(i), "", why)
            self.says(why=why, left=0, right=0, arrived=why == "end")
            self.assertEqual(self.hold(i), selfdrive.WHY[why])
            self.assertEqual(self.sd.status()["stopped"], selfdrive.WHY[why])
            self.says()                                                       # it is fine again, and the thumb is still on the button
            for _ in range(3):
                self.assertEqual(self.hold(i), selfdrive.WHY[why])

    def test_without_a_fresh_picture_he_stops(self):
        self.hold()
        self.clock.t += self.c.cfg.selfdrive.expire_s + 0.05
        self.assertIn("can't see", self.hold())
        self.sd.remember(ROUTE, None, "there is no picture from the camera")
        self.assertIn("no picture", self.hold(2))

    def test_only_memory_can_drive_him(self):
        for model in ("gnm", "vint"):
            self.c.cfg.selfdrive.model = model
            self.assertIsNone(self.sd.suggest({"model": model, "route": ROUTE, "left": 1, "right": 1, "stamp": self.sd.stamp()}))
            self.assertIn("only Memory", self.hold(self.n + 1))
        self.assertEqual(self.moves, [])

    def test_the_emergency_stop(self):
        self.hold()
        self.c.handle("/estop", by="app:Kai", role="dashboard")
        self.c.handle("/clear")                                               # so quickly that no message came in between
        self.assertIn("emergency stop", self.hold())                          # the thumb never left the button: he stays where he is
        self.c.handle("/estop")
        self.assertIn("emergency stop", self.hold(2))
        self.c.handle("/clear")
        self.assertEqual(self.hold(3), "")

    def test_a_stop_or_a_hand_on_the_stick_from_anybody_ends_it(self):
        ways = (lambda: self.sends({}, who="device Tablet", by="app:Kai"), lambda: self.sends({"left": 0.4, "right": 0.4}, who="web Kai", by="Kai"),
                lambda: self.c.manual(0.3, 0.3, 0.1), lambda: self.c.manual(-0.3, -0.3, 0.1, by="app:Kai"),
                lambda: self.c.handle("/selfdrive off", by="x", role="viewer"))
        for i, way in enumerate(ways, 1):
            self.assertEqual(self.hold(i), "", i)
            way()
            self.assertEqual(self.sends({"self": i}).get("over"), {1: "somebody stopped him", 5: "self-driving was switched off"}.get(i, "somebody took over the driving"))
            self.c.drive.stop()
        self.assertIn("self-driving is off", self.hold(9))

    def test_when_two_people_press_the_last_one_counts_and_both_can_stop_him(self):
        self.assertEqual(self.hold(), "")
        kai = dict(who="device Tablet", by="app:Kai")
        self.assertEqual(self.hold(1, **kai), "")
        self.assertIn("somebody else pressed", self.sends({"self": 1})["over"])
        self.says()
        self.assertEqual(self.hold(1, **kai), "")
        self.sends({})                                                        # the first one lets go
        self.assertFalse(self.c.drive.moving)
        self.assertIn("stopped", self.hold(1, **kai))

    def test_any_stop_at_all_ends_it_with_the_thumb_still_on_the_button(self):
        import blelink
        c = self.c
        ways = {"a voice": lambda: c.voice_command("Bob, stop!"), "/pause": lambda: c.handle("/pause", by="Kai", role="operator"),
                "Bluetooth": lambda: blelink.BleCore._do(SimpleNamespace(ctrl=c), "S", "S", "Tablet"), "the console, a controller...": c.drive.stop}
        for i, (name, stop) in enumerate(ways.items(), 1):
            self.assertEqual(self.hold(i), "", name)
            self.assertEqual(self.hold(i), "", name)
            stop()
            for _ in range(2):
                self.assertEqual(self.hold(i), "somebody stopped him", name)
        start = c.drive.start                                                 # and one that comes in the very moment the wheels start
        c.drive.start = lambda *a: (c.drive.stop(), start(*a))[1]
        self.assertEqual(self.sends({"self": 9})["over"], "somebody stopped him")
        self.assertFalse(c.drive.moving)

    def test_the_log_says_whether_it_was_let_go_or_somebody_else_stopped_him(self):
        ended = lambda: [e["why"] for e in self.events if e["action"] == "stopped"]
        for press, who in ((1, "device Pixel"), (2, "device Tablet")):
            self.hold(press)
            self.sends({}, who=who)
            self.assertFalse(self.sd.holding())
            until(lambda: len(ended()) == press)
        self.assertEqual(ended(), ["the button was let go", "somebody stopped him"])

    def test_a_press_that_isnt_allowed_or_is_over_disturbs_nobody(self):
        from profiles import Profiles
        path = self.folder / "profiles.toml"
        path.write_text('[person.Kai]\ndeny = ["drive"]\n')
        self.c.profiles = Profiles(path, "adam")
        self.assertEqual(self.hold(), "")
        self.assertIn("isn't allowed", self.sends({"self": 1}, who="device Tablet", by="app:Kai")["over"])
        self.assertEqual((self.c.drive.moving, self.sd.holding(), self.sd.stopped), (True, True, ""))
        self.assertEqual(self.hold(), "")
        self.sends({"left": 0.4, "right": 0.4}, who="device Sam", by="app:sam")          # Sam takes over with the stick...
        self.assertIn("took over", self.sends({"self": 1})["over"])
        self.assertTrue(self.c.drive.moving)                                             # ...and isn't stopped by the thumb that is still on the button
        self.assertEqual(self.moves[-1][:2], (0.4, 0.4))

    def test_two_things_never_steer_at_once(self):
        c = self.c
        c.controls.auto = True
        self.assertIn("AI thinking", self.hold(1))
        c.controls.auto = False
        c.handle("/motion off")
        self.assertIn("/motion on", self.hold(2))
        c.handle("/motion on")
        c.follower = SimpleNamespace(active=True, stop=lambda why: None)
        self.assertIn("busy", self.hold(3))
        c.follower.active = False
        self.assertEqual(self.hold(4), "")

    def test_the_persons_profile_counts(self):
        from profiles import Profiles
        path = self.folder / "profiles.toml"
        path.write_text('[person.Kai]\ndeny = ["drive"]\n[person.sam]\nmax_speed = 0.4\n')
        self.c.profiles = Profiles(path, "adam")
        self.assertIn("isn't allowed", self.hold(1, who="device Tablet", by="app:Kai"))
        asked = []
        self.says(steer=lambda cap: asked.append(cap) or (0.5, 0.25))
        self.assertEqual(self.hold(1, who="device Sam", by="app:sam"), "")
        self.assertAlmostEqual(asked[0], 0.4)                                 # memory steers for the speed this person really has...
        left, right, _ = self.moves[-1]
        self.assertAlmostEqual(left * self.c.drive.speed_cap, 0.5 * 0.4)      # ...and the wheels get no more than that
        self.assertAlmostEqual(right * self.c.drive.speed_cap, 0.25 * 0.4)

    def test_the_distance_sensor_ends_it(self):
        near = [None]
        self.c.drive.ranger = SimpleNamespace(too_close=lambda: near[0])
        self.assertEqual(self.hold(), "")
        near[0] = 14.0
        self.assertIn("14 cm", self.sends({"self": 1})["over"])
        self.assertFalse(self.c.drive.moving)
        near[0] = None
        self.assertIn("14 cm", self.sends({"self": 1})["over"])
        self.assertEqual(self.hold(2), "")
        near[0] = 9.0                                                         # it comes while he moves: the reflex stops him between two messages
        until = time.monotonic() + 1
        while self.c.drive.moving and time.monotonic() < until:
            time.sleep(0.01)
        near[0] = None
        self.assertIn("9 cm", self.sends({"self": 2})["over"])

    def test_a_connection_that_comes_back_doesnt_start_him(self):
        self.hold()
        self.clock.t += selfdrive.HELD_S + 0.1
        self.says()
        self.assertFalse(self.sd.holding())
        self.assertIn("connection", self.sends({"self": 1})["over"])
        self.assertEqual(self.hold(2), "")

    def test_a_stop_that_comes_while_he_is_being_started_wins(self):
        entered, go_on, manual = threading.Event(), threading.Event(), self.c.manual

        def slow(*a, **kw):
            entered.set()
            go_on.wait(5)
            return manual(*a, **kw)
        self.c.manual = slow
        self.n = 10
        move = threading.Thread(target=lambda: self.sends({"self": 1, "n": 8}))
        move.start()
        self.assertTrue(entered.wait(5))
        stop = threading.Thread(target=lambda: self.sends({"n": 9}))
        stop.start()
        time.sleep(0.05)
        go_on.set()
        move.join(5)
        stop.join(5)
        self.assertFalse(self.c.drive.moving)
        self.assertFalse(self.sd.holding())

    def test_what_happened_is_written_down(self):
        self.hold()
        self.assertTrue(self.sd.status()["holding"])
        self.says(why="lost", at=7)
        self.hold()
        until(lambda: len(self.events) > 1)
        self.assertEqual(sorted(self.events, key=lambda e: e["action"]), [
            {"action": "started", "route": ROUTE, "by": "app:adam", "at": 3, "of": 20},
            {"action": "stopped", "route": ROUTE, "why": selfdrive.WHY["lost"], "at": 7, "of": 20}])
        self.assertFalse(self.sd.status()["holding"])
        json.dumps(self.sd.status())
        self.assertIn("doesn't recognise", self.c.handle("/selfdrive"))

    def test_a_recording_says_that_he_drove_himself_and_where_he_thought_he_was(self):
        c, n = self.c, [0]

        def picture():
            n[0] += 1
            return b"\xff\xd8" + str(n[0]).encode()
        c.recorder.folder, c.recorder._picture, c.recorder.cfg.fps = self.folder / "new", picture, 20
        c.audio.say = lambda text: ""
        c.handle("/record on 1")
        self.hold()
        time.sleep(0.3)
        c.handle("/record off")
        self.assertTrue(c.recorder.wait(3))
        rows = [json.loads(line) for line in (c.recorder.folder / c.recorder.name / "frames.jsonl").read_text().splitlines()]
        info = json.loads((c.recorder.folder / c.recorder.name / "info.json").read_text())
        self.assertEqual((info["fov_deg"], info["least_power"]), (c.cfg.camera.fov_deg, c.drive.cfg.dc_min_duty if c.drive.cfg.type == "dc" else 0))
        self.assertEqual({r["by"] for r in rows if r["left"]}, {"self"})
        self.assertEqual(rows[0]["suggested"], {"model": "memory", "left": 0.5, "right": 0.3, "at": 3, "why": "", "alike": 0.8, "off": 0.0, "beside": 0.0})
        time.sleep(1.0)
        c.manual(0.3, 0.3, 0.1)
        self.assertEqual(c._steering(), "hand")


@unittest.skipUnless(HAVE_CV2, "needs OpenCV")
class InTheMadeUpRoom(Case):
    """All of it together: pictures of a made-up room, Bob's memory, the button's messages, the real Controller, and a pretend Bob who does as the
    wheels are told. In pretend time, so it takes a moment."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.room, cls.recordings = Room(), Path(tmp.name)
        cls.went = drive_by_hand(cls.room, cls.recordings, ROUTE)

    def begin(self, **start):
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        self.room.thing = None
        cfg = config.Config()
        cfg.stream.enabled, cfg.selfdrive.enabled, cfg.selfdrive.steer, cfg.camera.fov_deg = False, True, True, FOV
        cfg.drive.type, cfg.drive.dc_min_duty = "dc", LEAST
        self.c = c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(c.shutdown)
        self.addCleanup(setattr, c, "drive", c.drive)
        self.robot = robot = Robot(self.room, **start)
        c.drive = PretendWheels(robot, cfg.drive)
        clock = lambda: 1000 + robot.t
        sd = c.selfdrive
        sd.recordings, sd._clock, sd.memory._clock = self.recordings, clock, clock
        sd.memory._picture, sd.memory.begin = robot.picture, lambda: None
        self.order, self.n = driveorder.DriveOrder(clock), 0
        c.handle(f"/selfdrive route {ROUTE}")
        c.handle("/selfdrive on")
        for _ in range(5):                                                    # he learns the route, and sees where he is
            sd.memory.step()
            robot.pass_time(0.2)

    def message(self, body):
        self.n += 1
        return driveorder.handle(self.order, self.c, "device Pixel", "app:adam", {"left": 0, "right": 0, "s": "a", "n": self.n, "sent": 1000 + self.robot.t, **body})

    def hold(self, seconds=60.0, press=1) -> str:
        """A thumb on the button for so long. Returns why he stopped by himself, or ""."""
        until, look, send = self.robot.t + seconds, 0.0, 0.0
        while self.robot.t < until:
            if self.robot.t >= look:
                self.c.selfdrive.memory.step()
                look = self.robot.t + 0.2
            if self.robot.t >= send:
                if over := self.message({"self": press}).get("over"):
                    return over
                send = self.robot.t + 0.25
            self.robot.pass_time(0.05)
        return ""

    def test_from_the_beginning_to_the_end(self):
        for start in (dict(), dict(x=6, heading=-6, grip=20, pull=4, light=0.7)):
            self.begin(**start)
            self.assertEqual(self.hold(), selfdrive.WHY["end"], start)
            self.assertLess(off_the_way(self.went[-8:], self.robot.x, self.robot.z), 8, start)
            self.assertFalse(self.robot.moving)

    def test_letting_go_on_the_way_and_pressing_again(self):
        self.begin()
        self.assertEqual(self.hold(4), "")
        self.assertTrue(self.robot.moving)
        self.message({})
        at = self.robot.z
        self.robot.pass_time(0.2)
        self.robot.pass_time(2.0)
        self.assertLess(self.robot.z - at, 3)
        self.assertGreater(at, 20)
        self.assertEqual(self.hold(press=2), selfdrive.WHY["end"])

    def test_something_in_the_way(self):
        self.begin()
        self.room.thing = (-4, 105, 30, 40, 40)
        self.assertIn(self.hold(), (selfdrive.WHY["blocked"], selfdrive.WHY["lost"]))
        self.assertLess(self.robot.z, 90)
        self.room.thing = None
        for _ in range(6):
            self.robot.pass_time(0.2)
            self.c.selfdrive.memory.step()
        self.assertEqual(self.hold(press=2), selfdrive.WHY["end"])

    def test_picked_up_and_put_in_another_room(self):
        self.begin()
        self.assertEqual(self.hold(3), "")
        self.robot.room = Room(seed=5)
        self.assertEqual(self.hold(), selfdrive.WHY["lost"])

    def test_he_learns_from_his_other_drives_along_the_same_way(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder, done = Path(tmp), {"ended": "stopped by app:adam", "fov_deg": FOV}
            for name, room, notes, kw in ((ROUTE, self.room, done, {}), ("2026-12-20_110000", self.room, done, dict(x=8)), ("2026-12-20_110100", Room(seed=6), done, {}),
                                          ("2026-12-20_110200", self.room, {"fov_deg": FOV}, {}),                     # (still being recorded)
                                          ("2026-12-20_110300", self.room, {**done, "fov_deg": 60.0}, {}), ("2026-12-20_110400", self.room, done, dict(x=-8))):
                drive_by_hand(room, folder, name, **kw)
                (folder / name / "info.json").write_text(json.dumps(notes))

            def learn(**cfg):
                sd = SelfDrive(config.SelfDriveConfig(enabled=True, **cfg), folder, picture=Robot(self.room).picture, wheels=lambda: (0.0, 0.0, LEAST, 0.8), fov=FOV)
                sd.set_route(ROUTE)
                sd.memory.begin = lambda: None
                sd.start()
                sd.memory.step()
                for t in threading.enumerate():
                    if t.name == "self-drive-learn":
                        t.join(30)
                return sd
            with self.assertLogs("bob.selfdrive", "INFO") as logs:
                sd = learn()
            self.assertEqual(sd.status()["drives"], 3)
            self.assertIn("knows from 3 drives", sd.describe())
            self.assertIn("(also 2026-12-20_110400, 2026-12-20_110000)", logs.output[-1])
            sd.stop()
            self.assertEqual(sd.status()["drives"], 0)
            self.assertEqual(learn(extra_drives=1).drives, 2)
            sd = learn(extra_drives=0)
            self.assertEqual((sd.drives, sd.memory.guide.route.more), (1, []))

    def test_route_tags_are_named_and_a_moved_one_is_said_once(self):
        room = Room(2, wide=640, tags=[(101, -40, 95, 15), (102, 45, 150, 15)])
        room.furniture = []
        with tempfile.TemporaryDirectory() as tmp:
            drive_by_hand(room, Path(tmp), ROUTE)
            bob = Robot(room)
            sd = SelfDrive(config.SelfDriveConfig(enabled=True, extra_drives=0), Path(tmp), picture=bob.picture, wheels=lambda: (0.0, 0.0, LEAST, 0.8), fov=FOV)
            sd.memory.begin = lambda: None
            sd.set_route(ROUTE)
            sd.start()

            def look(times):
                for _ in range(times):
                    sd.memory.step()
                return sd.status()["suggestion"]
            self.assertEqual((s := look(6))["marks"], [101, 102])
            self.assertEqual(s["moved"], [])
            bob.room = Room(2, wide=640, tags=[(101, -40, 95, 15), (102, 15, 150, 15)])
            bob.room.furniture = []
            with self.assertLogs("bob.selfdrive", "INFO") as logs:
                s = look(8)
            self.assertEqual((s["marks"], s["moved"]), ([101], [102]))
            self.assertEqual(sum("tag 102 isn't where" in line for line in logs.output), 1)
            json.dumps(sd.status())

    def test_he_doesnt_learn_while_somebody_lets_him_drive(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in (ROUTE, "2026-12-20_110000"):
                drive_by_hand(self.room, Path(tmp), name)
                (Path(tmp) / name / "info.json").write_text('{"ended": "x"}')
            sd = SelfDrive(config.SelfDriveConfig(enabled=True), Path(tmp), picture=Robot(self.room).picture, wheels=lambda: (0.0, 0.0, LEAST, 0.8), fov=FOV)
            held = [True]
            sd.holding, sd.memory.begin = lambda: held[0], lambda: None
            sd.set_route(ROUTE)
            sd.start()
            sd.memory.step()
            time.sleep(0.5)
            self.assertEqual(sd.drives, 1)
            thread = next(t for t in threading.enumerate() if t.name == "self-drive-learn")
            held[0] = False
            thread.join(30)
            self.assertEqual(sd.drives, 2)

    def test_the_thread_that_does_the_looking(self):
        robot, broken = Robot(self.room), [False]

        def picture():
            if broken[0]:
                raise RuntimeError("the camera fell off")
            return robot.picture()
        sd = SelfDrive(config.SelfDriveConfig(enabled=True), self.recordings, picture=picture, wheels=lambda: (0.0, 0.0, LEAST, 0.8), fov=FOV)
        self.addCleanup(sd.memory.close)

        def wait(done):
            until = time.monotonic() + 10
            while not done() and time.monotonic() < until:
                time.sleep(0.02)
            self.assertTrue(done(), sd.status())
        self.assertIsNone(sd.set_route(ROUTE))
        self.assertIsNone(sd.start())
        wait(lambda: (sd.current() or {"why": "?"})["why"] == "")
        self.assertEqual(sd.status()["suggestion"]["at"], 0)
        with self.assertLogs("bob.selfdrive", "WARNING") as logs:
            broken[0] = True
            wait(lambda: "fell off" in sd.status()["note"])
        self.assertEqual(len(logs.records), 1)
        sd.stop()
        wait(lambda: sd.memory.guide is None)                                 # and the pictures of the route are forgotten
        self.assertIsNone(sd.current())


class PretendWheels:
    """Stands in for hardware.Drive: the robot in the made-up room does as it is told."""
    mecanum, stop_reason, speed_cap, sim = False, "", 0.8, True

    def __init__(self, robot, cfg):
        self.robot, self.cfg, self.estop, self.stops = robot, cfg, threading.Event(), 0

    @property
    def moving(self):
        return self.robot.moving

    @property
    def command(self):
        return (*self.robot.wheels, 0.0)

    def start(self, left, right, seconds):
        self.robot.drive(left, right, seconds)
        return True

    def stop(self):
        self.robot.stop()
        self.stops += 1


@unittest.skipUnless(HAVE_OPENSSL, "needs openssl")
class OverTheNetwork(Case):
    """The real server, the real program's connection, a real certificate."""

    def setUp(self):
        super().setUp()
        import stream
        cfg = config.StreamConfig()
        cfg.host, cfg.port, cfg.https_port, cfg.bonjour, cfg.fps = "127.0.0.1", 0, 0, False, 1000
        self.shade = 0
        self.srv = stream.StreamServer(cfg, SimpleNamespace(capture_jpeg=self.capture), base=self.folder)
        self.calls = []
        self.sd = SelfDrive(config.SelfDriveConfig(enabled=True, model="gnm", expire_s=5), self.folder / "recordings")
        refuse = lambda *a, **k: self.calls.append(a) or ""
        self.srv.controller = SimpleNamespace(selfdrive=self.sd, handle=refuse, manual=refuse, self_move=refuse, estop=refuse, cfg=config.Config(),
                                              drive=SimpleNamespace(stop=lambda: self.calls.append("stop")))
        self.srv.status = lambda: {"mode": "AUTO"}
        self.srv.start()
        self.addCleanup(self.srv.stop)
        self.port = self.srv._httpsd.server_address[1]
        self.camera = True

    def capture(self):
        self.shade = (self.shade + 1) % 250
        return (jpeg(self.shade) if HAVE_PICTURES else b"\xff\xd8" + bytes([self.shade])) if self.camera else None

    def paired(self) -> Link:
        link = Link("127.0.0.1", self.port)
        self.addCleanup(link.close)
        link.pair(appapi.show_code(self.srv.pairing.new_code("adam", driver=True)).lower(), "ThinkCentre")
        return link

    def switch_on(self, **kw):
        record(self.folder / "recordings", **kw)
        self.assertIsNone(self.sd.set_route(ROUTE))
        self.assertIsNone(self.sd.start())

    def test_it_pairs_looks_and_suggests(self):
        link = self.paired()
        self.assertEqual(self.srv.devices.listing()[0]["driver"], True)
        self.assertIn("only look and suggest", self.srv.devices.describe()[0])
        self.assertFalse(link.state()["on"])
        self.assertTrue(self.sd.connected())
        self.assertIsNone(link.picture())                                   # the camera is not shown while it is off
        with self.assertRaises(LinkError):
            link.route_picture(ROUTE, 0)
        self.switch_on()
        picture, stamp = link.picture()
        self.assertTrue(picture.startswith(b"\xff\xd8"))
        self.assertEqual(link.route_picture(ROUTE, 1), b"\xff\xd85")
        reply = link.suggest({"model": "gnm", "route": ROUTE, "left": 0.5, "right": 0.5, "at": 1, "stamp": stamp})
        self.assertTrue(reply["taken"], reply)
        self.assertEqual(self.sd.status()["suggestion"]["words"], "straight on")
        self.assertEqual(self.calls, [])

    def test_everything_else_is_refused(self):
        """The one that matters most: a driving computer that was taken over can't drive, stop, talk, look at settings or change anything."""
        link = self.paired()
        self.switch_on()
        asked = [("GET", p) for p in ("/status", "/me", "/people", "/snapshot", "/stream", "/admin/profiles", "/admin/settings", "/admin/devices",
                                     "/admin/routines", "/admin/history", "/nope", "/driverx", "/")]
        asked += [("POST", p) for p in ("/drive", "/cmd", "/ble", "/pin", "/switch", "/lock", "/nickname", "/admin/profiles", "/admin/settings",
                                        "/admin/devices", "/admin/routines", "/admin/pin")]
        for method, path in asked:
            body = {"left": 1, "right": 1, "self": 1, "cmd": "/resume", "person": "adam", "pin": "1234"} if method == "POST" else None
            self.assertEqual(link.request(method, path, body)[0], 403, (method, path))
        for path in ("/driver/drive", "/driver/route/../../status", "/driver/"):
            self.assertIn(link.request("GET", path)[0], (200 if path == "/driver/" else 404, 403), path)
        self.assertEqual(self.calls, [])
        ident = self.srv.devices.listing()[0]["name"]
        self.assertIsNone(self.srv.devices.ble_key(ident))
        self.assertIsNone(self.srv.devices.set_shared(ident, True))
        self.assertTrue(self.srv.devices.is_driver(ident))

    def test_a_code_for_a_person_is_not_kept_by_the_program(self):
        link = Link("127.0.0.1", self.port)
        self.addCleanup(link.close)
        with self.assertRaisesRegex(LinkError, "/pair driver"):
            link.pair(self.srv.pairing.new_code("adam"), "ThinkCentre")
        self.assertEqual(self.srv.devices.listing(), [])

    def test_a_wrong_code_and_a_removed_computer(self):
        stranger = Link("127.0.0.1", self.port)
        self.addCleanup(stranger.close)
        with self.assertRaises(LinkError):
            stranger.pair("WRONGWRONG12", "x")
        link = self.paired()
        self.srv.devices.remove(self.srv.devices.listing()[0]["name"])
        with self.assertRaises(Unpaired):
            link.state()

    def test_nothing_is_sent_to_a_stranger(self):
        link = self.paired()
        link.close()
        link.fingerprint = "ab" * 32
        before = dict(self.srv._seen_users)
        with self.assertRaisesRegex(LinkError, "not the Bob"):
            link.state()
        self.assertEqual(self.srv._seen_users, before)

    def test_the_connection_is_remembered_privately(self):
        link, path = self.paired(), self.folder / "home" / "link.json"
        link.save(path)
        self.assertEqual(oct(path.stat().st_mode)[-3:], "600")
        again = Link.load(path)
        self.addCleanup(again.close)
        self.assertFalse(again.state()["on"])
        path.write_text("{")
        with self.assertRaisesRegex(LinkError, "pair again"):
            Link.load(path)
        with self.assertRaisesRegex(LinkError, "not paired yet"):
            Link.load(self.folder / "none.json")

    def test_bad_suggestions_over_the_network(self):
        link = self.paired()
        self.switch_on()
        stamp = link.picture()[1]
        self.assertEqual(link.request("POST", "/driver/suggest", {"left": 2, "right": 0, "stamp": stamp})[0], 400)
        self.assertEqual(link.request("POST", "/driver/suggest", {"left": float("nan"), "right": 0, "stamp": stamp})[0], 400)
        self.assertEqual(link.request("GET", "/driver/route?name=x&n=zzz")[0], 400)
        self.assertEqual(link.request("GET", f"/driver/route?name=../{ROUTE}&n=0")[0], 404)

    @unittest.skipUnless(HAVE_PICTURES, "needs numpy and Pillow")
    def test_the_whole_program_with_the_model_switched_while_it_runs(self):
        link = self.paired()
        self.switch_on(picture=lambda i: jpeg(i * 8))
        said, seen = [], []
        ready = {n: PretendModel(n) for n in ("gnm", "vint")}
        d = Driver(link, ready, sleep=lambda s: None, say=said.append)

        def stop():
            s = self.sd.current()
            if s is not None:
                seen.append(s["model"])
                if seen.count("gnm") == 3:
                    self.sd.cfg.model = "vint"
            if seen.count("vint") == 3:
                self.sd.stop()
            return seen.count("vint") >= 3 and "waiting" in said[-1]
        t = time.monotonic()
        d.forever(stop=lambda: stop() or time.monotonic() - t > 20)
        self.assertEqual((seen[:3], seen[-1]), (["gnm"] * 3, "vint"))
        self.assertTrue(any("GNM" in s for s in said) and any("ViNT" in s for s in said), said)
        self.assertIsNone(d.nav)                                            # and the route's pictures are forgotten when it is switched off
        self.assertEqual(self.calls, [])


if HAVE_PICTURES:
    class PretendModel:
        """Knows how far each route picture is by its brightness, and steers for it: brighter = further along."""
        engine = "pretend"

        def __init__(self, name="gnm", side=0.0, far=0.0):
            self.name, self.side, self.far, self.asked = name, side, far, []

        def run(self, past, goals):
            now = float(past[-3:].mean())
            self.asked.append(len(goals))
            away = np.array([abs(float(g.mean()) - now) * 10 + self.far for g in goals])
            points = np.zeros((len(goals), 5, 4), np.float32)
            points[:, :, 0], points[:, :, 1] = np.arange(1, 6), self.side * np.arange(1, 6)
            return away, points


@unittest.skipUnless(HAVE_PICTURES, "needs numpy and Pillow")
class Following(Case):
    def test_pictures_are_prepared_the_way_the_makers_do(self):
        out = models.prepare(jpeg(128))
        self.assertEqual((out.shape, out.dtype), ((3, 64, 85), np.float32))
        want = (128 / 255 - np.array([0.485, 0.456, 0.406])) / np.array([0.229, 0.224, 0.225])
        np.testing.assert_allclose(out.mean((1, 2)), want, atol=0.02)

    def test_points_ahead_become_gentle_arcs(self):
        w = models.wheels
        self.assertEqual(w((3, 0)), (1.0, 1.0))
        left, right = w((3, 0.5))                                            # y is to the left, so the right wheel does more
        self.assertLess(left, right)
        self.assertEqual(w((3, -0.5)), (right, left))
        self.assertEqual(w((0, 2))[0], 0.0)
        self.assertEqual(w((0.01, 0.01)), (0.0, 0.0))
        self.assertEqual(w((float("nan"), 1)), (0.0, 0.0))
        rng = np.random.default_rng(3)
        for x, y in rng.normal(0, 5, (500, 2)):
            self.assertTrue(all(0 <= v <= 1 for v in w((x, y))), (x, y))     # never backward, never faster than full

    def test_it_waits_for_enough_pictures_then_follows_to_the_end(self):
        shades = list(range(0, 240, 12))
        nav, model = models.Navigator([models.prepare(jpeg(s)) for s in shades]), PretendModel()
        seen = [nav.see(models.prepare(jpeg(s)), model) for s in range(0, 240, 4)]
        self.assertEqual(seen[:5], [None] * 5)
        places = [s["at"] for s in seen[5:]]
        self.assertEqual(places, sorted(places))
        self.assertTrue(seen[-1]["arrived"])
        self.assertEqual((seen[-1]["left"], seen[-1]["right"]), (0, 0))
        self.assertFalse(any(s["arrived"] for s in seen[5:-6]))
        self.assertLessEqual(max(model.asked), models.WINDOW)

    def test_a_model_that_answers_nonsense_suggests_nothing(self):
        nav, model = models.Navigator([models.prepare(jpeg(0))] * 5), PretendModel(far=float("nan"))
        self.assertEqual([nav.see(models.prepare(jpeg(0)), model) for _ in range(8)], [None] * 8)

    def test_the_model_always_gets_the_same_size_and_only_real_answers_come_back(self):
        m = models.Model.__new__(models.Model)
        sizes = []

        def run(feed):
            sizes.append((feed["obs_img"].shape, feed["goal_img"].shape))
            return np.arange(models.WINDOW, dtype=np.float32)[:, None], np.zeros((models.WINDOW, 5, 4), np.float32)
        m._run = run
        for n in (1, 4, models.WINDOW):
            d, p = m.run(np.zeros((18, 64, 85), np.float32), np.zeros((n, 3, 64, 85), np.float32))
            self.assertEqual((len(d), len(p)), (n, n))
        self.assertEqual(set(sizes), {((10, 18, 64, 85), (10, 3, 64, 85))})
        with self.assertRaises(ValueError):
            m.run(np.zeros((18, 64, 85), np.float32), np.zeros((11, 3, 64, 85), np.float32))

    def test_a_missing_model_says_how_to_get_it(self):
        with self.assertRaisesRegex(FileNotFoundError, "get-models"):
            models.Model("gnm", self.folder)

    def test_comparing_with_the_person_who_drove(self):
        bends = lambda t: (0.2, 0.5) if 2 <= t < 5 else (0.5, 0.5)
        a = record(self.folder, seconds=8, steer=bends, picture=lambda i: jpeg(i * 5))
        b = record(self.folder, "2026-12-20_102000", seconds=8, steer=bends, picture=lambda i: jpeg(i * 5 + 1))
        left, right = comparing.compare(b, a, PretendModel(side=0.2)), comparing.compare(b, a, PretendModel("vint", side=-0.2))
        self.assertEqual((left["turned the same way"], right["turned the same way"]), (100, 0))
        straight = comparing.compare(b, a, PretendModel())
        self.assertEqual((straight["kept straight"], straight["turned the same way"], straight["arrived"]), (100, 0, True))
        text = comparing.table([left, right], same=False)
        self.assertIn("GNM", text)
        self.assertNotIn("same recording", text)
        self.assertIn("same recording", comparing.table([left], same=True))
        with self.assertRaisesRegex(ValueError, "too short"):
            comparing.compare(record(self.folder, "2026-12-20_103000", seconds=1), a, PretendModel())

    @unittest.skipUnless(HAVE_CV2, "needs OpenCV")
    def test_memory_is_compared_too(self):
        room, names = Room(), (ROUTE, "2026-12-20_102000", "2026-12-20_103000")
        for name, where in zip(names, ({}, {"x": 2.0, "heading": 2.0}, {"x": 60.0, "heading": 120.0, "wanted": lambda t: 120})):      # the way, again, another
            drive_by_hand(room, self.folder, name, **where)
        route, again, elsewhere = (self.folder / n for n in names)
        (route / "info.json").write_text(json.dumps({"fov_deg": FOV, "least_power": LEAST}))
        r = comparing.compare(again, route, "memory")
        self.assertGreater(r["turned the same way"], 80, r)
        self.assertLess(r["stood still"], 10, r)
        self.assertTrue(r["arrived"], r)
        self.assertGreater(comparing.compare(elsewhere, route, "memory")["stood still"], 60)
        text = comparing.table([r], same=False)
        self.assertIn("Memory", text)
        out = io.StringIO()                                                   # and the command itself, on a computer without the models
        with contextlib.redirect_stdout(out):
            self.assertEqual(driver_main(["compare", str(again), str(route), "--models", str(self.folder / "none")]), 0)
        self.assertIn(text.splitlines()[1][:70], out.getvalue())
        self.assertIn("Going on without it", out.getvalue())


@unittest.skipUnless(HAVE_PICTURES, "needs numpy and Pillow")
class TheLoop(Case):
    class Bob:
        """A pretend connection."""
        def __init__(self):
            self.wish = {"on": True, "model": "gnm", "route": "r", "pictures": 4}
            self.sent, self.camera, self.down = [], True, False

        def state(self):
            if self.down:
                raise LinkError("can't reach Bob")
            return dict(self.wish)

        def route_picture(self, name, n):
            return jpeg(n * 40)

        def picture(self):
            return (jpeg(10), "1.0") if self.camera else None

        def suggest(self, body):
            self.sent.append(body)
            return self.state()

    def setUp(self):
        self.bob, self.clock, self.said = self.Bob(), Clock(), []
        self.d = Driver(self.bob, {"gnm": PretendModel()}, clock=self.clock, sleep=self.sleep, say=self.said.append)
        self.slept = []

    def sleep(self, s):
        self.slept.append(s)
        self.clock.t += s

    def go(self, steps):
        n = iter(range(steps))
        self.d.forever(stop=lambda: next(n, None) is None)

    def test_about_four_times_a_second_and_it_says_things_once(self):
        self.go(30)
        self.assertGreater(len(self.bob.sent), 20)
        self.assertAlmostEqual(max(self.slept), 0.25)
        self.assertEqual(len([s for s in self.said if "suggesting" in s]), 1)

    def test_a_gap_makes_it_look_afresh(self):
        self.go(10)
        before = len(self.bob.sent)
        self.bob.camera = False
        self.go(3)
        self.assertIn("the camera is off", self.said)
        self.bob.camera = True
        self.go(5)
        self.assertEqual(len(self.bob.sent), before)
        self.go(5)
        self.assertGreater(len(self.bob.sent), before)

    def test_switching_it_off_is_not_mistaken_for_the_camera(self):
        self.go(8)
        self.bob.camera = False                        # Bob shows no picture once it is off, and the program hears why just after
        self.bob.wish["on"] = False
        self.d.step({**self.bob.wish, "on": True})
        self.go(2)
        self.assertNotIn("the camera is off", self.said)
        self.assertIn("suggestions are off", self.said[-1])
        self.bob.wish["model"] = "memory"              # Bob does it himself: this computer has nothing to do
        self.go(2)
        self.assertIn("his own memory", self.said[-1])

    def test_it_keeps_trying_when_bob_is_away_and_stops_when_unpaired(self):
        self.bob.down = True
        self.go(4)
        self.assertIn("still trying", self.said[-1])
        self.assertEqual(len(self.said), 1)
        self.bob.down = False
        self.go(12)
        self.assertTrue(self.bob.sent)
        self.bob.state = lambda: (_ for _ in ()).throw(Unpaired("pair it again"))
        with self.assertRaises(Unpaired):
            self.go(3)

    def test_an_unknown_model_or_off_sends_nothing(self):
        self.bob.wish["model"] = "other"
        self.go(5)
        self.bob.wish.update(model="gnm", on=False)
        self.go(5)
        self.assertEqual(self.bob.sent, [])
        self.assertEqual(self.slept[-1], 1.0)


class SmallThings(Case):
    def test_addresses(self):
        self.assertEqual([split_address(a) for a in ("bob.local:8443", "100.1.2.3", " bob:9 ")], [("bob.local", 8443), ("100.1.2.3", 8443), ("bob", 9)])

    def test_a_download_that_is_not_the_expected_file_is_thrown_away(self):
        from driver import get_models
        with self.assertRaisesRegex(SystemExit, "not the file"):
            get_models.get(self.folder, fetch=lambda url, to: Path(to).write_bytes(b"something else"), say=lambda t: None)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_the_models_and_the_recordings_stay_out_of_git_and_deploys(self):
        self.assertIn("/driver/models/", (BASE / ".gitignore").read_text())
        self.assertIn("/driver/models", (BASE / ".rsync-exclude").read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
