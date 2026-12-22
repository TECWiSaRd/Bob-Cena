"""The two driving models, GNM and ViNT, and following a route with them.

They were made at UC Berkeley (github.com/robodhruv/visualnav-transformer, MIT licence); the ONNX files come from the authors of arXiv 2603.25937
(MIT, see get_models.py). Both are given the last six pictures and one picture of the route, and answer how many steps away that is and which way
to go. So either can take over from the other at any moment. The steps below follow the makers' own navigate.py."""
from __future__ import annotations

import io
import math
import time
from collections import deque
from pathlib import Path

import numpy as np

NAMES = {"gnm": "GNM", "vint": "ViNT"}
WIDTH, HEIGHT = 85, 64
PAST = 6                   # pictures the models look at: now and the five before
RATE = 4.0                 # pictures a second they were made for
RADIUS = 4                 # look this many route pictures back and ahead of where he was
WINDOW = 2 * RADIUS + 2    # always compare this many, so the graphics chip only has to prepare for one size
CLOSE = 3.0                # steps: nearer than this counts as there, so head for the next one
WAYPOINT = 2               # which of the five points ahead to steer for (the makers' choice: the middle one)
FULL_TURN = math.radians(35)   # a point this far to the side means turning as hard as an arc allows. To be tuned on real drives
_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
_STD = np.array([0.229, 0.224, 0.225], np.float32)


def prepare(jpeg: bytes) -> np.ndarray:
    """A picture the way the models want it: (3, 64, 85)."""
    from PIL import Image
    with Image.open(io.BytesIO(jpeg)) as im:
        small = im.convert("RGB").resize((WIDTH, HEIGHT))
    return ((np.asarray(small, np.float32) / 255.0 - _MEAN) / _STD).transpose(2, 0, 1)


def wheels(waypoint) -> tuple[float, float]:
    """(left, right), 0 to 1, for a point ahead (x forward, y to the left; 1 is one ordinary step). Always an arc, never backward and never on the
    spot: gentle turns are what works on carpet."""
    x, y = float(waypoint[0]), float(waypoint[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        return 0.0, 0.0
    if math.hypot(x, y) < 0.05:
        return 0.0, 0.0
    turn = max(-1.0, min(1.0, math.atan2(y, max(x, 0.0)) / FULL_TURN))
    speed = max(0.0, min(1.0, math.hypot(max(x, 0.0), y) / (WAYPOINT + 1)))
    return speed * (1 - max(0.0, turn)), speed * (1 - max(0.0, -turn))


class Model:
    """One model, ready to run. `run(past, goals)` -> (steps away, points ahead) for each goal."""

    def __init__(self, name: str, folder: Path, device: str = "auto"):
        self.name, self.engine = name, ""
        path = Path(folder) / f"{name}.onnx"
        if not path.is_file():
            raise FileNotFoundError(f"{path} is missing: run  python -m driver get-models")
        problems = []
        for engine in ("GPU", "CPU", "onnx") if device == "auto" else (device,):
            try:
                self._run = self._onnx(path) if engine == "onnx" else self._openvino(path, engine)
                self.run(np.zeros((PAST * 3, HEIGHT, WIDTH), np.float32), np.zeros((WINDOW, 3, HEIGHT, WIDTH), np.float32))    # the first go is slow
                self.engine = {"GPU": "graphics", "CPU": "processor"}.get(engine, "processor, plain")
                return
            except Exception as e:                     # not installed, or this chip can't: try the next
                problems.append(f"{engine}: {str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__}")
        raise RuntimeError(f"{NAMES[name]} won't run here ({'; '.join(problems)})")

    def _openvino(self, path: Path, device: str):
        import openvino as ov
        core = ov.Core()
        model = core.read_model(path)
        model.reshape({"obs_img": [WINDOW, PAST * 3, HEIGHT, WIDTH], "goal_img": [WINDOW, 3, HEIGHT, WIDTH]})
        compiled = core.compile_model(model, device, {"PERFORMANCE_HINT": "LATENCY", "CACHE_DIR": str(path.parent / "cache")})

        def run(feed):
            out = compiled(feed)
            return out["distances"], out["waypoints"]
        return run

    def _onnx(self, path: Path):
        import onnxruntime as ort
        session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        return lambda feed: session.run(["distances", "waypoints"], feed)

    def run(self, past: np.ndarray, goals: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        n = len(goals)
        if not 1 <= n <= WINDOW:
            raise ValueError(f"between 1 and {WINDOW} route pictures at a time")
        filled = np.concatenate([goals, np.repeat(goals[-1:], WINDOW - n, 0)]) if n < WINDOW else goals
        distances, points = self._run({"obs_img": np.repeat(past[None], WINDOW, 0), "goal_img": filled})
        return np.asarray(distances).reshape(-1)[:n], np.asarray(points)[:n]


class Navigator:
    """Follows a route: finds the route picture that looks nearest, and steers for it or the one after."""

    def __init__(self, route: list[np.ndarray]):
        if not route:
            raise ValueError("an empty route")
        self.route = np.stack(route)
        self.past: deque = deque(maxlen=PAST)
        self.at = 0

    def see(self, picture: np.ndarray, model: Model) -> dict | None:
        """What to do now, or None until there are enough pictures. The model may be a different one each time."""
        self.past.append(picture)
        if len(self.past) < PAST:
            return None
        last = len(self.route) - 1
        start, end = max(self.at - RADIUS, 0), min(self.at + RADIUS + 1, last)
        t = time.perf_counter()
        distances, points = model.run(np.concatenate(list(self.past)), self.route[start:end + 1])
        ms = (time.perf_counter() - t) * 1000
        if not (np.isfinite(distances).all() and np.isfinite(points).all()):
            return None
        near = int(np.argmin(distances))
        if distances[near] > CLOSE:
            aim, self.at = near, start + near
        else:
            aim, self.at = min(near + 1, len(points) - 1), min(start + near + 1, last)
        arrived = self.at == last and start + near == last and float(distances[near]) <= CLOSE
        left, right = (0.0, 0.0) if arrived else wheels(points[aim][WAYPOINT])
        return {"model": model.name, "left": round(left, 3), "right": round(right, 3), "at": self.at, "arrived": arrived,
                "distance": round(float(distances[near]), 2), "ms": round(ms, 1)}

    def forget(self) -> None:
        """After a gap in the pictures: the ones before it say nothing about how he is moving now."""
        self.past.clear()
