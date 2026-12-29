"""Self-driving suggestions (manual 37): Bob's side, the driving computer's program, and the two talking over a real encrypted connection.
The models themselves are pretend here; no camera and no wheels."""
import io
import json
import os
import re
import sys
import tempfile
import time
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
import appapi  # noqa: E402
import certs  # noqa: E402
import config  # noqa: E402
import selfdrive  # noqa: E402
from driver import route as routes  # noqa: E402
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
        self.clock, self.cfg = Clock(), config.SelfDriveConfig(enabled=True)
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
        record(self.folder)

    def test_the_owner_sets_it_up_and_anyone_may_switch_it_off(self):
        c = self.c
        for by, role in (("sam", "operator"), ("app:Kai", "dashboard"), ("x", "viewer")):
            for line in ("on", "model vint", f"route {ROUTE}"):
                self.assertIn("only the owner", c.handle(f"/selfdrive {line}", by=by, role=role))
        self.assertIn("choose a route", c.handle("/selfdrive on"))
        self.assertIn("7 pictures", c.handle(f"/selfdrive route {ROUTE}"))
        self.assertIn("no driving computer is connected", c.handle("/selfdrive on"))
        self.assertTrue(c.selfdrive.on)
        self.assertIn("can't move him", c.handle("/selfdrive"))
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
        self.assertEqual(self.c.selfdrive.state(), {"on": False, "model": "gnm", "route": "", "pictures": 0})

    def test_a_suggestion_never_moves_the_wheels(self):
        """The whole point of this step: whatever is suggested, in whatever mode, nothing reaches the motors."""
        c = self.c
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
        self.assertEqual(moves, [])
        self.assertFalse(c.drive.moving)

    def test_only_the_recorder_and_the_screens_read_a_suggestion(self):
        """Fails when somebody connects suggestions to anything else, so that it is decided on purpose."""
        self.assertFalse([n for n, v in vars(self.c.selfdrive).items() if v is self.c.drive or v is self.c])
        uses = {}
        for path in BASE.glob("*.py"):
            for line in path.read_text().splitlines():
                if re.search(r"selfdrive\.(current|status|suggest)\(|sd\.suggest\(", line):
                    uses.setdefault(path.name, []).append(line.strip())
        self.assertEqual({k: len(v) for k, v in uses.items()}, {"bob.py": 1, "stream.py": 1, "appapi.py": 1}, uses)
        self.assertTrue(uses["bob.py"][0].startswith("suggestion=lambda"))
        self.assertNotRegex((BASE / "selfdrive.py").read_text(), r"import (hardware|bob|brain)|\.manual\(|drive\.(start|move)")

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
        c.handle(f"/selfdrive route {ROUTE}")
        c.handle("/selfdrive on")
        c.handle("/record on 1")
        c.drive.start(0.5, 0.5, 1.0)
        c.selfdrive.suggest({"model": "gnm", "route": ROUTE, "left": 0.2, "right": 0.4, "stamp": c.selfdrive.stamp()})
        time.sleep(0.3)
        c.handle("/record off")
        self.assertTrue(c.recorder.wait(3))
        rows = [json.loads(line) for line in (c.recorder.folder / c.recorder.name / "frames.jsonl").read_text().splitlines()]
        self.assertIn({"model": "gnm", "left": 0.2, "right": 0.4}, [r.get("suggested") for r in rows])

    def test_off_in_the_settings_means_off(self):
        self.assertFalse(config.Config().selfdrive.enabled)
        self.c.selfdrive = None
        self.assertIn("off", self.c.handle("/selfdrive on"))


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
        self.sd = SelfDrive(config.SelfDriveConfig(enabled=True, expire_s=5), self.folder / "recordings")
        refuse = lambda *a, **k: self.calls.append(a) or ""
        self.srv.controller = SimpleNamespace(selfdrive=self.sd, handle=refuse, manual=refuse, estop=refuse, cfg=config.Config(),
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
            body = {"left": 1, "right": 1, "cmd": "/resume", "person": "adam", "pin": "1234"} if method == "POST" else None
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
