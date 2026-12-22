"""Driving over a slow connection must never leave Bob driving after the stick is let go (driveorder.py). In December 2026 he drove on for
about ten seconds: moves had piled up in a phone's connection and arrived late and out of order."""
import curses
import json
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import driveorder  # noqa: E402
import stream  # noqa: E402
from console import ConsoleUI  # noqa: E402
from driveorder import MAX_AGE_S, MOVE_S, DriveOrder  # noqa: E402


class Bob:
    """A pretend Bob with a clock that is set by hand, and wheels that note when they were told to move and stop."""

    def __init__(self):
        self.t = 1000.0
        self.order = DriveOrder(lambda: self.t)
        self.did = []                                                         # (time, (left, right) or "stop")
        self.drive = SimpleNamespace(stop=lambda: self.did.append((self.t, "stop")))

    def manual(self, left, right, seconds, by=None):
        self.did.append((self.t, (left, right)))
        return "manual move"

    def gets(self, body, who="device Pixel"):
        return driveorder.handle(self.order, self, who, "app:Adam", body)

    @property
    def moves(self):
        return [what for _, what in self.did if what != "stop"]


def message(n, sent, left=0.5, right=0.5, run="a"):
    return {"left": left, "right": right, "s": run, "n": n, "sent": sent}


class OrderTests(unittest.TestCase):
    def setUp(self):
        self.bob = Bob()

    def test_moves_in_order_and_on_time_are_obeyed(self):
        for n in range(1, 5):
            self.bob.t += 0.25
            reply = self.bob.gets(message(n, self.bob.t - 0.1))
            self.assertEqual((reply["output"], reply.get("refused"), reply["clock"]), ("manual move", None, self.bob.t))
        self.assertEqual(len(self.bob.moves), 4)

    def test_a_move_that_was_overtaken_is_ignored(self):
        self.bob.gets(message(5, self.bob.t))
        for n in (3, 4, 5):                                                    # (5 again: the same message twice)
            self.assertEqual(self.bob.gets(message(n, self.bob.t))["refused"], "order")
        self.assertEqual(len(self.bob.moves), 1)

    def test_after_a_stop_nothing_sent_before_it_can_start_him_again(self):
        self.bob.gets(message(1, self.bob.t))
        self.bob.gets(message(4, self.bob.t, 0, 0))                            # the stop overtook moves 2 and 3
        for n in (2, 3):
            self.assertEqual(self.bob.gets(message(n, self.bob.t))["refused"], "order")
        self.assertEqual(self.bob.did[-1][1], "stop")
        self.assertIsNone(self.bob.gets(message(5, self.bob.t)).get("refused"))  # pushing the stick again works at once

    def test_a_move_that_took_too_long_is_ignored(self):
        self.assertEqual(self.bob.gets(message(1, self.bob.t - MAX_AGE_S - 0.01))["refused"], "late")
        self.assertIsNone(self.bob.gets(message(2, self.bob.t - MAX_AGE_S + 0.01)).get("refused"))

    def test_a_stop_always_stops_him(self):
        self.bob.gets(message(9, self.bob.t))
        for body in (message(2, self.bob.t - 60, 0, 0), {"left": 0, "right": 0}, {}, message(1, None, 0, 0, run="old"),
                     {"left": 0, "right": 0, "s": 5, "n": "x", "sent": "y"}):
            before = len(self.bob.did)
            self.assertNotIn("refused", self.bob.gets(body))
            self.assertEqual(self.bob.did[before][1], "stop", body)

    def test_an_older_app_can_stop_him_but_not_drive_him(self):
        with self.assertLogs("bob.drive", "WARNING") as logs:
            for _ in range(3):
                reply = self.bob.gets({"left": 1, "right": 1})
                self.assertEqual(reply["refused"], "update")
                self.assertIn("Update the Bob app", reply["output"])
        self.assertEqual(len(logs.output), 1)                                  # said once, not four times a second
        self.assertEqual(self.bob.moves, [])

    def test_numbers_that_make_no_sense_do_not_drive_him(self):
        now = self.bob.t
        for body in (message(True, now), message(-1, now), message(1.5, now), message("1", now), message(1, now, run=""),
                     message(1, now, run="x" * 41), message(1, now, run=7)):
            self.assertEqual(self.bob.gets(body)["refused"], "update", body)
        for n, sent in enumerate((None, "1000", True, float("nan"), float("-inf"), float("inf"), now + 60), start=1):
            self.assertEqual(self.bob.gets(message(n, sent))["refused"], "clock", sent)
        for left in (float("nan"), float("inf"), "x", None, [], 10 ** 400):
            self.assertIsNone(self.bob.gets(message(50, now, left=left)))
        self.assertEqual(self.bob.moves, [])

    def test_when_the_app_starts_again_leftovers_from_before_are_ignored(self):
        self.bob.gets(message(50, self.bob.t, run="before"))
        self.assertIsNone(self.bob.gets(message(1, self.bob.t, run="after")).get("refused"))
        self.assertEqual(self.bob.gets(message(51, self.bob.t, run="before"))["refused"], "restart")
        self.assertIsNone(self.bob.gets(message(2, self.bob.t, run="after")).get("refused"))
        for i in range(500):                                                   # and remembering them can't grow for ever
            self.bob.gets(message(1, self.bob.t, run=f"r{i}"))
        self.assertLessEqual(len(self.bob.order._senders["device Pixel"].ended), driveorder.OLD_RUNS)

    def test_devices_do_not_hold_each_other_up(self):
        self.bob.gets(message(100, self.bob.t))
        self.assertIsNone(self.bob.gets(message(1, self.bob.t), who="device Tablet").get("refused"))

    def test_a_stop_does_not_wait_and_wins_over_a_move_being_started(self):
        order, did, in_go, finish = DriveOrder(), [], threading.Event(), threading.Event()

        def go():
            in_go.set()
            finish.wait(5)
            did.append("move")
            return ""

        mover = threading.Thread(target=order.move, args=("p", message(1, order.now()), go))
        mover.start()
        self.assertTrue(in_go.wait(5))
        stopper = threading.Thread(target=order.stop, args=("p", message(2, order.now(), 0, 0), lambda: did.append("stop")))
        stopper.start()
        deadline = time.monotonic() + 5
        while not did and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertEqual(did, ["stop"])                                        # at once, though a move was in the middle of starting
        finish.set()
        mover.join(5)
        stopper.join(5)
        self.assertEqual(did, ["stop", "move", "stop"])                        # and again after it


class BadConnectionTests(unittest.TestCase):
    def deliver(self, messages):
        """(sent at, delay, body) -> Bob gets each one when it arrives."""
        bob = Bob()
        for at, _, body in sorted(((at + delay, i, body) for i, (at, delay, body) in enumerate(messages)), key=lambda m: m[:2]):
            bob.t = at
            bob.gets(body)
        return bob

    def test_he_is_never_still_driving_long_after_the_stick_was_let_go(self):
        """Every message is delayed by anything up to twelve seconds, a thousand times over."""
        rng = random.Random(26)
        obeyed = 0
        for _ in range(1000):
            messages, n, at = [], 0, 1000.0
            slow = rng.choice((0.2, 1.0, 12.0))
            for _ in range(20):
                n, at = n + 1, at + 0.25
                messages.append((at, rng.uniform(0.02, slow), message(n, at, rng.uniform(0.1, 1), rng.uniform(0.1, 1))))
            let_go = at + 0.1
            messages.append((let_go, rng.uniform(0.02, slow), message(n + 1, let_go, 0, 0)))
            bob = self.deliver(messages)
            last = max((t for t, what in bob.did if what != "stop"), default=0)
            self.assertLessEqual(last, let_go + MAX_AGE_S)
            self.assertLess(MAX_AGE_S + MOVE_S, 1.2)                           # so, at the very worst, he stops about a second later
            stop = next(t for t, what in bob.did if what == "stop")
            self.assertLessEqual(last, stop)                                   # and nothing at all after the stop has arrived
            obeyed += len(bob.moves)
        self.assertGreater(obeyed, 1000)                                       # while a good connection still drives him


@unittest.skipUnless(shutil.which("node"), "needs node to run the dashboard's own code")
class DashboardPageTests(unittest.TestCase):
    """The driving code in the web dashboard, taken from the page itself."""

    def run_js(self, script):
        code = re.search(r"// drive:begin.*?// drive:end", stream.DASH_PAGE, re.S).group(0)
        out = subprocess.run(["node", "-e", "let post,driven=()=>{};\n" + code + "\n(async()=>{" + script + "})()"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_the_whole_page_is_valid_javascript(self):
        script = re.search(r"<script>(.*?)</script>", stream.DASH_PAGE, re.S).group(1)
        out = subprocess.run(["node", "--check", "-"], input=script, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_one_move_at_a_time_the_newest_and_a_stop_goes_at_once(self):
        got = self.run_js("""
            const sent=[];let flying=0,most=0;const wait=ms=>new Promise(r=>setTimeout(r,ms));
            post=async(path,b)=>{sent.push(b);const m=b.left||b.right;if(m){flying++;most=Math.max(most,flying)}
              await wait(200);if(m)flying--;return {clock:5000+secs()}};
            heard(5000+secs());
            for(let i=1;i<=10;i++){drive(i/10,i/10);await wait(20)}
            const before=sent.length;drive(1,1);drive(0,0);const stopAt=sent.length;await wait(500);
            console.log(JSON.stringify({sent,most,before,stopAt,now:5000+secs()}))""")
        self.assertEqual(got["most"], 1)
        self.assertEqual([m["n"] for m in got["sent"]], list(range(1, len(got["sent"]) + 1)))
        self.assertEqual(got["sent"][0]["left"], 0.1)
        self.assertEqual(got["stopAt"], got["before"] + 1)
        self.assertEqual((got["sent"][-1]["left"], got["sent"][-1]["right"]), (0, 0))   # and the move that was waiting never went
        self.assertLess(abs(got["sent"][-1]["sent"] - got["now"]), 2)          # stamped with Bob's time
        self.assertEqual(len({m["s"] for m in got["sent"]}), 1)

    def test_it_learns_bobs_clock_and_starts_a_new_run_when_told(self):
        got = self.run_js("""
            const sent=[],say=[{refused:'clock',clock:50},{refused:'restart',clock:50},{clock:50}];
            post=async(path,b)=>{sent.push(b);return say.shift()};
            heard(9000);
            await drive(1,1);await drive(1,1);await drive(1,1);
            console.log(JSON.stringify(sent))""")
        self.assertGreater(got[0]["sent"], 8000)
        self.assertLess(got[1]["sent"], 60)                                    # the wrong time was forgotten, his answer taken
        self.assertNotEqual(got[1]["s"], got[2]["s"])
        self.assertEqual(got[2]["n"], 1)


class HeldKeyTests(unittest.TestCase):
    """The console: a held key repeats faster than a busy Pi redraws the screen."""

    def ui(self, keys):
        ui = object.__new__(ConsoleUI)
        ui.did, waiting = [], list(keys)

        def get_wch():
            if not waiting:
                raise curses.error("no input")
            return waiting.pop(0)

        ui.scr = SimpleNamespace(timeout=lambda ms: None, get_wch=get_wch)
        ui.ctrl = SimpleNamespace(manual=lambda l, r, s: ui.did.append((l, r)), leave_drive=lambda who: ui.did.append("left"),
                                  drive=SimpleNamespace(stop=lambda: ui.did.append("stop")))
        ui.edit_key = lambda ch: ui.did.append(f"typed {ch}")
        return ui

    def press(self, *keys):
        ui = self.ui(keys[1:])
        ui.drive_keys(ui.waiting(keys[0]))
        return ui.did

    def test_a_pile_of_repeats_is_one_move(self):
        self.assertEqual(self.press(*"w" * 300), [(1, 1)])
        self.assertEqual(self.press(*[curses.KEY_UP] * 50, curses.KEY_LEFT), [(-1, 1)])
        self.assertEqual(self.press("w"), [(1, 1)])

    def test_a_stop_beats_the_moves_before_it(self):
        self.assertEqual(self.press(*"wwwww "), ["stop"])
        self.assertEqual(self.press(*"ww", " ", "d"), ["stop", (1, -1)])

    def test_leaving_manual_drive_ends_it_and_what_follows_is_text(self):
        self.assertEqual(self.press(*"wwx/w"), ["stop", "left", "typed /", "typed w"])


if __name__ == "__main__":
    unittest.main()
