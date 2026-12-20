import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import console  # noqa: E402


class FakeScreen:
    """Just enough of a curses window for ConsoleUI.draw()."""

    def getmaxyx(self):
        return 30, 100

    def erase(self):
        pass

    def addnstr(self, *args):
        pass

    def move(self, *args):
        pass

    def clrtoeol(self):
        pass

    def refresh(self):
        pass

    def __getattr__(self, name):
        return lambda *a, **k: None


class FakeController:
    scroll_hint = ""

    def __init__(self):
        import types
        self.drive = types.SimpleNamespace(estop=threading.Event())

    def status_line(self):
        return "status"

    def driving_for(self, who):
        return False


class DrawingWhileOthersLog(unittest.TestCase):
    def test_the_screen_never_crashes_when_another_thread_logs_at_the_same_time(self):
        """A traceback from the Pi: RuntimeError: deque mutated during iteration, in ConsoleUI.draw. It ended Bob's console."""
        buf = console.LogBuffer()
        for i in range(3000):
            buf.screen.append((20, "X", f"line {i}"))                 # (what the screen draws from)
        stop = threading.Event()

        def spam():
            while not stop.is_set():
                buf.screen.append((20, "X", "new line"))

        worker = threading.Thread(target=spam, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(stop.set)
        ui = console.ConsoleUI.__new__(console.ConsoleUI)          # skip curses colour setup
        ui.scr, ui.ctrl, ui.logbuf = FakeScreen(), FakeController(), buf
        ui.buf, ui.scroll, ui.history, ui.hist_idx = "", 0, [], 0
        ui._attr = lambda level, tag: 0
        for _ in range(300):
            ui.draw()


class PrivateAnswers(unittest.TestCase):
    def test_the_owners_own_pairing_code_is_shown_to_them_and_never_logged(self):
        # /pair typed on Bob's own console makes an OWNER code. It used to go through the log, which every paired app and everyone on the
        # shared console can read.
        import logging
        import types
        buf, heard = console.LogBuffer(), []
        buf.setFormatter(logging.Formatter("%(message)s"))
        buf.listeners.append(lambda level, tag, line: heard.append(line))
        logger = logging.getLogger("bob")
        old = logger.level
        logger.setLevel(logging.INFO)
        logger.addHandler(buf)
        self.addCleanup(logger.setLevel, old)
        self.addCleanup(logger.removeHandler, buf)
        ui = console.ConsoleUI.__new__(console.ConsoleUI)
        ui.logbuf = buf
        ui.ctrl = types.SimpleNamespace(handle=lambda line: "Pairing code: K7PQ-2M9X-4TWD\n  Good for 5 minutes" if "pair" in line.lower() else "speed 0.5")
        for line in ("/pair", "/PAIR Kai", "/pair shared", "  /pair"):
            buf.lines.clear(), buf.screen.clear(), heard.clear()
            ui.submit(line)
            self.assertIn("K7PQ", str(list(buf.screen)), line)
            self.assertNotIn("K7PQ", str(list(buf.lines)) + str(heard), line)
        ui.submit("/speed")                                                # everything else is logged as before
        self.assertIn("speed 0.5", str(list(buf.lines)))
        self.assertIn("speed 0.5", str(list(buf.screen)))


if __name__ == "__main__":
    unittest.main()
