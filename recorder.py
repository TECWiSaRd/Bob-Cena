"""The drive recorder: pictures together with how Bob was being steered (manual 35).

It is for teaching a self-driving model later, and for looking back at how a drive went. Off until the owner types /record on (or uses the switch in
the app), and it ends by itself. While it runs, every app shows it, and ANYONE can stop it: people who are in the pictures get a say. Claude has no
tool for it. Nothing leaves the Pi unless the owner copies it.

A recording is a folder in recordings/, named after when it started:
    info.json       what was recorded, with which settings ("fov_deg" of the camera and "least_power" of the motors), and why it ended
    frames.jsonl    one line per picture: {"t": seconds since the start, "file": "000001.jpg", "left", "right", "strafe": what the wheels were told
                    (-1 to 1, before the speed cap), "cap": the speed cap, "by": "hand", "self", "claude", "follow", "dance"..., "dist": cm or null,
                    and "suggested": what self-driving said (selfdrive.py): {"model", "left", "right"}, and for memory where he thought he was}
    000001.jpg ...
Pictures are kept only while he moves (and for a moment after), because standing still teaches nothing and fills the card.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from pathlib import Path

log = logging.getLogger("bob.recorder")

NAME = re.compile(r"\d{4}-\d\d-\d\d_\d{6}(-\d+)?")
LINGER_S = 1.0         # keep recording this long after he stops: how he came to a halt is worth seeing
MB = 1024 * 1024


def folder_size(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


class DriveRecorder:
    def __init__(self, cfg, folder: Path, drive, picture, camera_on=lambda: True, steering=lambda: "", distance=lambda: None, on_end=None, suggestion=lambda: None,
                 notes=lambda: {}, clock=time.monotonic, sleep=time.sleep, free=lambda p: shutil.disk_usage(p).free):
        self.cfg, self.folder, self.drive = cfg, Path(folder), drive
        self._picture, self._camera_on, self._steering, self._distance = picture, camera_on, steering, distance
        self._suggestion = suggestion             # what a self-driving model would have done (selfdrive.py), kept next to what was done
        self._notes = notes                       # settings that whoever looks at the pictures later has to know
        self.on_end = on_end                      # called with the result when a recording ends
        self._clock, self._sleep, self._free = clock, sleep, free
        self.active, self.name, self.frames, self.result = False, "", 0, ""
        self._why = ""
        self._stop = threading.Event()
        self._start_lock = threading.Lock()
        self._thread: threading.Thread | None = None

    # ---- the owner's side ------------------------------------------------------------------------------------------
    def start(self, minutes: float | None = None) -> str | None:
        """Begin. Returns why not, or None."""
        with self._start_lock:
            if self.active:
                return f"already recording ({self.name})"
            if not self._camera_on():
                return "the camera is off"
            if self._picture() is None:
                return "there is no picture from the camera (see /check)"
            minutes = min(max(self.cfg.default_minutes if minutes is None else minutes, 0.1), self.cfg.max_minutes)
            try:
                self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                used = folder_size(self.folder)
                problem = self._full(used)
                if problem:
                    return problem
                path = self._new_folder()
                self._info(path, {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "fps": self.cfg.fps, "minutes": minutes, **self._notes()})
            except OSError as e:
                return f"can't write in {self.folder}: {e}"
            self.name, self.frames, self.result, self.active = path.name, 0, "", True
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, args=(path, minutes * 60, used), name="recorder", daemon=True)
            self._thread.start()
        log.info("RECORDING the drive: pictures and steering, for up to %g min (%s)", minutes, self.name)
        return None

    def stop(self, why: str = "stopped") -> None:
        if self.active:
            self._why = why
            self._stop.set()

    def wait(self, timeout: float | None = None) -> bool:
        if self._thread:
            self._thread.join(timeout)
        return not self.active

    def names(self) -> list[str]:
        try:
            return sorted(p.name for p in self.folder.iterdir() if NAME.fullmatch(p.name) and p.is_dir() and not p.is_symlink())
        except OSError:
            return []

    def describe(self) -> str:
        names = self.names()
        now = f"RECORDING now ({self.name}, {self.frames} pictures). /record off stops it" if self.active else "not recording"
        if not names:
            return f"{now}; no recordings kept"
        rows = [f"  {n}  {sum(1 for _ in (self.folder / n).glob('*.jpg'))} pictures" for n in names[-10:]]
        more = f"  (and {len(names) - 10} older)\n" if len(names) > 10 else ""
        return (f"{now}; {len(names)} kept, {folder_size(self.folder) / MB:.0f} of {self.cfg.max_mb} MB:\n{more}" + "\n".join(rows)
                + "\n  (/record delete NAME, or /record delete all)")

    def delete(self, name: str) -> str:
        if self.active and name in ("all", self.name):
            return "he is recording: /record off first"
        names = self.names()
        if name != "all" and name not in names:
            return f"there is no recording called {name}"
        gone = names if name == "all" else [name]
        try:
            for n in gone:
                shutil.rmtree(self.folder / n)
        except OSError as e:
            return f"couldn't delete everything: {e}"
        return f"deleted {len(gone)} recording{'s' * (len(gone) != 1)}"

    # ---- recording -------------------------------------------------------------------------------------------------
    def _full(self, used: int) -> str | None:
        if used >= self.cfg.max_mb * MB:
            return f"the recordings have reached their limit of {self.cfg.max_mb} MB (/record delete NAME makes room)"
        if self._free(self.folder) < self.cfg.keep_free_mb * MB:
            return "the memory card is nearly full"
        return None

    def _new_folder(self) -> Path:
        base = time.strftime("%Y-%m-%d_%H%M%S")
        for n in range(100):
            path = self.folder / (base if n == 0 else f"{base}-{n}")
            try:
                path.mkdir(mode=0o700)
                return path
            except FileExistsError:
                continue
        raise OSError("too many recordings with the same name")

    @staticmethod
    def _info(path: Path, data: dict) -> None:
        with open(os.open(path / "info.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(data, f, indent=1)

    def _run(self, path: Path, seconds: float, used: int) -> None:
        t0 = self._clock()
        last_moving, last_picture, why = float("-inf"), None, "the time was up"
        step = 1.0 / max(0.5, self.cfg.fps)
        try:
            with open(os.open(path / "frames.jsonl", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as rows:
                due = t0
                while (now := self._clock()) - t0 < seconds:
                    if self._stop.is_set():
                        why = self._why
                        break
                    if not self._camera_on():
                        why = "the camera was switched off"
                        break
                    moving = self.drive.moving
                    if moving:
                        last_moving = now
                    if now - last_moving <= LINGER_S:
                        left, right, strafe = self.drive.command if moving else (0.0, 0.0, 0.0)     # read with the picture, not after it
                        row = {"t": round(now - t0, 3), "left": round(left, 3), "right": round(right, 3), "strafe": round(strafe, 3),
                               "cap": round(self.drive.speed_cap, 3), "by": self._steering() if moving else "", "dist": self._distance()}
                        if (s := self._suggestion()) is not None:
                            row["suggested"] = {k: s[k] for k in ("model", "left", "right", "at", "why", "alike", "off", "beside") if k in s}
                        jpeg = self._picture()
                        if jpeg is not None and jpeg is not last_picture:
                            last_picture = jpeg
                            row["file"] = f"{self.frames + 1:06d}.jpg"
                            with open(os.open(path / row["file"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                                f.write(jpeg)
                            line = json.dumps(row)
                            rows.write(line + "\n")
                            rows.flush()
                            self.frames += 1
                            used += len(jpeg) + len(line) + 1
                            if self.frames % 20 == 0 and (full := self._full(used)):
                                why = full
                                break
                    due = max(due + step, self._clock())
                    while (left_s := due - self._clock()) > 0 and not self._stop.is_set():
                        self._sleep(min(0.05, left_s))
        except Exception as e:
            log.exception("The drive recorder failed")
            why = f"error: {e}"
        finally:
            took = self._clock() - t0
            try:
                info = json.loads((path / "info.json").read_text())
                self._info(path, {**info, "pictures": self.frames, "seconds": round(took, 1), "ended": why})
                if not self.frames:
                    shutil.rmtree(path)                          # he never moved: nothing worth keeping
            except (OSError, ValueError) as e:
                log.warning("Couldn't finish the recording's notes: %s", e)
            self.result = (f"recorded {self.frames} pictures in {took:.0f}s ({path.name}); ended: {why}" if self.frames else
                           f"nothing recorded, because he didn't move; ended: {why}")
            self.active = False
            log.info("RECORDING ended: %s", self.result)
            if self.on_end:
                self.on_end(self.result)
