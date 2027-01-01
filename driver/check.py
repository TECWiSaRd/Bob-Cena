"""Is this drive a good route? Goes back through the pictures of a recorded drive and says where Bob's memory (retrace.py) would have trouble, so a weak
stretch can be driven again before he is allowed to go along it (manual 37).

    python -m driver check FOLDER

It can only find what is wrong with the recording. It knows nothing about what has changed in the room since, or about low things in his way."""
from __future__ import annotations

from collections import deque
from pathlib import Path

from . import retrace, route as routes

DARK = 25.0                # a picture darker than this on the average (0 to 255)
FEW = 0.2                  # less detail than this is not much to go by (retrace.LITTLE: too little)
JUMPED = 0.4               # two pictures in a row less alike than this: the view changed all at once
SPUN = 20.0                # degrees turned on the spot before it matters
TWIN, APART = 0.5, 8       # another place, this many route pictures away, that looks this much like the start
QUICK_S = 0.6                # seconds: pictures this far apart must still be alike enough for him to keep his place (retrace.Retracer.SURE)
GLIMPSE = 0.6              # seconds: he goes on when there is nothing to see for less than this (retrace.DOUBT_S)
JOIN_S = 1.0               # faults of the same kind closer together than this are one

# kind: (is it bad enough to drive it again?, what is wrong, what to do)
FAULTS = {
    "dark": (True, "it is too dark to see where he is", "switch a light on, and record it again"),
    "bare": (True, "there is only a bare wall or floor to see", "keep something in his view there (furniture, a picture, a doorway), or go another way"),
    "plain": (False, "there isn't much to see", "a light, or something with a pattern on it, would help"),
    "jump": (True, "the view changed all at once", "drive more slowly and gently there; or something got in front of the camera"),
    "quick": (False, "what he sees changes quickly, so he has to be close to the same spot to know this place",
              "if he gets lost there, drive more slowly and keep further away from walls and furniture"),
    "spin": (True, "he turned on the spot, and by himself he only makes gentle turns", "take this corner in a wide, gentle bend"),
    "back": (False, "he backed up a little, and by himself he only goes forward", "go straight through without backing up if he stops there"),
    "far back": (True, "he backed up a long way, and by himself he only goes forward", "go straight through without backing up"),
    "stop": (True, "going the very same way, he would have stopped", "drive this part again, slowly"),
    "twin": (False, "the start looks a lot like this place, so he may think he is here", "put him down exactly on the start, and watch where he says he is"),
    "lost pictures": (False, "some pictures can't be read", "record it again if he stops there"),
}


def _tidy(faults: list[tuple[str, float, float]], start_is_plain: bool) -> list[tuple[str, float, float]]:
    """One line for one cause."""
    near = lambda s, kinds: [o for o in faults if o[0] in kinds and o is not s and o[1] - 2 * JOIN_S <= s[2] and s[1] <= o[2] + 2 * JOIN_S]
    faults = [s for s in faults if s[0] not in ("dark", "bare", "quick") or s[2] - s[1] >= GLIMPSE]
    out: list[tuple[str, float, float]] = []
    for s in faults:
        kind, a, b = s
        if kind == "back" and near(s, ("jump",)):                             # so far back that the pictures don't join up any more
            kind = "far back"
        if (kind == "jump" and near(s, ("back", "spin", "dark", "bare")) or kind == "quick" and near(s, ("jump", "back", "spin", "dark", "bare", "plain")) or kind == "plain" and near(s, ("dark", "bare"))
                or kind == "twin" and (start_is_plain or near(s, ("back", "dark", "bare")))):
            continue
        last = next((o for o in reversed(out) if o[0] == kind), None)
        if last and a - last[2] <= 2 * JOIN_S:                                # (what was left out in between may have kept these two apart)
            out[out.index(last)] = (kind, last[1], max(b, last[2]))
        else:
            out.append((kind, a, b))
    return out


def _stretches(marks: list[tuple[float, str]], end: float) -> list[tuple[str, float, float]]:
    """(kind, seconds) for every picture with a fault -> (kind, from, to), in the order he came to them."""
    out: list[list] = []
    for kind in FAULTS:
        for at in sorted(a for a, k in marks if k == kind):
            if out and out[-1][0] == kind and at - out[-1][2] <= JOIN_S:
                out[-1][2] = at
            else:
                out.append([kind, at, at])
    return sorted(((k, a, min(b, end)) for k, a, b in out), key=lambda s: s[1])


def check(folder: Path, fov: float, least: float, tag_cm: float = 0.0) -> dict:
    """What is wrong with this drive as a route. `tag_cm`: the size of its route tags (marks.py), 0 = none. ValueError if it can't be one at all."""
    if retrace.np is None:
        raise ValueError("this needs OpenCV, which isn't installed (./install.sh)")
    np, eye, everything = retrace.np, retrace.Eye(fov, tag_cm), routes.usable(folder)
    rows = routes.forward(everything)
    if len(routes.pick(rows)) < 3:
        raise ValueError("that drive is too short for a route: a few seconds of driving forward are needed")
    marks: list[tuple[float, str]] = []
    when: list[float] = []                                                    # for each row: after how many seconds of driving
    turned_by: list[float] = []

    def look(view, at, turned, alike):
        when.append(at)
        turned_by.append(turned if alike > retrace.JUMP else 0.0)
        if view is None:
            marks.append((at, "lost pictures"))
        elif view.detail < retrace.LITTLE:
            marks.append((at, "dark" if view.light < DARK else "bare"))
        elif view.detail < FEW:
            marks.append((at, "plain"))
        elif alike < JUMPED:
            marks.append((at, "jump"))
    route = retrace.Route.read(eye, folder, rows, least, look)
    if len(route) < 3:
        raise ValueError("there are too few pictures in that drive for a route")

    # turning on the spot, and backing up
    spinning = [(i, abs(turned_by[i])) for i, r in enumerate(rows) if r["left"] * r["right"] < 0]
    for _, a, b in _stretches([(when[i], "spin") for i, _ in spinning], when[-1]):
        inside = [(when[i], t) for i, t in spinning if a <= when[i] <= b]
        if sum(t for _, t in inside) >= SPUN:
            marks += [(at, "spin") for at, _ in inside]
    place = {r["file"]: when[i] for i, r in enumerate(rows)}
    at = 0.0
    for r in everything:
        at = place.get(r["file"], at)
        if r["left"] + r["right"] <= -0.05 and at < when[-1]:                 # (backing away at the very end is no part of the way)
            marks.append((at, "back"))

    # does the start look like somewhere else? (On a round trip he knows that he is at the beginning.)
    n = len(route)
    if n - 4 > APART:
        _, alike = eye.compare(route.views[0], route.views[APART:n - 4])
        best = int(np.argmax(alike))
        if alike[best] >= TWIN:
            marks.append((float(route.seconds[APART + best]), "twin"))

    # and let him go along it once in his head, with the pictures and the steering of that same drive
    guide, stops = retrace.Retracer(eye, route, retrace.Wheels(least, 1.0)), []
    clock, before = 0.0, None
    for i, r in enumerate(rows):
        clock += min(max(r["t"] - before["t"], 0.0), 0.5) if before else 0.0
        before, guide.wheels = r, retrace.Wheels(least, r["cap"])
        guide.see((folder / r["file"]).read_bytes(), clock, r["left"], r["right"])
        if guide.trouble in ("lost", "blocked") and clock > 1.5:              # (at first he is still finding his place)
            stops.append(when[i])

    # would he still know these places from a few centimetres further on? (Compared with itself, any drive looks perfect.)
    earlier, eye = deque(), retrace.Eye(fov)
    for i, r in enumerate(rows):
        view = eye.see((folder / r["file"]).read_bytes(), sizes=True)
        if view is None:
            continue
        while len(earlier) > 1 and when[i] - earlier[1][0] >= QUICK_S - 0.01:
            earlier.popleft()
        if earlier and QUICK_S - 0.01 <= when[i] - earlier[0][0] < 2 * QUICK_S and eye.find(view, [earlier[0][1]])[1][0] < retrace.Retracer.SURE:
            marks.append((when[i], "quick"))
        view.sizes = []
        earlier.append((when[i], view))
    faults = _tidy(_stretches(marks, when[-1]), route.views[0].detail < FEW)
    faults += [s for s in _stretches([(t, "stop") for t in stops], when[-1])   # (only where nothing above explains it)
               if s[2] - s[1] >= 0.4 and not any(FAULTS[k][0] and a - 2 <= s[2] and s[1] <= b + 2 for k, a, b in faults)]
    spot = lambda t: int(np.argmin(np.abs(route.seconds - t)))
    found = [{"kind": k, "bad": FAULTS[k][0], "at": round(a, 1), "for": round(b - a, 1), "from": spot(a), "to": spot(b)} for k, a, b in sorted(faults, key=lambda s: s[1])]
    seen = [set(v.marks) for v in route.views]
    return {"marks": sorted(set().union(*seen)), "marked": sum(map(bool, seen)), "verdict": "again" if any(f["bad"] for f in found) else "watch" if found else "good",
            "seconds": round(when[-1]), "of": n - 1, "faults": found}


def words(result: dict) -> str:
    """The same for a person to read."""
    head = {"good": "looks good: nothing in the recording would get him lost", "watch": "usable, but watch him in these places",
            "again": "better record it again: he would probably stop or go wrong in these places"}[result["verdict"]]
    lines = [f"{result['seconds']} seconds of driving, places 0 to {result['of']}: {head}"]
    for f in result["faults"]:
        _, wrong, todo = FAULTS[f["kind"]]
        where = f"place {f['from']}" if f["from"] == f["to"] else f"places {f['from']} to {f['to']}"
        lines.append(f"  {where} ({f['at']:.0f} s in): {wrong}. {todo[0].upper()}{todo[1:]}")
    if result.get("marks"):
        lines.append(f"  route tags: {', '.join(map(str, result['marks']))}, in view at {result['marked']} of {result['of'] + 1} places")
    return "\n".join(lines)
