"""The Pi 4's USB dropping out, and Bob getting it back without restarting (usbguard.py, bob-usb-reset.sh, hardware._UsbSource).

All with fakes: a pretend webcam, a pretend /sys, and a pretend chip that comes back when the reset program asks for it."""
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import config  # noqa: E402
import hardware  # noqa: E402
import usbguard  # noqa: E402
from usbguard import UsbGuard  # noqa: E402

CHIP = "0000:01:00.0"
PI4 = "Raspberry Pi 4 Model B Rev 1.5"


def until(test, seconds=4.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    return False


class Webcam:
    """A pretend webcam in a pretend /dev. Like Linux, it keeps its number busy for as long as somebody still has it open."""

    def __init__(self, dev: Path):
        self.dev, self.number, self.opened, self.most, self.now = dev, None, [], 0, 0
        (dev / "v4l/by-id").mkdir(parents=True)
        self.plug_in()
        cam = self

        class VideoCapture:
            def __init__(self, number, _api):
                self.number = number
                self.up = (dev / f"video{number}").exists()
                if self.up:
                    cam.opened.append(number)
                    cam.now += 1
                    cam.most = max(cam.most, cam.now)

            def isOpened(self):
                return self.up

            def set(self, *_):
                pass

            def read(self):
                time.sleep(0.01)
                return (True, object()) if self.up and cam.number == self.number else (False, None)

            def release(self):
                cam.now -= self.up
                self.up = False
        self.cv2 = types.SimpleNamespace(
            VideoCapture=VideoCapture, VideoWriter_fourcc=lambda *a: 0, CAP_V4L2=0, CAP_PROP_FOURCC=0, CAP_PROP_FRAME_WIDTH=0,
            CAP_PROP_FRAME_HEIGHT=0, CAP_PROP_BUFFERSIZE=0, IMWRITE_JPEG_QUALITY=0,
            imencode=lambda *a: (True, types.SimpleNamespace(tobytes=lambda: b"jpeg")))

    @property
    def link(self):
        return self.dev / "v4l/by-id/usb-Lenovo-video-index0"

    def plug_in(self):
        self.number = 1 if self.now else 0
        (self.dev / f"video{self.number}").touch()
        self.link.symlink_to(self.dev / f"video{self.number}")

    def pull_out(self):
        (self.dev / f"video{self.number}").unlink()
        self.link.unlink()
        self.number = None


class WebcamCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.web = Webcam(Path(tmp.name).resolve())
        for p in (mock.patch.dict(sys.modules, {"cv2": self.web.cv2}), mock.patch.multiple(
                hardware._UsbSource, DEV=self.web.dev, LOST_S=0.3, LOOK_S=0.1)):
            p.start()
            self.addCleanup(p.stop)

    def camera(self):
        cam = hardware.Camera(config.CameraConfig(source="usb"))
        self.addCleanup(cam.close)
        return cam


class AWebcamThatGoesAway(WebcamCase):
    def test_it_is_let_go_of_and_found_again_when_it_is_plugged_back_in(self):
        cam = self.camera()
        self.assertEqual(cam.capture_jpeg(), b"jpeg")
        with self.assertLogs("bob", "WARNING") as logs:
            self.web.pull_out()
            self.assertTrue(until(lambda: cam.lost))
        self.assertEqual(len(logs.output), 1)                       # said once, not on every try
        self.assertTrue(until(lambda: self.web.now == 0), "the lost webcam was not let go of")
        self.web.plug_in()
        self.assertTrue(until(lambda: not cam.lost))
        self.assertEqual((cam.capture_jpeg(), self.web.opened), (b"jpeg", [0, 0]))

    def test_it_is_found_under_a_new_number(self):
        cam = self.camera()
        self.web.pull_out()
        self.web.plug_in()                                          # so fast that the old number was still in use
        self.assertEqual(self.web.number, 1)
        self.assertTrue(until(lambda: self.web.opened == [0, 1] and not cam.lost))
        self.assertTrue(until(lambda: cam.capture_jpeg() == b"jpeg"))

    def test_with_two_other_webcams_it_does_not_guess(self):
        cam = self.camera()
        self.web.pull_out()
        for n in (4, 5):
            (self.web.dev / f"video{n}").touch()
            (self.web.dev / f"v4l/by-id/usb-Other{n}-video-index0").symlink_to(self.web.dev / f"video{n}")
        self.assertTrue(until(lambda: cam.lost))
        time.sleep(0.4)
        self.assertEqual(self.web.opened, [0])

    def test_a_camera_switched_off_stays_off(self):
        cam = self.camera()
        self.assertTrue(cam.set_enabled(False))
        self.web.pull_out()
        self.web.plug_in()
        time.sleep(0.6)
        self.assertFalse(cam.find() and cam.enabled)
        self.assertEqual((self.web.now, self.web.opened, cam.lost), (0, [0], False))

    def test_switched_off_while_it_is_lost(self):
        cam = self.camera()
        self.web.pull_out()
        self.assertTrue(until(lambda: self.web.now == 0))
        self.assertTrue(cam.set_enabled(False))
        self.web.plug_in()
        time.sleep(0.4)
        self.assertEqual(self.web.now, 0)
        self.assertTrue(cam.set_enabled(True))
        self.assertTrue(until(lambda: cam.capture_jpeg() == b"jpeg"))

    def test_none_at_the_start_can_be_found_later(self):
        self.web.pull_out()
        cam = self.camera()
        self.assertFalse(cam.available)
        self.assertFalse(cam.find())
        self.web.plug_in()
        self.assertTrue(cam.find())
        self.assertEqual(cam.capture_jpeg(), b"jpeg")

    def test_none_at_the_start_and_switched_off_is_not_opened(self):
        self.web.pull_out()
        cam = self.camera()
        cam.set_enabled(False)
        self.web.plug_in()
        self.assertFalse(cam.find())
        self.assertEqual(self.web.opened, [])
        cam.set_enabled(True)                                       # /camera on looks for it
        self.assertEqual(cam.capture_jpeg(), b"jpeg")

    def test_it_is_never_open_twice(self):
        cam = self.camera()
        for _ in range(4):
            self.web.pull_out()
            time.sleep(0.05)
            self.web.plug_in()
            cam.set_enabled(False)
            cam.set_enabled(True)
        self.assertTrue(until(lambda: cam.capture_jpeg() == b"jpeg"))
        self.assertEqual(self.web.most, 1)


class Guard(unittest.TestCase):
    """The watching, with a pretend hub, clock and reset program."""

    def setUp(self):
        tmp = tempfile.NamedTemporaryFile()
        self.addCleanup(tmp.close)
        self.helper = tmp.name
        self.now, self.hub, self.works, self.allowed = 1000.0, True, True, True
        self.log, self.alerts, self.events = [], [], []
        self.camera = types.SimpleNamespace(enabled=True, find=lambda: self.log.append("find camera"), capture_jpeg=lambda: b"jpeg")
        self.listener = types.SimpleNamespace(recover=lambda: self.log.append("microphone"))
        for name in ("BACK_S", "NAMES_S", "SETTLE_S"):
            p = mock.patch.object(usbguard, name, 0.01)
            p.start()
            self.addCleanup(p.stop)

    def run_(self, args, timeout=10):
        if "-l" in args:
            return (0 if self.allowed else 1), ""
        self.log.append("reset")
        self.assertEqual(args, ["sudo", "-n", self.helper])
        self.hub = self.works
        return (0 if self.works else 1), "said something"

    def guard(self, enabled=True, model=PI4, **kw):
        return UsbGuard(enabled, self.camera, lambda: self.log.append("stop wheels"), self.listener,
                        on_event=lambda **k: self.events.append(k), alert=lambda t, p: self.alerts.append((t, p)), run=self.run_,
                        model=lambda: model, hub=lambda: self.hub, **{"helper": self.helper, "clock": lambda: self.now, **kw})

    def pass_time(self, g, seconds, step=5):
        for _ in range(int(seconds / step)):
            self.now += step
            g.tick()

    def test_the_fault_is_put_right(self):
        g = self.guard()
        self.pass_time(g, 60)
        self.assertEqual(self.log, [])
        self.hub = False
        self.pass_time(g, 60)
        self.assertEqual(self.log, [], "Linux gets a minute to do it by itself")
        self.pass_time(g, 10)
        self.assertEqual(self.log, ["stop wheels", "reset", "find camera", "microphone"])
        self.assertIn("it is back.", self.alerts[0][0])
        self.assertEqual(self.events, [{"action": "reset", "worked": True, "said": "said something"}])
        self.pass_time(g, 600)
        self.assertEqual(self.log.count("reset"), 1)

    def test_usb_that_comes_back_by_itself_is_left_alone(self):
        g = self.guard()
        self.hub = False
        self.pass_time(g, 40)
        self.hub = True
        self.pass_time(g, 100)
        self.assertEqual(self.log, ["find camera", "microphone"])

    def test_it_gives_up_after_three_tries_and_says_so_once(self):
        g = self.guard()
        self.hub = self.works = False
        self.pass_time(g, 1800)
        self.assertEqual((self.log.count("reset"), len(self.alerts)), (3, 1))
        self.assertIn("3 times", self.alerts[0][0])
        self.assertEqual(self.alerts[0][1], "high")

    def test_a_fault_that_keeps_returning_is_not_reset_for_ever(self):
        g = self.guard()
        for _ in range(8):
            self.hub = False
            self.pass_time(g, 120)
        self.assertEqual(self.log.count("reset"), 3)

    def test_without_the_reset_program_it_says_what_to_do(self):
        for kw, allowed in (({"helper": "/nonexistent"}, True), ({}, False)):
            self.allowed, self.hub, self.alerts = allowed, True, []
            g = self.guard(**kw)
            self.hub = False
            self.assertEqual(g.check()[0], "fail")
            self.pass_time(g, 900)
            self.assertNotIn("reset", self.log)
            self.assertEqual(len(self.alerts), 1)
            self.assertIn("install_usb_reset.sh", self.alerts[0][0])
            self.assertIn("install_usb_reset.sh", g.check()[1])

    def test_a_camera_that_is_off_is_not_waited_for(self):
        g = self.guard()
        self.camera.enabled = False
        self.camera.capture_jpeg = lambda: self.fail("the camera is off")
        self.hub = False
        self.pass_time(g, 70)
        self.assertIn("it is back.", self.alerts[0][0])

    def test_wheels_that_refuse_to_stop_do_not_end_the_rescue(self):
        g = self.guard()
        g._stop_wheels = mock.Mock(side_effect=RuntimeError("no"))
        self.hub = False
        with self.assertLogs("bob.usb", "ERROR"):
            self.pass_time(g, 70)
        self.assertIn("reset", self.log)

    def test_it_only_watches_on_a_pi_4_and_when_switched_on(self):
        for kw in ({"model": "Raspberry Pi 3 Model B Plus Rev 1.3"}, {"model": "Raspberry Pi 5 Model B Rev 1.0"}, {"model": ""},
                   {"model": "Raspberry Pi 400 Rev 1.0"}, {"enabled": False}, {"sim": True}):
            g = self.guard(**kw)
            g.start(0.01)
            self.assertIsNone(g._thread, kw)
            self.assertEqual(g.check()[0], "off", kw)

    def test_check_says_it_is_ready(self):
        self.assertEqual(self.guard().check()[0], "ok")
        self.hub = False
        self.assertEqual(self.guard(enabled=False).check()[0], "fail")

    def test_the_watching_survives_a_slip_and_stops_when_told(self):
        looks = []

        def hub():
            looks.append(1)
            if len(looks) == 1:
                raise RuntimeError("odd")
            return True
        g = self.guard()
        g._hub = hub
        with self.assertLogs("bob.usb", "ERROR"):
            g.start(0.01)
            self.assertTrue(until(lambda: len(looks) > 3))
        g.stop()
        g._thread.join(2)
        self.assertFalse(g._thread.is_alive())

    def test_the_hub_is_told_apart_from_what_is_plugged_in(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)

            def device(name, vendor, product):
                (root / name).mkdir()
                (root / name / "idVendor").write_text(vendor + "\n")
                (root / name / "idProduct").write_text(product + "\n")
            device("usb1", "1d6b", "0002")
            device("1-1.1", "17ef", "4831")
            self.assertFalse(usbguard.hub_present(root))
            device("1-1", "2109", "3431")
            self.assertTrue(usbguard.hub_present(root))


class InBobHimself(unittest.TestCase):
    def controller(self):
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        cfg = config.Config()
        cfg.stream.enabled = False
        ctrl = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(ctrl.shutdown)
        return ctrl

    def test_an_emergency_stop_is_still_on_after_the_rescue(self):
        ctrl = self.controller()
        ctrl.handle("/estop")
        hub = [False]
        ctrl.usb._hub = lambda: hub[0]
        ctrl.usb._helper = __file__
        ctrl.usb._run = lambda args, timeout=10: (0, "") if "-l" in args else (hub.__setitem__(0, True), (0, ""))[1]
        with mock.patch.multiple(usbguard, BACK_S=0.01, NAMES_S=0.01, SETTLE_S=0.01):
            self.assertTrue(ctrl.usb.recover())
        self.assertTrue(ctrl.drive.estop.is_set())
        self.assertFalse(ctrl.quit.is_set())

    def test_check_has_a_line_and_claude_has_no_tool(self):
        import inspect
        import brain
        import selfcheck
        rows = {n: lv for lv, n, _ in selfcheck.run_checks(self.controller(), ROOT)}
        self.assertEqual(rows["usb rescue"], selfcheck.OFF)
        self.assertNotIn("usb", inspect.getsource(brain).lower())

    def test_check_says_when_the_webcam_is_lost(self):
        import selfcheck
        ctrl = self.controller()
        ctrl.camera = types.SimpleNamespace(available=True, enabled=True, stalled=False, lost=True, close=lambda: None)
        rows = {n: (lv, d) for lv, n, d in selfcheck.run_checks(ctrl, ROOT)}
        self.assertEqual(rows["camera"][0], selfcheck.FAIL)
        self.assertIn("looking for it", rows["camera"][1])

    def test_the_microphone_listens_again_only_if_it_had_given_up(self):
        ln = self.controller().listener
        ln.problem = lambda: None
        ln._preload = lambda: None
        ln.set_enabled(False)
        self.assertFalse(ln.recover())
        self.assertFalse(ln.on)                                     # somebody switched it off: it stays off
        ln.gave_up = True
        self.assertTrue(ln.recover())
        self.assertTrue(ln.on)
        self.assertFalse(ln.gave_up)

    def test_a_microphone_that_keeps_failing_gives_up_and_remembers_why(self):
        import listen
        ln = self.controller().listener
        ln._quit.clear()
        ln.on = True
        ln._open = mock.Mock(side_effect=RuntimeError("no such device"))
        ln._worker = lambda: None
        ln._want_on = False
        with mock.patch.object(listen.time, "sleep", lambda s: None), self.assertLogs("bob", "ERROR"):
            t = threading.Thread(target=ln.run, daemon=True)
            t.start()
            self.assertTrue(until(lambda: ln.gave_up))
        self.assertFalse(ln.on)
        ln.stop()
        t.join(2)


class ResetProgram(unittest.TestCase):
    """The program that runs as root, against a pretend /sys. A thread plays the part of Linux: it acts on what is written to bind and unbind."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name)
        self.sys = self.t / "sys"
        self.driver = self.sys / "bus/pci/drivers/xhci_hcd"
        chip = self.sys / "bus/pci/devices" / CHIP
        for d in (self.driver, chip, self.sys / "block/mmcblk0", self.sys / "bus/usb/devices/usb1"):
            d.mkdir(parents=True)
        (chip / "vendor").write_text("0x1106\n")
        (chip / "device").write_text("0x3483\n")
        (self.driver / "bind").touch()
        (self.driver / "unbind").touch()
        (self.driver / CHIP).mkdir()
        (self.t / "model").write_text(PI4 + "\0")
        self.did, self.hub_returns = [], True
        text = (ROOT / "bob-usb-reset.sh").read_text()
        for a, b in (("SYS=/sys\n", f"SYS='{self.sys}'\n"), ("MODEL=/proc/device-tree/model\n", f"MODEL='{self.t}/model'\n"),
                     ("sleep 2\n", "sleep 0.3\n"), ("sleep 1\n", "sleep 0.05\n")):
            self.assertIn(a, text)
            text = text.replace(a, b)
        (self.t / "reset.sh").write_text(text)

    def hub(self):
        d = self.sys / "bus/usb/devices/1-1"
        d.mkdir(exist_ok=True)
        (d / "idProduct").write_text("3431\n")
        (d / "idVendor").write_text("2109\n")

    def linux(self, done):
        while not done.is_set():
            for name in ("unbind", "bind"):
                f = self.driver / name
                if f.read_text().strip() == CHIP:
                    f.write_text("")
                    self.did.append(name)
                    if name == "unbind":
                        (self.driver / CHIP).rmdir()
                    else:
                        (self.driver / CHIP).mkdir()
                        if self.hub_returns:
                            self.hub()
            time.sleep(0.01)

    def go(self, *args):
        done = threading.Event()
        t = threading.Thread(target=self.linux, args=(done,), daemon=True)
        t.start()
        r = subprocess.run(["sh", str(self.t / "reset.sh"), *args], capture_output=True, text=True, timeout=30)
        done.set()
        t.join()
        return r.returncode, r.stdout

    def test_it_switches_the_chip_off_and_on(self):
        code, out = self.go()
        self.assertEqual((code, self.did), (0, ["unbind", "bind"]), out)
        self.assertIn("USB is back", out)

    def test_a_chip_that_was_left_off_is_switched_on(self):
        (self.driver / CHIP).rmdir()
        self.assertEqual((self.go()[0], self.did), (0, ["bind"]))

    def test_it_says_when_nothing_came_back(self):
        self.hub_returns = False
        code, out = self.go()
        self.assertEqual((code, self.did), (1, ["unbind", "bind"]))
        self.assertIn("didn't come back", out)

    def refused(self, why, *args):
        code, out = self.go(*args)
        self.assertEqual((code, self.did), (3, []), out)
        self.assertIn(why, out)

    def test_it_does_nothing_while_usb_works(self):
        self.hub()
        self.refused("USB is working")

    def test_it_does_nothing_with_a_usb_disk_in_use(self):
        (self.sys / "block/sda").mkdir()
        self.refused("disk")

    def test_it_does_nothing_on_another_pi_or_with_another_chip(self):
        for model in ("Raspberry Pi 3 Model B Plus Rev 1.3", "Raspberry Pi 5 Model B Rev 1.0", ""):
            (self.t / "model").write_text(model)
            self.refused("isn't a Raspberry Pi 4")
        (self.t / "model").write_text(PI4)
        (self.sys / "bus/pci/devices" / CHIP / "device").write_text("0x0001\n")
        self.refused("chip")

    def test_it_takes_no_instructions(self):
        self.refused("no arguments", "--force")
        self.assertNotIn("${BOB", (ROOT / "bob-usb-reset.sh").read_text())      # nor from the environment: it runs as root


class Installer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        t = Path(tmp.name)
        self.rule, self.helper = t / "rule", t / "helper"
        stubs = t / "stubs"
        stubs.mkdir()
        (stubs / "sudo").write_text('#!/bin/sh\nexec "$@"\n')
        (stubs / "visudo").write_text('#!/bin/sh\n[ -z "$VISUDO_FAIL" ] && grep -q "^[a-z][a-z0-9._-]* ALL=(root) NOPASSWD: /" "$3"\n')
        for p in stubs.iterdir():
            p.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}", "BOB_SUDOERS_FILE": str(self.rule),
                    "BOB_USB_HELPER": str(self.helper), "BOB_OWNER": "adam", "BOB_INSTALL_OWNER": ""}

    def run_script(self, *args, answer=None, **env):
        return subprocess.run(["bash", str(ROOT / "install_usb_reset.sh"), *args], input=answer, text=True, capture_output=True,
                              env={**self.env, **env}, cwd=ROOT)

    def test_it_installs_the_program_and_one_narrow_rule(self):
        r = self.run_script("--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [l for l in self.rule.read_text().splitlines() if not l.startswith("#")]
        self.assertEqual(lines, [f'adam ALL=(root) NOPASSWD: {self.helper} ""'])             # "" = with no arguments
        self.assertEqual([oct(f.stat().st_mode & 0o777) for f in (self.rule, self.helper)], ["0o440", "0o755"])
        self.assertEqual(self.helper.read_text(), (ROOT / "bob-usb-reset.sh").read_text())
        self.assertEqual(self.run_script("--undo").returncode, 0)
        self.assertFalse(self.rule.exists() or self.helper.exists())

    def test_a_bad_rule_or_name_installs_nothing(self):
        self.assertNotEqual(self.run_script("--yes", VISUDO_FAIL="1").returncode, 0)
        for bad in ("a b", "adam;rm", ""):
            self.assertNotEqual(self.run_script("--yes", BOB_OWNER=bad, USER="").returncode, 0, bad)
        self.assertFalse(self.rule.exists() or self.helper.exists())

    def test_it_explains_and_asks_first(self):
        r = self.run_script(answer="n\n")
        self.assertIn("Cancelled", r.stdout)
        self.assertIn("adds ONE rule", r.stdout)
        self.assertNotIn("pipefail", r.stdout)
        self.assertFalse(self.rule.exists() or self.helper.exists())

    def test_the_place_bob_looks_is_the_place_it_is_installed(self):
        self.assertIn(f":-{usbguard.HELPER}}}", (ROOT / "install_usb_reset.sh").read_text())


if __name__ == "__main__":
    unittest.main()
