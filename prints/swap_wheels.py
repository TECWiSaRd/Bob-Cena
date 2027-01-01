"""Wheels for Bob that swap by hand: one set for carpet, one for hard floors.

    python3 prints/swap_wheels.py            writes every part (each is printed twice, one per side)

A small mount goes on each yellow TT motor's shaft and stays there, held by a little hot glue. It has a six-sided part that turns the wheel and a
coarse thread at its end. A wheel slides over it, and a big nut, tightened with the fingers, holds it on.

    bob-wheel-mount.stl          PETG or PLA; the wide end goes to the motor
    bob-wheel-nut.stl            PETG or PLA
    bob-wheel-carpet.stl         PETG or PLA; short bars that dig into the pile
    bob-wheel-hard.stl           PETG or PLA, with bob-wheel-hard-tyre-TPU.stl stretched over it
    bob-wheel-hard-bands.stl     the same without TPU: put wide rubber bands round it

Everything prints as it lies, without supports. The mount lies on a flat side: standing on its end it
broke loose three times, and lying down it is stronger too, since its layers run along it. The chassis was made for wheels of 60 mm (Hiwonder's drawing), so these are too.
"""
import math

from manifold3d import CrossSection, Manifold

from carpet_wheel import bar, circle, save

WHEEL_D, WHEEL_W = 60.0, 24.0            # how high the wheel stands, and how wide it is
SHAFT_D, SHAFT_FLAT = 5.5, 3.7           # the motor's shaft: round, with two flat sides (from a maker's drawing of the TT motor)
FIT = 0.20                               # room round the shaft; the glue fills it
SHAFT_DEEP = 9.6                         # the shaft is 9.1 mm long
NECK_D, COLLAR_D, CONE, COLLAR = 13.0, 22.0, 4.5, 1.5     # the end at the motor: it keeps the wheel clear of the motor's screws
HEX, HEX_LONG = 15.0, 12.0               # across the flats
HEX_FIT = 0.30                           # room between the six-sided part and the wheel
HUB = HEX_LONG + 0.6                     # the wheel's middle is a little longer, so the nut presses on the wheel and not on the mount
THREAD_R, THREAD_E, PITCH = 6.2, 0.7, 3.0      # a round coarse thread: a circle this much off centre, turning as it goes up
THREAD_LONG, THREAD_FIT = 11.5, 0.35
FLAT = 5.3                               # the mount is cut flat this far from its middle, to lie on the printer's bed
NUT_D, NUT_HIGH = 26.0, 12.0
RIM_IN = 46.0                            # the hollow the nut and your fingers go into
CARPET_ROOT, CARPET_TIP, LUGS, LUG_W, LUG_LEAN = 54.0, 62.0, 16, 3.6, 12.0     # the bars sink into the pile a little, so they stand out 1 mm more
TYRE_IN, TYRE_GRIP, LIP = 52.0, 0.5, 1.5
KEYS, KEY_W, KEY_H = 8, 4.0, 1.0
BAND_D = 57.5                            # with a band or two of 1 to 1.5 mm it is about 60


def six(flats):
    return CrossSection.circle(flats / math.sqrt(3), 6)


def thread(long, room=0.0):
    turns = long / PITCH
    return CrossSection.circle(THREAD_R + room, 96).translate((THREAD_E, 0)).extrude(long, int(turns * 72), 360 * turns)


def mount():
    """Standing up, as it goes on the motor: z = 0 is the end at the motor. lying() turns it for printing."""
    collar = CONE + COLLAR
    body = Manifold.cylinder(CONE, NECK_D / 2, COLLAR_D / 2, 128) + circle(COLLAR_D).extrude(COLLAR).translate((0, 0, CONE))
    body += six(HEX).extrude(HEX_LONG).translate((0, 0, collar))
    end = collar + HEX_LONG
    top = THREAD_R + THREAD_E
    body += thread(THREAD_LONG).translate((0, 0, end)) ^ (circle(2 * top + 1).extrude(THREAD_LONG - 1.5)
                                                         + Manifold.cylinder(1.5, top + 0.1, top - 1.4, 96).translate((0, 0, THREAD_LONG - 1.5))).translate((0, 0, end))
    hole = circle(SHAFT_D + FIT, 64) ^ CrossSection.square((SHAFT_FLAT + FIT, 20), True)
    hole += CrossSection.square((1.6, SHAFT_D + 1.6), True)                 # a groove along each round side: this is where the glue goes
    body -= hole.extrude(SHAFT_DEEP + 1).translate((0, 0, -1))
    body -= Manifold.cylinder(0.6, SHAFT_D / 2 + 0.7, SHAFT_D / 2 + 0.1, 64).translate((0, 0, -0.01))      # helps the shaft in, and holds a bead of glue
    body -= circle(2.2, 32).extrude(60)                                     # lets the air out when it is pushed on
    return body - Manifold.cube((60, 60, 100)).translate((-30, -60 - FLAT, -10))


def lying(body):
    return body.rotate((90, 0, 0)).translate((0, 0, FLAT))


def nut():
    grip = circle(NUT_D)
    for i in range(8):
        grip -= circle(6.0, 48).translate(((NUT_D / 2 + 1.6) * math.cos(math.pi / 4 * i), (NUT_D / 2 + 1.6) * math.sin(math.pi / 4 * i)))
    body = grip.extrude(NUT_HIGH) - thread(NUT_HIGH + 2, THREAD_FIT).translate((0, 0, -1))
    wide, core = THREAD_R + THREAD_E + THREAD_FIT + 0.5, THREAD_R - THREAD_E + THREAD_FIT
    for z, a, b in ((-0.01, wide, core), (NUT_HIGH - (wide - core) + 0.01, core, wide)):
        body -= Manifold.cylinder(wide - core, a, b, 96).translate((0, 0, z))
    return body


def middle(outside):
    """What every wheel has: the rim, five spokes and the hub. z = 0 is the side at the motor."""
    body = (circle(outside) - circle(RIM_IN)).extrude(WHEEL_W) + circle(28).extrude(HUB) + circle(outside - 1).extrude(3.0)
    for i in range(5):
        body += bar(3.0, 10, RIM_IN / 2 + 1, 72 * i).extrude(HUB - 2)
    return body


def bore(body):
    hole = six(HEX + HEX_FIT)
    lead = Manifold.batch_hull([six(HEX + HEX_FIT + 1.6).extrude(0.01).translate((0, 0, -0.01)), hole.extrude(0.01).translate((0, 0, 0.8))])
    return body - hole.extrude(WHEEL_W + 2).translate((0, 0, -1)) - lead


def carpet():
    bars = CrossSection()
    for i in range(LUGS):
        bars += bar(LUG_W, CARPET_ROOT / 2 - 1, CARPET_TIP / 2, 360 / LUGS * i)
    bars, half = bars ^ circle(CARPET_TIP), WHEEL_W / 2                     # leaning one way, then back: they push the pile out to both sides evenly
    tread = bars.extrude(half + 0.01, 24, LUG_LEAN) + bars.rotate(LUG_LEAN).extrude(half, 24, -LUG_LEAN).translate((0, 0, half))
    return bore(middle(CARPET_ROOT) + tread)


def ridges(extra=0.0):
    out = CrossSection()
    for i in range(KEYS):
        out += bar(KEY_W + 2 * extra, TYRE_IN / 2 - 1, TYRE_IN / 2 + KEY_H + extra, 360 / KEYS * i)
    return out


def hard():
    return bore(middle(TYRE_IN) + ridges().extrude(WHEEL_W) + circle(TYRE_IN + 4).extrude(LIP))


def tyre():
    high, edge = WHEEL_W - LIP, 1.2                                         # the rounded edges let him turn without the tyre catching
    body = Manifold.cylinder(edge, WHEEL_D / 2 - edge, WHEEL_D / 2, 180) + circle(WHEEL_D, 180).extrude(high - 2 * edge).translate((0, 0, edge)) \
        + Manifold.cylinder(edge, WHEEL_D / 2, WHEEL_D / 2 - edge, 180).translate((0, 0, high - edge))
    return body - (circle(TYRE_IN - TYRE_GRIP) + ridges(0.15)).extrude(high + 2).translate((0, 0, -1))


def hard_bands():
    out = BAND_D + 1.6
    lip = Manifold.cylinder(1.0, BAND_D / 2, out / 2, 180) + circle(out).extrude(1.0).translate((0, 0, 1.0))        # keeps the bands on
    return bore(middle(BAND_D) + circle(out).extrude(1.2) + lip.translate((0, 0, WHEEL_W - 2)) - circle(RIM_IN).extrude(WHEEL_W).translate((0, 0, HUB)))


if __name__ == "__main__":
    for name, part in (("mount", lying(mount())), ("nut", nut()), ("carpet", carpet()), ("hard", hard()), ("hard-tyre-TPU", tyre()), ("hard-bands", hard_bands())):
        save(f"bob-wheel-{name}.stl", part)
