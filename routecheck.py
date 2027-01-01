"""Is a recorded drive a good route? Runs driver/check.py on it, as a program of its own at the lowest priority, so it can't get in the way of the
driving, the camera or a stop (manual 37). It starts by itself after a recording and when a route is chosen. The answer is kept beside the pictures
(check.json), so it goes when they are deleted. It only looks: it can't move him, and what it says never stops anybody from choosing that route."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("bob.routecheck")

BASE = Path(__file__).resolve().parent
FILE = "check.json"
VERSION = 5                # goes up when driver/check.py judges differently, so old answers are looked at again
LONGEST_S = 900.0
VERDICTS = ("good", "watch", "again")


class RouteChecker:
    def __init__(self, recordings: Path, fov: float, least=lambda: 0.45, on_done=lambda name, result: None, command=None, tag_cm: float = 0.0):
        self.tag_cm = tag_cm                     # the size of the route tags (driver/marks.py)
        self.recordings, self.fov, self._least, self._on_done = Path(recordings), fov, least, on_done
        self._command = command or [sys.executable, "-m", "driver", "check"]
        self._lock = threading.Lock()
        self._waiting: list[str] = []            # the first one is being looked at
        self._answers: dict[str, dict] = {}
        self._looked: dict[str, float] = {}      # when there was no answer on the card
        self._child: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._closed = False

    def ask(self, name: str) -> dict | None:
        """The answer if there is one; otherwise it is worked out, and comes later."""
        known = self.answer(name)
        if known is not None and known["verdict"] in VERDICTS:
            return known
        with self._lock:
            if self._closed or name in self._waiting:
                return None
            self._answers.pop(name, None)        # (it failed the last time: try again)
            self._waiting.append(name)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="route-check", daemon=True)
                self._thread.start()
        return None

    def checking(self, name: str) -> bool:
        with self._lock:
            return name in self._waiting

    def answer(self, name: str) -> dict | None:
        """{"verdict": "good", "watch", "again" or "failed", "text": in words}, or None if it hasn't been checked."""
        with self._lock:
            if name in self._answers:
                return self._answers[name]
            if time.monotonic() - self._looked.get(name, float("-inf")) < 5:      # (every app asks all the time)
                return None
            self._looked[name] = time.monotonic()
        try:
            kept = json.loads((self.recordings / name / FILE).read_text())
            if kept["version"] != VERSION or kept["fov"] != self.fov or kept["tag_cm"] != self.tag_cm or kept["verdict"] not in VERDICTS:
                return None
            found = {"verdict": kept["verdict"], "text": str(kept["text"])}
        except (OSError, ValueError, KeyError, TypeError):
            return None
        with self._lock:
            return self._answers.setdefault(name, found)

    def wait(self, timeout: float = 60.0) -> bool:
        thread = self._thread
        if thread:
            thread.join(timeout)
        return self._thread is None

    def close(self) -> None:
        with self._lock:
            self._closed, child = True, self._child
            del self._waiting[1:]
        if child is not None:
            child.kill()
        self.wait(5)

    # ---- the work, one at a time -----------------------------------------------------------------------------------
    def _run(self) -> None:
        while True:
            with self._lock:
                if not self._waiting or self._closed:
                    self._waiting.clear()
                    self._thread = None
                    return
                name = self._waiting[0]
            answer = self._look(name)
            with self._lock:
                self._waiting.pop(0)
                if self._closed:
                    continue
                self._answers[name] = answer
            log.info("ROUTE CHECK of %s: %s", name, answer["text"])
            try:
                self._on_done(name, answer)
            except Exception:
                log.exception("Couldn't pass on the route check")

    @staticmethod
    def _being_made(folder: Path) -> bool:
        try:
            return "ended" not in json.loads((folder / "info.json").read_text()) and time.time() - (folder / "frames.jsonl").stat().st_mtime < 30
        except (OSError, ValueError, TypeError):
            return False

    def _look(self, name: str) -> dict:
        folder = self.recordings / name
        if self._being_made(folder):
            return {"verdict": "failed", "text": "he is still recording this drive"}
        try:
            with self._lock:
                if self._closed:
                    return {"verdict": "failed", "text": "stopped"}
                self._child = subprocess.Popen(["nice", "-n", "15", *self._command, str(folder), "--fov", str(self.fov), "--least", str(self._least()), "--tag-cm", str(self.tag_cm), "--json"],
                                               cwd=BASE, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                out, err = self._child.communicate(timeout=LONGEST_S)
            except subprocess.TimeoutExpired:
                self._child.kill()
                self._child.communicate()
                return {"verdict": "failed", "text": "it couldn't be checked: that took too long"}
            if self._child.returncode != 0:
                return {"verdict": "failed", "text": f"it couldn't be checked: {(err.strip().splitlines() or ['no reason given'])[-1][:200]}"}
            said = json.loads(out)
            answer = {"verdict": said["verdict"], "text": str(said["text"])}
            if answer["verdict"] not in VERDICTS:
                raise ValueError("an answer it doesn't know")
        except (OSError, ValueError, KeyError, TypeError) as e:
            return {"verdict": "failed", "text": f"it couldn't be checked: {e}"}
        finally:
            self._child = None
        try:                                     # (the recording may have been deleted meanwhile)
            part = folder / (FILE + ".part")
            with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump({"version": VERSION, "fov": self.fov, "tag_cm": self.tag_cm, **said}, f, indent=1)
            os.replace(part, folder / FILE)
        except OSError as e:
            log.info("Couldn't keep the route check of %s: %s", name, e)
        return answer
