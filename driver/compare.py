"""How would each of them have driven? Plays a recorded drive to Bob's memory and to both models, and compares them with the person who drove
(manual 37).

Use two recordings of the same way: one as the route, the other as the drive. With one recording for both, they are shown the very pictures they are
looking for, which is far easier than real life."""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

from . import route as routes
from .models import NAMES, Navigator, prepare

TURNING = 0.12             # a person steering harder than this was turning on purpose
NEAR = 0.2                 # and this close to theirs is a good match when going straight
PACE = 0.6                 # how fast Bob goes by himself ([selfdrive] pace)
FOV, LEAST = 87.0, 0.45    # what the camera sees and the power that just turns the wheels, for a recording without notes about them


class ByModel:
    """GNM or ViNT along the route."""

    def __init__(self, route: Path, way: list[dict], model):
        self.name, self.model = model.name, model
        self.nav = Navigator([prepare((route / r["file"]).read_bytes()) for r in routes.pick(way)])
        self.last, self._before = len(self.nav.route) - 1, None

    @property
    def at(self) -> int:
        return self.nav.at

    def see(self, jpeg: bytes, row: dict) -> dict | None:
        if self._before is not None and row["t"] - self._before > 1.0:
            self.nav.forget()
        self._before = row["t"]
        return self.nav.see(prepare(jpeg), self.model)


class ByMemory:
    """Bob's own memory (retrace.py)."""
    name = "memory"

    def __init__(self, route: Path, way: list[dict], fov: float, least: float):
        from . import retrace
        if retrace.np is None:
            raise ValueError("Memory needs OpenCV: python -m pip install -r driver/requirements.txt")
        eye = retrace.Eye(fov)
        self.guide = retrace.Retracer(eye, retrace.Route.read(eye, route, way, least), retrace.Wheels(least, 1.0))
        self.last, self._wheels, self._least = len(self.guide.route) - 1, retrace.Wheels, least

    @property
    def at(self) -> int:
        return round(float(self.guide.at))

    def see(self, jpeg: bytes, row: dict) -> dict | None:
        g, t = self.guide, time.perf_counter()
        g.wheels = self._wheels(self._least, row["cap"])
        if not g.see(jpeg, row["t"], row["left"], row["right"]):
            return None
        left, right = g.steer(PACE)
        return {"left": left, "right": right, "arrived": g.arrived, "why": g.trouble, "ms": 1000 * (time.perf_counter() - t)}


def notes(folder: Path) -> dict:
    """What the recorder wrote about the camera and the motors."""
    try:
        found = json.loads((folder / "info.json").read_text())
        return {k: float(found[k]) for k in ("fov_deg", "least_power") if k in found}
    except (OSError, ValueError, TypeError):
        return {}


def compare(drive: Path, route: Path, model, limit: int = 2000, fov: float | None = None, least: float | None = None) -> dict:
    """`model` is a models.Model, or "memory"."""
    rows, way = routes.forward(routes.read_frames(drive))[:limit], routes.forward(routes.read_frames(route))
    if len(rows) < 12 or len(routes.pick(way)) < 3:
        raise ValueError("these recordings are too short: a few seconds of driving forward are needed in each")
    known = notes(route)
    guide = ByModel(route, way, model) if model != "memory" else ByMemory(
        route, way, fov or known.get("fov_deg", FOV), known.get("least_power", LEAST) if least is None else least)
    turns, straights, times, arrived, stood = [], [], [], False, 0
    for row in rows:
        s = guide.see((drive / row["file"]).read_bytes(), row)
        if s is None:
            continue
        times.append(s["ms"])
        if s["arrived"]:
            arrived = True
            continue
        if s.get("why"):
            stood += 1
            continue
        person, machine = routes.turn_of(row["left"], row["right"]), routes.turn_of(s["left"], s["right"])
        if abs(person) >= TURNING:
            turns.append(machine * person > 0 and abs(machine) >= 0.05)
        else:
            straights.append(abs(machine) <= NEAR)
    share = lambda xs: None if not xs else round(100 * sum(xs) / len(xs))
    return {"model": guide.name, "pictures": len(times), "turns": len(turns), "turned the same way": share(turns), "straights": len(straights),
            "kept straight": share(straights), "stood still": round(100 * stood / len(times)) if guide.name == "memory" and times else None,
            "got to": guide.at, "route": guide.last, "arrived": arrived, "ms": round(statistics.median(times)) if times else None}


def table(results: list[dict], same: bool) -> str:
    show = lambda v, unit="%": "-" if v is None else f"{v}{unit}"
    rows = [f"{'':6} {'same way in turns':>18} {'straight when you were':>23} {'would have stopped':>19} {'got to picture':>15} {'found the end':>14} {'time':>7}"]
    for r in results:
        rows.append(f"{ {'memory': 'Memory', **NAMES}[r['model']]:6} {show(r['turned the same way']):>18} {show(r['kept straight']):>23} "
                    f"{show(r['stood still']):>19} {str(r['got to']) + ' of ' + str(r['route']):>15} {'yes' if r['arrived'] else 'no':>14} "
                    f"{show(r['ms'], ' ms'):>7}")
    if results and min(r["turns"] for r in results) < 20:
        rows.append(f"Only {min(r['turns'] for r in results)} pictures with a turn: record a drive with more bends before believing the first column.")
    if same:
        rows.append("The drive and the route are the same recording, which is much easier than real life. Record the same way twice for a fair test.")
    return "\n".join(rows)
