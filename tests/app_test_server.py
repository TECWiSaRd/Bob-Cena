"""A small Bob stand-in for testing the Bob app (Dart) against the real Python server code.

Starts the real StreamServer (HTTPS, pairing, the version-1 API) with a pretend controller, and talks to the test over stdin and
stdout, one JSON object per line:

    stdout  {"ready": true, "https_port": 8443, "fingerprint": "..."}        when it is up
    stdin   code     ->  stdout {"code": "K7PQ-2M9X-4TWD"}                  a fresh pairing code
    stdin   handled  ->  stdout {"handled": [["/say hi", "app:Test Mac"]], "moves": [[0.5, 0.5]],
                                      "moved_at": [when each move was obeyed], "clock": the time now}
    stdin   self-stops WHY   ->  {"ok": true}                          from now on he won't drive himself, and says WHY (nothing = he will)
    stdin   ble-rx HEX ->  stdout {"tx": ["HEX", ...]}                       one radio packet from the app, answered the way Bob's
                                                                            Bluetooth side would (blelink.BleCore on the same device list)
    stdin   profile-file PATH        ->  {"ok": true}                       use this profiles.toml (profiles.Profiles), as Bob would
    stdin   profile-allows NAME W..  ->  {"allows": {"W": true, ...}}       what Bob's own profile code decides for that person
    stdin   profiles-file     ->  {"text": "..."}                      the profiles.toml Bob now has on disk
    stdin   code-shared       ->  {"code": ...}                        a code that pairs a shared tablet (/pair shared)
    stdin   pin NAME PIN      ->  {"ok": true}                         give NAME a PIN for shared tablets (as python3 pins.py set does)
    stdin   quit     ->  exits
"""
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import blecodec  # noqa: E402
import blelink  # noqa: E402
import config
from identity import Identity  # noqa: E402
import stream  # noqa: E402
from appapi import show_code  # noqa: E402


class FakeController:
    def __init__(self):
        self.cfg = config.Config()                          # a real one: the app's Manage Bob lists the real live settings
        self.cfg.radio.name, self.cfg.ble.enabled = "TestBob", True
        self.handled, self.moves, self.moved_at = [], [], []
        self.drive = SimpleNamespace(stop=lambda: self.moves.append("stop"), estop=threading.Event(), speed_cap=0.8)
        self.controls = SimpleNamespace(auto=False)
        self.drive_mode = False
        self.stops_himself = ""                              # why he won't drive himself (Controller.self_move), or ""

    def estop(self, source="console"):
        self.moves.append("estop")
        self.drive.estop.set()

    def handle(self, line, by=None, role="owner"):
        self.handled.append([line, by])
        return f"did {line}"

    def set_command(self, arg, role):
        self.handled.append(["/set " + arg, None])
        return f"did /set {arg}"

    def manual(self, left, right, seconds, by=None, **kw):
        self.moves.append([left, right])
        self.moved_at.append(time.monotonic())
        return "moved"

    def self_move(self, who, run, press, seconds, by=None):
        if not self.stops_himself:
            self.moves.append(["self", press])
            self.moved_at.append(time.monotonic())
        return self.stops_himself


def main() -> None:
    base = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
    cfg = config.StreamConfig()
    cfg.host, cfg.port, cfg.https_port, cfg.bonjour = "127.0.0.1", 0, 0, False
    count = [0]

    def picture() -> bytes:                               # a different picture every time, as a real camera gives
        count[0] += 1
        return b"\xff\xd8" + f"jpeg-{count[0]}-".encode() * 50 + b"\xff\xd9"

    srv = stream.StreamServer(cfg, SimpleNamespace(capture_jpeg=picture), base=base)
    ctrl = FakeController()
    srv.controller = ctrl
    ctrl.stream, ctrl.identity = srv, Identity("adam", lambda: ["sam"])
    import bob
    for name in ("known_people", "rename_device", "claim_device"):      # Bob's own code for these, not a stand-in
        setattr(ctrl, name, getattr(bob.Controller, name).__get__(ctrl))
    from profiles import Profiles
    ctrl.profiles = Profiles(base / "profiles.toml", "adam")          # the owner is adam: a device paired for adam is the owner
    import history
    from routines import Routines
    ctrl.history = history.History(base / "history")
    history.set_active(ctrl.history)
    ctrl.routines = Routines(config.RoutinesConfig(timezone="America/Los_Angeles"), base / "routines.json", run_command=ctrl.handle)
    srv.start_identity = Identity("adam", lambda: ["sam"])
    srv.status = lambda: {"mode": "AUTO", "clock": srv.drive_order.now(), "thinking": False, "camera": "on", "mic": "off", "muted": False, "cap": 0.8,
                          "cost": 0.1, "model": "sonnet-5-5", "effort": "low", "version": "test", "rooms": ["Kitchen"],
                          "usage": {"today": 0.5, "all": 3.25, "since": "2026-10-20"}, "events": [], "log": []}
    srv.hub.interval = 0.05
    stream.RECHECK_S = 0.2
    srv.start()
    srv.pairing.identity = srv.start_identity
    core = blelink.BleCore(config.BleConfig(enabled=True), ctrl, srv.devices, run_command=srv.run_command, label_of=srv.person_label)
    assembler = blecodec.LineAssembler()
    print(json.dumps({"ready": True, "https_port": srv._httpsd.server_address[1], "fingerprint": srv.fingerprint}), flush=True)
    for line in sys.stdin:
        word = line.strip()
        if word == "code":
            print(json.dumps({"code": show_code(srv.pairing.new_code("test"))}), flush=True)
        elif word.startswith("code-for "):
            person = srv.pairing.identity.resolve(word[len("code-for "):])
            print(json.dumps({"code": show_code(srv.pairing.new_code("test", person))}), flush=True)
        elif word == "profiles-file":
            path = ctrl.profiles.path
            print(json.dumps({"text": path.read_text() if path.exists() else ""}), flush=True)
        elif word == "code-shared":
            print(json.dumps({"code": show_code(srv.pairing.new_code("test", shared=True))}), flush=True)
        elif word.startswith("pin "):
            name, pin = word[4:].rsplit(None, 1)
            srv.pins.set(name, pin)
            print(json.dumps({"ok": True}), flush=True)
        elif word == "handled":
            print(json.dumps({"handled": ctrl.handled, "moves": ctrl.moves, "moved_at": ctrl.moved_at, "clock": time.monotonic()}), flush=True)
        elif word.startswith("self-stops"):
            ctrl.stops_himself = word[len("self-stops"):].strip()
            print(json.dumps({"ok": True}), flush=True)
        elif word == "viewers":
            print(json.dumps({"viewers": srv.clients}), flush=True)
        elif word == "whose-nobodys":                      # a device paired before people were recorded
            print(json.dumps({"name": srv.devices.add("Old phone")[0]}), flush=True)
        elif word.startswith("profile-file "):
            from profiles import Profiles
            ctrl.profiles = Profiles(Path(word[len("profile-file "):]), "adam")
            print(json.dumps({"ok": True, "problem": ctrl.profiles.problem}), flush=True)
        elif word.startswith("profile-allows "):
            name, *words = word.split()[1:]
            prof = ctrl.profiles.for_person(name.lower())
            print(json.dumps({"allows": {w: prof.allows(w) for w in words}, "chat": prof.chat}), flush=True)
        elif word.startswith("ble-rx "):
            replies = []
            for text in assembler.feed(bytes.fromhex(word[len("ble-rx "):])):
                replies += core.handle(text)
            print(json.dumps({"tx": [piece.hex() for reply in replies for piece in blecodec.chunks(reply)]}), flush=True)
        elif word == "quit":
            break
    srv.stop()


if __name__ == "__main__":
    threading.current_thread().name = "main"
    main()
