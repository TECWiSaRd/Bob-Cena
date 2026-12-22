import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nicknames  # noqa: E402
import pins  # noqa: E402
from pins import PinStore, Sessions  # noqa: E402
from test_appapi import HAVE_OPENSSL, Clock, HttpsApiTests, RobotCommandTests  # noqa: E402

pins.SCRYPT = {"n": 2 ** 10, "r": 8, "p": 1}            # fast hashing in tests (Bob itself uses 2**14)


class PinStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "pins.json"
        self.clock = Clock()
        self.store = PinStore(self.path, clock=self.clock)

    def test_a_pin_is_checked_and_only_a_salted_hash_is_kept(self):
        self.store.set("Kai", "4821")
        self.assertTrue(self.store.check("kai", "4821"))
        self.assertTrue(self.store.check("  KAI ", "4821"))                       # names compare like logins do
        self.assertFalse(self.store.check("kai", "4822"))
        text = self.path.read_text()
        self.assertNotIn("4821", text)
        self.assertEqual(oct(self.path.stat().st_mode)[-3:], "600")
        self.store.set("sam", "4821")
        self.assertNotEqual(*(self.store._read()[k]["hash"] for k in ("kai", "sam")))  # the same PIN hashes differently

    def test_only_four_to_eight_digits(self):
        for bad in ("123", "123456789", "12a4", "", " 1234"):
            with self.assertRaises(ValueError, msg=bad):
                self.store.set("kai", bad)
        self.store.set("kai", "12345678")
        self.assertFalse(self.store.check("kai", "1234567 8"))

    def test_five_wrong_pins_lock_that_person_out_for_five_minutes(self):
        self.store.set("kai", "4821")
        for _ in range(5):
            self.assertFalse(self.store.check("kai", "0000"))
        self.assertGreater(self.store.locked_for("kai"), 0)
        self.assertFalse(self.store.check("kai", "4821"))                          # even the right PIN, while locked
        self.assertEqual(self.store.locked_for("sam"), 0)                          # only Kai
        self.clock.t += pins.LOCKOUT_SECONDS + 1
        self.assertTrue(self.store.check("kai", "4821"))

    def test_the_picker_shows_names_as_written_and_a_cleared_pin_is_gone(self):
        self.store.set("grandma jo", "1111", display="Grandma Jo")
        self.store.set("Kai", "2222")
        self.assertEqual(self.store.people(), ["Grandma Jo", "Kai"])
        self.assertTrue(self.store.clear("GRANDMA JO"))
        self.assertFalse(self.store.check("grandma jo", "1111"))
        self.assertFalse(self.store.clear("nobody"))

    def test_a_pin_set_from_the_pi_is_seen_without_restarting_bob(self):
        PinStore(self.path).set("kai", "4821")                                     # python3 pins.py set, in another process
        self.assertTrue(self.store.check("kai", "4821"))

    def test_an_unreadable_file_lets_nobody_in(self):
        self.path.write_text("{nope")
        self.assertEqual(self.store.people(), [])
        self.assertFalse(self.store.check("kai", "4821"))


class NicknameStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "nicknames.json"
        self.store = nicknames.Nicknames(self.path)

    def test_a_nickname_is_kept_against_the_real_name_whatever_its_case(self):
        self.assertEqual(self.store.set("Kai", "Dino Boy"), "Dino Boy")
        self.assertEqual(self.store.get("  KAI "), "Dino Boy")
        self.assertIsNone(self.store.get("sam"))
        self.assertEqual(nicknames.Nicknames(self.path).get("kai"), "Dino Boy")          # and after a restart
        self.assertEqual(oct(self.path.stat().st_mode)[-3:], "600")

    def test_it_is_tidied_and_an_empty_one_clears_it(self):
        self.assertEqual(self.store.set("kai", "  Dino \n\t Boy\x00 "), "Dino Boy")
        self.assertEqual(len(self.store.set("kai", "x" * 100)), nicknames.MAX_LENGTH)
        self.assertEqual(self.store.set("kai", "   "), "")
        self.assertIsNone(self.store.get("kai"))
        with self.assertRaises(ValueError):
            self.store.set("  ", "Boss")

    def test_an_unreadable_file_shows_real_names(self):
        self.path.write_text("{nope")
        self.assertIsNone(self.store.get("kai"))
        self.assertEqual(self.store.all(), {})


class SessionTests(unittest.TestCase):
    def test_a_session_belongs_to_one_device_and_ends_when_idle(self):
        clock = Clock()
        s = Sessions(300, clock=clock)
        token = s.open("Kitchen tablet", "Kai")
        self.assertEqual(s.check("Kitchen tablet", token), "Kai")
        self.assertIsNone(s.check("Other tablet", token))
        self.assertIsNone(s.check("Kitchen tablet", token + "x"))
        clock.t += 299
        self.assertEqual(s.check("Kitchen tablet", token), "Kai")                  # using it keeps it alive
        clock.t += 301
        self.assertIsNone(s.check("Kitchen tablet", token))

    def test_switching_replaces_the_last_person_and_locking_ends_it(self):
        s = Sessions(300)
        kai = s.open("t", "Kai")
        sam = s.open("t", "Sam")
        self.assertIsNone(s.check("t", kai))
        self.assertEqual(s.check("t", sam), "Sam")
        self.assertTrue(s.close("t"))
        self.assertIsNone(s.check("t", sam))

    def test_clearing_a_persons_pin_locks_every_tablet_they_are_on(self):
        s = Sessions(300)
        a, b = s.open("t1", "Kai"), s.open("t2", "kai")
        c = s.open("t3", "Sam")
        self.assertEqual(s.close_person("KAI"), 2)
        self.assertEqual((s.check("t1", a), s.check("t2", b), s.check("t3", c)), (None, None, "Sam"))


@unittest.skipUnless(HAVE_OPENSSL, "openssl isn't installed")
class SharedTabletApiTests(HttpsApiTests):
    """A tablet paired with /pair shared, over the real HTTPS server."""

    def setUp(self):
        super().setUp()
        code = self.srv.pairing.new_code("adam", shared=True)
        _, _, status, reply = self.pair(code, device="Kitchen tablet")
        self.assertEqual(status, 200)
        self.assertTrue(reply["shared"])
        self.assertNotIn("user", reply)
        self.tablet = reply["token"]
        self.srv.pins.set("Kai", "4821")
        self.srv.pins.set("adam", "90210")

    def as_tablet(self, method, path, body=None, session=None):
        return self.call(method, path, body, token=self.tablet, headers={"X-Bob-Session": session} if session else None)

    def switch(self, person, pin):
        return self.as_tablet("POST", "/api/v1/switch", {"person": person, "pin": pin})

    def test_locked_it_shows_bob_and_the_picker_and_only_stops_him(self):
        self.assertEqual(self.as_tablet("GET", "/api/v1/status")[0], 200)
        status, me = self.as_tablet("GET", "/api/v1/me")
        self.assertEqual((me["shared"], me["locked"], me["person"], me["owner"], me["lock_after"]), (True, True, None, False, 300))
        self.assertEqual(self.as_tablet("GET", "/api/v1/people")[1]["people"], ["adam", "Kai"])
        for method, path, body in (("POST", "/api/v1/cmd", {"cmd": "/say hi"}), ("POST", "/api/v1/drive", {"left": 1, "right": 1}),
                                   ("GET", "/api/v1/snapshot", None), ("GET", "/api/v1/stream", None),
                                   ("POST", "/api/v1/unpair", {}), ("POST", "/api/v1/ble", {}), ("POST", "/api/v1/pin", {"pin": "1234"})):
            status, reply = self.as_tablet(method, path, body)
            self.assertEqual(status, 423, path)
        self.assertEqual(self.ctrl.moves, [])
        self.assertGreaterEqual(self.ctrl.stops, 1)                                # a drive request while locked stops the wheels
        self.assertEqual([h[0] for h in self.ctrl.handled], [])
        self.assertEqual(self.as_tablet("POST", "/api/v1/cmd", {"cmd": "/estop"})[0], 200)
        self.assertEqual(self.ctrl.handled[-1][:3], ("/estop", "app:Kitchen tablet", "dashboard"))

    def test_with_the_right_pin_the_tablet_acts_as_that_person(self):
        status, reply = self.switch("kai", "4821")
        self.assertEqual((status, reply["person"]), (200, "Kai"))
        session = reply["session"]
        self.as_tablet("POST", "/api/v1/cmd", {"cmd": "/say hi"}, session=session)
        self.assertEqual(self.ctrl.handled[-1][:2], ("/say hi", "app:Kai"))       # Kai's profile and Kai's Claude key
        self.as_tablet("POST", "/api/v1/drive", {"left": 0.5, "right": 0.5, "s": "t", "n": 1, "sent": self.srv.drive_order.now()}, session=session)
        self.assertEqual(self.ctrl.drivers[-1], "app:Kai")
        me = self.as_tablet("GET", "/api/v1/me", session=session)[1]
        self.assertEqual((me["person"], me["locked"]), ("Kai", False))
        self.assertEqual(self.as_tablet("POST", "/api/v1/lock", {}, session=session)[1], {"locked": True})
        self.assertEqual(self.as_tablet("POST", "/api/v1/cmd", {"cmd": "/say hi"}, session=session)[0], 423)

    def test_a_wrong_pin_is_refused_and_five_lock_that_person_out(self):
        self.assertEqual(self.switch("kai", "0000")[0], 403)
        self.assertEqual(self.switch("nobody", "4821")[0], 403)
        for _ in range(4):
            self.switch("kai", "1111")
        status, reply = self.switch("kai", "4821")
        self.assertEqual(status, 429)
        self.assertIn("too many wrong PINs for kai", reply["error"])

    def test_a_session_only_works_on_the_tablet_it_was_made_on(self):
        session = self.switch("kai", "4821")[1]["session"]
        _, _, _, phone = self.pair(device="Kai's phone")
        self.assertEqual(self.call("POST", "/api/v1/switch", {"person": "kai", "pin": "4821"}, token=phone["token"])[0], 403)
        _, _, _, other = self.pair(self.srv.pairing.new_code("adam", shared=True), device="Hall tablet")
        status, _ = self.call("POST", "/api/v1/cmd", {"cmd": "/say hi"}, token=other["token"], headers={"X-Bob-Session": session})
        self.assertEqual(status, 423)

    def test_it_locks_itself_after_the_idle_time(self):
        session = self.switch("kai", "4821")[1]["session"]
        self.srv.sessions.idle = 0.0
        import time
        time.sleep(0.01)
        self.assertEqual(self.as_tablet("POST", "/api/v1/cmd", {"cmd": "/say hi"}, session=session)[0], 423)

    def test_setting_your_own_pin(self):
        _, _, _, phone = self.pair(device="Sam's phone")
        from identity import Principal
        self.srv.devices.devices["Sam's phone"]["principal"] = Principal("sam", "Sam", "app").as_dict()
        token = phone["token"]
        self.assertEqual(self.call("POST", "/api/v1/pin", {"pin": "12"}, token=token)[0], 400)
        self.assertEqual(self.call("POST", "/api/v1/pin", {"pin": "5555"}, token=token)[1], {"ok": True, "person": "Sam"})
        self.assertIn("Sam", self.as_tablet("GET", "/api/v1/people")[1]["people"])
        self.assertEqual(self.call("POST", "/api/v1/pin", {"pin": "6666"}, token=token)[0], 403)              # changing needs the old one
        self.assertEqual(self.call("POST", "/api/v1/pin", {"pin": "6666", "current": "5555"}, token=token)[0], 200)
        session = self.switch("kai", "4821")[1]["session"]                                                  # and on the tablet, as yourself
        self.assertEqual(self.as_tablet("POST", "/api/v1/pin", {"pin": "1357", "current": "4821"}, session=session)[0], 200)
        self.assertTrue(self.srv.pins.check("kai", "1357"))
        self.assertEqual(self.srv.pins.people().count("Kai"), 1)

    def test_a_nickname_is_what_the_app_shows_but_bob_keeps_the_real_name(self):
        _, _, _, phone = self.pair(device="Kai's phone")
        from identity import Principal
        self.srv.devices.devices["Kai's phone"]["principal"] = Principal("kai", "Kai", "app").as_dict()
        token = phone["token"]
        self.assertIsNone(self.call("GET", "/api/v1/me", token=token)[1]["nickname"])
        self.assertEqual(self.call("POST", "/api/v1/nickname", {"nickname": "Dino Boy"}, token=token)[1],
                         {"ok": True, "person": "Kai", "nickname": "Dino Boy"})
        self.assertEqual(self.call("GET", "/api/v1/me", token=token)[1]["nickname"], "Dino Boy")
        self.assertEqual(self.as_tablet("GET", "/api/v1/people")[1]["nicknames"], {"Kai": "Dino Boy"})       # on the lock screen too
        session = self.switch("kai", "4821")[1]["session"]
        me = self.as_tablet("GET", "/api/v1/me", session=session)[1]
        self.assertEqual((me["person"], me["nickname"]), ("Kai", "Dino Boy"))                                 # the real name is still the person
        self.as_tablet("POST", "/api/v1/cmd", {"cmd": "/say hi"}, session=session)
        self.assertEqual(self.ctrl.handled[-1][:2], ("/say hi", "app:Kai"))                                   # and what Bob acts on
        self.assertEqual(self.call("POST", "/api/v1/nickname", {"nickname": ""}, token=token)[1]["nickname"], None)
        self.assertEqual(self.as_tablet("GET", "/api/v1/people")[1]["nicknames"], {})

    def test_a_tablet_nickname_is_for_whoever_is_switched_in_and_a_locked_one_cannot_set_it(self):
        self.assertEqual(self.as_tablet("POST", "/api/v1/nickname", {"nickname": "Boss"})[0], 423)
        session = self.switch("adam", "90210")[1]["session"]
        self.assertEqual(self.as_tablet("POST", "/api/v1/nickname", {"nickname": "Boss"}, session=session)[1]["person"], "adam")
        self.assertEqual(self.srv.nicknames.get("adam"), "Boss")
        self.assertIsNone(self.srv.nicknames.get("kai"))

    def test_a_personal_device_is_unchanged(self):
        _, _, _, phone = self.pair(device="Adam's Mac")
        me = self.call("GET", "/api/v1/me", token=phone["token"])[1]
        self.assertNotIn("shared", me)
        self.call("POST", "/api/v1/cmd", {"cmd": "/say hi"}, token=phone["token"])
        self.assertEqual(self.ctrl.handled[-1][1], "app:Adam's Mac")


class SharedTabletCommandTests(RobotCommandTests):
    def _with_pairing(self):
        pairing = super()._with_pairing()
        self.ctrl.stream.pins = PinStore(None)
        self.ctrl.stream.sessions = Sessions(300)
        self.ctrl.stream.nicknames = nicknames.Nicknames(None)
        self.ctrl.stream.cfg = SimpleNamespace(tablet_lock_minutes=5.0)
        return pairing

    def test_only_the_owner_pairs_a_shared_tablet(self):
        pairing = self._with_pairing()
        self.assertIn("only the owner", self.ctrl.handle("/pair shared", by="sam", role="operator"))
        self.assertEqual(pairing.open_codes(), 0)
        text = self.ctrl.handle("/pair shared")
        self.assertIn("SHARED TABLET", text)
        self.assertIn("Nobody has a PIN yet", text)
        info = next(iter(pairing._codes.values()))
        self.assertTrue(info["shared"])
        self.assertIsNone(info["principal"])

    def test_pin_lists_and_clears_but_never_takes_a_pin(self):
        self._with_pairing()
        self.ctrl.stream.pins.set("Kai", "4821")
        session = self.ctrl.stream.sessions.open("tablet", "Kai")
        self.assertIn("Kai", self.ctrl.handle("/pin"))
        self.assertIn("only the owner", self.ctrl.handle("/pin", by="sam", role="operator"))
        self.assertIn("locked 1 tablet", self.ctrl.handle("/pin clear kai"))
        self.assertIsNone(self.ctrl.stream.sessions.check("tablet", session))
        self.assertIn("pins.py set", self.ctrl.handle("/pin set kai 1234"))       # not a way to set one: it would show in the console

    def test_devices_share_turns_a_device_into_a_tablet_and_back(self):
        pairing = self._with_pairing()
        pairing.devices.add("Kitchen iPad", "adam")
        self.assertIn("only the owner", self.ctrl.handle("/devices share kitchen ipad on", by="sam", role="operator"))
        self.assertIn("now a shared tablet", self.ctrl.handle("/devices share kitchen ipad on"))
        self.assertTrue(pairing.devices.is_shared("Kitchen iPad"))
        self.assertIn("everyone (a shared tablet", self.ctrl.handle("/devices"))
        self.assertIn("personal device again", self.ctrl.handle("/devices share Kitchen iPad off"))
        self.assertFalse(pairing.devices.is_shared("Kitchen iPad"))
        self.assertIn("usage", self.ctrl.handle("/devices share Kitchen iPad"))

    def test_nick_lists_and_clears_for_the_owner_only(self):
        self._with_pairing()
        self.assertIn("Nobody has a nickname", self.ctrl.handle("/nick"))
        self.ctrl.stream.nicknames.set("Kai", "Dino Boy")
        self.assertIn("kai is shown as Dino Boy", self.ctrl.handle("/nick"))
        self.assertIn("only the owner", self.ctrl.handle("/nick", by="sam", role="operator"))
        self.assertIn("usage", self.ctrl.handle("/nick kai"))
        self.assertIn("cleared kai's nickname", self.ctrl.handle("/nick kai clear"))
        self.assertIn("has no nickname", self.ctrl.handle("/nick kai clear"))

    def test_claude_has_no_way_to_see_or_change_pins(self):
        self.assertFalse({t["name"] for t in self.ctrl.brain.tools if "pin" in t["name"] or "nick" in t["name"] or "session" in t["name"] or "switch" in t["name"]})


# Built on the app-API tests for their set-up only: their own tests run from test_appapi.py, not again here.
for _cls, _base in ((SharedTabletApiTests, HttpsApiTests), (SharedTabletCommandTests, RobotCommandTests)):
    for _name in dir(_base):
        if _name.startswith("test") and _name not in vars(_cls):
            setattr(_cls, _name, None)
del HttpsApiTests, RobotCommandTests, _cls, _base, _name

if __name__ == "__main__":
    unittest.main()
