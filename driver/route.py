"""Turning a recorded drive (recordings/, manual 35) into a route: pictures of the way, about a second of driving apart.

Used by Bob (selfdrive.py) and by the driving computer, so it needs nothing but Python itself."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

PICTURE = re.compile(r"\d{6}\.jpg")
EVERY_S = 1.0          # the spacing the models' authors use for their routes
LONGEST = 600          # pictures: ten minutes of driving
FOV, LEAST = 87.0, 0.45    # what the camera sees and the power that just turns the wheels, for a recording without notes about them


def turn_of(left: float, right: float) -> float:
    """How hard these wheel speeds turn him: 1 = spinning left on the spot, 0 = straight, -1 = spinning right."""
    total = abs(left) + abs(right)
    return 0.0 if total < 1e-6 else (right - left) / total


def read_frames(folder: Path) -> list[dict]:
    """The rows of a recording that can be used: known picture names and ordinary numbers. A half-written last line is left out."""
    rows = []
    for line in (Path(folder) / "frames.jsonl").read_text().splitlines():
        try:
            row = json.loads(line)
            row["t"], row["left"], row["right"], row["cap"] = float(row["t"]), float(row["left"]), float(row["right"]), float(row.get("cap") or 1.0)
            if PICTURE.fullmatch(row["file"]) and all(map(math.isfinite, (row["t"], row["left"], row["right"], row["cap"]))):
                rows.append(row)
        except (ValueError, KeyError, TypeError):
            continue
    return rows


def usable(folder: Path) -> list[dict]:
    """The rows whose picture is really there (a link to something else doesn't count)."""
    folder = Path(folder)
    return [r for r in read_frames(folder) if (folder / r["file"]).is_file() and not (folder / r["file"]).is_symlink()]


def forward(rows: list[dict]) -> list[dict]:
    """Only where he was driving on or turning: standing still and backing up are no part of the way."""
    return [r for r in rows if max(abs(r["left"]), abs(r["right"])) > 0.01 and r["left"] + r["right"] > -0.05]


def pick(rows: list[dict], every: float = EVERY_S) -> list[dict]:
    """The rows that make the route: about `every` seconds of driving apart, with the first and the last."""
    rows = forward(rows)
    if not rows:
        return []
    out, since, before = [rows[0]], 0.0, rows[0]["t"]
    for row in rows[1:]:
        since += min(max(row["t"] - before, 0.0), 0.5)         # (a pause in the drive is not driving)
        before = row["t"]
        if since >= every - 1e-6:
            out.append(row)
            since = 0.0
    if out[-1] is not rows[-1]:
        out.append(rows[-1])
    return out


def notes(folder: Path) -> dict:
    """What the recorder wrote about the camera and the motors."""
    try:
        found = json.loads((folder / "info.json").read_text())
        return {k: float(found[k]) for k in ("fov_deg", "least_power") if k in found}
    except (OSError, ValueError, TypeError):
        return {}
