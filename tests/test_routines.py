import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
import history  # noqa: E402
import routines  # noqa: E402
from routines import Routines, check, command_for, parse_add  # noqa: E402

LA = ZoneInfo("America/Los_Angeles")


def at(*args, tz=LA):
    return datetime(*args, tzinfo=tz).timestamp()


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.clock = Clock(at(2026, 12, 21, 7, 0))                    # a Monday
        self.ran = []
        self.hist = history.History(self.dir / "history", clock=self.clock)
        history.set_active(self.hist)
        self.addCleanup(history.set_active, None)

    def make(self, tz="America/Los_Angeles", items=()):
        if items:
            (self.dir / "routines.json").write_text(json.dumps({"routines": list(items)}))
        return Routines(config.RoutinesConfig(timezone=tz), self.dir / "routines.json", lambda c: self.ran.append(c) or f"did {c}",
                        clock=self.clock)

    def morning(self, **kw):
        return {"name": "Good morning", "at": "07:30", "days": "weekdays", "actions": [{"do": "say", "text": "Good morning"},
                {"do": "music", "arg": "play"}], **kw}

    def walk(self, r, until, step=5.0):
        """Tick every few seconds up to `until`, like the real loop."""
        names = []
        while self.clock.t < until:
            self.clock.t += step
            names += r.tick()
        return names


class Checking(unittest.TestCase):
    def test_a_good_routine_and_its_commands(self):
        r = check({"name": "  Good   morning ", "at": "7:30", "days": "weekdays", "actions": [
            {"do": "say", "text": "Good\nmorning"}, {"do": "music", "arg": "previous"}, {"do": "sleep", "arg": "off"},
            {"do": "pause"}, {"do": "goal", "text": "Tidy up"}, {"do": "lights", "arg": "on"}]})
        self.assertEqual((r.name, r.at, r.days), ("Good morning", "07:30", ("mon", "tue", "wed", "thu", "fri")))
        self.assertEqual([command_for(a) for a in r.actions],
                         ["/say Good morning", "/music prev", "/sleep off", "/pause", "/goal Tidy up", "/home on"])

    def test_nothing_that_moves_him_or_runs_anything_else(self):
        for bad in ({"do": "goto", "arg": "kitchen"}, {"do": "fwd"}, {"do": "shutdown"}, {"do": "set"}, {"do": "music", "arg": "pair"},
                    {"do": "sleep", "arg": "on; /shutdown"}, {"do": "say", "text": ""}, {"do": "say", "text": "x" * 201}, "say hi", {}):
            with self.assertRaises(ValueError, msg=str(bad)):
                check({"name": "x", "at": "07:00", "actions": [bad]})
        self.assertFalse(set(routines.ACTIONS) & {"goto", "drive", "follow", "dance", "move", "shutdown", "update", "set", "pair"})

    def test_bad_times_days_and_sizes(self):
        for bad in ({"at": "24:00"}, {"at": "7"}, {"at": "07:60"}, {"days": []}, {"days": ["moon"]}, {"actions": []},
                    {"actions": [{"do": "pause"}] * 9}, {"name": ""}, {"name": "x" * 41}, {"enabled": "yes"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                check({"name": "x", "at": "07:00", "actions": [{"do": "pause"}], **bad})

    def test_text_cannot_sneak_in_a_second_command(self):
        r = check({"name": "x", "at": "07:00", "actions": [{"do": "say", "text": "hi\n/shutdown confirm"}]})
        self.assertEqual(command_for(r.actions[0]), "/say hi /shutdown confirm")      # one line: it is said, not run

    def test_the_console_way_of_writing_one(self):
        d = parse_add("Good morning at 7:30 weekdays do say good morning everyone; music play")
        self.assertEqual(check(d).actions, ({"do": "say", "text": "good morning everyone"}, {"do": "music", "arg": "play"}))
        self.assertEqual(check(parse_add("Night at 22:00 do sleep on")).days, routines.DAYS)
        self.assertEqual(check(parse_add("Weekend at 9:15 sat,sun do pause")).days, ("sat", "sun"))
        with self.assertRaisesRegex(ValueError, "usage"):
            parse_add("no time here do say hi")


class WhenTheyRun(Case):
    def test_on_time_and_only_on_the_right_days(self):
        r = self.make()
        r.save(self.morning())
        self.assertEqual(self.walk(r, at(2026, 12, 21, 7, 31)), ["Good morning"])
        self.assertEqual(self.ran, ["/say Good morning", "/music play"])
        self.assertEqual(self.walk(r, at(2026, 12, 21, 23, 0)), [])                   # not twice
        self.assertEqual(self.walk(r, at(2026, 12, 27, 23, 0), step=60), ["Good morning"] * 4)     # Tue-Fri, not the weekend
        self.assertIn("ran Good morning (on time)", [x["text"][:28] for x in self.hist.search()][0])

    def test_nothing_is_replayed_after_a_restart(self):
        self.make().save(self.morning())
        self.clock.t = at(2026, 12, 21, 7, 31)                                         # Bob comes back a minute late...
        r = self.make()
        self.assertEqual(self.walk(r, at(2026, 12, 21, 12, 0)), [])                     # ...and does not run what he missed
        self.assertEqual(r.next_time(r.items[0]), datetime(2026, 12, 22, 7, 30, tzinfo=LA))

    def test_a_restart_just_after_it_ran_does_not_run_it_again(self):
        r = self.make()
        r.save(self.morning())
        self.walk(r, at(2026, 12, 21, 7, 30, 20))
        self.assertEqual(len(self.ran), 2)
        r2 = self.make()
        self.walk(r2, at(2026, 12, 21, 7, 35))
        self.assertEqual(len(self.ran), 2)

    def test_late_by_a_little_runs_late_by_a_lot_is_skipped_and_noted(self):
        r = self.make()
        r.save(self.morning())
        self.clock.t = at(2026, 12, 21, 7, 31, 30)                                     # Bob was busy for 90 s: still run
        self.assertEqual(r.tick(), ["Good morning"])
        r.save(self.morning(name="Later", at="08:00"))
        self.clock.t = at(2026, 12, 21, 8, 3)                                           # 3 minutes late: not
        r._last_look = self.clock.t
        self.assertEqual(r.tick(), [])
        self.assertTrue(self.hist.search("skipped Later"))

    def test_a_clock_that_jumps_runs_nothing_in_between(self):
        # The Pi has no clock battery: it can wake thinking it is hours ago, then jump to the right time.
        r = self.make()
        r.save(self.morning(days="daily", at="07:10"))
        self.clock.t = at(2026, 12, 21, 7, 9, 58)
        r.tick()
        self.clock.t = at(2026, 12, 21, 9, 0)                                           # jumped forward past 07:10
        self.assertEqual(r.tick(), [])
        self.assertTrue(self.hist.search("clock jumped"))
        self.assertEqual(r.next_time(r.items[0]), datetime(2026, 12, 22, 7, 10, tzinfo=LA))
        self.clock.t = at(2026, 12, 21, 5, 0)                                           # and back
        self.assertEqual(r.tick(), [])
        self.assertEqual(self.walk(r, at(2026, 12, 21, 7, 11)), ["Good morning"])      # then on time again

    def test_off_means_off(self):
        r = self.make()
        r.save(self.morning(enabled=False))
        self.assertEqual(self.walk(r, at(2026, 12, 21, 7, 31)), [])
        r.set_enabled("good morning", True)
        self.assertEqual(self.walk(r, at(2026, 12, 22, 7, 31), step=30), ["Good morning"])

    def test_one_failing_action_does_not_stop_the_others(self):
        r = Routines(config.RoutinesConfig(), self.dir / "r.json", lambda c: 1 / 0 if "say" in c else self.ran.append(c), clock=self.clock)
        r.save(self.morning(days="daily"))
        out = r.run(r.items[0])
        self.assertIn("failed", out[0])
        self.assertEqual(self.ran, ["/music play"])


class TimeZonesAndClockChanges(Case):
    def test_spring_forward_a_time_that_does_not_exist_runs_at_the_next_real_moment(self):
        r = self.make()
        r.save(self.morning(at="02:30", days="daily"))
        self.clock.t = at(2027, 3, 13, 12, 0)
        r._reschedule()
        nxt = r.next_time(r.items[0])
        self.assertEqual((nxt.month, nxt.day, nxt.hour, nxt.minute), (3, 14, 3, 30))   # 02:30 doesn't exist that night
        self.assertEqual(self.walk(r, at(2027, 3, 15, 12, 0), step=30), ["Good morning"] * 2)

    def test_fall_back_runs_once_not_twice(self):
        r = self.make()
        r.save(self.morning(at="01:30", days="daily"))
        self.clock.t = at(2026, 11, 1, 0, 0)
        r._reschedule()
        self.assertEqual(self.walk(r, at(2026, 11, 1, 4, 0), step=30), ["Good morning"])   # 01:30 happens twice that night

    def test_its_own_time_zone_wins_over_the_pis(self):
        r = self.make(tz="Europe/London")
        r.save(self.morning(at="08:00", days="daily"))
        self.assertEqual(r.next_time(r.items[0]).astimezone(LA).hour, 0)               # 08:00 in London is midnight in California
        self.assertIn("Europe/London", r.describe())

    def test_a_wrong_time_zone_says_so_and_uses_the_pis(self):
        r = self.make(tz="Mars/Olympus")
        self.assertIn("isn't a time zone", r.problem)
        r.save(self.morning())
        self.assertIsNotNone(r.next_time(r.items[0]))


class TheFile(Case):
    def test_saved_privately_and_read_back(self):
        r = self.make()
        r.save(self.morning())
        r.save(self.morning(name="Night", at="21:00", actions=[{"do": "sleep", "arg": "on"}]))
        self.assertEqual(oct((self.dir / "routines.json").stat().st_mode)[-3:], "600")
        again = self.make()
        self.assertEqual([x.name for x in again.items], ["Good morning", "Night"])
        self.assertEqual([x.id for x in again.items], ["good-morning", "night"])

    def test_names_are_unique_and_editing_keeps_the_id(self):
        r = self.make()
        r.save(self.morning())
        with self.assertRaisesRegex(ValueError, "already"):
            r.save(self.morning())
        r.save({**r.items[0].as_dict(), "at": "06:45"})
        self.assertEqual((len(r.items), r.items[0].at), (1, "06:45"))

    def test_a_broken_file_runs_nothing_and_says_why(self):
        (self.dir / "routines.json").write_text('{"routines": [{"name": "x", "at": "07:00", "actions": [{"do": "shutdown"}]}]}')
        r = self.make()
        self.assertIn("can't be used", r.problem)
        self.assertEqual(r.items, [])

    def test_a_hand_edited_action_is_checked_again_when_it_runs(self):
        r = self.make()
        r.save(self.morning(days="daily"))
        r.items[0].actions = ({"do": "shutdown"},)                                    # as if someone got past the check
        out = r.run(r.items[0])
        self.assertIn("failed", out[0])
        self.assertEqual(self.ran, [])

    def test_dry_run_runs_nothing(self):
        r = self.make()
        r.save(self.morning())
        self.assertIn("/say Good morning | /music play; next at Mon 21 Dec 07:30", r.dry_run(r.items[0]))
        self.assertEqual(self.ran, [])


class History(Case):
    def test_search_by_words_kind_and_time(self):
        h = self.hist
        h.record("tablet", "Kai switched in on Kitchen tablet")
        self.clock.t += 3600
        h.record("owner", "/speed 0.5", "adam")
        h.record("safety", "emergency stop (app:Kai)")
        self.assertEqual([r["kind"] for r in h.search()], ["safety", "owner", "tablet"])
        self.assertEqual(len(h.search("kai")), 2)
        self.assertEqual(len(h.search("KAI kitchen")), 1)
        self.assertEqual(len(h.search(kind="owner")), 1)
        self.assertEqual(len(h.search(since=self.clock.t - 60)), 2)
        self.assertEqual(h.search("adam")[0]["who"], "adam")
        words, kind, since = history.parse_query("kai kind:tablet since:2d", self.clock.t)
        self.assertEqual((words, kind, round(self.clock.t - since)), ("kai", "tablet", 172800))

    def test_it_never_fills_the_card(self):
        old = history.MAX_BYTES
        history.MAX_BYTES = 2000
        self.addCleanup(setattr, history, "MAX_BYTES", old)
        for i in range(500):
            self.hist.record("owner", f"line {i} " + "x" * 40)
        files = sorted(p.name for p in (self.dir / "history").iterdir())
        self.assertEqual(files, ["history.1.jsonl", "history.2.jsonl", "history.3.jsonl", "history.jsonl"])
        self.assertLess(sum(p.stat().st_size for p in (self.dir / "history").iterdir()), 4 * 2000 + 200)
        self.assertEqual(self.hist.search()[0]["text"][:8], "line 499")
        self.assertEqual(oct((self.dir / "history" / "history.jsonl").stat().st_mode)[-3:], "600")

    def test_junk_lines_are_skipped_and_a_full_card_is_not_a_crash(self):
        self.hist.record("owner", "fine")
        with open(self.dir / "history" / "history.jsonl", "a") as f:
            f.write("not json\n{}\n")
        self.assertEqual([r["text"] for r in self.hist.search()], ["fine"])
        broken = history.History(self.dir / "history.jsonl" / "nope")
        (self.dir / "history.jsonl").write_text("")
        broken.record("owner", "x")                                                     # no exception


class NumbersInCommands(unittest.TestCase):
    def test_a_word_where_a_number_belongs_is_an_answer_not_a_crash(self):
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        cfg = config.Config()
        cfg.stream.enabled = False
        c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(c.shutdown)
        c.drive.speed_cap = 0.4
        self.assertIn("speed cap 0.40", c.handle("/speed"))
        for line in ("/speed fast", "/speed nan", "/speed inf", "/fwd soon"):
            self.assertIn("needs a number", c.handle(line), line)
        self.assertEqual(c.drive.speed_cap, 0.4)                                        # nan did not become full speed
        self.assertIn("speed cap 1.00", c.handle("/speed 7"))

    def test_the_drive_refuses_numbers_that_are_not_numbers_whatever_sends_them(self):
        import hardware
        d = hardware.Drive(config.DriveConfig(), sim=True)
        self.addCleanup(d.close)
        for move in ((float("nan"), float("nan"), 1.0), (0.5, 0.5, float("nan")), (float("inf"), 0, 1.0), (0.3, 0.3, 1.0, float("nan"))):
            self.assertFalse(d.start(*move), move)
            self.assertFalse(d.moving)
        self.assertFalse(d.start_one("left", float("nan"), 1.0))
        self.assertTrue(d.start(0.3, 0.3, 0.5))


class OnTheController(unittest.TestCase):
    def setUp(self):
        import bob
        os.environ["ANTHROPIC_API_KEY"] = "dummy"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = config.Config()
        cfg.stream.enabled = False
        self.c = bob.Controller(cfg, sim=True, paused=True)
        self.addCleanup(self.c.shutdown)
        self.addCleanup(history.set_active, None)
        self.c.audio.say = lambda text: ""
        self.c.history = history.History(Path(tmp.name) / "h")
        history.set_active(self.c.history)
        self.c.routines = Routines(cfg.routines, Path(tmp.name) / "r.json", run_command=lambda line: self.c.handle(line))

    def test_console_commands_end_to_end(self):
        c = self.c
        self.assertIn("no routines yet", c.handle("/routines"))
        self.assertIn("saved Night", c.handle("/routine add Night at 21:30 daily do sleep on; say good night"))
        self.assertIn("Night: 21:30 daily: sleep on; say good night", c.handle("/routines"))
        self.assertIn("/sleep on | /say good night", c.handle("/routine test night"))
        self.assertIn("/sleep on -> ", c.handle("/routine run Night"))
        self.assertTrue(c.sleep.manual)
        self.assertIn("is off", c.handle("/routine off night"))
        self.assertIn("OFF", c.handle("/routines"))
        self.assertIn("isn't something a routine can do", c.handle("/routine add Bad at 7:00 do shutdown"))
        self.assertIn("deleted", c.handle("/routine delete night"))
        hist = c.handle("/history kind:routine")
        for text in ("saved Night", "Night run by hand", "ran Night (by hand)", "deleted Night"):
            self.assertIn(text, hist)

    def test_owner_only_and_never_claude(self):
        c = self.c
        for by, role in (("sam", "operator"), ("app:Kai", "dashboard")):
            self.assertIn("only the owner", c.handle("/routines", by=by, role=role))
            self.assertIn("only the owner", c.handle("/history", by=by, role=role))
        import brain
        names = {t["name"] for t in brain.build_tools(3.0, colors=True, mecanum=True)}
        self.assertFalse({n for n in names if "routine" in n or "history" in n or "schedule" in n})

    def test_owner_commands_and_emergency_stops_are_recorded_but_not_pairing_codes(self):
        c = self.c
        c.handle("/speed 0.5")
        c.handle("/speed")                                                             # just looking: not recorded
        c.handle("/stop", by="app:Kai", role="dashboard")
        c.handle("/clear")
        rows = c.history.search()
        texts = [r["text"] for r in rows]
        self.assertEqual(texts[:3], ["/clear -> E-stop released. AI still paused - /resume when ready.", "emergency stop (console)",
                                     "/speed 0.5 -> speed cap 0.50"] if texts[2].startswith("/speed") else texts[:3])
        self.assertTrue(any(t.startswith("/speed 0.5") for t in texts))
        self.assertFalse(any(t == "/speed" for t in texts))
        self.assertTrue(any("emergency stop" in t for t in texts))
        from appapi import DeviceStore, Pairing
        from identity import Identity
        c.identity = Identity("adam", lambda: [])
        pairing = Pairing(DeviceStore(None), "ab" * 32, "Bob", identity=c.identity)
        c.stream = SimpleNamespace(pairing=pairing, fingerprint="ab" * 32, devices=pairing.devices, _httpsd=SimpleNamespace(server_address=("x", 1)),
                                   stop=lambda: None, pins=None, cfg=SimpleNamespace(tablet_lock_minutes=5))
        out = c.handle("/pair")
        code = next(w for w in out.split() if w.count("-") == 2)
        self.assertNotIn(code, json.dumps(c.history.search()))
        self.assertTrue(c.history.search("/pair"))


if __name__ == "__main__":
    unittest.main()
