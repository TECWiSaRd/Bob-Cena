import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
import profiles  # noqa: E402
from profiles import OWNER, Profiles  # noqa: E402

GOOD = """
[everyone]
deny = ["shutdown", "set", "calibrate"]
max_speed = 0.6

[person.Kai]
max_speed = 0.3
deny = ["shutdown", "set", "calibrate", "music", "drive"]
claude_model = "haiku"
claude_effort = "low"
daily_usd = 0.5
api_key = "ANTHROPIC_API_KEY_KAI"
about = "Kai is 9.\\nLoves dinosaurs."
goal = "Play hide and seek."

[person.sam]
commands = ["say", "sound", "me", "dance"]
chat = false

[person.adam]
claude_model = "opus"
about = "The owner."
max_speed = 0.1
deny = ["everything"]
"""


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.path = self.dir / "profiles.toml"
        self.now = [1_800_000_000.0]

    def profiles(self, text=GOOD):
        self.path.write_text(text)
        return Profiles(self.path, "adam", clock=lambda: self.now[0], spend_path=self.dir / "spend.json")


class TheFile(Case):
    def test_without_a_file_everyone_may_do_what_their_role_allows(self):
        p = Profiles(self.dir / "missing.toml", "adam")
        kai = p.for_person("kai")
        self.assertTrue(kai.allows("shutdown") and kai.allows("dance") and kai.chat)
        self.assertEqual(kai.speed_scale(0.8), 1.0)

    def test_people_inherit_from_everyone_and_override_what_they_set(self):
        p = self.profiles()
        stranger = p.for_person("zoe")
        self.assertEqual(stranger.max_speed, 0.6)
        self.assertFalse(stranger.allows("shutdown"))
        self.assertTrue(stranger.allows("dance"))
        kai = p.for_person("kai")                                     # the file said [person.Kai]: case doesn't matter
        self.assertEqual((kai.max_speed, kai.claude_model, kai.daily_usd), (0.3, "haiku", 0.5))
        self.assertFalse(kai.allows("music"))

    def test_about_and_goal_are_one_tidy_paragraph(self):
        kai = self.profiles().for_person("kai")
        self.assertEqual(kai.about, "Kai is 9. Loves dinosaurs.")
        long = self.profiles('[person.x]\nabout = "' + "word " * 400 + '"\n').for_person("x")
        self.assertLessEqual(len(long.about), 600)

    def test_a_broken_file_locks_everyone_but_the_owner_out_until_it_is_fixed(self):
        for bad in ('[everyone]\nmax_sped = 1\n', '[people.kai]\n', '[everyone]\nmax_speed = 3\n', '[everyone]\ndeny = "music"\n',
                    '[everyone]\nchat = "yes"\n', '[everyone]\nclaude_effort = "huge"\n', "[everyone\n"):
            p = self.profiles(bad)
            self.assertTrue(p.problem, bad)
            kai = p.for_person("kai")
            self.assertFalse(kai.allows("say") or kai.chat, bad)
            self.assertTrue(kai.allows("estop"), bad)                   # but the emergency stop always works
            self.assertTrue(p.for_person(OWNER).allows("shutdown"), bad)
            self.assertIn("BROKEN", p.describe())
        self.path.write_text(GOOD)
        self.assertIn("3 people", p.load())
        self.assertFalse(p.problem)


class WhatTheyMayDo(Case):
    def test_the_owner_is_never_limited_but_keeps_his_claude_settings(self):
        p = self.profiles()
        me = p.for_person(OWNER)
        self.assertTrue(me.owner)
        self.assertTrue(me.allows("shutdown") and me.allows("everything") and me.chat)
        self.assertEqual(me.speed_scale(0.8), 1.0)
        self.assertEqual((me.claude_model, me.about), ("opus", "The owner."))
        self.assertTrue(p.for_person("adam").owner)                  # his login name is the owner too

    def test_the_owner_does_not_pick_up_what_is_written_for_guests(self):
        p = self.profiles('[everyone]\nabout = "A guest."\ngoal = "Be brief."\nclaude_model = "haiku"\napi_key = "GUEST"\ndaily_usd = 0.5\n'
                          '[person.adam]\nclaude_effort = "high"\n[person.kai]\n')
        me, kai = p.for_person(OWNER), p.for_person("kai")
        self.assertEqual((me.about, me.goal, me.claude_model, me.api_key, me.claude_effort), ("", "", "", "", "high"))
        self.assertEqual((kai.about, kai.claude_model, kai.api_key), ("A guest.", "haiku", "GUEST"))

    def test_every_name_of_a_command_is_blocked_together(self):
        # Found in review: denying "face" left /faces working. Read the names from bob.py itself, so a new one can't be forgotten.
        import re
        src = (Path(__file__).resolve().parent.parent / "bob.py").read_text()
        body = src[src.index("    def _handle(self"):]
        body = body[:body.index("\n    def ", 10)]
        groups = [re.findall(r'"([^"]+)"', m) for m in re.findall(r"^ {12}case ([^:]+):", body, re.M)]
        self.assertGreater(len(groups), 50)
        for names in groups:
            self.assertLessEqual(len({profiles.ALIASES.get(n, n) for n in names}), 1, names)
        everything = {n for names in groups for n in names} | {"ask", "tell"}
        for word, _ in profiles.FEATURES:                                   # and every switch in the app's editor blocks something real
            self.assertTrue(word in profiles.TOOL_FEATURE.values() or word in everything, word)

    def test_blocking_lights_or_follow_blocks_the_command_as_well_as_claudes_tool(self):
        p = self.profiles('[person.kai]\ndeny = ["lights", "follow"]\n').for_person("kai")
        for word in ("home", "lights", "follow", "find"):
            self.assertFalse(p.allows(word), word)
        self.assertFalse(p.allows_tool("home") or p.allows_tool("find_person"))

    def test_odd_numbers_are_not_a_budget(self):
        for bad in ("nan", "inf", "-inf"):
            self.assertIn("ordinary number", self.profiles(f"[person.kai]\ndaily_usd = {bad}\n").problem, bad)

    def test_deny_wins_and_a_command_list_is_all_they_get(self):
        p = self.profiles()
        sam = p.for_person("sam")
        self.assertTrue(sam.allows("say") and sam.allows("/dance".lstrip("/")))
        self.assertFalse(sam.allows("music") or sam.allows("fwd"))
        self.assertFalse(sam.chat)

    def test_driving_words_all_mean_drive(self):
        kai = self.profiles().for_person("kai")
        for word in ("drive", "fwd", "back", "left", "right", "move", "strafe"):
            self.assertFalse(kai.allows(word), word)

    def test_the_emergency_stop_help_and_me_always_work(self):
        sam = self.profiles().for_person("sam")
        for word in ("estop", "stop", "help", "h", "?", "me", "whoami"):
            self.assertTrue(sam.allows(word), word)

    def test_claude_tools_follow_the_same_words(self):
        kai = self.profiles().for_person("kai")
        self.assertFalse(kai.allows_tool("music"))
        self.assertFalse(kai.allows_tool("drive"))
        self.assertFalse(kai.allows_tool("set_wheels"))
        self.assertTrue(kai.allows_tool("speak"))
        self.assertTrue(kai.allows_tool("look"))

    def test_speed_only_ever_goes_down(self):
        p = self.profiles()
        kai = p.for_person("kai")
        self.assertAlmostEqual(kai.speed_scale(0.6), 0.5)            # 0.3 under a 0.6 cap
        self.assertEqual(kai.speed_scale(0.2), 1.0)                  # the cap is already lower: never raised
        self.assertEqual(p.for_person(OWNER).speed_scale(0.8), 1.0)


class WhoIsAsking(Case):
    def test_requests_are_matched_to_people(self):
        p = self.profiles()
        self.assertEqual(p.person_for(None, "owner"), OWNER)
        self.assertEqual(p.person_for("app:Kai", "dashboard"), "kai")
        self.assertEqual(p.person_for("Sam", "operator"), "sam")
        for owner_ish in ("owner", "adam", "app:Adam", "console", "gamepad", "microbit"):
            self.assertEqual(p.person_for(owner_ish, "dashboard"), OWNER, owner_ish)
        self.assertEqual(p.person_for("", "dashboard"), "someone")


class Spending(Case):
    def test_a_daily_budget_counts_up_resets_tomorrow_and_survives_a_restart(self):
        p = self.profiles()
        kai = p.for_person("kai")
        p.add_spend("kai", 0.3)
        self.assertFalse(p.over_budget(kai))
        p.add_spend("kai", 0.25)
        self.assertTrue(p.over_budget(kai))
        again = Profiles(self.path, "adam", clock=lambda: self.now[0], spend_path=self.dir / "spend.json")
        self.assertTrue(again.over_budget(kai))
        self.now[0] += 86400
        self.assertFalse(p.over_budget(kai))
        self.assertFalse(p.over_budget(p.for_person(OWNER)))


class OnTheController(Case):
    def controller(self):
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        cfg = config.Config()
        cfg.stream.enabled = False
        c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(c.shutdown)
        c.profiles = self.profiles()
        c.profiles.owner_name = c.identity.owner.lower()
        c.brain.profiles = c.profiles
        return c

    def test_a_friend_is_told_plainly_and_the_owner_can_do_anything(self):
        c = self.controller()
        self.assertIn("isn't allowed for kai", c.handle("/shutdown", by="kai", role="operator"))
        self.assertIn("isn't allowed for zoe", c.handle("/calibrate", by="app:Zoe", role="dashboard"))
        self.assertNotIn("isn't allowed", c.handle("/speed 0.5"))
        self.assertIn("isn't allowed", c.handle("/music", by="kai", role="operator"))

    def test_chat_can_be_switched_off(self):
        c = self.controller()
        self.assertIn("talking to Claude isn't allowed for sam", c.handle("hello Bob", by="sam", role="operator"))
        self.assertIn("isn't allowed", c.handle("/ask hi", by="sam", role="operator"))
        self.assertIsNotNone(c.handle("hello", by="kai", role="operator"))
        self.assertEqual(c.controls.take_inbox_from()[-1], ("[kai] hello", "kai"))

    def test_driving_by_hand_follows_the_profile(self):
        c = self.controller()
        starts = []
        c.drive.start = lambda l, r, s, *a: starts.append((round(l, 3), round(r, 3))) or True
        c.drive.speed_cap = 0.6
        self.assertIn("driving isn't allowed for kai", c.manual(1, 1, 0.4, by="app:Kai"))
        c.manual(1, 1, 0.4, by="Zoe")                                       # everyone: 0.6 ceiling under a 0.6 cap: untouched
        c.manual(1, 1, 0.4)                                                 # the owner
        self.assertEqual(starts, [(1.0, 1.0), (1.0, 1.0)])
        c.drive.speed_cap = 0.8
        c.manual(1, -1, 0.4, by="zoe")                                      # 0.6 under 0.8: scaled to 0.75
        self.assertEqual(starts[-1], (0.75, -0.75))

    def test_the_emergency_stop_always_works_for_everyone(self):
        c = self.controller()
        c.handle("/estop", by="sam", role="operator")
        self.assertTrue(c.drive.estop.is_set())

    def test_me_and_profile(self):
        c = self.controller()
        self.assertIn("you are kai", c.handle("/me", by="kai", role="operator"))
        self.assertIn("top speed 0.3", c.handle("/me", by="kai", role="operator"))
        self.assertIn("the owner", c.handle("/me"))
        self.assertIn("only the owner", c.handle("/profile", by="kai", role="operator"))
        self.assertIn("kai:", c.handle("/profile"))
        self.assertIn("profiles:", c.handle("/profile reload"))

    def test_claude_has_no_tool_to_change_profiles(self):
        import brain
        names = {t["name"] for t in brain.build_tools(3.0, colors=True, mecanum=True)}
        self.assertFalse({n for n in names if "profile" in n or "permission" in n})


class ClaudeForThem(Case):
    def brain(self):
        c = OnTheController.controller(self)
        return c, c.brain

    def test_his_model_effort_and_notes_are_used_while_he_is_answering_kai(self):
        import vault
        c, b = self.brain()
        v = SimpleNamespace(get=lambda name, default=None: "sk-ant-kai" if name == "ANTHROPIC_API_KEY_KAI" else default,
                            names=lambda: ["ANTHROPIC_API_KEY_KAI"])
        vault.set_active(v)
        self.addCleanup(vault.set_active, None)
        self.assertIsNone(b._for_person(["kai"]))
        self.assertEqual((b._tick_model, b._tick_effort), ("claude-haiku-5-5", "low"))
        self.assertEqual(b._tick_client.api_key, "sk-ant-kai")             # billed to Kai's own key
        status = b._status(["[kai] hi"], False)
        self.assertIn("You are answering kai", status)
        self.assertIn("Kai is 9. Loves dinosaurs.", status)
        self.assertIn("hide and seek", status)

    def test_without_his_key_he_is_told_and_the_owners_key_is_not_used_instead(self):
        c, b = self.brain()
        skip = b._for_person(["kai"])
        self.assertIn("key for you isn't set up", skip)

    def test_over_budget_he_is_told_and_claude_is_not_called(self):
        c, b = self.brain()
        c.profiles.add_spend("kai", 1.0)
        self.assertIn("budget", b._for_person(["kai"]))

    def test_the_tools_he_may_not_use_are_blocked_and_his_ceiling_applies_to_claudes_driving(self):
        c, b = self.brain()
        b._stepping, b._gen = True, c.controls.stop_gen                      # as if in the middle of a tick (Bob is paused in tests)
        b._tick_profile = c.profiles.for_person("zoe")
        moves = []
        c.drive.move = lambda l, r, s, *a: moves.append((round(l, 3), round(r, 3))) or s
        c.drive.speed_cap = 0.8
        b._dispatch("drive", {"direction": "forward", "speed": 1.0, "seconds": 0.5})
        self.assertEqual(moves[-1], (0.75, 0.75))                          # Zoe's 0.6 under the 0.8 cap
        b._tick_profile = c.profiles.for_person("kai")
        out, err = b._dispatch("drive", {"direction": "forward", "speed": 1.0, "seconds": 0.5})
        self.assertTrue(err and "BLOCKED" in out)
        out, err = b._dispatch("music", {"action": "pause"})
        self.assertTrue(err and "BLOCKED" in out)

    def test_a_tick_with_nobody_speaking_uses_bobs_own_settings(self):
        c, b = self.brain()
        self.assertIsNone(b._for_person([None]))
        self.assertIsNone(b._tick_profile)
        self.assertEqual(b._tick_model, c.cfg.brain.model)
        self.assertIs(b._tick_client, b.client)

    def test_spending_while_answering_kai_counts_toward_kais_budget(self):
        c, b = self.brain()
        b._tick_profile = c.profiles.for_person("kai")
        b._tick_model = "claude-haiku-5-5"
        b._account(SimpleNamespace(input_tokens=1_000_000, output_tokens=0, cache_creation_input_tokens=0, cache_read_input_tokens=0))
        self.assertGreater(c.profiles.spent_today("kai"), 0)


if __name__ == "__main__":
    unittest.main()


class FakeVault:
    def __init__(self, values):
        self.values = dict(values)
        self.path = "fake"

    def get(self, name, default=None):
        return self.values.get(name, default)

    def names(self):
        return sorted(self.values)


KEYS_ONLY = """
[claude]
per_person_keys_only = true

[everyone]
deny = ["shutdown"]

[person.kai]
claude_model = "haiku"

[person."mary ann"]
max_speed = 0.5

[person.sam]
api_key = "SAM_SECRET_KEY"

[person.adam]
claude_model = "opus"
"""


class NoSharedKey(Case):
    """[claude] per_person_keys_only = true: everyone's chats use their own key, Bob's own thinking uses the owner's, and the shared key is never used."""

    def setUp(self):
        super().setUp()
        import brain
        import vault
        self.built = []
        real = brain.anthropic.Anthropic
        brain.anthropic.Anthropic = lambda **kw: (self.built.append(kw["api_key"]), SimpleNamespace(api_key=kw["api_key"]))[1]
        self.addCleanup(setattr, brain.anthropic, "Anthropic", real)
        self.addCleanup(vault.set_active, None)
        self.vault = vault

    def controller(self, text=KEYS_ONLY, keys=None, shared="the-shared-key"):
        c = OnTheController.controller(self)
        c.profiles = self.profiles(text)
        c.profiles.owner_name = c.identity.owner.lower()
        c.brain.profiles = c.profiles
        self.owner_key = profiles.default_key_name(c.profiles.owner_name)
        values = {"ANTHROPIC_API_KEY": shared} if shared else {}
        values.update(keys or {})
        self.vault.set_active(FakeVault(values))
        os.environ.pop("ANTHROPIC_API_KEY", None) if not shared else None
        self.built.clear()
        c.brain._clients.clear()
        c.brain._global_client = None
        return c, c.brain

    def test_the_setting_is_read_and_checked(self):
        self.assertTrue(self.profiles(KEYS_ONLY).per_person_keys_only)
        self.assertFalse(self.profiles(GOOD).per_person_keys_only)
        for bad in ('[claude]\nper_person_keys_only = "yes"\n', '[claude]\nshared = true\n', "claude = 1\n"):
            self.assertTrue(self.profiles(bad).problem, bad)
        self.assertIn("each person's own", self.profiles(KEYS_ONLY).describe())
        self.assertIn("no shared key", self.profiles(KEYS_ONLY).load())

    def test_a_persons_key_is_named_after_them_unless_their_profile_says_otherwise(self):
        p = self.profiles(KEYS_ONLY)
        self.assertEqual(p.key_name(p.for_person("kai")), "ANTHROPIC_API_KEY_KAI")
        self.assertEqual(p.key_name(p.for_person("mary ann")), "ANTHROPIC_API_KEY_MARY_ANN")
        self.assertEqual(p.key_name(p.for_person("sam")), "SAM_SECRET_KEY")
        self.assertEqual(profiles.default_key_name("o'neil-jr"), "ANTHROPIC_API_KEY_O_NEIL_JR")

    def test_a_friend_is_answered_with_their_own_key_and_the_shared_one_is_never_used(self):
        c, b = self.controller(keys={"ANTHROPIC_API_KEY_KAI": "kai-key", "SAM_SECRET_KEY": "sam-key"})
        self.assertIsNone(b._for_person(["kai"]))
        self.assertEqual(b._tick_client.api_key, "kai-key")
        self.assertEqual(b._tick_model, "claude-haiku-5-5")
        self.assertIsNone(b._for_person(["sam"]))
        self.assertEqual(b._tick_client.api_key, "sam-key")                       # a key named in their profile
        self.assertEqual(self.built, ["kai-key", "sam-key"])
        self.assertNotIn("the-shared-key", self.built)

    def test_bobs_own_thinking_with_nobody_speaking_uses_the_owners_key_and_settings(self):
        c, b = self.controller(keys={})
        c.profiles.owner_name = c.identity.owner.lower()
        self.vault.set_active(FakeVault({"ANTHROPIC_API_KEY": "the-shared-key", self.owner_key: "owner-key"}))
        self.assertIsNone(b._for_person([None]))
        self.assertEqual(b._tick_client.api_key, "owner-key")
        self.assertIsNone(b._tick_profile)                                      # nobody is being answered: no limits or notes
        self.assertEqual(b._tick_key, self.owner_key)
        self.assertNotIn("the-shared-key", self.built)

    def test_the_owner_speaking_uses_the_owners_key_too(self):
        c, b = self.controller()
        self.vault.set_active(FakeVault({self.owner_key: "owner-key"}))
        self.assertIsNone(b._for_person([profiles.OWNER]))
        self.assertEqual(b._tick_client.api_key, "owner-key")

    def test_a_friend_with_no_key_is_told_and_nobody_elses_key_is_used(self):
        c, b = self.controller()
        self.vault.set_active(FakeVault({self.owner_key: "owner-key"}))
        said = b._for_person(["kai"])
        self.assertIn("key for you isn't set up", said)
        self.assertFalse(b._skip_quiet)
        self.assertEqual(self.built, [])                                         # neither the shared key nor the owner's was used for Kai

    def test_with_no_owner_key_bobs_own_thinking_stops_quietly(self):
        c, b = self.controller()
        said = b._for_person([None])
        self.assertTrue(b._skip_quiet)
        self.assertIn(self.owner_key, said)
        spoken = []
        c.audio.say = lambda text: spoken.append(text)
        captured = []
        c.camera.capture_jpeg = lambda: captured.append(1) or None
        b.tick()
        self.assertEqual((spoken, captured), ([], []))                           # nothing said out loud, and no picture or API call spent

    def test_the_shared_key_still_works_when_the_setting_is_off(self):
        c, b = self.controller(text=GOOD, keys={})
        self.assertIsNone(b._for_person([None]))
        self.assertEqual(b._tick_key, "ANTHROPIC_API_KEY")
        self.assertEqual(b._tick_client.api_key, "the-shared-key")
        self.assertIsNone(b._for_person(["zoe"]))                                # no key of her own: the shared one
        self.assertEqual(b._tick_client.api_key, "the-shared-key")

    def test_with_no_key_at_all_bob_starts_and_says_so_instead_of_crashing(self):
        c, b = self.controller(text=GOOD, shared="")
        self.assertIsNone(b.client)
        self.assertTrue(b._for_person(["zoe"]))                                  # told, not a crash
        self.assertTrue(b._for_person([None]) and b._skip_quiet)

    def test_a_friends_rejected_key_does_not_pause_bob_for_everyone(self):
        c, b = self.controller(keys={"ANTHROPIC_API_KEY_KAI": "kai-key"})
        c.controls.auto = True
        spoken = []
        c.audio.say = lambda text: spoken.append(text)
        b._for_person(["kai"])
        b._key_rejected()
        self.assertTrue(c.controls.auto)                                          # still running
        self.assertIn("kai", spoken[0].lower())
        self.assertNotIn("ANTHROPIC_API_KEY_KAI", b._clients)                      # and the bad key is dropped, so a corrected one is picked up

    def test_the_owners_rejected_key_pauses_the_ai_and_names_the_secret(self):
        c, b = self.controller(keys={})
        self.vault.set_active(FakeVault({self.owner_key: "owner-key"}))
        c.controls.auto = True
        b._for_person([None])
        with self.assertLogs("bob.brain", level="ERROR") as logs:
            b._key_rejected()
        self.assertFalse(c.controls.auto)
        self.assertIn(f"vault.py set {self.owner_key}", logs.output[0])

    def test_spending_while_answering_a_friend_still_counts_toward_their_budget(self):
        c, b = self.controller(keys={"ANTHROPIC_API_KEY_KAI": "kai-key"})
        b._for_person(["kai"])
        b._tick_model = "claude-haiku-5-5"
        b._account(SimpleNamespace(input_tokens=1_000_000, output_tokens=0, cache_creation_input_tokens=0, cache_read_input_tokens=0))
        self.assertGreater(c.profiles.spent_today("kai"), 0)
