"""A mount that holds a big round furniture slider under Bob, in place of the printed skid's rough dome. Prints chassis side down, with
supports "on build plate only": they hold up the ring where the sides are cut away.

    python3 prints/slider_mount.py --gap 5 --deep 6 --base 3 --foam 8
    python3 prints/slider_mount.py --gap 5 --deep 6 --base 3 --foam 8 --ring       only the ring, to try in the groove first (as high as the foam)

The slider is a plastic dish with a foam pad in it, and a groove all round between the two. The mount's ring stands in that groove, so Bob's
weight goes straight into the plastic and the foam is left alone.

The chassis is the small plate of Hiwonder's Mecanum Wheel Smart Chassis. It has a flap folded down at each corner to hold a motor, and Bob's
front two are empty: the mount goes between them, so its sides are flat. The back motors reach to about the middle of the plate, so the leg
towards them is narrow. THE NARROW LEG POINTS TO THE BACK. Measure, in mm:

    --gap    how wide the groove is, from the foam to the plastic edge
    --deep   how deep the groove is, from the top of the plastic edge down to the bottom of the groove
    --base   how thick the plastic is under the groove (from the floor up to the bottom of the groove)
    --foam   how high the foam stands above the bottom of the groove
"""
import argparse
import math

from manifold3d import CrossSection, Manifold

from carpet_wheel import save

FOAM_D = 110.0                       # the foam pad: 4.25 inches with a ruler, but a cut test ring (107.5 mm) opened 5/16 inch around it, so 110 mm
SLIDER_D = 127.0                     # the whole slider: 5 inches
HEIGHT = 50.8                        # from the underside of the chassis to the floor: 2 inches
SLOT_FROM, SLOT_TO, SCREW = 24.5, 39.0, 3.5      # the same screws and holes as the no-nuts skid
SCREW_DEEP = 20.0
LOOSE = 0.6                          # the ring is this much thinner than the groove
SQUEEZE = 0.0                        # and its inside this much smaller than the foam (it has to push on by hand)
WALL = 4.0                           # how thick the bell between the ring and the screws is, square to its slope
BETWEEN = 66.0                       # as wide as it may be between the front flaps (about 71 mm apart, measured in the maker's photo)
BACK_LEG, BACK_FROM = 28.0, 30.0     # the leg between the back motors (about 34 mm apart): this wide, from this far behind the screws
CUT_DEEP = 39.0                      # the flaps and motors hang down about 34 mm: below this there is only the ring
TOP = (52.0, 30.0)                   # what touches the chassis


def circle(d, n=180):
    return CrossSection.circle(d / 2, n)


def slab(shape, z, thick=0.01):
    return shape.extrude(thick).translate((0, 0, z))


def ring_sizes(gap):
    inside = FOAM_D - SQUEEZE
    return inside, FOAM_D + 2 * (gap - LOOSE)


def in_the_way():
    """The room the flaps and the back motors need. Bob's back is +y."""
    far, deep = 100.0, CUT_DEEP + 1
    room = Manifold()
    for side in (-1, 1):
        room += Manifold.cube((far, 2 * far, deep), True).translate((side * (BETWEEN + far) / 2, 0, CUT_DEEP - deep / 2))
        room += Manifold.cube((far, far, deep), True).translate((side * (BACK_LEG + far) / 2, BACK_FROM + far / 2, CUT_DEEP - deep / 2))
    return room


def mount(gap, deep, base, foam):
    """z = 0 is the chassis side (on the printer's bed); the ring's edge is at the top."""
    high = HEIGHT - base
    inside, outside = ring_sizes(gap)
    straight = max(deep, foam) + 1.5                  # the ring goes straight up this far, past the plastic edge and the foam
    if gap - LOOSE < 1.6:
        raise SystemExit("the groove is too narrow for a ring that is strong enough")
    if outside > SLIDER_D:
        raise SystemExit("that groove is wider than the slider")
    lean = high - straight                            # what is left for the bell
    if lean < SCREW_DEEP + 8:
        raise SystemExit("there isn't enough height left for the screws")
    if high - CUT_DEEP < deep:
        raise SystemExit("the ring would be lower than the groove beside the flaps")
    top = circle(TOP[1]).scale((TOP[0] / TOP[1], 1.0))
    ring = circle(outside)
    body = Manifold.batch_hull([slab(top, 0, 3.0), slab(ring, lean), slab(ring, high - 0.01)])
    roof = SCREW_DEEP + 4                             # solid under the chassis this far, for the screws
    slope = (outside - TOP[1]) / 2 / (lean - 3.0)     # how much the bell widens for every mm up, where it is steepest
    small = circle(TOP[1] + 2 * slope * (roof - 3.0) - 2 * WALL * math.hypot(1, slope))
    body -= Manifold.batch_hull([slab(small, roof), slab(circle(inside), lean + WALL / 2), slab(circle(inside), high + 1)])
    slot = SCREW * 0.8
    for width, z, thick in ((slot, -1, SCREW_DEEP + 1), (SCREW + 0.4, -0.4, 1.0)):       # the second helps the screw start straight
        for side in (-1, 1):
            hole = CrossSection.batch_hull([circle(width, 48).translate((side * x / 2, 0)) for x in (SLOT_FROM, SLOT_TO)])
            body -= hole.extrude(thick).translate((0, 0, z))
    return body - in_the_way()


def ring_only(gap, foam):
    """As high as the foam: standing in the groove, the two should be level."""
    inside, outside = ring_sizes(gap)
    return (circle(outside) - circle(inside)).extrude(foam)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("gap", "deep", "base", "foam"):
        ap.add_argument(f"--{name}", type=float, required=True)
    ap.add_argument("--ring", action="store_true")
    a = ap.parse_args()
    if a.ring:
        save("bob-slider-ring-test.stl", ring_only(a.gap, a.foam))
    else:
        save("bob-slider-mount.stl", mount(a.gap, a.deep, a.base, a.foam))
