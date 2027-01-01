#!/usr/bin/env python3
"""Bob - a Claude-driven mini robot for the Raspberry Pi 4B.

    python bob.py              # full robot with the live console
    python bob.py --sim        # no hardware: test the AI loop and console anywhere
    python bob.py --paused     # boot with the AI paused (overrides only)
    python bob.py --headless   # plain log output + commands on stdin
"""
from __future__ import annotations

import argparse
import json
import math
import logging
import getpass
import os
import re
import signal
import socket
import sys
import threading
import time
import warnings
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

# urllib3 warns (harmlessly) when a SOCKS proxy is set in the environment without the optional PySocks package
warnings.filterwarnings("ignore", message=".*SOCKS support in urllib3.*")

import config  # noqa: E402
from brain import MODEL_ALIASES, PRICES, Brain, Controls, Memory, People
from hardware import SOUNDS, Audio, Camera, Drive
from listen import Listener
from music import MusicSystem
from radio import Radio
from sensors import RangeSensor
from calibrate import Calibrator
from identity import Identity, IdentityError
from faces import FaceBook, FaceService, SFaceBackend
from colors import NAMES as COLOR_NAMES, ColorFinder, ColorFollower
from dance import NAMES as DANCE_NAMES, Dancer
from recorder import DriveRecorder
from routecheck import RouteChecker
from selfdrive import MODELS as DRIVE_MODELS, SelfDrive
from routines import Routines
import history
from wheelcheck import WheelTest, describe_pins, pin_problems, wheel_list
from blelink import BleCore, BleLink
from vision import FaceDetector, Follower
from access import AccessPolicy
from stream import StreamServer
from selfcheck import format_report, run_checks
from timeline import Timeline
from index import Index
from home import Home
from power import PowerControl
from battery import BatteryMonitor
from usbguard import UsbGuard
from gamepad import Gamepad
from microbit import MicroBit
from startup import Stagger
from usage import UsageLedger
from update import Updater
import vault
from profiles import Profiles
from sleepmode import SleepMode
from alerts import Alerts, clear_running, mark_running
from version import console_hash, describe as describe_version

BASE = Path(__file__).resolve().parent
log = logging.getLogger("bob")
TUNING = BASE / "tuning.json"  # Pi-only live adjustments; overrides config.toml, survives rsync
TUNABLE = ("left_trim", "right_trim", "back_left_trim", "back_right_trim", "dc_min_duty")

HELP = """\
Commands (text without a leading / is said to Bob; /ask TEXT makes him answer now, even when paused):
  SPACE on empty line   EMERGENCY STOP (also /estop)
  /clear                release the E-stop (AI stays paused)
  /pause (or /hush)     stop Bob thinking now: cancels the request in progress
  /goto ROOM            drive to a room by following its tag (/goto stop cancels; needs room tags, manual 19)
  /sleep [on|off|auto]  rest: no wandering, thinks rarely, quiet; speaking to him wakes him for a while
  /alerts [test]        whether the heartbeat and phone notifications are working (manual 23)
  /version              which code this is (and whether it is a git checkout)
  /set [SECTION.KEY VALUE]  owner only: change a setting now and save it (/set alone lists them; add 'once' to not save)
  /update               owner only: show what is new on GitHub; /update confirm installs it and restarts Bob
  /pair [NAME]          a one-time code to add a phone or computer to the Bob app, for you or (owner only) for NAME; /devices lists them (manual 23)
  /pair shared          (owner) a code for a tablet everyone shares: lock screen, people switch in with their PIN; /pin lists or clears PINs (manual 34)
  /face                 who Bob recognises (off by default): /face remember NAME, /face improve NAME, /face forget NAME|all, /face on|off (manual 26)
  /color [NAME|center]  which colours the camera sees and where; /color red finds red; /color center shows the middle's HSV for tuning (manual 28)
  /usage                what Claude has cost, all time (today, 7 days, month, per model)
  /resume               start autonomous AI ticks again (/think on|off also works)
  /model opus|sonnet|haiku   switch Claude model live (haiku is ~40x cheaper than opus)
  /step                 run one AI tick while paused
  /drive [all]          manual WASD/arrow-key driving for you (pauses AI); 'all' = everyone attached
  /fwd /back /left /right [secs]   quick manual moves
  /move L R SECS [S]    raw wheel speeds -1..1 (S = sideways, mecanum only)
  /strafe left|right [secs]   slide sideways (mecanum wheels only, manual 29)
  /motion on|off        allow / forbid AI movement (AI keeps seeing and talking)
  /camera on|off        turn the camera off: no frames reach Claude or /snap
  /speed 0-1            set the global speed cap
  /trim [left|right X]  drift fix: +0.05 = that wheel 5% faster (/trim reset clears)
  /minduty [X]          lowest motor power that turns the wheels (0-0.9); both are saved on the Pi
  /listen on|off        microphone (also: mode ptt|hands-free, threshold X, wake off|oww|text; /listen alone shows the level)
  /radio                Bluetooth link to the other robot: status. Also: log [n], say <text>, on|off, ai on|off
  /music                Bluetooth/AirPlay speaker: status. Also: play|pause|next|prev, vol N|up|down, pair [secs], devices, forget MAC, ai on|off
  /calibrate auto       Bob measures himself with the camera: lowest power, drift, turns (add 'go' to run; or just power|straight|turn; show, undo)
  /me                   what your profile lets you do (/profile: owner only, everyone's; /profile reload after editing profiles.toml)
  /secrets              owner only: where the secrets are kept (the encrypted vault, or .env) and their names; never the values
  /ble                  Bluetooth control from the Bob app (manual 31): is it running, who has been talking to him
  /dance [name] [secs]  a little dance that keeps him roughly in one spot: party, wiggle, spin or steps (/dance off stops it)
  /wheels               the pins he expects, and whether two things share one; /wheels test turns each wheel on its own (manual 35)
  /routines             things Bob does at set times: /routine add NAME at 07:30 weekdays do say good morning; music play (owner; manual 36)
  /history [words]      what happened: routines, profile changes, devices, tablet PINs, owner commands, emergency stops (owner; manual 36)
  /record on [minutes]  keep pictures together with the steering, for a self-driving model (owner; anyone can /record off). manual 35
  /selfdrive            along a way you recorded: says how to steer, or drives while you hold the button in the app (on|off, model, route, check). manual 37
  /color follow COLOR   drive toward that colour until stopped (/color follow off, /stop, /estop); /color alone just looks
  /follow [seconds]     follow the nearest face (default 30 s); /follow off stops it
  /find [seconds]       turn slowly on the spot until a face is seen, then say so (/find off stops)
  /check                one report: camera, motors, audio, mic, stream, sensor, temperature, power, Wi-Fi, disk
  /battery              how full the battery is, and whether it is charging (needs the battery board, manual 38)
  /timeline             record what Bob saw and did (on|off, show [n], clear)
  /search WORDS         search everything Bob has recorded: /search lens covered kind:estop since:2d
  /home                 lights in Bob's room via Home Assistant: status, on, off, ai on|off (may Claude use them?), check
  /locate [seconds]     turn slowly on the spot looking for a room tag, to find out which room he's in (/locate off stops)
  /tags                 what room tags the camera sees right now (point him at a tag to test it)
  /tags min [px|reset]  set how big a tag must look to count: stand him at the farthest distance you want, facing a tag
  /access               the Wi-Fi network Bob is on and which dashboard tokens work on it right now
  /shutdown             power the Pi off (then /shutdown confirm). The Pi can't be switched back on from here
  /who                  who is attached to the shared console (manual 20)
  /where [room|clear]   tell Bob which room he is in (overrides the room sensor); /where alone shows it
  /index                the search index: status, sync, rebuild, ai on|off (may Claude search his history?)
  /range                distance sensor reading; also: on|off, stop <cm>
  /talk (or Tab)        push-to-talk: press to start recording, again to send
  /say TEXT             speak through the speaker
  /sound NAME           play a sound: """ + " ".join(SOUNDS) + """
  /mute /unmute         silence all audio
  /goal [TEXT]          show or set Bob's goal
  /snap                 save a camera photo to captures/
  /notes /forget        show / wipe Bob's long-term notes
  /people               who Bob knows; also: forget <name>, clear
  /effort low|medium|high
  /detach              leave tmux, Bob keeps running (same as Ctrl-B d)
  /quit"""


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            key = key.strip()
            # WIFI[...] and TOKEN_ lines are read by access.py; they stay out of the environment that child programs inherit
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) and not key.startswith("TOKEN_"):
                os.environ.setdefault(key, value.strip().strip("'\""))


TAG_MIN_LIMITS = (15.0, 400.0)   # the room-tag size limit (pixels) /tags min may set
TUNING_LIMITS = {"left_trim": (-0.5, 0.5), "right_trim": (-0.5, 0.5), "back_left_trim": (-0.5, 0.5), "back_right_trim": (-0.5, 0.5),
                 "dc_min_duty": (0.0, 0.9)}


def load_tuning(drive_cfg, home_cfg=None, extra: dict | None = None) -> dict:
    """Apply tuning.json over config.toml. Returns the saved calibration (turn rates) or {}.

    `extra` collects other saved values (so they are written back later); `home_cfg` gets the room-tag size limit."""
    if not TUNING.exists():
        return {}
    try:
        data = json.loads(TUNING.read_text())
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        values = {key: max(lo, min(hi, float(data[key])))  # parse everything first: all or nothing
                  for key, (lo, hi) in TUNING_LIMITS.items() if key in data}
        calib = {}
        raw = data.get("calibration")
        if isinstance(raw, dict) and isinstance(raw.get("turn"), dict):
            calib = {"turn": {str(k): float(v) for k, v in raw["turn"].items()}, "cap": float(raw.get("cap", 1.0))}
            if isinstance(raw.get("turn_right"), dict):                      # (older files have only one direction and no delay)
                calib["turn_right"] = {str(k): float(v) for k, v in raw["turn_right"].items()}
                calib["lag"] = max(-0.1, min(0.3, float(raw.get("lag", 0.0))))
        for key, value in values.items():
            setattr(drive_cfg, key, value)
        tag_min = data.get("tag_min_px")
        if home_cfg is not None and isinstance(tag_min, (int, float)) and not isinstance(tag_min, bool):
            home_cfg.tag_min_px = max(TAG_MIN_LIMITS[0], min(TAG_MIN_LIMITS[1], float(tag_min)))
            if extra is not None:
                extra["tag_min_px"] = home_cfg.tag_min_px
            log.info("Applied tag_min_px=%g from %s", home_cfg.tag_min_px, TUNING.name)
        if values:
            log.info("Applied %s over config.toml: %s", TUNING.name,
                     ", ".join(f"{k}={v:g}" for k, v in values.items()))
        return calib
    except (ValueError, TypeError, OSError) as e:
        log.warning("Ignoring unreadable %s (%s)", TUNING.name, e)
        return {}


def save_tuning(drive_cfg, calibration: dict | None = None, extra: dict | None = None) -> None:
    data = {k: getattr(drive_cfg, k) for k in TUNABLE}
    data.update(extra or {})
    if calibration:
        data["calibration"] = calibration
    TUNING.write_text(json.dumps(data, indent=1))


class Controller:
    def __init__(self, cfg: config.Config, sim: bool, paused: bool):
        self.cfg = cfg
        self.default_tag_min = cfg.home.tag_min_px      # the config.toml value, for /tags min reset
        self.tuning_extra: dict = {}                    # other saved tuning (the tag size limit)
        self.calibration = load_tuning(cfg.drive, cfg.home, self.tuning_extra)
        self.calibrating = None   # the Calibrator while a calibration run is in progress
        self._calib_undo: tuple | None = None        # (drive settings, calibration) from before the last one, for /calibrate undo
        self.quit = threading.Event()
        self._check_lock = threading.Lock()
        self.identity = Identity(getpass.getuser())          # the account Bob runs as is the owner
        self.profiles = Profiles(BASE / "profiles.toml", self.identity.owner, spend_path=BASE / "profiles_spend.json")
        log.info("%s", self.profiles.load())                  # what each person may do (manual 32)
        self.updater = Updater(BASE, channel=cfg.update.channel)
        self.local_config = BASE / "config.local.toml"       # where /set keeps what you change (read after config.toml at start)
        self.alerts = Alerts(cfg.alerts, cfg.robot_name(), vault.secret("HEARTBEAT_URL"), vault.secret("NOTIFY_URL"), BASE)
        self._update_pending: dict[str, float] = {}
        self.restart_requested = False       # set by a confirmed /update: Bob quits and the service starts the new code
        self._staging_halt = threading.Event()      # set at shutdown so parts still waiting their turn never start
        self.stagger = None
        self._drive_mode = False
        self.drive_users: set[str] = set()            # who is driving by hand (/drive adds you, /drive all adds everyone attached)
        self._drive_lock = threading.RLock()
        self.gamepad = Gamepad(cfg.gamepad, self) if cfg.gamepad.enabled else None
        if cfg.microbit.enabled and not cfg.microbit.key:
            cfg.microbit.key = vault.secret("MICROBIT_KEY")          # moved to the vault by `vault.py migrate`
        self.microbit = MicroBit(cfg.microbit, self) if cfg.microbit.enabled else None
        self.ranger = RangeSensor(cfg.sensor, sim)
        self.drive = Drive(cfg.drive, sim, self.ranger)
        self.drive.on_estop = self.estop
        self.camera = Camera(cfg.camera, sim)
        self.access = AccessPolicy.load(BASE / ".env", vault.secret("BOB_STREAM_TOKEN"), vault_tokens=vault.secrets_with_prefix("TOKEN_"))
        self.stream = StreamServer(cfg.stream, self.camera, self.access, base=BASE) if cfg.stream.enabled else None
        self.audio = Audio(cfg.audio, BASE / "sounds", sim, BASE / "voices", warm_up=not cfg.startup.stagger)
        self.listener = Listener(cfg.mic, self.heard, self.audio, self.drive)
        self.listener.on_wake = lambda: self.background(self.audio.play, "chirp")
        self.music = MusicSystem(cfg.music, BASE, cfg.robot_name()) if cfg.music.enabled else None
        if self.music:
            for problem in self.music.problems:
                log.warning("Music: %s", problem)
            self.audio.duck = self.music.duck      # the music falls while Bob speaks
            self.listener.music_busy = lambda: bool(cfg.music.mic_deaf_while_playing and self.music.playing)
        self.radio = self._make_radio(cfg.radio)
        self.follower = Follower(cfg.follow, cfg.camera.fov_deg, self.camera, self.drive, self.ranger,
                                 lambda: FaceDetector(BASE / "models"))
        self.timeline = Timeline(cfg.timeline, BASE / "logs" / "timeline")
        self._last_manual_event = float("-inf")
        self.index = Index(cfg.index, BASE)
        self.power = PowerControl(cfg.power, sim=sim)
        self.home = Home(cfg.home, vault.secret("HA_TOKEN"))
        self.home.wifi_reader = self.access.wifi
        self.home.on_event = lambda **kw: self.timeline.record("home", **kw)
        self.drive.on_event = lambda why: self.timeline.record("stop", reason=why)
        self.controls = Controls(cfg.brain.goal, auto=not (paused or cfg.brain.start_paused))
        self.controls.usage = UsageLedger(BASE / "usage.json")
        self.sleep = SleepMode(cfg.sleep)
        self.controls.sleep = self.sleep
        self.controls.calibration = self.calibration
        self.controls.recall_ai = cfg.index.ai
        self.controls.speed_cap = lambda: self.drive.speed_cap
        self.memory = Memory(BASE / "memory.json")
        self.people = People(BASE / "people.json")
        self.faces = FaceService(cfg.faces, FaceBook(BASE / "faces.json", cfg.faces.max_people, cfg.faces.max_samples),
                                 lambda: SFaceBackend(BASE / "models"))
        self.colors = None
        self.color_follower = None
        self.ble = None
        if cfg.ble.enabled:
            if self.stream is None:
                log.warning("Bluetooth control needs the Bob app's secure port ([stream] enabled): it is off")
            else:
                core = BleCore(cfg.ble, self, self.stream.devices, run_command=self.stream.run_command, label_of=self.stream.person_label)
                self.ble = BleLink(core, cfg.robot_name())
        self.dancer = Dancer(cfg.dance, self.drive, sound=lambda n: self.background(self.audio.play, n)) if cfg.dance.enabled else None
        self.history = history.History(BASE / "logs" / "history")
        history.set_active(self.history)
        self.routines = Routines(cfg.routines, BASE / "routines.json", run_command=lambda line: self.handle(line))
        log.info("%s", self.routines.problem or self.routines.load())
        self.wheel_test = WheelTest(cfg, self.drive, say=lambda text: self.background(self.audio.say, text))
        self._last_manual = self._last_himself = float("-inf")
        self._stops_then = 0                       # drive.stops when he last drove himself
        self.recorder = None
        self.selfdrive = None
        if cfg.selfdrive.enabled:                      # (it is never given the wheels, only what they are doing: see self_move)
            self.selfdrive = SelfDrive(cfg.selfdrive, BASE / "recordings", wheels=self._wheels_now, fov=cfg.camera.fov_deg,
                                       picture=lambda: self.stream.hub.get() if self.stream else self.camera.capture_jpeg(),
                                       on_event=lambda **kw: self.timeline.record("self_drive", **kw),
                                       checker=RouteChecker(BASE / "recordings", cfg.camera.fov_deg, least=lambda: self._wheels_now()[2], tag_cm=cfg.selfdrive.tag_cm))
        if cfg.record.enabled:
            self.recorder = DriveRecorder(cfg.record, BASE / "recordings", self.drive,
                                          picture=lambda: self.stream.hub.get() if self.stream else self.camera.capture_jpeg(),
                                          camera_on=lambda: self.camera.enabled, steering=self._steering,
                                          distance=lambda: self.ranger.distance_cm if self.ranger.enabled else None,
                                          suggestion=lambda: self.selfdrive.current() if self.selfdrive else None,
                                          notes=lambda: {"fov_deg": cfg.camera.fov_deg, "least_power": self._wheels_now()[2]},
                                          on_end=self._recorded)
        if cfg.colors.enabled:
            try:
                self.colors = ColorFinder(cfg.colors, cfg.camera.fov_deg)
                self.color_follower = ColorFollower(cfg.colors, self.colors, self.camera, self.drive, ranger=self.ranger)
            except Exception as e:                     # no OpenCV or numpy: Bob works without colour finding
                log.warning("Colour finding unavailable (%s)", e)
        self.brain = Brain(cfg.brain, self.controls, self.memory, self.drive, self.camera, self.audio, self.radio, self.follower, self.people, self.music, self.index, self.home, sleep_cfg=cfg.sleep, faces=self.faces, colors=self.colors, name=cfg.robot_name(),
                           profiles=self.profiles)
        self.brain.timeline = self.timeline
        self.usb = UsbGuard(cfg.camera.usb_recover, self.camera, self.drive.stop, self.listener, sim=sim,      # the Pi 4's USB fault (manual 17)
                            on_event=lambda **kw: self.timeline.record("usb", **kw),
                            alert=lambda text, priority: self.alerts.notify("camera", text, priority))

        self.battery = None                            # the battery board under the Pi (manual 38)
        if cfg.battery.enabled:
            self.battery = self.brain.battery = BatteryMonitor(cfg.battery, self._battery_says, self._battery_empty, sim=sim)

    def _make_radio(self, rc):
        if not rc.enabled:
            return None
        secret = vault.secret("BOB_RADIO_SECRET")
        if len(secret) < 16:
            log.error("Radio disabled: set BOB_RADIO_SECRET in .env to a long random text (16+ characters), "
                      "the same on both robots")
            return None
        try:
            return Radio(self.cfg.robot_name(), rc.peer_name, secret, rc.role, rc.peer_address, rc.channel,
                         lambda sender, text: self.controls.post_radio(sender, text),
                         rc.ai_max_per_minute, BASE / "logs" / "radio.jsonl",
                         transport=rc.transport, port=rc.port, bind=rc.bind)
        except ValueError as e:
            log.error("Radio disabled: %s", e)
            return None

    @staticmethod
    def background(fn, *args) -> None:
        """Run an audio call off the console thread; report failures in the log, not on the TUI."""
        def run():
            try:
                fn(*args)
            except Exception as e:
                log.warning("Audio failed: %s", getattr(e, "stderr", None) or e)
        threading.Thread(target=run, daemon=True).start()

    def start(self) -> None:
        log.info("Bob starting - AI %s", "running" if self.controls.auto else "paused")
        self.background(self.audio.play, "startup")
        if self.stream:
            try:
                self.stream.start()
            except OSError as e:
                log.warning("Camera stream not started (%s)", e)
                self.stream = None
        def vision():
            self.camera.watch(self.cfg.camera.restart_after_s, self.camera_stuck)
            self.home.attach_camera(self.camera, self.drive)
            self.usb.start()

        if self.battery is not None:
            self.battery.start()
        steps = [("the AI", self.brain.start), ("camera watch and room tags", vision)]
        if self.gamepad:
            steps.append(("the controller", self.gamepad.start))
        if self.microbit:
            steps.append(("the micro:bit", self.microbit.start))
        steps += [("the voice", self.audio.warm_up_async), ("the search index", self.index.start)]
        if self.radio:
            steps.append(("the radio", self.radio.start))
        if self.music:
            steps.append(("music", self.music.start))
        if self.ble:
            steps.append(("Bluetooth control", self.ble.start))
        if self.cfg.routines.enabled:
            steps.append(("routines", self.routines.start))
        steps.append(("the microphone", self.listener.start))     # the heaviest (speech model, wake word): last
        if not self.cfg.startup.stagger:
            for _, fn in steps:
                fn()
            return
        self.stagger = Stagger(self.cfg.startup, stop=self._staging_halt.is_set)
        threading.Thread(target=self.stagger.run, args=(steps,), name="startup", daemon=True).start()

    def music_command(self, words: list[str]) -> str:
        m, c = self.music, self.controls
        if m is None:
            return "music is off: set [music] enabled = true in config.toml (run ./install_music.sh on the Pi first)"
        sub = words[0].lower() if words else "status"
        rest = words[1:]
        if sub == "status":
            text = m.describe() + f"\nBob may control it: {'yes' if c.music_ai else 'NO'}"
            return text + ("\nproblems: " + "; ".join(m.problems) if m.problems else "")
        if sub in ("play", "pause", "next"):
            return m.act(sub)[1]
        if sub in ("prev", "previous"):
            return m.act("previous")[1]
        if sub in ("vol", "volume"):
            if rest and rest[0].lower() in ("up", "down"):
                return m.act("volume_" + rest[0].lower())[1]
            if rest:
                return m.act("set_volume", float(rest[0]))[1]
            v = m.current_volume()
            return f"music volume {round(v * 100)}%" if v is not None else "no music is connected"
        if sub == "pair":
            return m.pair(int(rest[0]) if rest else 120)
        if sub == "devices":
            devs = m.devices()
            return "\n".join(f"{mac}  {alias}" for mac, alias in devs) or "no paired Bluetooth devices"
        if sub == "forget" and rest:
            return m.forget(rest[0])
        if sub == "ai" and rest and rest[0].lower() in ("on", "off"):
            c.music_ai = rest[0].lower() == "on"
            return f"Bob {'may' if c.music_ai else 'may NOT'} control the music"
        return "usage: /music | play | pause | next | prev | vol N|up|down | pair [seconds] | devices | forget MAC | ai on|off"

    def _announce_find(self, session: int) -> None:
        """After a /find: say so out loud if it worked. Runs off the console thread.

        It reads the result of its own session, so a find or follow started right afterwards can't change it."""
        outcome = self.follower.outcome(session, self.cfg.follow.max_seconds + 5)
        if outcome and outcome[0]:
            self.audio.play("chirp")
            self.audio.say("There you are!")

    def home_command(self, words: list[str]) -> str:
        h = self.home
        if not h.enabled:
            return f"Home Assistant isn't set up: {h.problem or 'set enabled = true under [home]'}"
        sub = words[0] if words else "status"
        if sub == "check":
            level, detail = h.check()
            return f"{level}: {detail}"
        if sub == "ai" and len(words) == 2 and words[1] in ("on", "off"):
            self.controls.home_ai = words[1] == "on"
            return f"Bob {'may' if self.controls.home_ai else 'may NOT'} use the lights"
        if sub in ("status", "on", "off"):
            pct = int(words[1]) if sub == "on" and len(words) > 1 and words[1].isdigit() else None
            text, _ = h.act(sub, pct, operator=True)
            return text + f"  (Bob may use the lights himself: {'yes' if self.controls.home_ai else 'NO'})" * (sub == "status")
        return "usage: /home | on [brightness%] | off | check | ai on|off"

    def camera_stuck(self, seconds: float, exit_fn=os._exit) -> None:
        """The camera driver has hung. Stop the wheels, and, when a service will bring Bob back, restart him.

        Nothing can un-hang the driver from inside the program, and a normal shutdown would wait on it too, so Bob
        leaves with a failure code: the tmux loop in bob.service (or systemd) starts a fresh copy a few seconds later.
        """
        log.error("Camera has been stuck for %.0fs", seconds)
        try:
            self.drive.stop()
        except Exception:
            log.exception("Couldn't stop the wheels")
        if os.environ.get("BOB_SUPERVISED") != "1":
            log.error("Not restarting: Bob wasn't started by the service. Restart him yourself (and reboot the Pi if it repeats)")
            return
        log.error("Restarting Bob now (the service brings him back in a few seconds)")
        self.alerts.notify("camera", f"The camera driver hung for {seconds:.0f}s, so Bob is restarting himself.", "high", force=True)
        self.alerts.stop(3)
        try:
            self.drive.close()                    # motor driver in standby before the process goes (only on this path)
        except Exception:
            log.exception("Couldn't close the motor driver cleanly")
        for h in logging.getLogger("bob").handlers:
            try:
                h.flush()
            except Exception:
                pass
        exit_fn(75)

    def set_command(self, arg: str, role: str) -> str:
        """/set shows the settings that can change while Bob runs; /set SECTION.KEY VALUE [once] changes one, now and for next time.
        Owner only, and only settings that are read fresh each time (config.LIVE_SETTINGS). Claude has no way to do this."""
        if role != "owner":
            return "only the owner can change settings"
        words = arg.split()
        if not words:
            rows = [f"  {s}.{k} = {getattr(getattr(self.cfg, s), k)}" for s, k in config.LIVE_SETTINGS]
            return ("settings you can change right now (the rest need config.local.toml and a restart, manual 15):\n" + "\n".join(rows)
                    + "\nusage: /set SECTION.KEY VALUE   (add 'once' to skip saving it for next time)")
        section, _, key = words[0].lower().partition(".")
        if (section, key) not in config.LIVE_SETTINGS:
            return self.set_command("", role) if not key else \
                f"{words[0]} can't be changed while Bob runs. Edit config.local.toml and restart him (/set alone lists the ones that can)"
        target = getattr(self.cfg, section)
        current = getattr(target, key)
        if len(words) == 1:
            return f"{section}.{key} = {current}"
        once = len(words) > 2 and words[-1].lower() == "once"
        text = " ".join(words[1:-1] if once else words[1:])
        try:
            value = config.parse_setting(section, key, text.lower() if isinstance(current, str) else text)
        except ValueError as e:
            return str(e)
        setattr(target, key, value)
        log.info("SET %s.%s: %s -> %s%s", section, key, current, value, " (once)" if once else "")
        history.record("owner", f"/set {section}.{key}: {current} -> {value}" + (" (until restart)" if once else ""))
        if once:
            return f"{section}.{key}: {current} -> {value} (until Bob restarts)"
        try:
            config.save_local(self.local_config, section, key, value)
        except (OSError, ValueError) as e:
            log.warning("SET could not save %s.%s: %s", section, key, e)
            return f"{section}.{key}: {current} -> {value} now, but I couldn't save it for next time ({e})"
        return f"{section}.{key}: {current} -> {value} (now, and saved to {self.local_config.name})"

    def update_command(self, words: list[str], by: str | None, role: str) -> str | None:
        """/update shows what is new on GitHub; /update confirm installs it and restarts Bob. Owner only."""
        if role != "owner":
            return "only the owner can update Bob"
        who = by or "the console"
        if words and words[0] == "cancel":
            return "cancelled" if self._update_pending.pop(who, None) else "nothing to cancel"
        if words and words[0] == "confirm":
            until = self._update_pending.pop(who, None)
            if until is None or time.monotonic() > until:
                return "type /update first, then /update confirm within a minute"
            if not self._check_lock.acquire(blocking=False):
                return "a check or update is already running"

            def work():
                try:
                    ok, text, changed = self.updater.apply()
                    log.info("UPDATE %s", text) if ok else log.warning("UPDATE failed: %s", text)
                    self.alerts.notify("update", ("Updated: " if ok and changed else "Update failed: ") + text.splitlines()[0], force=not ok)
                    if ok and changed:
                        if os.environ.get("BOB_SUPERVISED") == "1":
                            log.warning("Restarting Bob to run the new code (the service brings him back in a few seconds)")
                            self.restart_requested = True
                            self.quit.set()
                        else:
                            log.warning("Updated. Restart Bob yourself to run the new code (/quit, then start him again)")
                finally:
                    self._check_lock.release()

            threading.Thread(target=work, name="update", daemon=True).start()
            return "updating... (the result appears in the log)"

        if not self._check_lock.acquire(blocking=False):
            return "a check or update is already running"

        def look():
            try:
                ok, text, behind = self.updater.status()
                log.info("UPDATE %s", text) if ok else log.warning("UPDATE: %s", text)
                if ok and behind:
                    self._update_pending[who] = time.monotonic() + 60
            finally:
                self._check_lock.release()

        threading.Thread(target=look, name="update-look", daemon=True).start()
        return "looking on GitHub... (the answer appears in the log)"

    def face_command(self, arg: str, by: str | None, role: str) -> str:
        if role not in ("owner", "operator"):
            return "only the owner or an operator can use /face"
        words = arg.split(None, 1)
        sub = words[0].lower() if words else ""
        rest = words[1].strip() if len(words) > 1 else ""
        who = by or "console"
        faces = self.faces
        if sub in ("", "list", "status"):
            return faces.describe()
        if sub in ("on", "off"):
            faces.enabled = sub == "on"
            if faces.enabled and not faces.available:
                return f"face recognition is on but can't work: {faces.problem}"
            return f"face recognition {'on' if faces.enabled else 'off'} (until Bob restarts; [faces] enabled in config.local.toml makes it permanent)"
        if not faces.enabled:
            return "face recognition is off: /face on (or [faces] enabled = true in config.local.toml)"
        if sub == "remember":
            lowered = rest.lower()
            if lowered == "confirm":
                return faces.confirm_remember(who, lambda: self.camera.grab_bgr(), by)
            if lowered == "cancel":
                return faces.cancel_remember(who)
            return faces.request_remember(who, rest)
        if sub == "improve":
            return faces.improve(rest, by) if rest else "usage: /face improve <name> (stand in front of Bob first)"
        if sub == "forget":
            if rest.lower() == "all":
                return faces.forget_all()
            return faces.forget(rest) if rest else "usage: /face forget <name> | all"
        return "usage: /face [remember NAME | remember confirm | improve NAME | forget NAME|all | on | off]"

    def color_command(self, arg: str) -> str:
        """/color: what colours the camera sees (read-only; it never moves Bob)."""
        if self.colors is None:
            return "colour finding is off or unavailable ([colors] enabled in config.toml; it needs OpenCV)"
        if not self.camera.enabled:
            return "the camera is off: /camera on"
        word = arg.strip().lower()
        if word.split(" ")[0] == "follow":
            return self.color_follow_command(word.split()[1:])
        if word in ("center", "centre"):
            frame = self.camera.grab_bgr()
            if frame is None:
                return "camera unavailable"
            h, s, v, name = self.colors.centre(frame)
            return f"the middle of the picture: hue {h} (0-179), saturation {s}, value {v} (0-255): {name}"
        if word and word != "any" and word not in COLOR_NAMES:
            return f"usage: /color [{'|'.join(COLOR_NAMES)}|center|follow COLOR|follow off]"
        return self.brain.colors_report(word or "any")

    def _color_follow_ok(self) -> bool:
        """Checked every step while following a colour or dancing: it ends the moment the AI is allowed to think again, movement is switched
        off, or somebody starts driving by hand, so Bob never has two things steering him at once."""
        c = self.controls
        return c.motion_enabled and not c.auto and not self._drive_mode

    def stop_color_follow(self, why: str) -> None:
        """Stop every routine that steers him by itself (following a colour, dancing, the wheel test). Called by every override."""
        self.wheel_test.stop(why)
        if self.color_follower is not None:
            self.color_follower.stop(why)
        if self.dancer is not None:
            self.dancer.stop(why)

    def _steering(self) -> str:
        """Who is moving the wheels right now, for the drive recorder."""
        if time.monotonic() - self._last_manual < 1.0:
            return "self" if self._last_himself >= self._last_manual else "hand"
        return self._busy_with() or ("claude" if self.controls.auto or self.controls.busy else "other")

    def _busy_with(self) -> str:
        """The thing that steers him by itself right now, if there is one."""
        for name, thing in (("calibrate", self.calibrating), ("test", self.wheel_test.active), ("dance", self.dancer is not None and self.dancer.active),
                            ("color", self.color_follower is not None and self.color_follower.active), ("follow", self.follower.active),
                            ("goto", self.home.goer is not None and self.home.goer.active)):
            if thing:
                return name
        return ""

    def _recorded(self, result: str) -> None:
        """A recording ended: would it make a good route? (routecheck.py works that out in its own time)"""
        self.timeline.record("recording", result=result)
        if self.selfdrive is not None and self.selfdrive.checker is not None and self.recorder.frames:
            self.selfdrive.checker.ask(self.recorder.name)

    def _wheels_now(self) -> tuple[float, float, float, float]:
        """For self-driving to look at: what the wheels were told (left, right), the least power that turns them, and the speed cap."""
        d = self.drive
        left, right = d.command[:2] if d.moving else (0.0, 0.0)
        return left, right, d.cfg.dc_min_duty if d.cfg.type == "dc" else 0.0, d.speed_cap

    def routine_command(self, arg: str, by: str | None) -> str:
        """/routines, /routine add ..., /routine on|off|test|run|delete NAME (manual 36). Owner only; nothing here moves Bob."""
        r = self.routines
        word, _, rest = arg.strip().partition(" ")
        word = word.lower()
        if not word:
            return r.describe()
        if word == "add":
            try:
                from routines import parse_add
                saved = r.save(parse_add(rest), who=by or "console")
            except ValueError as e:
                return str(e)
            return f"saved {saved.name}: {r.dry_run(saved)}"
        if word not in ("on", "off", "test", "run", "delete") or not rest.strip():
            return "usage: /routines | /routine add NAME at HH:MM [weekdays] do say hi; music play | /routine on|off|test|run|delete NAME"
        found = r.find(rest)
        if found is None:
            return f"there is no routine called {rest.strip()} (/routines lists them)"
        if word in ("on", "off"):
            r.set_enabled(found.id, word == "on", who=by or "console")
            return f"{found.name} is {word}" + (f": {r.dry_run(r.find(found.id))}" if word == "on" else "")
        if word == "test":
            return r.dry_run(found)
        if word == "delete":
            r.delete(found.id, who=by or "console")
            return f"deleted {found.name}"
        history.record("routine", f"{found.name} run by hand", by or "console")
        return "\n".join(r.run(found, why="by hand"))

    def history_command(self, arg: str) -> str:
        """/history [words] [kind:tablet] [since:2d]: the activity history, newest first (manual 36)."""
        words, kind, since = history.parse_query(arg, time.time())
        rows = self.history.search(words, kind, since, limit=25)
        if not rows:
            return "nothing in the activity history matches" if arg.strip() else "the activity history is empty"
        return "\n".join(history.describe(row) for row in reversed(rows)) + \
            f"\n  (/history WORDS, kind:{'|'.join(history.KINDS)}, since:30m|2h|3d)"

    def wheels_command(self, words: list[str]) -> str:
        """/wheels: the pins he expects. /wheels test go: turn each wheel on its own, to check the wiring (manual 35). Moves him, so not for Claude."""
        t = self.wheel_test
        if not words:
            return describe_pins(self.cfg) + "\n  /wheels test checks each wheel (he should be propped up, wheels off the ground)"
        if words[0] in ("off", "stop"):
            if not t.active:
                return t.result or "no wheel test is running"
            t.stop()
            return "stopping"
        if words[0] != "test" or words[1:] not in ([], ["go"]):
            return "usage: /wheels | /wheels test [go] | /wheels off"
        if words[1:] != ["go"]:
            order = "".join(f"\n  {i}. {label}" for i, (_, label) in enumerate(wheel_list(self.cfg), 1)) if not pin_problems(self.cfg) else ""
            return (f"PROP BOB UP so no wheel touches the ground. He turns one at a time, about a second forward, then backward:{order}\n"
                    "Type /wheels test go to start. Space, /stop or /wheels off ends it.")
        if not self.controls.motion_enabled:
            return "movement is disabled (/motion on)"
        if self.follower.active or self.calibrating or (self.dancer is not None and self.dancer.active) \
                or (self.color_follower is not None and self.color_follower.active):
            return "he is busy moving: /stop first, then /clear"
        was_thinking = self.controls.auto
        self.controls.auto = False
        self.controls.stop_gen += 1
        err = t.start(self._color_follow_ok)
        if err is not None:
            self.controls.auto = was_thinking
            return f"can't test the wheels: {err}"
        return ("testing the wheels: watch which one turns" + (" (SIMULATED: the motors aren't connected to this program, so nothing will turn)" if self.drive.sim else "")
                + ("; the AI is paused (/resume lets him think again)" if was_thinking else ""))

    def record_command(self, words: list[str], owner: bool, by: str | None) -> str:
        """/record: pictures together with the steering (manual 35). Only the owner starts or deletes; anyone may see that it runs, and stop it."""
        r = self.recorder
        if r is None:
            return "recording drives is off ([record] enabled in config.toml)"
        word = words[0] if words else ""
        if word in ("off", "stop"):
            if not r.active:
                return r.result or "not recording"
            r.stop(f"stopped by {by or 'the console'}")
            return "recording stopped"
        if not word:
            return r.describe() if owner else ("RECORDING now. /record off stops it" if r.active else "not recording")
        if not owner:
            return "only the owner can start or delete recordings (anyone can stop one: /record off)"
        if word == "delete" and len(words) > 1:
            if words[1] == "all" and words[2:] != ["confirm"]:
                return f"this deletes all {len(r.names())} recordings for good: /record delete all confirm"
            return r.delete(words[1])
        if word != "on" or len(words) > 2:
            return "usage: /record | on [MINUTES] | off | delete NAME | delete all"
        try:
            minutes = float(words[1]) if len(words) > 1 else None
            if minutes is not None and not 0 < minutes <= self.cfg.record.max_minutes:
                raise ValueError
        except ValueError:
            return f"say how many minutes, up to {self.cfg.record.max_minutes:g}"
        err = r.start(minutes)
        if err is not None:
            return f"can't record: {err}"
        self.background(self.audio.say, "I'm recording my drive now.")
        self.timeline.record("recording", started=r.name, by=by)
        return (f"recording for up to {minutes or self.cfg.record.default_minutes:g} min, whenever he moves: pictures and steering, kept on the Pi. "
                "Anyone in view is in the pictures, so tell them. /record off stops it")

    def selfdrive_command(self, words: list[str], owner: bool, by: str | None) -> str:
        """/selfdrive: along a way he was driven once (manual 37). Only the owner sets it up; anyone may switch it off. Nothing here moves him: that takes
        somebody who holds the button in the app (self_move)."""
        sd = self.selfdrive
        if sd is None:
            return "self-driving is off ([selfdrive] enabled in config.local.toml, then restart; manual 37)"
        word = words[0] if words else ""
        if word in ("off", "stop"):
            held = sd.holding()
            sd.stop()
            if held:
                self.drive.stop()
            return "self-driving is off"
        if not word:
            return sd.describe()
        if not owner:
            return "only the owner can set up self-driving (anyone can switch it off: /selfdrive off)"
        if word == "on" and len(words) == 1:
            err = sd.start()
            if err:
                return f"can't start: {err}"
            if sd.may_steer():
                return "on: hold the button on the app's Drive page to let him drive, and stay next to him"
            return (f"{DRIVE_MODELS[sd.model]} says how it would steer, and can't move him" if sd.model == "memory" or sd.connected() else
                    "on, but no driving computer is connected yet: start the driver program there (manual 37)")
        if word == "model" and len(words) == 1:
            return f"{DRIVE_MODELS[sd.model]} (/selfdrive model {'|'.join(DRIVE_MODELS)})"
        if word == "model" and len(words) == 2:
            if words[1] not in DRIVE_MODELS:
                return f"pick one of: {', '.join(DRIVE_MODELS)}"
            self.set_command(f"selfdrive.model {words[1]}", "owner")
            return f"{DRIVE_MODELS[sd.model]} from now on"
        if word == "route" and len(words) == 2:
            if words[1] in ("none", "off"):
                sd.forget_route()
                return "no route, and self-driving is off"
            err = sd.set_route(words[1])
            return f"can't use that: {err}" if err else f"route {sd.route}: {sd.state()['pictures']} pictures" + \
                ("" if sd.model == "memory" else ". While it is on, the driving computer gets them and what the camera sees")
        if word == "check" and len(words) <= 2:
            return sd.check(words[1] if len(words) == 2 else "")
        return f"usage: /selfdrive | on | off | model {'|'.join(DRIVE_MODELS)} | route NAME|none | check [NAME]"

    def dance_command(self, words: list[str]) -> str:
        """/dance [party|wiggle|spin|steps] [seconds]: a little dance that keeps him roughly in one spot. /dance off stops it."""
        d = self.dancer
        if d is None:
            return "dancing is off ([dance] enabled in config.toml)"
        if words and words[0] in ("off", "stop"):
            if not d.active:
                return d.result or "not dancing"
            d.stop()
            return "stopping"
        name, seconds = "party", None
        for word in words:
            if word in DANCE_NAMES:
                name = word
                continue
            try:
                seconds = float(word)
            except ValueError:
                return f"usage: /dance [{'|'.join(DANCE_NAMES)}] [seconds]  or  /dance off"
        c = self.controls
        if not c.motion_enabled:
            return "movement is disabled (/motion on)"
        if self.follower.active or (self.color_follower is not None and self.color_follower.active):
            return "he is following something: stop that first (/follow off, /color follow off)"
        if self.calibrating:
            return "he is calibrating: wait for it to finish"
        was_thinking = c.auto
        c.auto = False                      # the AI and the dance must never steer at once: it stays paused until /resume
        c.stop_gen += 1
        err = d.start(name, seconds, self._color_follow_ok)
        if err is not None:
            c.auto = was_thinking
            return f"can't dance: {err}"
        return (f"dancing the {name} for up to {min(max(seconds or self.cfg.dance.default_seconds, 3.0), self.cfg.dance.max_seconds):.0f}s: "
                "/dance off (or /stop, /estop) ends it" + ("; the AI is paused meanwhile (/resume ends the dance and lets him think again)" if was_thinking else ""))

    def color_follow_command(self, words: list[str]) -> str:
        """/color follow COLOR: drive toward that colour until stopped. /color follow off stops. Owner and operators only (it moves Bob)."""
        f = self.color_follower
        if f is None:
            return "colour following needs colour finding (see /color)"
        if not words:
            return f"usage: /color follow COLOR ({'|'.join(COLOR_NAMES)}) or /color follow off" + (f"  (now following {f.color})" if f.active else "")
        if words[0] in ("off", "stop"):
            if not f.active:
                return f.result or "not following a colour"
            f.stop()
            return "stopping"
        name = words[0]
        if name not in COLOR_NAMES:
            return f"usage: /color follow [{'|'.join(COLOR_NAMES)}] or /color follow off"
        c = self.controls
        if not c.motion_enabled:
            return "movement is disabled (/motion on)"
        if self.follower.active:
            return "he is following a face: /follow off first"
        if self.dancer is not None and self.dancer.active:
            return "he is dancing: /dance off first"
        if self.calibrating:
            return "he is calibrating: wait for it to finish"
        was_thinking = c.auto
        c.auto = False                      # the AI and the follower must never steer at once: it stays paused until /resume
        c.stop_gen += 1
        err = f.start(name, self._color_follow_ok)
        if err is not None:
            c.auto = was_thinking
            return f"can't follow {name}: {err}"
        return (f"following {name} until you stop him: /color follow off (or /stop, /estop)"
                + ("; the AI is paused meanwhile (/resume ends the following and lets him think again)" if was_thinking else ""))

    def pair_command(self, name: str, by: str | None, role: str) -> str:
        """/pair [NAME]: a one-time invite for adding a phone or computer to the Bob app, for one particular person.
        With no name it is for you. The owner can invite anyone; everyone else can only invite themselves."""
        if role not in ("owner", "operator"):
            return "only the owner or an operator can pair a device"
        stream = self.stream
        if stream is None or stream.pairing is None:
            return ("the app's secure port isn't running (needs [stream] https = true and openssl; see the log for why). "
                    "Manual 23 has the details")
        host = socket.gethostname().split(".")[0]
        port = stream._httpsd.server_address[1]
        from appapi import show_code
        if name.strip().lower() == "shared":
            # A tablet for everyone: it belongs to nobody, and people switch in on it with their PIN (pins.py, manual 34)
            if role != "owner":
                return "only the owner can pair a shared tablet"
            code = stream.pairing.new_code(by or "the console", shared=True)
            people = stream.pins.people()
            return (f"Pairing code for a SHARED TABLET: {show_code(code)}\n  Good for 5 minutes, one device. In the Bob app on the tablet choose "
                    f"Add Bob and enter it.\n  It opens on a lock screen; people switch in with their PIN and it locks again after "
                    f"{stream.cfg.tablet_lock_minutes:g} minutes unused.\n"
                    + (f"  People with a PIN: {', '.join(people)}\n" if people else
                       "  Nobody has a PIN yet: set one in the app (More, Tablet PIN) or on the Pi with python3 pins.py set NAME\n")
                    + f"  Bob should appear by himself on this network; if not, enter the address {host}.local:{port}")
        if name.strip().lower() == "driver":
            # A computer that suggests steering (selfdrive.py, manual 37): it belongs to nobody and can only look and suggest
            if role != "owner":
                return "only the owner can pair a driving computer"
            code = stream.pairing.new_code(by or "the console", driver=True)
            return (f"Pairing code for a DRIVING COMPUTER: {show_code(code)}\n  Good for 5 minutes, one computer. There, run: python -m driver pair "
                    f"{host}.local:{port}\n  While /selfdrive is on with GNM or ViNT, it can see the camera and suggest steering. Nothing else")
        try:
            me = self.identity.resolve(by) if by else self.identity.resolve(self.identity.owner)
            target = self.identity.resolve(name) if name.strip() else me
        except IdentityError as e:
            return f"can't do that: {e}"
        problem = self.identity.invite_problem(me, target)
        if problem:
            return f"can't do that: {problem}"
        code = stream.pairing.new_code(by or "the console", target)
        advice = self.identity.advice(target)
        return (f"Pairing code for {target.label}: {show_code(code)}\n  Good for 5 minutes, one device. In the Bob app choose Add Bob and enter it.\n"
                + (f"  {advice}\n" if advice else "") +
                f"  Bob should appear by himself on this network; if not, enter the address {host}.local:{port}\n"
                f"  His certificate: {stream.fingerprint[:16]}... (the app checks it)")

    def nick_command(self, words: list[str], role: str) -> str:
        """/nick: the nicknames people gave themselves in the app (they only change what the app shows); /nick NAME clear removes one."""
        if role != "owner":
            return "only the owner can see or clear nicknames (people set their own in the app: More, Your name)"
        stream = self.stream
        if stream is None:
            return "the app's secure port isn't running"
        if words:
            rest = words[0] if len(words) == 1 else " ".join(words)
            name = rest[:-len(" clear")] if rest.lower().endswith(" clear") else None
            if not name:
                return "usage: /nick | /nick NAME clear"
            return f"cleared {name}'s nickname" if stream.nicknames.clear(name) else f"{name} has no nickname"
        nicks = stream.nicknames.all()
        return ("Nicknames (shown in the app only; the real names are still used everywhere else):\n  " +
                "\n  ".join(f"{k} is shown as {v}" for k, v in sorted(nicks.items()))) if nicks else "Nobody has a nickname."

    def pin_command(self, words: list[str], role: str) -> str:
        """/pin: who has a PIN for shared tablets; /pin clear NAME. PINs are never typed here (they would show in the console):
        people set their own in the app, and the owner can set anyone's on the Pi with python3 pins.py set NAME."""
        if role != "owner":
            return "only the owner can manage PINs (set your own in the app: More, Tablet PIN)"
        stream = self.stream
        if stream is None:
            return "the app's secure port isn't running"
        if words and words[0].lower() == "clear":
            if len(words) < 2:
                return "usage: /pin clear NAME"
            if not stream.pins.clear(words[1]):
                return f"{words[1]} has no PIN"
            locked = stream.sessions.close_person(words[1])
            return f"cleared {words[1]}'s PIN" + (f"; locked {locked} tablet(s) they were using" if locked else "")
        people = stream.pins.people()
        return (("PINs for shared tablets: " + ", ".join(people)) if people else "Nobody has a PIN for shared tablets yet.") + \
            "\n  (/pin clear NAME; set one with: python3 pins.py set NAME, or in the app under More, Tablet PIN)"

    def devices_command(self, words: list[str], role: str) -> str:
        if role not in ("owner", "operator"):
            return "only the owner or an operator can manage paired devices"
        store = self.stream.devices if self.stream else None
        if store is None:
            return "the app's secure port isn't running"
        if words and words[0].lower() == "share":
            rest = words[1].rsplit(None, 1) if len(words) > 1 else []
            if role != "owner":
                return "only the owner can make a device a shared tablet"
            if len(rest) != 2 or rest[1].lower() not in ("on", "off"):
                return "usage: /devices share NAME on|off"
            hit = store.set_shared(rest[0], rest[1].lower() == "on")
            if hit is None:
                return f"no paired device called {rest[0]}"
            self.stream.sessions.close(hit)
            return (f"{hit} is now a shared tablet: it opens on a lock screen and people switch in with their PIN" if rest[1].lower() == "on"
                    else f"{hit} is a personal device again")
        if words and words[0].lower() == "remove":
            if len(words) < 2:
                return "usage: /devices remove NAME"
            return f"removed {words[1]}: it has to pair again" if store.remove(words[1]) else f"no paired device called {words[1]}"
        if words and words[0].lower() in ("rename", "claim"):
            if role != "owner":
                return f"only the owner can {words[0].lower()} a device"
            rename = words[0].lower() == "rename"
            text, joint = words[1] if len(words) > 1 else "", " to " if rename else " for "
            # Names can hold the joining word too ("Notes for Kai"), so the longest name that is a paired device wins.
            cuts = [m.start() for m in re.finditer(joint, text, re.IGNORECASE)]
            cut = next((i for i in reversed(cuts) if store.find(text[:i].strip())), cuts[0] if cuts else None)
            if cut is None:
                return "usage: /devices rename NAME to NEW NAME" if rename else "usage: /devices claim NAME for PERSON"
            return (self.rename_device if rename else self.claim_device)(text[:cut].strip(), text[cut + len(joint):].strip())
        rows = store.describe()
        return ("Paired devices:\n  " + "\n  ".join(rows) if rows else "No devices are paired. /pair makes a code.") + \
            "\n  (/devices remove NAME to take one out; /devices rename NAME to NEW NAME; /devices claim NAME for PERSON when it is nobody's yet;" \
            "\n   /devices share NAME on|off for a tablet everyone uses)"

    def known_people(self) -> list[str]:
        """Names worth offering when saying whose a device is: the Pi's logins, people with a profile, and people with a device."""
        names = {n.casefold(): n for n in self.identity.logins()}
        devices = self.stream.devices.listing() if self.stream else []
        for n in [*self.profiles.document()["people"], *(d["person"] for d in devices if d["person"])]:
            names.setdefault(n.casefold(), n)
        return sorted(names.values(), key=str.casefold)

    def rename_device(self, name: str, to: str) -> str:
        """Give a paired device another name (owner only: checked by whoever calls this)."""
        store = self.stream.devices
        hit = store.find(name)
        info = next((d for d in store.listing() if d["name"] == hit), None)
        if info and not (info["person"] or info["shared"] or info["driver"]) and to.strip().casefold() in {p.casefold() for p in self.known_people()}:
            # A device that is nobody's yet is judged by its own name, so this would quietly give it that person's limits.
            return f"{to.strip()} is a person's name. To make {hit} theirs: /devices claim {hit} for {to.strip()}"
        try:
            old, new = store.rename(name, to)
        except ValueError as e:
            return str(e)
        self.stream.device_renamed(old)
        return f"{old} is now called {new}"

    def claim_device(self, name: str, person: str) -> str:
        """Say whose a device is that belongs to nobody yet (owner only: checked by whoever calls this)."""
        try:
            who = self.identity.resolve(person)
            hit = self.stream.devices.claim(name, who)
        except ValueError as e:                     # (an IdentityError is one too)
            return str(e)
        return f"{hit} is now for {who.label}"

    def check_command(self) -> str | None:
        """/check can take many seconds (network lookups, the camera), so it runs beside the console, never inside it."""
        if not self._check_lock.acquire(blocking=False):
            return "a check is already running"

        def work():
            try:
                log.info("%s", format_report(run_checks(self, BASE)))
            except Exception as e:
                log.warning("/check failed: %s", e)
            finally:
                self._check_lock.release()

        threading.Thread(target=work, name="check", daemon=True).start()
        return "checking (this can take up to 20 seconds; the report appears in the log)..."

    def detach_command(self, by: str | None) -> str:
        """/detach: the same as Ctrl-B then d. Leaves tmux and keeps Bob running."""
        if by is not None:
            return "/detach only works in the tmux console Bob was started in (in bob-console, /detach or Ctrl-C leaves)"
        if not os.environ.get("TMUX"):
            return "Bob isn't running inside tmux, so there is nothing to detach from (use /quit to stop him)"
        import subprocess
        try:
            name = subprocess.run(["tmux", "display-message", "-p", "#{session_name}"], capture_output=True,
                                  text=True, timeout=3).stdout.strip()
            done = subprocess.run(["tmux", "detach-client", "-s", name] if name else ["tmux", "detach-client"],
                                  capture_output=True, text=True, timeout=3)
        except (OSError, subprocess.SubprocessError) as e:
            return f"couldn't run tmux: {e}"
        return "" if done.returncode == 0 else f"tmux said: {done.stderr.strip() or done.returncode}"

    def _battery_says(self, text: str, priority: str) -> None:
        self.timeline.record("battery", text=text)
        self.alerts.notify("battery", text, priority, force=priority == "urgent")
        if self.cfg.battery.say and not self.sleep.asleep():
            self.background(self.audio.say, text)

    def _battery_empty(self, text: str) -> str:
        """The battery is empty (battery.py decided so): stop, and power the Pi off cleanly. Returns "", or why he can't."""
        self.drive.stop()
        ok, why = self.power.at_once()
        if not ok:
            return why
        self.controls.auto = False
        self.alerts.notify("battery", text, "urgent", force=True)
        self.timeline.record("power", action="shutdown", by="the battery")
        late = threading.Timer(10.0, self.quit.set)      # a speaker that hangs mustn't keep him running until the power is gone
        late.daemon = True
        late.start()

        def goodbye():
            try:
                if self.cfg.battery.say and not self.sleep.asleep():
                    self.audio.say("My battery is empty. Goodbye!")
            finally:
                self.quit.set()
        self.background(goodbye)
        return ""

    def shutdown_command(self, words: list[str], by: str | None, role: str) -> str:
        """/shutdown, then /shutdown confirm: power the Pi off. Two steps, by the same person."""
        if not self.power.allows(role):
            return "powering the Pi off from here isn't allowed for your kind of user ([power] in config.toml)"
        who = by or "the console"
        if words[:1] == ["cancel"]:
            return self.power.cancel(who)
        if words[:1] != ["confirm"]:
            return self.power.request(who)
        ok, message = self.power.confirm(who)
        if not ok:
            return message
        log.warning("SHUTDOWN: %s is powering the Pi off", who)
        again = "Unplug and replug the power" if self.battery is None else \
            "Slide the battery board's switch OFF and ON" if self.battery.plugged else "Plug in the charger"
        self.alerts.notify("power", f"{who} is powering the Pi off. {again} to start it again.", force=True)
        self.timeline.record("power", action="shutdown", by=by or "console")

        def goodbye():
            try:
                self.audio.say("Shutting down now. Goodbye!")
            finally:
                self.quit.set()           # main() shuts Bob down cleanly, then runs the power-off
        self.background(goodbye)
        return f"Shutting down: stopping Bob, then powering the Pi off. {again} to start it again."

    def search_command(self, query: str) -> str:
        if not self.index.enabled:
            return "the search index is off: set [index] enabled = true in config.toml"
        if not query.strip():
            return ("usage: /search WORDS [kind:estop] [source:timeline|note|person|radio|log|manual] [since:2h|3d|today|2026-10-16]\n"
                    "  e.g. /search lens covered  |  /search kind:estop since:yesterday  |  /search calibrate source:manual")
        try:
            hits = self.index.search(query, 20)
        except ValueError as e:
            return str(e)
        return "\n".join(self.index.format_hit(h) for h in reversed(hits)) or "nothing found"

    def index_command(self, words: list[str]) -> str:
        if not words:
            return self.index.status() + "  (/search WORDS; /index sync|rebuild|ai on|off)"
        if words[0] == "sync":
            self.index.sync()
            return self.index.status()
        if words[0] == "rebuild":
            return self.index.rebuild()
        if words[0] == "ai" and len(words) == 2 and words[1] in ("on", "off"):
            self.controls.recall_ai = words[1] == "on"
            return f"Bob {'may' if self.controls.recall_ai else 'may NOT'} search his history"
        return "usage: /index | sync | rebuild | ai on|off"

    def tag_min_command(self, words: list[str]) -> str:
        """/tags min: how big (in pixels) a tag must look before Bob believes it. Measured, typed, or reset."""
        cfg = self.cfg.home
        lo, hi = TAG_MIN_LIMITS
        if not words:
            if self.drive.moving:
                return "hold still: he's moving"
            size, text = self.home.measure_tag()
            if size is None:
                return text
            cfg.tag_min_px = self.tuning_extra["tag_min_px"] = max(lo, min(hi, round(size * 0.9)))
            save_tuning(self.cfg.drive, self.calibration, self.tuning_extra)
            return f"{text}\nMinimum set to {cfg.tag_min_px:g} px (90% of that) and saved: tags that look smaller, meaning further away, are ignored."
        if words == ["reset"]:
            cfg.tag_min_px = self.default_tag_min
            self.tuning_extra.pop("tag_min_px", None)
            save_tuning(self.cfg.drive, self.calibration, self.tuning_extra)
            return f"minimum back to {cfg.tag_min_px:g} px (config.toml)"
        try:
            value = float(words[0])
        except ValueError:
            return "usage: /tags min | /tags min <pixels> | /tags min reset"
        cfg.tag_min_px = self.tuning_extra["tag_min_px"] = max(lo, min(hi, value))
        save_tuning(self.cfg.drive, self.calibration, self.tuning_extra)
        return f"minimum set to {cfg.tag_min_px:g} px and saved"

    def _announce_locate(self, session: int) -> None:
        """After a /locate: say the room out loud if it worked. Runs off the console thread."""
        finder = self.home.finder
        outcome = finder.outcome(session, self.cfg.home.tag_search_seconds + 130)
        if outcome and outcome[0]:
            room, _ = self.home.where()
            self.audio.play("chirp")
            self.audio.say(f"I'm in the {room}." if room else "I found a room tag.")
        log.info("LOCATE %s", outcome[1] if outcome else "no result")

    def _announce_goto(self, session: int) -> None:
        goer = self.home.goer
        outcome = goer.outcome(session, self.cfg.home.goto_seconds + 130)
        if outcome and outcome[0]:
            self.audio.play("chirp")
        log.info("GOTO %s", outcome[1] if outcome else "no result")

    def timeline_command(self, words: list[str]) -> str:
        tl = self.timeline
        if not words:
            return tl.describe() + "  (/timeline on|off, show [n], clear)"
        if words[0] in ("on", "off"):
            tl.enabled = words[0] == "on"
            return "timeline " + ("recording" if tl.enabled else "stopped (existing records are kept; /timeline clear deletes them)")
        if words[0] == "show":
            rows = tl.recent(int(words[1]) if len(words) > 1 and words[1].isdigit() else 20)
            return "\n".join(tl.format(r) for r in rows) or "nothing recorded yet"
        if words[0] == "clear":
            removed = tl.clear()
            self.index.forget("timeline")
            return f"deleted {removed} timeline files and their search records"
        return "usage: /timeline | on | off | show [n] | clear"

    def calibrate_command(self, words: list[str]) -> str:
        what = words[0] if words else "show"
        if what == "show":
            turn, right = self.calibration.get("turn"), self.calibration.get("turn_right")
            d = self.cfg.drive
            rates = lambda r: ", ".join(f"{k}: {v:g}" for k, v in r.items())
            return ((f"measured turn rates (deg/s at command speed, speed cap {self.calibration.get('cap', 1.0):.2f}): {rates(turn)}"
                     + (f"; to the right {rates(right)}" if right else "")
                     + (f"; {self.calibration['lag']:.2f}s to get going" if self.calibration.get("lag") else ""))
                    if turn else "no turn calibration yet (/calibrate turn)") + \
                f"\ntrims: left {d.left_trim:+.3f}, right {d.right_trim:+.3f}; backing up: left {d.back_left_trim:+.3f}, right {d.back_right_trim:+.3f}" + \
                f"\nlowest motor power {d.dc_min_duty:.2f}"
        if what == "undo":
            if self.calibrating:
                return "a calibration is running (/calibrate cancel)"
            if self._calib_undo is None:
                return "nothing to undo since Bob started"
            values, calib = self._calib_undo
            self._calib_undo = None
            for key, value in values.items():
                setattr(self.cfg.drive, key, value)
            self.calibration = self.controls.calibration = calib
            save_tuning(self.cfg.drive, self.calibration, self.tuning_extra)
            return "put back the trims, motor power and turn rates from before the last calibration"
        if what == "cancel":
            if self.calibrating:
                self.calibrating.cancel = True
                return "cancelling..."
            return "no calibration is running"
        if what not in ("auto", "turn", "straight", "power"):
            return "usage: /calibrate auto | power | straight | turn | show | undo | cancel   (add 'go' to start)"
        if self.calibrating:
            return "a calibration is already running (/calibrate cancel)"
        if self.drive.estop.is_set():
            return "E-stop active - /clear first"
        if self.controls.auto or self.follower.active or self.wheel_test.active:
            return "pause Bob first (/pause): calibration needs the wheels to itself"
        if not self.camera.enabled or self.camera.grab_bgr() is None:
            return "calibration needs the camera (is it on?)"
        d = self.cfg.drive
        if what == "power" and d.type != "dc":
            return "finding the lowest motor power is for DC motors only"
        plan = ("Bob will do the whole set, about 4 minutes: find the lowest motor power, fix his drift forward and backward (checking that it really got "
                "better), then measure his turns. He needs a metre of clear floor ahead AND behind, room to turn, and a room with some detail in view (not a "
                "blank wall). Nobody should walk past. /calibrate undo puts the old values back."
                if what == "auto" else
                "Bob will try each side's wheels with more and more power until they just turn him. He moves only a few degrees each way, and needs a room "
                "with some detail in view (not a blank wall). Do this before the other calibrations."
                if what == "power" else
                "Bob will spin left and right in short bursts (5 pairs at each of 3 speeds), "
                "so he needs clear floor around him and a room with some detail in view (not a blank wall)."
                if what == "turn" else
                "Bob will drive forward and back to fix drift going forward, and then BACKWARD and forward to fix drift going backward "
                "(about half a metre each way at the normal 1.2 s, 6 to 10 times, then again with the new trim to check it; /calibrate straight go 0.6 makes each run shorter; add 'forward' or 'back' to do only "
                "that part). He needs a metre of clear floor ahead AND behind him (his distance sensor can't see behind), and a room with some detail in view "
                "(not a blank wall).")
        if words[1:2] != ["go"]:
            return f"{plan}\nIt runs at the current speed cap ({self.drive.speed_cap:.2f}). Type '/calibrate {what} go' to start, or press Space to stop."
        if what != "straight" and words[2:]:
            return f"usage: /calibrate {what} go"
        run_seconds, reverse, forward = None, True, True
        if what == "straight":
            for word in words[2:]:
                if word == "forward":
                    reverse = False                    # skip the backing-up part (no clear floor behind him)
                    continue
                if word in ("back", "backward", "reverse"):
                    forward = False                    # only the backing-up part
                    continue
                try:
                    run_seconds = float(word)
                except ValueError:
                    return ("usage: /calibrate straight go [SECONDS] [forward|back]   (SECONDS: each run, 0.4 to 2, default 1.2; "
                            "'forward' does only the forward part, 'back' only the backing-up part)")
                if not 0.4 <= run_seconds <= 2.0:
                    return "each run should be between 0.4 and 2 seconds (the default is 1.2)"
            if not forward and not reverse:
                return "choose one: forward or back (leave both out to do both parts)"

        def run():
            cal = Calibrator(self.camera, self.drive, self.ranger, self.cfg.camera.fov_deg, say=lambda m: log.info("%s", m),
                             save_failed=BASE / "captures")
            self.calibrating = cal
            before = ({k: getattr(d, k) for k in TUNABLE}, dict(self.calibration))
            try:
                if what in ("auto", "power") and d.type == "dc":
                    res = cal.power()
                    self._calib_undo, d.dc_min_duty = before, res["min_duty"]
                    save_tuning(d, self.calibration, self.tuning_extra)
                    log.info("CALIB done: the left side turns from %.0f%% power and the right from %.0f%%; lowest motor power now %.2f - saved",
                             res["left"] * 100, res["right"] * 100, d.dc_min_duty)
                if what in ("auto", "straight"):
                    try:
                        res = cal.straight(**({"seconds": run_seconds} if run_seconds else {}), reverse=reverse, forward=forward, repeats=2, verify=True)
                        self._calib_undo = before
                        self._save_straight(res, forward)
                    except RuntimeError as e:
                        if what != "auto" or cal.cancel or self.drive.estop.is_set():
                            raise
                        log.warning("CALIB: couldn't fix the drift (%s); going on with the turns", e)
                if what in ("auto", "turn"):
                    res = cal.turn()
                    self._calib_undo = before
                    self.calibration = {**res, "cap": round(self.drive.speed_cap, 3)}
                    self.controls.calibration = self.calibration
                    save_tuning(d, self.calibration, self.tuning_extra)
                    rates = lambda r: ", ".join(f"{k}: {v:g}" for k, v in r.items())
                    log.info("CALIB done: turn rates (deg/s at command speed): left %s; right %s; %.2fs to get going - saved, and Bob has been told",
                             rates(res["turn"]), rates(res["turn_right"]), res["lag"])
                if what == "auto":
                    log.info("CALIB all done. /calibrate show lists it, /fwd 3 shows how straight he goes, /calibrate undo puts the old values back")
                    self.background(self.audio.say, "All calibrated.")
            except Exception as e:
                log.error("CALIB failed: %s", e)
            finally:
                self.drive.stop()
                self.calibrating = None

        threading.Thread(target=run, name="calibrate", daemon=True).start()
        return f"calibrating ({what}); watch the log. Space = emergency stop."

    def _save_straight(self, res: dict, forward: bool) -> None:
        """Use and save what Calibrator.straight() found, and say in the log what changed."""
        d = self.cfg.drive
        if forward:                                      # a part that wasn't run leaves its saved trims exactly as they were
            d.right_trim, d.left_trim = res["right_trim"], res["left_trim"]
        if "back_right_trim" in res:
            d.back_right_trim, d.back_left_trim = res["back_right_trim"], res["back_left_trim"]
        save_tuning(d, self.calibration, self.tuning_extra)
        for part, pre, left, right, check in (("going forward", "", d.left_trim, d.right_trim, "/fwd 3"),
                                              ("backing up", "back_", d.back_left_trim, d.back_right_trim, "/back 3")):
            if f"{pre}drift_before" not in res:
                continue
            after = res.get(f"{pre}drift_after")
            if res.get(f"{pre}kept"):
                log.info("CALIB done: %s he drifts %+.1f deg/s, and no other trim did better: kept left %+.3f, right %+.3f", part,
                         res[f"{pre}drift_before"], left, right)
            else:
                log.info("CALIB done: %s he drifted %+.1f deg/s%s; trims now left %+.3f, right %+.3f - saved. Try %s", part, res[f"{pre}drift_before"],
                         f", now {after:+.1f}" if after is not None else "", left, right, check)
        if "back_error" in res:
            log.warning("CALIB: %sbacking up couldn't be measured (%s); set it by hand with /trim back left|right X",
                        "the forward trim is saved, but " if forward else "", res["back_error"])

    FOLLOW_PHRASES = {"follow me", "come with me", "come here", "come to me", "follow"}
    STOP_PHRASES = {"stop", "halt", "freeze", "stay", "stay there", "stop following", "stop it"}

    def voice_command(self, text: str) -> str | None:
        """Short spoken commands handled right here, without waiting for Claude: 'follow me' and 'stop'.
        Only an utterance that is exactly one of these counts, so ordinary sentences never trigger it."""
        words = " ".join(w for w in re.sub(r"[^\w\s']", " ", text.lower()).split() if w not in ("please", "bob", "now"))
        if words in self.STOP_PHRASES:
            self.follower.stop("told to stop")
            self.stop_color_follow("told to stop")
            self.drive.stop()
            self.controls.auto = False
            self.controls.stop_gen += 1
            return "stopped (AI paused)"
        if words in self.FOLLOW_PHRASES and self.controls.motion_enabled:
            err = self.follower.start(30.0)
            return "following" if err is None else f"can't follow: {err}"
        return None

    def heard(self, text: str, ptt: bool) -> None:
        """A transcript from the microphone. Push-to-talk gets an answer now, even while paused."""
        log.info("HEARD %s", text)
        if (done := self.voice_command(text)) is not None:
            log.info("VOICE command: %s", done)
            return
        self.controls.post(text)
        if ptt and not self.controls.auto and not self.drive.estop.is_set():
            self.controls.step_once.set()

    def shutdown(self) -> None:
        log.info("Shutting down")
        self._staging_halt.set()
        self.usb.stop()
        if self.battery is not None:
            self.battery.stop()
        self.follower.stop("shutting down")
        self.stop_color_follow("shutting down")
        if self.selfdrive is not None:
            self.selfdrive.stop()
            if self.selfdrive.checker is not None:
                self.selfdrive.checker.close()
            if self.selfdrive.memory is not None:
                self.selfdrive.memory.close()
        self.routines.stop()
        if self.recorder is not None:
            self.recorder.stop("Bob was shutting down")
            self.recorder.wait(2)
        if self.ble:
            self.ble.stop()
        if self.music:
            self.music.stop()     # puts the music volume back if it was ducked
        if self.gamepad:
            self.gamepad.stop()
        if self.microbit:
            self.microbit.stop()
        self.listener.stop()
        self.index.stop()
        self.home.stop()
        if self.radio:
            self.radio.stop()
            if self.radio.is_alive():
                self.radio.join(3)
        self.brain.halt.set()
        self.controls.wake.set()
        self.drive.emergency_stop()  # no new moves while the brain winds down
        if self.brain.is_alive():
            self.brain.join(5)
        self.controls.usage.flush()           # after the last thought has been counted
        if self.stream:
            self.stream.stop()
        self.drive.close()
        self.ranger.close()
        self.camera.close()

    # ---- manual driving: for one person, or for everyone attached ------------------------------------------
    @property
    def drive_mode(self) -> bool:
        """Is Bob under manual control (AI paused)? Who is driving is in drive_users."""
        return self._drive_mode

    @drive_mode.setter
    def drive_mode(self, value: bool) -> None:
        if value:                                   # old-style "drive mode on" means the console is driving
            self.join_drive(None)
            return
        with self._drive_lock:
            self._drive_mode = False
            self.drive_users = set()

    def driving_for(self, who: str | None) -> bool:
        """Is this person's keyboard (or controller) driving? `None` is the console Bob runs in."""
        with self._drive_lock:
            return self._drive_mode and (who or "console") in self.drive_users

    def join_drive(self, who: str | None, everyone: bool = False) -> None:
        """Start manual driving for one person, or (everyone) for everyone attached right now."""
        names = {who or "console"}
        if everyone:
            names |= {"console"} | set(getattr(getattr(self, "remote", None), "drivers", lambda: [])())
            if self.gamepad is not None and self.gamepad.connected:
                names.add("gamepad")
            if self.microbit is not None and self.microbit.connected:
                names.add("microbit")
        with self._drive_lock:
            self.drive_users = (self.drive_users | names) if self._drive_mode else names
            self._drive_mode = True

    def leave_drive(self, who: str | None) -> None:
        """One person stops driving. Manual control ends when nobody is left driving."""
        with self._drive_lock:
            if not self._drive_mode:
                return
            self.drive_users.discard(who or "console")
            if not self.drive_users:
                self._drive_mode = False

    # ---- overrides ------------------------------------------------------
    def estop(self, source: str = "console") -> None:
        history.record("safety", f"emergency stop ({source})")
        self.follower.stop("emergency stop")
        self.stop_color_follow("emergency stop")
        self.drive.emergency_stop()
        if self.selfdrive is not None:
            self.selfdrive.let_go("emergency stop")            # so he stays where he is after /clear, even with a thumb still on the button
        self.controls.auto = False
        self.controls.stop_gen += 1
        self.drive_mode = False
        log.warning("EMERGENCY STOP (%s) - motors locked, AI paused. /clear to release.", source)
        self.timeline.record("estop", source=source)
        self.alerts.notify("estop", f"Emergency stop ({source}). The motors are locked until someone types /clear.", "high")

    def status_line(self) -> str:
        c = self.controls
        if self.drive.estop.is_set():
            mode = "E-STOP"
        elif self.drive_mode:
            mode = "MANUAL DRIVE"
        elif c.auto and self.sleep.asleep():
            mode = "SLEEPING"
        else:
            mode = "AUTO" if c.auto else "PAUSED"
        return (
            f" BOB  {mode} | {'thinking' if c.busy else 'idle'} | "
            f"motion {'on' if c.motion_enabled else 'OFF'} | "
            f"camera {'on' if self.camera.enabled else 'OFF'} | mic {self.listener.describe()} | "
            + (f"radio {self.radio.state} | " if self.radio else "")
            + ("FOLLOWING | " if self.follower.active else "")
            + (f"FOLLOWING {self.color_follower.color.upper()} | " if self.color_follower is not None and self.color_follower.active else "")
            + ("RECORDING | " if self.recorder is not None and self.recorder.active else "")
            + ("DANCING | " if self.dancer is not None and self.dancer.active else "")
            + ("CALIBRATING | " if self.calibrating else "")
            + ("MUSIC | " if self.music and self.music.playing else "")
            + (f"dist {self.ranger.distance_cm:.0f}cm | " if self.ranger.enabled and self.ranger.distance_cm is not None else "")
            + (f"battery {b['percent'] if b['percent'] is not None else '?'}% | " if self.battery is not None and (b := self.battery.status()) else "")
            + f"audio {'MUTED' if self.audio.muted else 'on'} | cap {self.drive.speed_cap:.2f} | "
            f"tick {c.ticks} | ${c.cost:.3f} | {self.cfg.brain.model}/{self.cfg.brain.effort}"
            + (" | SIM" if self.drive.sim else "")
        )

    def self_move(self, who: str, run: str, press: int, seconds: float, by: str | None = None) -> str:
        """Somebody is holding "Hold to let him drive" in the app (manual 37): he goes on along his route for a moment. Returns "", or why he stops;
        then that press is over, and they have to let go and press again.

        This is the ONLY way from self-driving to the wheels. driveorder.py calls it, so a message that is late, or older than a stop, never gets here;
        and manual() puts the same limits on it as on a move by hand: emergency stop, profile, speed and distance sensor."""
        sd, drive = self.selfdrive, self.drive
        if sd is None:
            return "self-driving is off in his settings (manual 37)"
        profile = self.profiles.for_request(by, "owner" if by is None else "dashboard")
        stops = drive.stops
        why, going = self._not_by_himself(profile), sd.held(who, run, press)
        if not why and going:                                  # the distance sensor cut the last moment short, or a stop came from anywhere at all:
            why = drive.stop_reason or ("somebody stopped him" if stops != self._stops_then else "")     # a voice, /pause, Bluetooth, the console...
        speeds, why = sd.along(who, run, press, drive.speed_cap * profile.speed_scale(drive.speed_cap), refuse=why, by=by)
        if speeds is None:
            if going:                                          # (if not, somebody else may be driving by now)
                drive.stop()
            return why
        self._stops_then = stops
        self.manual(*speeds, seconds, by=by, himself=True)
        if drive.stops != stops:                               # it came at this very moment: the stop wins
            why = "somebody stopped him"
        elif not drive.moving:
            why = drive.stop_reason or "the wheels wouldn't start"
        if why:
            drive.stop()
            sd.let_go(why)
        return why

    def _not_by_himself(self, profile) -> str:
        """Why he may not drive himself at this moment, or "". Asked again for every message, so any of these stops him at once."""
        c = self.controls
        if self.drive.estop.is_set():
            return "the emergency stop is on"
        if not profile.allows("drive"):
            return f"driving isn't allowed for {profile.name} (their profile, manual 32)"
        if not c.motion_enabled:
            return "moving is switched off (/motion on)"
        if c.auto or c.busy:
            return "Claude is awake, and two can't steer at once: switch AI thinking off first"
        return f"he is busy with something else ({name})" if (name := self._busy_with()) else ""

    def manual(self, left: float, right: float, seconds: float, blocking: bool = False, strafe: float = 0.0, by: str | None = None,
               himself: bool = False) -> str:
        """A move by hand. `by` is who asked (None = the owner at the console): their profile may forbid driving or lower the top speed.
        `himself`: they are only holding the button, and he steers (self_move)."""
        if self.drive.estop.is_set():
            return "E-stop active - /clear first"
        profile = self.profiles.for_request(by, "owner" if by is None else "dashboard")
        if not profile.allows("drive"):
            return f"driving isn't allowed for {profile.name} (their profile, manual 32)"
        scale = profile.speed_scale(self.drive.speed_cap)
        if scale < 1.0:
            left, right, strafe = left * scale, right * scale, strafe * scale
        if self.color_follower is not None and self.color_follower.active:
            self.color_follower.stop("someone took over the driving")
        if self.dancer is not None and self.dancer.active:
            self.dancer.stop("someone took over the driving")
        if strafe and not self.drive.mecanum:
            return 'this robot can\'t move sideways: set drive_style = "mecanum" for four mecanum wheels (manual 29)'
        if self.wheel_test.active:
            self.wheel_test.stop("someone took over the driving")
        if not himself and self.selfdrive is not None:
            self.selfdrive.let_go("somebody took over the driving")
        now = self._last_manual = time.monotonic()
        if himself:
            self._last_himself = now               # (selfdrive.py notes when he starts and why he stops)
        elif now - self._last_manual_event > 2.0:   # a held key sends many moves a second: note the start of each burst
            self._last_manual_event = now
            self.timeline.record("manual_move", left=round(left, 2), right=round(right, 2), seconds=round(seconds, 2), by=by,
                                 **({"strafe": round(strafe, 2)} if strafe else {}))
        extra = (strafe,) if strafe else ()          # (only passed when sliding, so every drive keeps working with the old arguments)
        if blocking:
            threading.Thread(target=self.drive.move, args=(left, right, seconds, *extra), daemon=True).start()
        else:
            self.drive.start(left, right, seconds, *extra)
        return f"manual move L={left:+.2f} R={right:+.2f}{f' strafe={strafe:+.2f}' if strafe else ''} {seconds:.1f}s"

    # Commands worth a line in the activity history (only when they change something: not "/devices" alone, nor "show").
    AUDITED = {"update", "shutdown", "pair", "devices", "pin", "pins", "nick", "nickname", "profile", "profiles", "minduty", "trim", "calibrate",
               "record", "selfdrive", "speed", "motion", "camera", "clear", "wheels", "face", "faces"}

    def handle(self, line: str, by: str | None = None, role: str = "owner") -> str | None:
        text = line.strip()
        cmd, _, arg = text[1:].partition(" ") if text.startswith("/") else ("", "", "")
        cmd, arg = cmd.lower(), arg.strip()
        try:
            out = self._handle(line, by, role)
        except ValueError:                                      # a word where a number was needed: say so, don't crash the caller
            return f"/{cmd}: that needs a number there (/help shows how to use it)"
        if cmd in self.AUDITED and (arg or cmd in ("clear", "pair")) and arg.lower() not in ("show", "status", "list") and \
                not (out or "").lower().startswith(("usage", "only ", "/" + cmd + " isn't allowed")):
            result = "" if cmd in ("pair", "nick", "nickname") else f" -> {' '.join(str(out or '').split())[:120]}"   # (never a pairing code)
            history.record("owner", f"/{cmd} {arg}{result}", by or "console")
        return out

    def _handle(self, line: str, by: str | None = None, role: str = "owner") -> str | None:
        """Run one console line. `by` names the person when it came from the shared console or dashboard;
        `role` says what kind of user they are (owner, operator, viewer or dashboard)."""
        line = line.strip()
        if not line:
            return None
        who = f"[{by}] " if by else ""
        profile = self.profiles.for_request(by, role)
        if not line.startswith("/"):
            if not profile.chat:
                return f"talking to Claude isn't allowed for {profile.name} (their profile, manual 32)"
            log.info("YOU  %s%s", who, line)
            self.timeline.record("operator", text=line, by=by)
            self.controls.post(f"{who}{line}", person=self.profiles.person_for(by, role))
            return None if self.controls.auto else "queued for Bob - use /ask to get an answer now"

        cmd, _, arg = line[1:].partition(" ")
        arg = arg.strip()
        c = self.controls
        if not profile.allows(cmd):
            log.info("PROFILE %s may not use /%s", profile.name, cmd.lower())
            return f"/{cmd.lower()} isn't allowed for {profile.name} (their profile, manual 32)"
        if cmd.lower() not in ("ask", "tell", "timeline", "search", "index"):   # /ask is recorded below; the rest would record themselves
            self.timeline.record("operator_command", cmd=cmd.lower(), arg=arg or None, by=by)
        if cmd.lower() in ("ask", "tell"):
            if not arg:
                return "usage: /ask <message> - Bob answers now, even while paused"
            if self.drive.estop.is_set():
                return "E-stop active - /clear first"
            if not profile.chat:
                return f"talking to Claude isn't allowed for {profile.name} (their profile, manual 32)"
            log.info("YOU  %s%s", who, arg)
            self.timeline.record("operator", text=arg, by=by)
            c.post(f"{who}{arg}", person=self.profiles.person_for(by, role))
            if not c.auto:
                c.step_once.set()
            return None

        def secs(default=1.0):
            return float(arg) if arg else default

        match cmd.lower():
            case "help" | "h" | "?":
                return HELP
            case "estop" | "stop":
                self.estop()
            case "clear":
                self.drive.clear_estop()
                return "E-stop released. AI still paused - /resume when ready."
            case "pause" | "hush":
                c.auto = False
                c.stop_gen += 1
                self.follower.stop("paused by the operator")
                self.stop_color_follow("paused by the operator")
                self.drive.stop()
                return "AI paused; any thought in progress is cancelled"
            case "pair":
                return self.pair_command(arg, by, role)
            case "nick" | "nickname" | "nicknames":
                return self.nick_command(arg.split(None, 1), role)
            case "routine" | "routines":
                if role != "owner":
                    return "only the owner can see and change routines"
                return self.routine_command(arg, by)
            case "history":
                if role != "owner" or (by is not None and not profile.owner):
                    return "only the owner can read the activity history"
                return self.history_command(arg)
            case "pin" | "pins":
                return self.pin_command(arg.split(None, 1), role)
            case "devices":
                return self.devices_command(arg.split(None, 1), role)
            case "sleep":
                return self.sleep.set(arg) if role != "viewer" else "view-only users can't change sleep mode"
            case "alerts":
                if arg.lower() == "test":
                    if role not in ("owner", "operator"):
                        return "only the owner or an operator can send a test message"
                    sent = self.alerts.notify("test", f"Test message from {self.cfg.robot_name()}: alerts are working.", force=True)
                    return "test message queued (it should reach your phone in a few seconds)" if sent else \
                        "no NOTIFY_URL is set, so there is nowhere to send it (manual 23)"
                return "alerts: " + self.alerts.describe()
            case "version":
                return describe_version(BASE)
            case "update":
                return self.update_command(arg.lower().split(), by, role)
            case "set":
                return self.set_command(arg, role)
            case "face" | "faces":
                return self.face_command(arg, by, role)
            case "color" | "colour" | "colors" | "colours":
                return self.color_command(arg)
            case "dance":
                return self.dance_command(arg.lower().split())
            case "wheels":
                return self.wheels_command(arg.lower().split())
            case "record":
                return self.record_command(arg.lower().split(), profile.owner, by)
            case "selfdrive":
                return self.selfdrive_command(arg.lower().split(), profile.owner, by)
            case "me" | "whoami":
                name = "the owner" if profile.owner else profile.name
                return f"you are {name}: {profile.summary()}"
            case "profile" | "profiles":
                if role != "owner" or by is not None:
                    return "only the owner can see everyone's profiles (/me shows yours)"
                word = arg.lower()
                if word == "reload":
                    return self.profiles.load()
                if word:
                    return f"{word}: {self.profiles.for_person(word).summary()}"
                return self.profiles.describe() + "\n(edit profiles.toml on the Pi, then /profile reload; manual 32)"
            case "secrets" | "vault":
                if role != "owner":
                    return "only the owner can see where the secrets are kept"
                return vault.describe() + " | change them on the Pi with: python3 vault.py (manual 33); values are never shown here"
            case "ble" | "bluetooth":
                if not self.ble:
                    return "Bluetooth control is off ([ble] enabled = true in config.local.toml, and pip install bless; manual 31)"
                state = "running" if self.ble.running else f"NOT running ({self.ble.error or 'starting'})"
                return f"Bluetooth control {state}: {self.ble.core.status()}"
            case "battery":
                if self.battery is None:
                    return "no battery board: set [battery] enabled = true in config.local.toml (manual 38)"
                return f"battery: {self.battery.describe()}"
            case "usage" | "cost":
                return self.controls.usage.report(c.cost)
            case "think":
                if arg.lower() in ("change", "always"):
                    self.cfg.brain.think_when = "change" if arg.lower() == "change" else "interval"
                    c.wake.set()
                    return ("Bob now thinks only when something changes (or every "
                            f"{self.cfg.brain.idle_max_s:.0f}s)" if arg.lower() == "change"
                            else f"Bob now thinks every {self.cfg.brain.tick_seconds:g}s")
                if arg.lower() == "off":
                    return self.handle("/pause")
                if arg.lower() == "on":
                    return self.handle("/resume")
                return (f"thinking is {'on' if c.auto else 'OFF'}, "
                        f"{'only when something changes' if self.cfg.brain.think_when == 'change' else 'every tick'}"
                        f" ({self.brain.gate.skipped} looks skipped; thresholds: picture {self.cfg.brain.change_percent:g}%, "
                        f"distance {self.cfg.brain.change_distance_cm:g} cm, routine look every {self.cfg.brain.idle_max_s:g}s)"
                        " - /think on|off|change|always")
            case "model":
                if not arg:
                    return f"model: {self.cfg.brain.model} (/model opus|sonnet|haiku)"
                model = MODEL_ALIASES.get(arg.lower(), arg)
                if not model.startswith("claude-"):
                    return "unknown model - try /model opus, sonnet or haiku"
                self.cfg.brain.model = model
                note = "" if model in PRICES else " (cost estimate will use Opus rates)"
                return f"model now {model}, applies from the next thought{note}"
            case "resume" | "go" | "auto":
                if self.drive.estop.is_set():
                    return "E-stop active - /clear first"
                self.drive_mode = False
                c.auto = True
                c.wake.set()
                return "AI running"
            case "step":
                c.step_once.set()
                c.wake.set()
                return "running one tick"
            case "drive":
                if self.drive.estop.is_set():
                    return "E-stop active - /clear first"
                c.auto = False
                everyone = arg.lower() == "all"
                if arg and not everyone:
                    return "usage: /drive (for you) or /drive all (for everyone attached)"
                self.join_drive(by, everyone)
                who = f"{by} is" if by else "you are"
                return ("manual drive for EVERYONE attached right now: " if everyone else f"manual drive ({who} driving; others keep typing): ") + \
                    "WASD/arrows, SPACE stop, Q/ESC exit"
            case "fwd":
                return self.manual(0.6, 0.6, secs(), blocking=True, by=by)
            case "back":
                return self.manual(-0.6, -0.6, secs(), blocking=True, by=by)
            case "left":
                return self.manual(-0.6, 0.6, secs(0.5), blocking=True, by=by)
            case "right":
                return self.manual(0.6, -0.6, secs(0.5), blocking=True, by=by)
            case "strafe":
                side, _, rest = arg.partition(" ")
                if side.lower() not in ("left", "right"):
                    return "usage: /strafe left|right [secs]  (mecanum wheels only)"
                try:
                    secs_ = float(rest) if rest.strip() else 0.8
                except ValueError:
                    return "usage: /strafe left|right [secs]"
                return self.manual(0.0, 0.0, secs_, blocking=True, strafe=-0.6 if side.lower() == "left" else 0.6, by=by)
            case "move":
                try:
                    nums = [float(x) for x in arg.split()]
                except ValueError:
                    nums = []
                if len(nums) not in (3, 4):
                    return "usage: /move L R SECS [STRAFE]"
                return self.manual(nums[0], nums[1], nums[2], blocking=True, strafe=nums[3] if len(nums) == 4 else 0.0, by=by)
            case "motion":
                c.motion_enabled = arg.lower() != "off"
                return f"AI motion {'enabled' if c.motion_enabled else 'DISABLED'}"
            case "camera" | "cam":
                if arg.lower() not in ("on", "off"):
                    return f"camera is {'on' if self.camera.enabled else 'OFF'} - /camera on|off"
                if not self.camera.set_enabled(arg.lower() == "on"):
                    return "camera failed to start (unplugged? see the log); it stays off"
                if not self.camera.available:
                    return f"camera switched {arg.lower()} (no camera hardware detected)"
                return f"camera {'on' if self.camera.enabled else 'OFF - sensor stopped, no frames go to Claude'}"
            case "trim":
                d = self.cfg.drive
                words = arg.lower().split()
                def trims() -> str:
                    return (f"left {d.left_trim:+.3f}, right {d.right_trim:+.3f}; when backing up: left {d.back_left_trim:+.3f}, "
                            f"right {d.back_right_trim:+.3f}")
                if not words:
                    return f"trim: {trims()}  (+0.05 = that wheel 5% faster)"
                try:
                    if words == ["reset"]:
                        d.left_trim = d.right_trim = d.back_left_trim = d.back_right_trim = 0.0
                    elif words == ["back", "reset"]:
                        d.back_left_trim = d.back_right_trim = 0.0
                    elif len(words) == 2 and words[0] in ("left", "right"):
                        setattr(d, f"{words[0]}_trim", max(-0.5, min(0.5, float(words[1]))))
                    elif len(words) == 3 and words[0] == "back" and words[1] in ("left", "right"):
                        setattr(d, f"back_{words[1]}_trim", max(-0.5, min(0.5, float(words[2]))))
                    else:
                        raise ValueError
                except ValueError:
                    return ("usage: /trim | /trim left 0.05 | /trim right -0.03 | /trim back left 0.03 | /trim back right -0.02 "
                            "| /trim back reset | /trim reset   (the 'back' ones are for a wheel being driven backward)")
                save_tuning(d, self.calibration, self.tuning_extra)
                return f"trim saved: {trims()}"
            case "minduty":
                d = self.cfg.drive
                if not arg:
                    return f"minimum motor duty {d.dc_min_duty:.2f} (raise if a wheel hums without turning)"
                d.dc_min_duty = max(0.0, min(0.9, float(arg)))
                save_tuning(d, self.calibration, self.tuning_extra)
                return f"minimum motor duty {d.dc_min_duty:.2f} saved"
            case "listen" | "mic":
                words = arg.lower().split()
                if not words:
                    return self.listener.status()
                if words[0] in ("on", "off"):
                    return self.listener.set_enabled(words[0] == "on")
                if words[0] == "mode" and len(words) == 2:
                    return self.listener.set_mode(words[1])
                if words[0] == "wake":
                    return self.listener.set_wake(arg.lower().partition("wake")[2])
                if words[0] == "threshold" and len(words) == 2:
                    self.listener.threshold = max(0.002, min(0.5, float(words[1])))
                    return f"speech threshold {self.listener.threshold:.3f} (loudness above this counts as speech)"
                return "usage: /listen | on | off | mode ptt|hands-free | threshold 0.03 | wake ..."
            case "radio":
                if not self.radio:
                    return "radio is off: set [radio] enabled = true in config.toml and BOB_RADIO_SECRET in .env"
                parts = arg.split(None, 1)
                sub_cmd = parts[0].lower() if parts else ""
                rest = parts[1] if len(parts) > 1 else ""
                if not sub_cmd:
                    return self.radio.status() + f"; Bob may send: {'yes' if c.radio_ai else 'NO'}"
                if sub_cmd == "log":
                    return "\n".join(self.radio.format_history(int(rest) if rest else 15)) or "no radio messages yet"
                if sub_cmd == "say":
                    if not rest:
                        return "usage: /radio say <message>"
                    return self.radio.send(rest, source="operator")[1]
                if sub_cmd in ("on", "off"):
                    return self.radio.set_enabled(sub_cmd == "on")
                if sub_cmd == "ai" and rest.lower() in ("on", "off"):
                    c.radio_ai = rest.lower() == "on"
                    return f"Bob {'may' if c.radio_ai else 'may NOT'} send radio messages"
                return "usage: /radio | log [n] | say <text> | on | off | ai on|off"
            case "music":
                return self.music_command(arg.split())
            case "calibrate":
                return self.calibrate_command(arg.lower().split())
            case "follow":
                word = arg.lower().strip()
                if word in ("off", "stop"):
                    self.follower.stop()
                    return "stopping" if self.follower.active else "not following"
                if not c.motion_enabled:
                    return "movement is disabled (/motion on)"
                err = self.follower.start(float(word) if word else 30.0)
                return f"following the nearest face (/follow off to stop; the emergency stop works too)" if err is None \
                    else f"can't follow: {err}"
            case "find":
                word = arg.lower().strip()
                if word in ("off", "stop"):
                    self.follower.stop()
                    return "stopping" if self.follower.active else "not looking"
                if not c.motion_enabled:
                    return "movement is disabled (/motion on)"
                err = self.follower.start(float(word) if word else self.cfg.follow.scan_seconds, mode="find")
                if err is not None:
                    return f"can't look: {err}"
                self.background(self._announce_find, self.follower.session)
                return "turning on the spot to look for a face (/find off to stop; the emergency stop works too)"
            case "check":
                return self.check_command()
            case "timeline":
                return self.timeline_command(arg.lower().split())
            case "where":
                if not self.home.enabled:
                    return "Home Assistant isn't set up ([home] in config.toml), so Bob doesn't track rooms"
                if arg:
                    return self.home.set_manual(arg)
                room, why = self.home.where()
                return f"Bob is in the {room} ({why})" if room else f"Bob doesn't know his room ({why or 'use /where <room>'}). Rooms: {', '.join(self.home.rooms.values())}"
            case "locate":
                word = arg.lower().strip()
                if word in ("off", "stop"):
                    if self.home.finder and self.home.finder.active:
                        self.home.finder.stop()
                        return "stopping"
                    return "not looking"
                if not self.home.enabled:
                    return "Home Assistant isn't set up ([home] in config.toml), so Bob doesn't track rooms"
                if not c.motion_enabled:
                    return "movement is disabled (/motion on)"
                status, text = self.home.locate(float(word) if word else None)
                if status == "started":
                    self.background(self._announce_locate, self.home.finder.session)
                    return text + " (/locate off to stop; the emergency stop works too)"
                return text
            case "goto":
                word = arg.strip()
                if word.lower() in ("stop", "off", "cancel"):
                    if self.home.goer and self.home.goer.active:
                        self.home.goer.stop()
                        return "stopping"
                    return "not going anywhere"
                if not self.home.enabled:
                    return "Home Assistant isn't set up ([home] in config.toml), so Bob doesn't use room tags"
                if not word:
                    return "usage: /goto ROOM | /goto stop.  Rooms with a tag: " + (", ".join(self.home.destinations()) or "none")
                if not c.motion_enabled:
                    return "movement is disabled (/motion on)"
                if self.sleep.asleep():
                    return "he is asleep (/sleep off first)"
                if self.drive.estop.is_set():
                    return "E-stop active - /clear first"
                status, text = self.home.goto(word)
                if status == "started":
                    self.background(self._announce_goto, self.home.goer.session)
                    return text + " (/goto stop to cancel; the emergency stop works too)"
                return text
            case "tags":
                if not self.home.enabled:
                    return "Home Assistant isn't set up ([home] in config.toml), so Bob doesn't track rooms"
                words = arg.lower().split()
                if words[:1] == ["min"]:
                    return self.tag_min_command(words[1:])
                if words:
                    return "usage: /tags | /tags min | /tags min <pixels> | /tags min reset"
                return self.home.tags_report(self.camera.grab_bgr() if self.camera.enabled else None)
            case "home":
                return self.home_command(arg.lower().split())
            case "access":
                if not self.access.configured:
                    return "no dashboard tokens are set: add BOB_STREAM_TOKEN or TOKEN_NAME lines to .env (manual 07)"
                return self.access.describe()
            case "shutdown":
                return self.shutdown_command(arg.lower().split(), by, role)
            case "who":
                text = self.remote.describe() if getattr(self, "remote", None) else "off"
                return "the shared console is off ([remote] enabled = true)" if text == "off" else text
            case "search":
                return self.search_command(arg)
            case "index":
                return self.index_command(arg.lower().split())
            case "range" | "sensor":
                words = arg.lower().split()
                if not self.ranger.available and not words:
                    return "no distance sensor: set [sensor] enabled = true in config.toml and wire it up (see README)"
                if not words:
                    return f"{self.ranger.describe()} (stops forward moves inside {self.ranger.stop_cm} cm; /range stop N, /range on|off)"
                if words[0] in ("on", "off"):
                    self.ranger.enabled = words[0] == "on"
                    return f"obstacle reflex {'on' if self.ranger.enabled else 'OFF (the wheels will NOT stop for obstacles)'}"
                if words[0] == "stop" and len(words) == 2:
                    self.ranger.stop_cm = max(3, min(100, int(float(words[1]))))
                    return f"forward moves now stop inside {self.ranger.stop_cm} cm"
                return "usage: /range | on | off | stop <cm>"
            case "talk":
                return self.listener.ptt_toggle()
            case "speed":
                if not arg:
                    return f"speed cap {self.drive.speed_cap:.2f} (/speed 0-1 changes it)"
                value = float(arg)
                if not math.isfinite(value):                     # (NaN would otherwise come out of the clamp as full speed)
                    raise ValueError(arg)
                self.drive.speed_cap = max(0.0, min(1.0, value))
                return f"speed cap {self.drive.speed_cap:.2f}"
            case "say":
                if not arg:
                    return "usage: /say <text>"
                self.background(self.audio.say, arg)
                return f"saying: {arg}"
            case "sound":
                if arg not in SOUNDS:
                    return f"unknown sound - try: {' '.join(SOUNDS)}"
                self.background(self.audio.play, arg)
                return f"playing {arg}"
            case "mute" | "unmute":
                self.audio.muted = cmd == "mute"
                return "audio muted" if self.audio.muted else "audio on"
            case "goal":
                if arg:
                    c.goal = arg
                    c.wake.set()
                return f"goal: {c.goal}"
            case "snap":
                if not self.camera.enabled:
                    return "camera is off - /camera on first"
                jpeg = self.camera.capture_jpeg()
                if jpeg is None:
                    return "camera unavailable"
                path = BASE / "captures" / f"{datetime.now():%Y%m%d-%H%M%S}.jpg"
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(jpeg)
                return f"saved {path.relative_to(BASE)}"
            case "notes":
                return "\n".join(f"  - {n}" for n in self.memory.notes) or "no notes"
            case "people":
                words = arg.split(None, 1)
                if words and words[0].lower() == "forget" and len(words) == 2:
                    done = self.people.forget(words[1])
                    self.index.sync()
                    return f"forgot {words[1]}" if done else f"I don't know a {words[1]}"
                if words and words[0].lower() == "clear":
                    for n in list(self.people.people):
                        self.people.forget(n)
                    self.index.sync()
                    return "forgot everyone"
                return "\n".join(self.people.lines()) or "Bob doesn't know anybody yet (/people forget <name>, /people clear)"
            case "forget":
                self.memory.clear()
                self.index.sync()
                return "notes wiped"
            case "effort":
                if arg not in ("low", "medium", "high", "xhigh", "max"):
                    return "effort must be low|medium|high|xhigh|max"
                self.cfg.brain.effort = arg
                return f"effort {arg}"
            case "detach":
                return self.detach_command(by)
            case "quit" | "exit":
                self.quit.set()
            case _:
                return f"unknown command /{cmd} - try /help"
        return None


def run_headless(ctrl: Controller) -> None:
    def reader():
        for line in sys.stdin:
            try:
                out = ctrl.handle(line)
            except Exception as e:
                out = f"error: {e}"
            if out:
                print(out, flush=True)
        # stdin closed (e.g. under systemd): keep running until signalled
    threading.Thread(target=reader, daemon=True).start()
    ctrl.quit.wait()


def main() -> None:
    ap = argparse.ArgumentParser(description="Bob the Claude-powered robot")
    ap.add_argument("--config", type=Path, default=BASE / "config.toml")
    ap.add_argument("--sim", action="store_true", help="simulate all hardware")
    ap.add_argument("--paused", action="store_true", help="start with the AI paused")
    ap.add_argument("--headless", action="store_true", help="no TUI; log to stdout")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    load_env(BASE / ".env")
    cfg = config.load(args.config)

    (BASE / "logs").mkdir(exist_ok=True)
    log.setLevel(logging.DEBUG if args.debug else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-5s %(message)s", "%H:%M:%S")
    fh = RotatingFileHandler(BASE / "logs" / "bob.log", maxBytes=2_000_000, backupCount=5)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-5s %(name)s: %(message)s"))
    log.addHandler(fh)
    for noisy in ("httpx", "httpcore", "anthropic", "picamera2", "faster_whisper", "huggingface_hub", "hf_xet"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    log.info("%s", vault.open_for_bob())                 # the encrypted secrets, if they have been moved there (manual 33)

    from console import LogBuffer
    logbuf = LogBuffer()          # the console and the phone dashboard both read recent lines from here
    logbuf.setFormatter(fmt)
    log.addHandler(logbuf)
    if args.headless:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        log.addHandler(sh)

    ctrl = Controller(cfg, sim=args.sim, paused=args.paused)
    from remote import RemoteConsole
    ctrl.remote = RemoteConsole(cfg.remote, ctrl, logbuf)
    signal.signal(signal.SIGTERM, lambda *_: ctrl.quit.set())
    signal.signal(signal.SIGHUP, lambda *_: ctrl.quit.set())
    if ctrl.stream:
        ctrl.stream.attach(ctrl, logbuf)
    unclean = mark_running(BASE / ".bob-running")
    ctrl.start()
    ctrl.remote.start()
    ctrl.alerts.start()
    if unclean:
        ctrl.alerts.notify("restart", f"{cfg.robot_name()} started again after an unexpected stop (a crash, a freeze or a power cut).", "high")
    ctrl.alerts.notify("start", f"{cfg.robot_name()} started ({describe_version(BASE).split(',')[0]}).")
    try:
        if args.headless:
            run_headless(ctrl)
        else:
            from console import run_console
            run_console(ctrl, logbuf, BASE / "logs" / "stderr.log")
    except KeyboardInterrupt:
        pass
    finally:
        ctrl.remote.stop()
        ctrl.shutdown()
        clear_running(BASE / ".bob-running")      # a clean stop: the next start will not look like a crash
        ctrl.alerts.notify("stopped", f"{cfg.robot_name()} stopped.")
        ctrl.alerts.stop(3)
        if ctrl.restart_requested:                # a confirmed /update: exit with a failure code so the service restarts him
            print("Restarting to run the updated code", file=sys.stderr)
            sys.exit(75)
        if ctrl.power.requested:                  # a confirmed /shutdown: Bob is stopped cleanly, now power off
            if ctrl.battery is not None and not args.sim and ctrl.power.capable()[0]:
                os.sync()
                ctrl.battery.cut_power()              # half a minute from now, when the Pi has long been off (manual 38)
            ok, message = ctrl.power.execute()
            log.warning("%s", message)
            print(message, file=sys.stderr)


if __name__ == "__main__":
    main()
