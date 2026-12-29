"""Carpet wheel for Bob's yellow TT motors: a hard hub and a wide TPU tyre. Change a number, run it again, and it writes new STL files.

    pip install manifold3d trimesh numpy
    python3 prints/carpet_wheel.py
"""
from pathlib import Path

import numpy as np
import trimesh
from manifold3d import CrossSection, Manifold

# --- sizes in mm --------------------------------------------------------------------------------------------------
TYRE_D, TYRE_W = 54.0, 26.0          # outside of the finished wheel (about 2 inches), and how wide the tyre is
RIM_D = 42.0                         # outside of the hub, where the tyre sits
SHAFT_D, SHAFT_FLAT = 5.4, 3.7       # the TT motor's shaft: round, with two flat sides this far apart
FIT = 0.20                           # extra room in the shaft hole (use the fit test to choose)
SHAFT_DEEP = 9.0                     # how far the shaft goes in
TYRE_GRIP = 0.4                      # the tyre's hole is this much smaller than the rim, so it stretches on
KEYS, KEY_W, KEY_H = 8, 4.0, 1.2     # ridges that stop the tyre slipping round
TREAD, TREAD_W, TREAD_DEEP, TREAD_LEAN = 18, 3.2, 1.8, 12.0      # tread grooves: how many, width, depth, lean in degrees
FLANGE = 1.5                         # the outer lip that stops the tyre walking off
CLEAR = 1.5                          # the middle sticks out this far past the rim, so the rim can't rub on the gearbox
OUT = Path(__file__).resolve().parent


def circle(d, n=128):
    return CrossSection.circle(d / 2, n)


def bar(w, r0, r1, angle):
    """A radial bar from radius r0 to r1."""
    return CrossSection.square((r1 - r0, w)).translate((r0, -w / 2)).rotate(angle)


def shaft_hole(fit):
    return circle(SHAFT_D + fit, 64) ^ CrossSection.square((SHAFT_FLAT + fit, 20), True)


def keys(extra=0.0):
    out = CrossSection()
    for i in range(KEYS):
        out += bar(KEY_W + 2 * extra, RIM_D / 2 - 1, RIM_D / 2 + KEY_H + extra, 360 / KEYS * i)
    return out


def hub():
    high = FLANGE + TYRE_W                                          # printed outer face down
    rim = (circle(RIM_D) + keys() - circle(RIM_D - 6)).extrude(high)
    face = circle(RIM_D + 2 * KEY_H + 1.6).extrude(FLANGE) + circle(RIM_D - 1).extrude(3)
    boss = circle(14).extrude(high + CLEAR)
    spokes = Manifold()
    for i in range(5):
        spokes += bar(2.4, 5, RIM_D / 2 - 1, 72 * i).extrude(high - 4)
    body = rim + face + boss + spokes
    top = high + CLEAR
    body -= shaft_hole(FIT).extrude(SHAFT_DEEP + 1).translate((0, 0, top - SHAFT_DEEP))
    lead = Manifold.cylinder(1.0, SHAFT_FLAT / 2 + 0.6, SHAFT_FLAT / 2 + 1.4, 64).translate((0, 0, top - 0.9))      # a small lead-in
    body -= lead
    body -= Manifold.cylinder(top, 1.4, 1.4, 48)                    # the motor's screw (optional) goes through the middle...
    body -= Manifold.cylinder(top - SHAFT_DEEP - 3 + 1, 3.2, 3.2, 48).translate((0, 0, -1))      # ...its head in here
    return body


def tyre():
    grooves = CrossSection()
    for i in range(TREAD):
        grooves += bar(TREAD_W, TYRE_D / 2 - TREAD_DEEP, TYRE_D / 2 + 2, 360 / TREAD * i)
    ring = circle(TYRE_D, 180).extrude(TYRE_W)
    half = TYRE_W / 2
    ring -= grooves.extrude(half + 0.01, 24, TREAD_LEAN)            # leaning one way, then back: a V tread
    ring -= grooves.rotate(TREAD_LEAN).extrude(half + 0.01, 24, -TREAD_LEAN).translate((0, 0, half))
    return ring - (circle(RIM_D - TYRE_GRIP) + keys(0.15)).extrude(TYRE_W + 2).translate((0, 0, -1))


def fit_test():
    """Five shaft holes, tightest first (one notch), for finding the right FIT."""
    fits = [0.05, 0.15, 0.25, 0.35, 0.45]
    body = CrossSection.square((12 * len(fits) + 2, 14)).extrude(8)
    for i, fit in enumerate(fits):
        body -= shaft_hole(fit).extrude(10).translate((7 + 12 * i, 7, -1))
        for n in range(i + 1):
            body -= Manifold.cube((1.0, 1.5, 10)).translate((3.0 + 12 * i + 1.8 * n, -0.1, -1))
    return body, fits


def save(name, solid, pieces=1):
    m = solid.to_mesh()
    mesh = trimesh.Trimesh(m.vert_properties[:, :3], m.tri_verts, process=True)
    assert mesh.is_watertight and mesh.is_winding_consistent and len(mesh.split()) == pieces, f"{name} isn't {pieces} closed solid(s)"
    assert abs(mesh.bounds[0][2]) < 1e-6, f"{name} doesn't sit on the bed"
    mesh.export(OUT / name)
    print(f"{name}: {np.round(mesh.extents, 1)} mm, {mesh.volume / 1000:.1f} cm3")
    return mesh


if __name__ == "__main__":
    h, t = hub(), tyre()
    save("bob-wheel-hub.stl", h)
    save("bob-wheel-tyre-TPU.stl", t)
    f, fits = fit_test()
    save("bob-shaft-fit-test.stl", f)
    print("fit test holes, by number of notches:", {i + 1: x for i, x in enumerate(fits)})
    squeeze = (h ^ t.translate((0, 0, FLANGE))).volume()
    print(f"tyre on hub: {squeeze / 1000:.2f} cm3 of stretch (the tyre is meant to be tight)")
