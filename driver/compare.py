"""How would each model have driven? Plays a recorded drive to both and compares them with the person who drove (manual 37).

Use two recordings of the same way: one as the route, the other as the drive. With one recording for both, the models are shown the very pictures
they are looking for, which is far easier than real life."""
from __future__ import annotations

import statistics
from pathlib import Path

from . import route as routes
from .models import NAMES, Navigator, prepare

TURNING = 0.12             # a person steering harder than this was turning on purpose
NEAR = 0.2                 # and this close to theirs is a good match when going straight


def compare(drive: Path, route: Path, model, limit: int = 2000) -> dict:
    rows = routes.forward(routes.read_frames(drive))[:limit]
    way = [prepare((route / r["file"]).read_bytes()) for r in routes.pick(routes.read_frames(route))]
    if len(rows) < 12 or len(way) < 3:
        raise ValueError("these recordings are too short: a few seconds of driving forward are needed in each")
    nav = Navigator(way)
    turns, straights, times, arrived, before = [], [], [], False, None
    for row in rows:
        if before is not None and row["t"] - before > 1.0:
            nav.forget()
        before = row["t"]
        s = nav.see(prepare((drive / row["file"]).read_bytes()), model)
        if s is None:
            continue
        times.append(s["ms"])
        arrived = arrived or s["arrived"]
        if s["arrived"]:
            continue
        person, machine = routes.turn_of(row["left"], row["right"]), routes.turn_of(s["left"], s["right"])
        if abs(person) >= TURNING:
            turns.append(machine * person > 0 and abs(machine) >= 0.05)
        else:
            straights.append(abs(machine) <= NEAR)
    share = lambda xs: None if not xs else round(100 * sum(xs) / len(xs))
    return {"model": model.name, "pictures": len(times), "turns": len(turns), "turned the same way": share(turns), "straights": len(straights),
            "kept straight": share(straights), "got to": nav.at, "route": len(way) - 1, "arrived": arrived,
            "ms": round(statistics.median(times)) if times else None}


def table(results: list[dict], same: bool) -> str:
    show = lambda v, unit="%": "-" if v is None else f"{v}{unit}"
    rows = [f"{'':6} {'same way in turns':>18} {'straight when you were':>23} {'got to picture':>15} {'found the end':>14} {'time':>7}"]
    for r in results:
        rows.append(f"{NAMES[r['model']]:6} {show(r['turned the same way']):>18} {show(r['kept straight']):>23} "
                    f"{str(r['got to']) + ' of ' + str(r['route']):>15} {'yes' if r['arrived'] else 'no':>14} {show(r['ms'], ' ms'):>7}")
    if results and min(r["turns"] for r in results) < 20:
        rows.append(f"Only {results[0]['turns']} pictures with a turn: record a drive with more bends before believing the first column.")
    if same:
        rows.append("The drive and the route are the same recording, which is much easier than real life. Record the same way twice for a fair test.")
    return "\n".join(rows)
