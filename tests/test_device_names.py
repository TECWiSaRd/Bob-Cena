"""Renaming a paired device, and saying whose an old one is: it must keep working, and nobody may end up with someone else's rights or key."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import appapi  # noqa: E402
import blecodec  # noqa: E402
import config  # noqa: E402
import test_appapi  # noqa: E402
import test_ble  # noqa: E402
from identity import Identity, Principal  # noqa: E402
from profiles import Profiles  # noqa: E402

KAI = Principal("kai", "Kai", "app")
ADAM = Principal("adam", "adam", "owner")


class TheStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "devices.json"
        self.s = appapi.DeviceStore(self.path)

    def test_a_renamed_device_keeps_its_token_its_person_and_its_place_in_the_file(self):
        _, token = self.s.add("localhost", "adam", KAI)
        self.assertEqual(self.s.rename("LOCALHOST", "  Kai's \n phone\x00 "), ("localhost", "Kai's phone"))
        for store in (self.s, appapi.DeviceStore(self.path)):                    # now, and after a restart
            self.assertEqual(store.check(token), "Kai's phone")
            self.assertEqual(store.principal_of("Kai's phone"), KAI)
            self.assertIsNone(store.find("localhost"))
        self.assertEqual(oct(self.path.stat().st_mode & 0o777), "0o600")

    def test_names_that_cannot_be_used(self):
        self.s.add("Phone")
        self.s.add("Tablet")
        for name, to, why in (("Phone", "tablet", "already a device called Tablet"), ("Phone", " \n ", "needs a name"), ("Nope", "X", "no paired device")):
            with self.assertRaisesRegex(ValueError, why):
                self.s.rename(name, to)
        self.assertEqual(sorted(self.s.devices), ["Phone", "Tablet"])
        self.assertEqual(self.s.rename("Phone", "PHONE")[1], "PHONE")             # only its capitals: fine
        self.assertEqual(len(self.s.rename("PHONE", "x" * 90)[1]), 40)

    def test_two_devices_never_differ_only_in_capitals(self):
        self.s.add("Phone")
        self.assertEqual(self.s.add("phone")[0], "phone (2)")                     # /devices remove phone would not know which one is meant

    def test_the_bluetooth_key_goes_with_the_device_and_not_with_the_name(self):
        self.s.add("Phone", "", KAI)
        key, short = self.s.ble_key("Phone"), self.s.ble_id_of("Phone")
        self.assertEqual(short, blecodec.short_id("Phone"))
        self.s.rename("Phone", "Old phone")
        self.assertEqual((self.s.ble_key("Old phone"), self.s.ble_id_of("Old phone")), (key, short))      # its app needn't learn anything new
        self.assertEqual(self.s.ble_lookup(short), ("Old phone", key))
        self.s.add("Phone", "", ADAM)                                             # someone else's phone, under the name that is free again
        self.assertNotEqual(self.s.ble_key("Phone"), key)
        self.assertNotEqual(self.s.ble_id_of("Phone"), short)
        self.assertEqual(self.s.ble_lookup(short)[0], "Old phone")
        self.assertEqual(self.s.ble_lookup(self.s.ble_id_of("Phone"))[0], "Phone")
        self.s.rename("Old phone", "Third")
        self.assertEqual(self.s.ble_lookup(short), ("Third", key))                # and again

    def test_the_same_with_the_keys_in_the_vault(self):
        import vault
        kept = {}
        v = SimpleNamespace(get=kept.get, set=kept.__setitem__, delete=lambda n: kept.pop(n, None))
        old, vault.active = vault.active, lambda: v
        self.addCleanup(lambda: setattr(vault, "active", old))
        self.s.add("Phone")
        key = self.s.ble_key("Phone")
        self.s.rename("Phone", "Old phone")
        self.s.add("Phone")
        other = self.s.ble_key("Phone")
        self.assertNotEqual(other, key)
        self.assertEqual((self.s.ble_key("Old phone"), len(kept)), (key, 2))
        self.s.remove("Phone")
        self.assertEqual(list(kept.values()), [key])                              # only its own key went
        self.s.set_shared("Old phone", True)
        self.assertEqual(kept, {})

    def test_only_a_device_that_is_nobodys_can_be_claimed(self):
        self.s.add("Old Mac")
        self.assertEqual(self.s.claim("old mac", KAI), "Old Mac")
        self.assertEqual(appapi.DeviceStore(self.path).principal_of("Old Mac"), KAI)
        self.s.add("Tablet", shared=True)
        self.s.add("ThinkCentre", driver=True)
        for name, why in (("Old Mac", "already for Kai"), ("Tablet", "shared tablet"), ("ThinkCentre", "driving computer"), ("Nope", "no paired device")):
            with self.assertRaisesRegex(ValueError, why):
                self.s.claim(name, ADAM)
        self.s.set_shared("Tablet", False)                                       # made personal again, it is nobody's: now it can be
        self.assertEqual(self.s.claim("Tablet", ADAM), "Tablet")


class OverBluetooth(test_ble.CoreCase):
    def test_a_rename_in_the_middle_of_a_session_changes_nothing_for_the_rider(self):
        names = []
        self.core.label_of = lambda ident: names.append(ident) or "Adam"
        self.hello()
        self.go("C", "C /say hi")
        self.devices.rename(self.ident, "Adam's new name")
        self.assertNotEqual(self.go("C", "C /say hi"), ["ERR session"])
        self.assertEqual(names, [self.ident, "Adam's new name"])                  # judged by the device, not by a name that is gone

    def test_a_key_that_changed_ends_the_session(self):
        self.hello()
        self.devices.devices[self.ident]["ble_key"] = "ab" * 32
        self.assertEqual(self.go("S"), ["ERR session"])


class TheConsole(unittest.TestCase):
    def setUp(self):
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        cfg = config.Config()
        cfg.stream.enabled = False
        self.ctrl = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(self.ctrl.shutdown)
        self.ctrl.identity = Identity("adam", lambda: ["sam"])
        self.store = appapi.DeviceStore(None)
        self.fresh = []
        self.ctrl.stream = SimpleNamespace(devices=self.store, device_renamed=self.fresh.append, stop=lambda: None)

    def test_rename_and_claim(self):
        self.store.add("Old Mac")
        self.assertEqual(self.ctrl.handle("/devices rename old mac to Adam's Mac"), "Old Mac is now called Adam's Mac")
        self.assertEqual(self.fresh, ["Old Mac"])
        self.assertEqual(self.ctrl.handle("/devices claim adam's mac for ADAM"), "Adam's Mac is now for adam (owner)")
        self.assertIn("Adam's Mac for adam (owner)", self.ctrl.handle("/devices"))

    def test_names_that_hold_the_joining_word(self):
        self.store.add("A")
        self.store.add("A to B")
        self.assertEqual(self.ctrl.handle("/devices rename A to B to C to D"), "A to B is now called C to D")
        self.assertEqual(self.ctrl.handle("/devices rename A to Z"), "A is now called Z")
        self.store.add("Notes for Kai")
        self.assertIn("now for sam", self.ctrl.handle("/devices claim Notes for Kai for sam"))

    def test_only_the_owner_may(self):
        self.store.add("Phone")
        for cmd in ("/devices rename Phone to X", "/devices claim Phone for sam"):
            for role in ("operator", "viewer", "dashboard"):
                self.assertIn("only the owner", self.ctrl.handle(cmd, by="sam", role=role), (cmd, role))
        self.assertEqual(self.store.listing()[0]["name"], "Phone")
        self.assertIsNone(self.store.listing()[0]["person"])

    def test_mistakes_are_explained(self):
        self.store.add("Phone")
        for cmd, why in (("/devices rename Phone", "usage"), ("/devices claim", "usage"), ("/devices rename Nope to X", "no paired device called Nope"),
                         ("/devices claim Phone for console", "a name Bob uses for himself"), ("/devices claim Phone for <b>", "names can use letters")):
            self.assertIn(why, self.ctrl.handle(cmd), cmd)
        self.assertIsNone(self.store.listing()[0]["person"])

    def test_renaming_never_gives_an_unclaimed_device_a_persons_limits(self):
        # A device that is nobody's is judged by its own name, so a name that is a person's would quietly make it theirs.
        self.store.add("Phone")
        self.assertIn("/devices claim Phone for Sam", self.ctrl.handle("/devices rename Phone to Sam"))
        self.assertEqual(self.store.listing()[0]["name"], "Phone")
        self.store.add("Kai's", principal=KAI)
        self.assertIn("now called Sam", self.ctrl.handle("/devices rename Kai's to Sam"))      # this one is Kai's, whatever it is called

    def test_claude_has_no_tool_for_it(self):
        import inspect
        import brain
        for word in ("rename_device", "claim_device", "/devices"):
            self.assertNotIn(word, inspect.getsource(brain))


@unittest.skipUnless(test_appapi.HAVE_OPENSSL, "openssl isn't installed")
class OverTheNetwork(unittest.TestCase):
    call, pair, seen_fingerprint = (getattr(test_appapi.HttpsApiTests, n) for n in ("call", "pair", "seen_fingerprint"))

    def setUp(self):
        test_appapi.HttpsApiTests.setUp(self)
        import bob
        c = self.ctrl
        c.cfg, c.stream, c.identity = config.Config(), self.srv, Identity("adam", lambda: ["sam"])
        c.profiles = Profiles(Path(self.tmp.name) / "profiles.toml", "adam")
        for name in ("known_people", "rename_device", "claim_device"):
            setattr(c, name, getattr(bob.Controller, name).__get__(c))
        self.owner = self.device("Adam's Mac", ADAM)
        self.kai = self.device("localhost", KAI)

    def device(self, name, principal=None, **kw):
        return self.srv.devices.add(name, "adam", principal, **kw)[1]

    def manage(self, token=None, **body):
        return self.call("POST", "/api/v1/admin/devices", body, token=token or self.owner)

    def test_renaming_from_the_app(self):
        self.assertEqual(self.manage(op="rename", name="localhost", to="Kai's phone"), (200, {"ok": True, "output": "localhost is now called Kai's phone"}))
        status, me = self.call("GET", "/api/v1/me", token=self.kai)
        self.assertEqual((status, me["device"], me["person"], me["owner"]), (200, "Kai's phone", "Kai", False))
        names = {d["name"]: d["person"] for d in self.call("GET", "/api/v1/admin/devices", token=self.owner)[1]["devices"]}
        self.assertEqual(names, {"Adam's Mac": "adam", "Kai's phone": "Kai"})

    def test_claiming_from_the_app(self):
        old = self.device("Old phone")
        self.assertEqual(self.call("GET", "/api/v1/me", token=old)[1]["person"], "Old phone")
        reply = self.call("GET", "/api/v1/admin/devices", token=self.owner)[1]
        self.assertEqual(reply["people"], ["adam", "Kai", "sam"])                 # names to choose from
        self.assertEqual(self.manage(op="claim", name="Old phone", person="Kai")[0], 200)
        me = self.call("GET", "/api/v1/me", token=old)[1]
        self.assertEqual((me["person"], me["owner"]), ("Kai", False))
        self.assertIn("already for Kai", self.manage(op="claim", name="Old phone", person="adam")[1]["output"])
        self.assertFalse(self.call("GET", "/api/v1/me", token=old)[1]["owner"])

    def test_nobody_but_the_owner(self):
        old = self.device("adam")                                                 # paired before people were recorded, and named like the owner
        for token in (self.kai, old):
            for body in ({"op": "claim", "name": "adam", "person": "adam"}, {"op": "rename", "name": "localhost", "to": "x"}):
                self.assertEqual(self.manage(token, **body)[0], 403)
        self.assertIsNone(self.srv.devices.principal_of("adam"))

    def test_a_renamed_shared_tablet_goes_back_to_its_lock_screen(self):
        tablet = self.device("Tablet", shared=True)
        session = self.srv.sessions.open("Tablet", "Kai")
        get = lambda: self.call("GET", "/api/v1/people", token=tablet, headers={"X-Bob-Session": session})[0]
        me = lambda: self.call("GET", "/api/v1/me", token=tablet, headers={"X-Bob-Session": session})[1]["locked"]
        self.assertEqual((get(), me()), (200, False))
        self.manage(op="rename", name="Tablet", to="Kitchen")
        self.assertEqual((get(), me()), (200, True))

    def test_a_device_that_vanishes_during_its_own_request_is_never_taken_for_a_person(self):
        # Who is calling is settled by the token. If its name were looked up a second time, a device called "owner" that is removed at that very
        # moment would be taken for the person with the owner's dashboard token.
        sneaky = self.device("owner")
        note = self.srv.note_user
        self.srv.note_user = lambda who: (note(who), self.srv.devices.remove("owner"))
        self.assertEqual(self.call("GET", "/api/v1/admin/devices", token=sneaky)[0], 401)

    def test_a_device_renamed_during_its_own_request_carries_on(self):
        note = self.srv.note_user
        self.srv.note_user = lambda who: (note(who), who == "localhost" and self.srv.devices.rename("localhost", "Kai's phone"))
        status, me = self.call("GET", "/api/v1/me", token=self.kai)
        self.assertEqual((status, me["person"], me["device"]), (200, "Kai", "Kai's phone"))

    def test_the_picture_goes_on_after_a_rename_and_ends_when_it_should(self):
        checks = []
        h = SimpleNamespace(is_tls=True, headers={"Authorization": f"Bearer {self.kai}"}, client_address=("127.0.0.1", 1),
                            _stream=lambda still_ok: checks.append(still_ok), _json=lambda *a: self.fail(a))
        appapi.handle_v1(h, self.srv, "GET", SimpleNamespace(path="/api/v1/stream"), {})
        ok = checks[0]
        self.assertTrue(ok())
        self.srv.devices.rename("localhost", "Kai's phone")
        self.assertTrue(ok())
        self.srv.devices.set_shared("Kai's phone", True)
        self.assertFalse(ok())                                                    # a shared tablet is locked until someone switches in
        self.srv.devices.set_shared("Kai's phone", False)
        self.srv.devices.remove("Kai's phone")
        self.srv.devices.add("Kai's phone")                                       # another device that took the name
        self.assertFalse(ok())


if __name__ == "__main__":
    unittest.main()
