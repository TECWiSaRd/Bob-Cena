"""The app's Manage Bob: writing profiles.toml safely, and the owner-only /api/v1/admin routes."""
import http.client
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import pins  # noqa: E402
import profiles  # noqa: E402
from profiles import Profiles  # noqa: E402
from test_appapi import HAVE_OPENSSL, HttpsApiTests  # noqa: E402

pins.SCRYPT = {"n": 2 ** 10, "r": 8, "p": 1}

SAMPLE = {
    "keys_only": True,
    "everyone": {"deny": ["shutdown", "set"], "max_speed": 0.5},
    "people": {
        "kai": {"max_speed": 0.35, "chat": False, "claude_model": "haiku", "daily_usd": 0.5, "about": "Kai is 9.", "goal": "Hide and seek."},
        "Mary  Ann": {"commands": ["say", "dance"]},
    },
}


class WritingProfiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "profiles.toml"
        self.p = Profiles(self.path, "adam")

    def test_a_document_is_saved_checked_and_used(self):
        self.assertIn("2 people", self.p.save_document(SAMPLE))
        self.assertEqual(oct(self.path.stat().st_mode)[-3:], "600")
        self.assertTrue(self.p.per_person_keys_only)
        kai = self.p.for_person("kai")
        self.assertEqual((kai.max_speed, kai.chat, kai.claude_model, kai.daily_usd), (0.35, False, "haiku", 0.5))
        self.assertEqual(self.p.for_person("mary ann").commands, ("say", "dance"))         # names are tidied and compared like logins
        self.assertEqual(self.p.for_person("zoe").max_speed, 0.5)                           # everyone's settings apply to the rest
        again = Profiles(self.path, "adam")                                                 # and it is a real file Bob reads on restart
        self.assertEqual(again.document()["people"]["kai"]["goal"], "Hide and seek.")
        self.assertEqual(again.problem, "")

    def test_the_document_round_trips_through_the_editor(self):
        self.p.save_document(SAMPLE)
        doc = self.p.document()
        self.assertEqual(doc["owner"], "adam")
        self.assertEqual(doc["everyone"], {"deny": ["shutdown", "set"], "max_speed": 0.5})
        self.p.save_document(doc)                                                           # saving what it was given changes nothing
        self.assertEqual(self.p.document()["people"], doc["people"])

    def test_a_bad_document_is_refused_and_nothing_changes(self):
        self.p.save_document(SAMPLE)
        before = self.path.read_text()
        for bad in ({"people": {"kai": {"max_speed": 5}}}, {"people": {"kai": {"nope": 1}}},
                    {"people": {"kai": {"chat": "yes"}}}, {"everyone": {"deny": "shutdown"}},
                    {"people": {'k"ai': {}}}, {"people": {"x" * 41: {}}}, {"people": {"everyone": {}}},
                    {"people": {"Kai": {}, "kai": {}}}, {"surprise": 1}, {"people": {"kai": {"max-speed": 1}}}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.p.save_document(bad)
        self.assertEqual(self.path.read_text(), before)
        self.assertEqual(self.p.for_person("kai").max_speed, 0.35)                          # still the old profiles in force
        self.assertFalse(list(Path(self.tmp.name).glob("*.new")))                           # no half-written file left over

    def test_the_old_file_is_kept_as_a_backup(self):
        self.path.write_text('# my own notes\n[person.kai]\nmax_speed = 0.2\n')
        p = Profiles(self.path, "adam")
        p.save_document(SAMPLE)
        self.assertIn("my own notes", self.path.with_name("profiles.toml.bak").read_text())

    def test_it_can_replace_a_broken_file(self):
        self.path.write_text("[person.kai\nbroken")
        p = Profiles(self.path, "adam")
        self.assertTrue(p.problem)
        self.assertEqual(p.document()["problem"], p.problem)
        p.save_document({"people": {"kai": {"max_speed": 0.4}}})
        self.assertEqual(p.problem, "")
        self.assertEqual(p.for_person("kai").max_speed, 0.4)

    def test_a_broken_file_is_kept_apart_so_the_next_save_cannot_lose_it(self):
        self.path.write_text("[person.kai\nmy careful limits")
        p = Profiles(self.path, "adam")
        p.save_document({"people": {"kai": {}}})
        p.save_document({"people": {"sam": {}}})                                            # (this one's backup is profiles.toml.bak)
        broken = self.path.with_name("profiles.toml.broken")
        self.assertIn("my careful limits", broken.read_text())
        self.assertEqual(oct(broken.stat().st_mode)[-3:], "600")

    def test_an_edit_made_by_hand_on_the_pi_is_not_overwritten(self):
        self.p.save_document(SAMPLE)
        doc = self.p.document()
        by_hand = self.path.read_text() + '\n[person.zoe]\nchat = false\n'
        self.path.write_text(by_hand)
        with self.assertRaisesRegex(ValueError, "/profile reload"):
            self.p.save_document(doc)
        self.assertEqual(self.path.read_text(), by_hand)
        self.p.load()
        with self.assertRaisesRegex(ValueError, "changed somewhere else"):                  # the screen is still the old one
            self.p.save_document(doc)
        self.p.save_document(self.p.document())
        self.assertIn("zoe", self.p.document()["people"])

    def test_two_screens_open_at_once_do_not_undo_each_other(self):
        self.p.save_document(SAMPLE)
        mine, theirs = self.p.document(), self.p.document()
        mine["people"]["kai"]["chat"] = True
        self.p.save_document(mine)
        theirs["people"]["zoe"] = {}
        with self.assertRaisesRegex(ValueError, "changed somewhere else"):
            self.p.save_document(theirs)
        self.assertTrue(self.p.for_person("kai").chat)

    def test_the_editor_sees_command_words_under_their_real_names(self):
        self.path.write_text('[everyone]\ndeny = ["/Mic", "home", "colours"]\n')           # else the switch would show "on" for something blocked
        self.assertEqual(Profiles(self.path, "adam").document()["everyone"]["deny"], ["listen", "lights", "color"])

    def test_a_refused_save_does_not_say_the_real_file_is_broken(self):
        self.p.save_document(SAMPLE)
        with self.assertNoLogs("bob.profiles", level="ERROR"), self.assertRaises(ValueError):
            self.p.save_document({"people": {"kai": {"max_speed": 5}}})

    def test_private_copies_never_reach_git_or_the_pi(self):
        root = Path(__file__).resolve().parent.parent
        self.assertIn("profiles.toml*", (root / ".gitignore").read_text().splitlines())
        self.assertIn("/profiles.toml*", (root / ".rsync-exclude").read_text().splitlines())

    def test_awkward_text_survives_the_trip(self):
        about = 'Likes "quotes", back\\slashes and ünïcode'
        self.p.save_document({"people": {"kai": {"about": about, "commands": ["say"]}}})
        self.assertEqual(Profiles(self.path, "adam").for_person("kai").about, about)

    def test_no_file_to_write_to(self):
        with self.assertRaises(ValueError):
            Profiles(None, "adam").save_document({})

    def test_the_editor_cannot_take_away_the_owners_or_anyones_emergency_stop(self):
        self.p.save_document({"everyone": {"commands": [], "deny": ["estop", "help"]}})
        self.assertTrue(self.p.for_person("kai").allows("estop"))
        self.assertTrue(self.p.for_person("kai").allows("help"))


class SecurityReview(unittest.TestCase):
    """Things a one-off security review found; they stay fixed."""

    def test_names_bob_uses_for_himself_cannot_be_taken_by_someone_in_the_app(self):
        from identity import Identity, IdentityError
        ident = Identity("adam", lambda: ["sam"])
        for name in ("owner", "OWNER", "Owner ", "console", "gamepad", "microbit", "everyone", "someone", "nobody"):
            with self.assertRaises(IdentityError, msg=name):
                ident.resolve(name)
        self.assertEqual(ident.resolve("Grandma Jo").kind, "app")
        self.assertEqual(ident.resolve("ADAM").kind, "owner")                          # the owner's own name is still the owner
        self.assertEqual(ident.resolve("sam").kind, "pi")

    def test_only_bobs_own_hardware_is_called_console_gamepad_or_microbit(self):
        p = Profiles(None, "adam")
        for by in ("console", "gamepad", "microbit", "owner"):
            self.assertEqual(p.person_for(by), profiles.OWNER, by)                      # the local controls and the owner's own token
        for by in ("app:console", "app:gamepad", "app:microbit", "app:owner", "app:Owner", "app:CONSOLE"):
            self.assertNotEqual(p.person_for(by, "dashboard"), profiles.OWNER, by)      # a person paired in the app is never one of them
            self.assertFalse(p.for_request(by, "dashboard").owner, by)
        self.assertEqual(p.person_for("app:adam", "dashboard"), profiles.OWNER)         # the owner's own phone is the owner
        self.assertEqual(p.person_for("app:ADAM", "dashboard"), profiles.OWNER)

    def test_parallel_wrong_pins_cannot_outrun_the_limit(self):
        import threading
        store = pins.PinStore(None)
        store.set("zed", "4821")
        threads = [threading.Thread(target=store.check, args=("zed", f"{1000 + i:04d}")) for i in range(40)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(len(store._wrong["zed"]), pins.MAX_WRONG)                     # 5 counted, the other 35 refused without being checked
        self.assertFalse(store.check("zed", "4821"))                                    # locked, even for the right PIN
        self.assertGreater(store.locked_for("zed"), 0)

    def test_the_right_pin_still_works_while_there_are_tries_left_and_resets_the_count(self):
        store = pins.PinStore(None)
        store.set("zed", "4821")
        for _ in range(pins.MAX_WRONG - 1):
            self.assertFalse(store.check("zed", "0000"))
        self.assertTrue(store.check("zed", "4821"))
        for _ in range(pins.MAX_WRONG - 1):                                             # a fresh allowance after a success
            self.assertFalse(store.check("zed", "0000"))
        self.assertTrue(store.check("zed", "4821"))

    def test_invented_names_cannot_grow_the_lockout_list_without_end(self):
        store = pins.PinStore(None)
        for i in range(2500):
            store.check(f"nobody{i}", "0000")
        self.assertLessEqual(len(store._wrong), 2001)

    def test_a_profiles_document_of_the_wrong_shape_is_a_clean_refusal(self):
        for bad in ({"people": "x"}, {"people": ["a"]}, {"everyone": "x"}, {"everyone": [1]}, {"keys_only": "yes"}, {"people": 5},
                    {"people": {"kai": "x"}}, {"people": {"kai": [1]}}, {"people": {"kai": {"deny": {"a": 1}}}}):
            with self.assertRaises(ValueError, msg=str(bad)):
                profiles.render(bad)

    def test_a_legacy_device_named_like_the_owner_is_not_the_owner(self):
        # A device paired before people were recorded is named whatever it called itself.
        from types import SimpleNamespace
        import appapi
        import identity
        import stream
        store = appapi.DeviceStore(None)
        for name in ("adam", "Adam", "owner", "console", "gamepad"):
            store.add(name, "old")
        srv = stream.StreamServer.__new__(stream.StreamServer)
        srv.devices = store
        srv.controller = SimpleNamespace(identity=identity.Identity("adam", lambda: []))
        for name in ("adam", "Adam", "owner", "console", "gamepad"):
            self.assertEqual(srv.person_label(name), f"device {name}")
            self.assertNotEqual(Profiles(None, "adam").person_for(f"app:device {name}", "dashboard"), profiles.OWNER)
        store.add("Adam's Mac", "old")
        self.assertEqual(srv.person_label("Adam's Mac"), "Adam's Mac")                  # ordinary names are left alone


class TheSettingsList(unittest.TestCase):
    def test_wheel_inversion_is_not_offered_and_values_are_current(self):
        cfg = config.Config()
        cfg.brain.tick_seconds = 3.5
        rows = {r["key"]: r for r in config.setting_info(cfg)}
        self.assertFalse([k for k in rows if k.startswith("drive.")])
        self.assertEqual(rows["brain.tick_seconds"]["value"], 3.5)
        self.assertEqual(set(config.SETTING_LABELS), set(rows))                             # every one has a plain name, and no leftovers
        self.assertEqual((rows["brain.tick_seconds"]["kind"], rows["brain.tick_seconds"]["min"]), ("number", 0.5))
        self.assertEqual(rows["brain.think_when"]["choices"], ["interval", "change"])
        self.assertEqual(rows["brain.fallbacks"]["kind"], "bool")
        for key in rows:
            self.assertIn(tuple(key.split(".")), config.LIVE_SETTINGS)


@unittest.skipUnless(HAVE_OPENSSL, "openssl isn't installed")
class ManageBobApi(HttpsApiTests):
    """Over the real HTTPS server, with a real Profiles and a real config behind a pretend controller."""

    def setUp(self):
        super().setUp()
        from identity import Principal
        self.ctrl.cfg = config.Config()
        self.ctrl.profiles = Profiles(Path(self.tmp.name) / "profiles.toml", "adam")
        self.ctrl.set_command = lambda arg, role: self.ctrl.handled.append(("SET " + arg, None, role)) or f"set {arg}"
        self.tokens = {}
        for device, who in (("Adam's Mac", Principal("adam", "adam", "owner")), ("Sam's phone", Principal("sam", "sam", "pi"))):
            code = self.srv.pairing.new_code("adam", who)
            _, _, status, reply = self.pair(code, device)
            self.assertEqual(status, 200)
            self.tokens[who.key] = reply["token"]
        self.owner, self.sam = self.tokens["adam"], self.tokens["sam"]

    def test_only_the_owner_gets_in_whatever_the_route(self):
        routes = (("GET", "/admin/profiles", None), ("POST", "/admin/profiles", SAMPLE), ("GET", "/admin/settings", None),
                  ("POST", "/admin/settings", {"key": "brain.tick_seconds", "value": "3"}), ("GET", "/admin/devices", None),
                  ("POST", "/admin/devices", {"op": "remove", "name": "x"}), ("POST", "/admin/pair", {"person": "kai"}))
        for method, path, body in routes:
            status, reply = self.call(method, "/api/v1" + path, body, token=self.sam)
            self.assertEqual((status, reply["error"]), (403, "only the owner can manage Bob"), path)
        self.assertEqual(self.ctrl.profiles.document()["people"], {})
        self.assertEqual([h for h in self.ctrl.handled if h[0].startswith(("/devices", "/pair", "SET"))], [])

    def test_a_shared_tablet_switched_in_as_a_friend_is_not_the_owner_but_as_the_owner_it_is(self):
        code = self.srv.pairing.new_code("adam", shared=True)
        _, _, _, tablet = self.pair(code, "Kitchen tablet")
        self.srv.pins.set("sam", "4821")
        self.srv.pins.set("adam", "90210")
        t = tablet["token"]
        get = lambda session: self.call("GET", "/api/v1/admin/profiles", token=t, headers={"X-Bob-Session": session} if session else None)
        self.assertEqual(get(None)[0], 423)                                                  # locked: nothing at all
        sam = self.call("POST", "/api/v1/switch", {"person": "sam", "pin": "4821"}, token=t)[1]["session"]
        self.assertEqual(get(sam)[0], 403)
        adam = self.call("POST", "/api/v1/switch", {"person": "adam", "pin": "90210"}, token=t)[1]["session"]
        self.assertEqual(get(adam)[0], 200)

    def test_profiles_can_be_read_and_saved_by_the_owner(self):
        status, doc = self.call("GET", "/api/v1/admin/profiles", token=self.owner)
        self.assertEqual((status, doc["people"], doc["keys_only"], doc["problem"]), (200, {}, False, ""))
        self.assertIn("drive", [f["word"] for f in doc["features"]])
        self.assertEqual(doc["key_names"]["adam"], "ANTHROPIC_API_KEY_ADAM")
        status, reply = self.call("POST", "/api/v1/admin/profiles", SAMPLE, token=self.owner)
        self.assertEqual(status, 200, reply)
        self.assertEqual(self.ctrl.profiles.for_person("kai").max_speed, 0.35)               # in force at once, no restart
        doc = self.call("GET", "/api/v1/admin/profiles", token=self.owner)[1]
        self.assertEqual(doc["key_names"]["mary ann"], "ANTHROPIC_API_KEY_MARY_ANN")
        self.assertTrue(doc["keys_only"])

    def test_a_bad_profile_is_a_plain_error_and_changes_nothing(self):
        self.call("POST", "/api/v1/admin/profiles", SAMPLE, token=self.owner)
        status, reply = self.call("POST", "/api/v1/admin/profiles", {"people": {"kai": {"max_speed": 9}}}, token=self.owner)
        self.assertEqual(status, 400)
        self.assertIn("max_speed should be between 0 and 1", reply["error"])
        self.assertEqual(self.ctrl.profiles.for_person("kai").max_speed, 0.35)

    def test_settings_are_listed_and_changed_through_the_same_set_command(self):
        status, reply = self.call("GET", "/api/v1/admin/settings", token=self.owner)
        keys = [r["key"] for r in reply["settings"]]
        self.assertIn("brain.tick_seconds", keys)
        self.assertFalse([k for k in keys if k.startswith("drive.")])
        status, reply = self.call("POST", "/api/v1/admin/settings", {"key": "brain.tick_seconds", "value": "3"}, token=self.owner)
        self.assertEqual(status, 200)
        self.assertEqual(self.ctrl.handled[-1], ("SET brain.tick_seconds 3", None, "owner"))

    def test_settings_the_app_may_not_touch_or_values_out_of_range_are_refused(self):
        sets = []
        self.ctrl.set_command = lambda arg, role: sets.append(arg) or "ok"
        for key, value in (("drive.left_invert", "true"), ("drive.max_speed", "1"), ("brain.tick_seconds", "0.01"),
                           ("brain.tick_seconds", "abc"), ("brain.effort", "extreme"), ("nope.nothing", "1"), ("", "")):
            status, reply = self.call("POST", "/api/v1/admin/settings", {"key": key, "value": value}, token=self.owner)
            self.assertEqual(status, 400, (key, value))
        self.assertEqual(sets, [])                                                           # none of them reached Bob's settings

    def test_devices_are_listed_and_managed_by_the_console_commands(self):
        status, reply = self.call("GET", "/api/v1/admin/devices", token=self.owner)
        names = {d["name"]: d for d in reply["devices"]}
        self.assertEqual(names["Sam's phone"]["person"], "sam")
        self.assertFalse(names["Sam's phone"]["shared"])
        for body, command in (({"op": "remove", "name": "Sam's phone"}, "/devices remove Sam's phone"),
                              ({"op": "share", "name": "Sam's phone", "on": True}, "/devices share Sam's phone on"),
                              ({"op": "share", "name": "Sam's phone"}, "/devices share Sam's phone off"),
                              ({"op": "clear_pin", "name": "Kai"}, "/pin clear Kai")):
            self.assertEqual(self.call("POST", "/api/v1/admin/devices", body, token=self.owner)[0], 200)
            self.assertEqual(self.ctrl.handled[-1], (command, None, "owner"))
        self.assertEqual(self.call("POST", "/api/v1/admin/devices", {"op": "explode", "name": "x"}, token=self.owner)[0], 400)

    def test_pairing_codes_come_from_the_same_command(self):
        self.call("POST", "/api/v1/admin/pair", {"person": "Kai"}, token=self.owner)
        self.assertEqual(self.ctrl.handled[-1], ("/pair Kai", None, "owner"))
        self.call("POST", "/api/v1/admin/pair", {"shared": True}, token=self.owner)
        self.assertEqual(self.ctrl.handled[-1], ("/pair shared", None, "owner"))
        self.call("POST", "/api/v1/admin/pair", {}, token=self.owner)
        self.assertEqual(self.ctrl.handled[-1], ("/pair", None, "owner"))

    def test_a_device_with_no_person_is_never_the_owner_whatever_it_is_called(self):
        srv, ctrl = self.srv, self.ctrl
        srv.devices.add("adam", "old")                                                   # paired before people were recorded
        token = secrets_token = None
        import secrets as sec
        token = sec.token_urlsafe(32)
        srv.devices.devices["adam"]["token_hash"] = srv.devices._hash(token)
        status, reply = self.call("GET", "/api/v1/admin/profiles", token=token)
        self.assertEqual((status, reply["error"]), (403, "only the owner can manage Bob"))
        me = self.call("GET", "/api/v1/me", token=token)[1]
        self.assertFalse(me["owner"])
        self.assertEqual(self.call("POST", "/api/v1/admin/devices", {"op": "remove", "name": "x"}, token=token)[0], 403)

    def test_a_realistic_profiles_document_can_be_saved_but_an_enormous_one_cannot(self):
        # Found in a security review (as a plain bug): the 4 KB request limit would have refused a document with a handful of full notes.
        big = {"people": {f"person{i}": {"about": "a" * 600, "goal": "g" * 600} for i in range(6)}}
        status, reply = self.call("POST", "/api/v1/admin/profiles", big, token=self.owner)
        self.assertEqual(status, 200, reply)
        self.assertEqual(len(self.ctrl.profiles.document()["people"]), 6)
        huge = {"people": {f"p{i}": {"about": "a" * 600} for i in range(200)}}
        try:
            outcome = self.call("POST", "/api/v1/admin/profiles", huge, token=self.owner)[0]
        except (OSError, http.client.HTTPException):
            outcome = 413                       # the server answered 413 and hung up while the client was still sending (seen as a reset on Linux)
        self.assertEqual(outcome, 413)
        self.assertEqual(len(self.ctrl.profiles.document()["people"]), 6)               # unchanged
        self.assertEqual(self.call("POST", "/api/v1/cmd", {"cmd": "x" * 5000}, token=self.owner)[0], 413)   # other routes keep the small limit

    def test_wrong_shapes_over_http_are_plain_400s_not_crashes(self):
        for body in ({"people": "x"}, {"everyone": [1]}, {"people": {"kai": 5}}, {"keys_only": "yes"}):
            status, reply = self.call("POST", "/api/v1/admin/profiles", body, token=self.owner)
            self.assertEqual(status, 400, body)
            self.assertIn("error", reply)
        self.assertEqual(self.call("GET", "/api/v1/admin/profiles", token=self.owner)[0], 200)      # and the connection/server is fine

    def test_a_friend_sending_a_broken_body_gets_exactly_one_clean_answer(self):
        import socket
        import ssl
        raw = (f"POST /api/v1/admin/profiles HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {self.sam}\r\nContent-Type: text/plain\r\n"
               "Content-Length: 4\r\n\r\nnope"
               f"GET /api/v1/status HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {self.sam}\r\n\r\n").encode()
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s, self.ctx.wrap_socket(s) as t:
            t.sendall(raw)
            t.settimeout(3)
            data = b""
            try:
                while True:
                    chunk = t.recv(4096)
                    if not chunk:
                        break
                    data += chunk
            except (socket.timeout, ssl.SSLError):
                pass
        self.assertEqual(data.count(b"HTTP/1.1 "), 2, data)                              # one answer per request, never two for one
        self.assertTrue(data.startswith(b"HTTP/1.1 415"), data[:60])

    def with_routines(self):
        import history
        import routines
        self.ran = []
        self.ctrl.routines = routines.Routines(config.RoutinesConfig(timezone="America/Los_Angeles"), Path(self.tmp.name) / "r.json",
                                               run_command=lambda line: self.ran.append(line) or f"did {line}")
        self.ctrl.history = history.History(Path(self.tmp.name) / "h")
        history.set_active(self.ctrl.history)
        self.addCleanup(history.set_active, None)

    def test_routines_through_the_api(self):
        self.with_routines()
        get = lambda: self.call("GET", "/api/v1/admin/routines", token=self.owner)[1]
        doc = get()
        self.assertEqual((doc["routines"], doc["timezone"]), ([], "America/Los_Angeles"))
        self.assertEqual(doc["actions"]["music"]["needs"], ["play", "pause", "next", "previous"])
        morning = {"name": "Good morning", "at": "07:30", "days": ["mon", "fri"], "actions": [{"do": "say", "text": "hi"}]}
        status, reply = self.call("POST", "/api/v1/admin/routines", {"op": "save", "routine": morning}, token=self.owner)
        self.assertEqual((status, reply["id"]), (200, "good-morning"))
        row = get()["routines"][0]
        self.assertEqual((row["summary"], row["next"][11:16]), ("07:30 mon,fri: say hi", "07:30"))
        self.assertIn("/say hi", self.call("POST", "/api/v1/admin/routines", {"op": "test", "id": "good-morning"}, token=self.owner)[1]["output"])
        self.assertEqual(self.ran, [])                                                   # a dry run runs nothing
        self.call("POST", "/api/v1/admin/routines", {"op": "run", "id": "good-morning"}, token=self.owner)
        self.assertEqual(self.ran, ["/say hi"])
        self.call("POST", "/api/v1/admin/routines", {"op": "enable", "id": "good-morning", "on": False}, token=self.owner)
        self.assertIsNone(get()["routines"][0]["next"])
        bad = {**morning, "actions": [{"do": "goto", "arg": "kitchen"}]}
        status, reply = self.call("POST", "/api/v1/admin/routines", {"op": "save", "routine": bad}, token=self.owner)
        self.assertEqual(status, 400)
        self.assertIn("isn't something a routine can do", reply["error"])
        self.assertEqual(self.call("POST", "/api/v1/admin/routines", {"op": "run", "id": "nope"}, token=self.owner)[0], 404)
        self.assertEqual(self.call("POST", "/api/v1/admin/routines", {"op": "delete", "id": "good-morning"}, token=self.owner)[0], 200)
        self.assertEqual(get()["routines"], [])

    def test_history_through_the_api_owner_only(self):
        self.with_routines()
        import history
        history.record("tablet", "Kai switched in on Kitchen tablet")
        history.record("owner", "/speed 0.5", "adam")
        rows = self.call("GET", "/api/v1/admin/history", token=self.owner)[1]["rows"]
        self.assertEqual([r["kind"] for r in rows], ["owner", "tablet"])
        rows = self.call("GET", "/api/v1/admin/history?q=kai", token=self.owner)[1]["rows"]
        self.assertEqual(len(rows), 1)
        rows = self.call("GET", "/api/v1/admin/history?kind=owner&limit=5", token=self.owner)[1]
        self.assertEqual([r["kind"] for r in rows["rows"]], ["owner"])
        self.assertIn("tablet", rows["kinds"])
        for path in ("/api/v1/admin/history", "/api/v1/admin/routines"):
            self.assertEqual(self.call("GET", path, token=self.sam)[0], 403)
        self.assertEqual(self.call("POST", "/api/v1/admin/routines", {"op": "save", "routine": {}}, token=self.sam)[0], 403)

    def test_saving_profiles_is_in_the_history(self):
        self.with_routines()
        self.call("POST", "/api/v1/admin/profiles", SAMPLE, token=self.owner)
        self.assertTrue(self.ctrl.history.search("profiles saved in the app"))

    def test_claude_has_no_tool_for_any_of_it(self):
        import brain
        names = {t["name"] for t in brain.build_tools(3.0, colors=True, mecanum=True)}
        self.assertFalse({n for n in names if any(w in n for w in ("admin", "profile", "setting", "device", "pair", "pin"))})


for _name in dir(HttpsApiTests):                       # built on the app-API tests for their set-up only; they run from test_appapi.py
    if _name.startswith("test") and _name not in vars(ManageBobApi):
        setattr(ManageBobApi, _name, None)
del HttpsApiTests, _name

if __name__ == "__main__":
    unittest.main()
