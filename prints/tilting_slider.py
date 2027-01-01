"""Holds a big round furniture slider under Bob on a hinge, so that it always lies flat on the floor. Two parts and a pin.

    python3 prints/tilting_slider.py

The first mount (slider_mount.py) was stiff: a few millimetres too tall and the slider stood on its edge. This one tips forward and back by itself, so
the height only has to be about right, and it goes with every set of wheels.

    bob-slider-post.stl     screws under the chassis, with the same two screws; prints as it lies, no supports
    bob-slider-foot.stl     its ring stands in the slider's groove; needs supports "on build plate only"
    bob-slider-pin.stl      the hinge: push it through, with a dab of hot glue on its head

THE NARROW END OF THE FOOT POINTS TO THE BACK, between the motors.
"""
import argparse

from manifold3d import CrossSection, Manifold

from carpet_wheel import save
from slider_mount import BACK_LEG, SCREW, SCREW_DEEP, SLOT_FROM, SLOT_TO, circle, ring_sizes

AXLE = 21.0                              # from the underside of the chassis down to the axle: worked out from the maker's photo and sizes, about 1.5 either way
WHEEL_D = 60.0                           # swap_wheels.py
GAP, DEEP, BASE, FOAM = 3.5, 6.35, 3.2, 11.1         # the slider: see slider_mount.py
WIDE = 60.0                              # the bridge over the foam: it goes between the two empty flaps at the front (71 mm apart)
THICK = 4.0
BACK_FROM = 20.0                         # from here to the back the foot is narrow, to stay clear of the motors when he sits a little low
CLEAR = 0.8                              # between the foam and the bridge
TONGUE, FORK, ROOM = 8.0, 6.0, 0.6       # the hinge: the foot's tongue, each side of the post's fork, and the space beside the tongue
PIN, PIN_FIT = 5.0, 0.35
ROUND = 5.5                              # the hinge's ends are this round
BLOCK = (52.0, 24.0)                     # the part of the post with the screws

BRIDGE = BASE + FOAM + CLEAR             # heights above the floor
PIVOT = BRIDGE + THICK + 6.0


def height(wheel=WHEEL_D):
    return AXLE + wheel / 2


def across(d, x0, x1, z, n=64):
    """A round bar lying along x."""
    return Manifold.cylinder(x1 - x0, d / 2, d / 2, n).rotate((0, 90, 0)).translate((x0, 0, z))


def foot():
    """z = 0 is the bottom of the slider's groove. Bob's back is +y."""
    inside, outside = ring_sizes(GAP)
    up = BRIDGE - BASE
    ring = (circle(outside) - circle(inside)).extrude(DEEP + 1.0)
    shape = CrossSection.square((WIDE, 200), True) - CrossSection.square((WIDE, 200)).translate((BACK_LEG / 2, BACK_FROM)) \
        - CrossSection.square((WIDE, 200)).translate((-BACK_LEG / 2 - WIDE, BACK_FROM))
    bridge = (circle(outside) ^ shape).extrude(THICK).translate((0, 0, up))
    legs = ((circle(outside) - circle(inside)) ^ shape).extrude(up + 0.01)                      # from the ring up to the bridge
    at = PIVOT - BASE
    tongue = Manifold.batch_hull([across(2 * ROUND, -TONGUE / 2, TONGUE / 2, at), Manifold.cube((TONGUE, 18, 0.5), True).translate((0, 0, up + THICK - 0.25))])
    return ring + bridge + legs + tongue - across(PIN + PIN_FIT, -20, 20, at)


def post(high):
    """z = 0 is the chassis side, on the printer's bed."""
    at, half = high - PIVOT, TONGUE / 2 + ROOM
    deep = SCREW_DEEP + 0.5
    if at + 2 < SCREW_DEEP:
        raise SystemExit("there isn't enough height left for the screws")
    block = CrossSection.batch_hull([circle(BLOCK[1], 96).translate((side * (BLOCK[0] - BLOCK[1]) / 2, 0)) for side in (-1, 1)]).extrude(deep)
    wide = 2 * (half + FORK)
    fork = Manifold.batch_hull([Manifold.cube((wide, 18, 1), True).translate((0, 0, deep - 3)), across(2 * ROUND, -wide / 2, wide / 2, at)])
    body = block + fork - Manifold.cube((2 * half, 60, 60), True).translate((0, 0, at - ROUND - 1.0 + 30))
    body -= across(PIN + PIN_FIT, -half - 0.1, 30, at) + across(PIN - 0.1, -30, 0, at)           # loose on the side it goes in, tight on the other
    slot = SCREW * 0.8
    for width, z, thick in ((slot, -1, SCREW_DEEP + 0.5), (SCREW + 0.4, -0.4, 1.0)):              # the second helps the screw start straight
        for side in (-1, 1):
            body -= CrossSection.batch_hull([circle(width, 48).translate((side * x / 2, 0)) for x in (SLOT_FROM, SLOT_TO)]).extrude(thick).translate((0, 0, z))
    return body


def pin():
    """Lies on a flat side to print."""
    long = 2 * (TONGUE / 2 + ROOM + FORK)
    body = across(PIN, 0, long, 0) + across(9.0, -2.0, 0.01, 0) - across(PIN + 3, long - 0.8, long + 1, 0) + \
        Manifold.cylinder(0.8, PIN / 2, PIN / 2 - 0.7, 64).rotate((0, 90, 0)).translate((long - 0.81, 0, 0))
    flat = PIN / 2 - 0.5
    return (body ^ Manifold.cube((100, 100, 50)).translate((-50, -50, -flat))).translate((0, 0, flat))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--wheel", type=float, default=WHEEL_D, help="how high the wheels stand, in mm")
    a = ap.parse_args()
    print(f"underside of the chassis to the floor: {height(a.wheel):.1f} mm; hinge {PIVOT:.1f} mm up")
    save("bob-slider-post.stl", post(height(a.wheel)))
    save("bob-slider-foot.stl", foot())
    save("bob-slider-pin.stl", pin())
