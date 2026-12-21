"""A smooth skid to replace Bob's ball caster on carpet. Prints plate down, dome up, no supports.

    python3 prints/carpet_skid.py            writes the usual heights
    python3 prints/carpet_skid.py 23.5       writes one of exactly that height (mm)
    python3 prints/carpet_skid.py 50.8 --holes 38 --screw 3
                                             no nuts: 3 mm screws, 38 mm apart, come down through the chassis and bite into the plastic
    python3 prints/carpet_skid.py 50.8 --from 24.5 --to 39 --screw 3.5
                                             the same, for holes anywhere between 24.5 and 39 mm apart
"""
import sys

from manifold3d import CrossSection, Manifold

from carpet_wheel import save

PLATE = (54.0, 22.0, 3.0)            # length (along the two screws), width, thickness
SLOT_FROM, SLOT_TO = 26.0, 44.0      # screw spacings that fit, centre to centre
SCREW = 3.4                          # slot width: M3
FOOT = (17.0, 40.0)                  # the dome: narrow between the screw heads, wide across the robot, so it doesn't sink in
DOME = 8.0                           # how rounded the bottom is
HEIGHTS = (12, 16, 20, 24, 28, 32)


def ellipse(x, y):
    return CrossSection.circle(1.0, 96).scale((x / 2, y / 2))


def skid(height):
    if height < PLATE[2] + DOME:
        raise SystemExit(f"it has to be at least {PLATE[2] + DOME:g} mm high")
    length, width, thick = PLATE
    if height > 35:
        thick = 5.0                      # a tall one is a longer lever on the plate when he bumps something
    plate = CrossSection.square((length - width, width), True) + CrossSection.circle(width / 2, 64).translate((length / 2 - width / 2, 0)) \
        + CrossSection.circle(width / 2, 64).translate((width / 2 - length / 2, 0))
    slots = CrossSection()
    for side in (-1, 1):
        a, b = side * SLOT_FROM / 2, side * SLOT_TO / 2
        slots += CrossSection.square((abs(b - a), SCREW), True).translate(((a + b) / 2, 0))
        slots += CrossSection.circle(SCREW / 2, 32).translate((a, 0)) + CrossSection.circle(SCREW / 2, 32).translate((b, 0))
    body = plate.extrude(thick) + ellipse(*FOOT).extrude(height - DOME)
    ball = Manifold.sphere(1.0, 128).scale((FOOT[0] / 2, FOOT[1] / 2, DOME))
    top = ball ^ Manifold.cube((100, 100, 50)).translate((-50, -50, 0))
    return body + top.translate((0, 0, height - DOME)) - slots.extrude(thick + 20).translate((0, 0, -1))


def skid_no_nuts(height, apart, screw=3.0, deep=20.0):
    """The same dome, with a solid post under each chassis hole for the screw to cut its own thread in."""
    deep = min(deep, height - 6)
    post = screw + 7.0
    base = CrossSection.batch_hull([CrossSection.circle(post / 2, 64).translate((side * apart / 2, 0)) for side in (-1, 1)])
    body = (base.extrude(5) + ellipse(*FOOT).extrude(height - DOME))
    ball = Manifold.sphere(1.0, 128).scale((FOOT[0] / 2, FOOT[1] / 2, DOME))
    body += (ball ^ Manifold.cube((100, 100, 50)).translate((-50, -50, 0))).translate((0, 0, height - DOME))
    for side in (-1, 1):
        x = side * apart / 2
        body += Manifold.cylinder(deep + 3, post / 2, post / 2, 64).translate((x, 0, 0))
        body += CrossSection.square((apart / 2, 5), True).translate((x / 2, 0)).extrude(deep + 3)      # a rib to the dome
        body -= Manifold.cylinder(deep + 1, screw * 0.43, screw * 0.43, 48).translate((x, 0, -1))
        body -= Manifold.cylinder(1.0, screw / 2 + 0.3, screw * 0.43, 48).translate((x, 0, -0.01))     # helps the screw start straight
    return body


def skid_any_spacing(height, near, far, screw=3.5, deep=20.0):
    """No nuts and no exact measurement: each screw bites into the two long walls of a narrow slot, wherever its chassis hole happens to be."""
    slot, wall = screw * 0.8, 4.5
    def slots(width):
        out = CrossSection()
        for side in (-1, 1):
            out += CrossSection.batch_hull([CrossSection.circle(width / 2, 48).translate((side * x / 2, 0)) for x in (near, far)])
        return out
    block = CrossSection.batch_hull([CrossSection.circle(slot / 2 + wall, 64).translate((side * far / 2, 0)) for side in (-1, 1)])
    ball = Manifold.sphere(1.0, 128).scale((FOOT[0] / 2, FOOT[1] / 2, DOME)) ^ Manifold.cube((100, 100, 50)).translate((-50, -50, 0))
    body = block.extrude(deep + 4) + ellipse(*FOOT).extrude(height - DOME) + ball.translate((0, 0, height - DOME))
    return body - slots(slot).extrude(deep + 1).translate((0, 0, -1)) - slots(screw + 0.4).extrude(1.0).translate((0, 0, -0.4))


if __name__ == "__main__":
    if "--from" in sys.argv:
        import argparse
        ap = argparse.ArgumentParser()
        ap.add_argument("height", type=float)
        ap.add_argument("--from", dest="near", type=float, required=True)
        ap.add_argument("--to", dest="far", type=float, required=True)
        ap.add_argument("--screw", type=float, default=3.5)
        a = ap.parse_args()
        save(f"bob-skid-{a.height:g}mm-no-nuts.stl", skid_any_spacing(a.height, a.near, a.far, a.screw))
        raise SystemExit
    if "--holes" in sys.argv:
        import argparse
        ap = argparse.ArgumentParser()
        ap.add_argument("height", type=float)
        ap.add_argument("--holes", type=float, required=True)
        ap.add_argument("--screw", type=float, default=3.0)
        a = ap.parse_args()
        save(f"bob-skid-{a.height:g}mm-screw-in-{a.holes:g}apart.stl", skid_no_nuts(a.height, a.holes, a.screw))
        raise SystemExit
    for h in [float(x) for x in sys.argv[1:]] or HEIGHTS:
        save(f"bob-skid-{h:g}mm.stl", skid(h))
