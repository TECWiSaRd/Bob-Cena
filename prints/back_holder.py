"""Puts Bob's batteries and webcam over his wheels, where the weight helps them grip, and his Pi at the front. Everything snaps into the chassis' slots.

    python3 prints/back_holder.py

    bob-back-holder.stl     battery box, power bank and webcam in layers. Prints on its side, as it lies, without supports: its layers run along the walls
    bob-wide-clip.stl       holds the holder: two, in the two outer slots at the back
    bob-slot-clip.stl       the Pi case's clip, for the two inner slots, which only the front has. The holder takes this one too, so it fits either end
    bob-back-adapter.stl    only for the first holder that was printed, which takes small clips alone: it goes between that holder and the chassis, on one
                            wide clip, and the holder's two small clips catch in it. Prints upside down, as it lies
    bob-front-deck.stl      not needed as Bob is now: a base for the Pi's case at an end without inner slots. Prints upside down, as it lies

Each clip drops into a groove from above, and its legs catch under the chassis (the owner tried both kinds: they fit). The webcam sits on a 1/4 inch camera
screw, put in from below before the power bank. The end of the chassis with FOUR long slots and the big round hole is Bob's FRONT (the owner, 31 December
2026); the wheels are at the end with two.
"""
from manifold3d import CrossSection, Manifold

from carpet_wheel import circle, save

BOX = (69.9, 66.7, 19.1)                 # battery box: along Bob, across, high (2 3/4 x 2 5/8 x 3/4 in)
BANK = (50.8, 82.6, 25.4)                # power bank: 2 x 3 1/4 x 1 in; it sticks out a little on both sides
INNER, IN_FROM, IN_TO = 27.0, 7.9, 46.1          # the two inner slots, only at the front: spacing, and where they start and end behind the chassis' front edge
OUTER, OUT_FROM, OUT_TO = 59.2, 8.8, 42.0        # the two outer slots at the front (the photo of the chassis: 58.7 there, 59.4 at the back)
BACK_FROM, BACK_TO = 98.9, 132.2                 # and at the back
SLOT_W = 3.8
CHASSIS = 140.0
AXLE_AT = 126.0                          # behind the front edge: the shaft's hole is about 14 mm from the end of the flap
FRONT = 90.5                             # the holder starts just behind the Pi's case
FLOOR, WALL, SHELF, ROOF = 4.0, 2.6, 2.4, 7.5
RIDGE = 1.5                              # low ridges at both sides keep the box from sliding out
SCREW, HEAD, HEAD_DEEP = 6.8, 13.0, 4.0  # 1/4 inch screw, room for its head
TRAVEL = 12.0                            # the webcam can be moved this much forward or back
CLIP_LONG, LEG, PLATE = 10.0, 2.0, 2.0
LOW = 2.0                                # underside of a clip's bar, above the chassis
DECK, DECK_TOP, DECK_LONG, DECK_WIDE = 7.0, 2.0, 89.5, 71.0      # the front deck: height, thickness on top, size
CASE_CLIP = 13.3                         # middle of the Pi case's clip, from the end of the case

IN = BOX[0] + 1.0
BACK = FRONT + IN + 2 * WALL
WIDE = BOX[1] + 2.4 + 2 * 2.5            # across Bob
Z1 = FLOOR + BOX[2] + 2.0                # underside of the shelf
Z2 = Z1 + SHELF
Z3 = Z2 + BANK[2] + 1.2                  # underside of the roof
TOP = Z3 + ROOF
UP0 = AXLE_AT - BANK[0] / 2 - 0.6        # the power bank's front, right over the wheels
UP1 = UP0 + BANK[0] + 1.2
REEL, REEL_Z = UP1 + WALL + 16.5, (Z2 + TOP) / 2
CLIPS = (BACK_FROM + 0.5 + CLIP_LONG / 2, 131.2 - 0.3 - CLIP_LONG / 2)      # inside the slots of either end
DECK_CLIP = OUT_TO - 0.4 - CLIP_LONG / 2  # at the back of the slots, clear of the slider's mount


def rect(x0, x1, z0, z1):
    return CrossSection.square((x1 - x0, z1 - z0)).translate((x0, z0))


def box(x0, x1, y0, y1, z0, z1):
    return Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def holder():
    """x is behind the chassis' front edge, y across, z = 0 the top of the chassis."""
    side = rect(FRONT, BACK, 0, FLOOR) + rect(FRONT, FRONT + WALL, 0, Z2) + rect(BACK - WALL, BACK, 0, Z2) + rect(FRONT, BACK, Z1, Z2)
    side += rect(UP0 - WALL, UP0, Z1, TOP) + rect(UP1, UP1 + WALL, Z1, TOP) + rect(UP0 - WALL, UP1 + WALL, Z3, TOP)
    for x, way, foot in ((UP0 - WALL + 0.1, -1, 4), (UP1 + WALL - 0.1, 1, 3)):                    # a foot outside each upper wall
        side += CrossSection.batch_hull([rect(min(x, x + way * foot), max(x, x + way * foot), Z2 - 0.1, Z2), rect(min(x, x + way * 0.1), max(x, x + way * 0.1), Z2, Z2 + foot)])
    side += rect(UP1 + WALL - 0.1, REEL, REEL_Z - 1.4, REEL_Z + 1.4) + rect(REEL - 2.8, REEL, Z2 + 4, TOP - 1)      # the webcam's cable is wound round this
    for x in CLIPS:
        side -= rect(x - CLIP_LONG / 2 - 0.3, x + CLIP_LONG / 2 + 0.3, LOW, FLOOR + 0.01)
    body = side.extrude(WIDE).rotate((90, 0, 0)).translate((0, WIDE / 2, 0))
    for way in (-1, 1):
        y = way * WIDE / 2
        body += Manifold.batch_hull([box(FRONT, BACK, min(y, y - way * 2.5), max(y, y - way * 2.5), FLOOR - 0.5, FLOOR),
                                     box(FRONT, BACK, min(y, y - way), max(y, y - way), FLOOR, FLOOR + RIDGE)])
        for x in CLIPS:                                                                         # room for the legs to bend inward
            for a, b in ((INNER / 2 - 4.0, INNER / 2 + 4.1), (OUTER / 2 - 3.6, OUTER / 2 + 3.4)):
                a, b = sorted((way * a, way * b))
                body -= box(x - CLIP_LONG / 2 - 0.3, x + CLIP_LONG / 2 + 0.3, a, b, -1, FLOOR)
    mid = (UP0 + UP1) / 2
    for d, z0, z1 in ((SCREW, Z3 - 1, TOP + 1), (HEAD, Z3 - 1, Z3 + HEAD_DEEP)):
        body -= CrossSection.batch_hull([circle(d, 48).translate((mid + s * TRAVEL / 2, 0)) for s in (-1, 1)]).extrude(z1 - z0).translate((0, 0, z0))
    diamond = lambda half, high: CrossSection([[(-half, 0), (0, -high), (half, 0), (0, high)]])   # windows: lighter, air for the power bank, and somewhere to tie the cables
    for z, high, far in (((Z2 + Z3) / 2, 9.0, UP0 + 5), ((FLOOR + Z1) / 2, 6.5, BACK + 5)):       # the motor board is tied to the front ones
        for y in (-22, 0, 22):
            body -= diamond(9, high).extrude(far - 20).rotate((90, 0, 90)).translate((20, y, z))
    return body


def clip(slots, bar, thick, longer=0.0, ticks=0):
    """Across Bob is x, up is y, and y = 0 is the top of the chassis. `longer` moves the catch down; the ticks on the bar's edge tell the lengths apart."""
    out, top, low = slots / 2 + SLOT_W / 2 - 0.2, LOW + thick, -PLATE - longer
    tip = out + 1.2
    end, start = (-PLATE - 3.8, 0.3) if longer else (-PLATE - 3.4, 0.7)         # never deeper than this: in the adapter there are only 4 mm under its top
    leg = CrossSection([[(out - LEG, top - 0.2), (out - LEG, end), (out - start, end), (tip, low - 0.9), (tip, low - 0.55), (out, low + 0.75), (out, top - 0.2)]])
    leg += CrossSection([[(out - LEG - 1.2, LOW + 0.01), (out - LEG + 0.1, LOW - 1.2), (out - LEG + 0.1, LOW + 0.01)]])
    leg += CrossSection([[(out + 1.2, LOW + 0.01), (out - 0.1, LOW + 0.01), (out - 0.1, LOW - 1.2)]])
    body = (rect(-bar, bar, LOW, top) + leg + leg.mirror((1, 0))).extrude(CLIP_LONG)
    for i in range(ticks):
        body -= rect(3.0 * i - 0.6, 3.0 * i + 0.6, LOW - 1, top + 1).extrude(1).translate((0, 0, CLIP_LONG - 0.5))
    return body


LONGER = (("medium", 0.6, 1), ("long", 1.2, 2))


def slot_clip(longer=0.0, ticks=0):
    return clip(INNER, 20.8, 1.5, longer, ticks)


def wide_clip(longer=0.0, ticks=0):
    return clip(OUTER, 34.0, 2.0, longer, ticks)


def deck():
    """Same places as holder(). The case's own clip catches under its top, as it would under the chassis."""
    half, rim = DECK_WIDE / 2, 2.4
    body = box(0, DECK_LONG, -half, half, 0, DECK) - box(rim, DECK_LONG - rim, -half + rim, half - rim, -1, DECK - DECK_TOP)
    body += box(0, DECK_LONG, -1.2, 1.2, 0, DECK)
    x0, x1 = DECK_CLIP - CLIP_LONG / 2 - 0.3, DECK_CLIP + CLIP_LONG / 2 + 0.3
    body += box(x0 - 2, x1 + 2, -half, half, 0, DECK)
    body -= box(x0, x1, -34.3, 34.3, LOW, DECK + 1)
    for way in (-1, 1):
        a, b = sorted((way * (OUTER / 2 - 3.6), way * (OUTER / 2 + 3.4)))
        body -= box(x0, x1, a, b, -1, DECK)
        for end in (CASE_CLIP, 89.0 - CASE_CLIP):                                                # the case fits either way round
            a, b = sorted((way * (INNER / 2 - SLOT_W / 2), way * (INNER / 2 + SLOT_W / 2)))
            body -= box(end - 5.3, end + 5.3, a, b, -1, DECK + 1)
    return body


FIRST_CLIPS = (99.3, 126.7)              # where the first holder has its grooves
ADAPTER, ADAPTER_TO, ADAPTER_CLIP = 6.0, 146.0, 113.0


def adapter():
    """Same places as holder(), which stands on it."""
    half, rim = DECK_WIDE / 2, 2.4
    body = box(FRONT, ADAPTER_TO, -half, half, 0, ADAPTER) - box(FRONT + rim, ADAPTER_TO - rim, -half + rim, half - rim, -1, ADAPTER - DECK_TOP)
    for y in (-23.0, 0.0, 23.0):
        body += box(FRONT, ADAPTER_TO, y - 1.2, y + 1.2, 0, ADAPTER)
    x0, x1 = ADAPTER_CLIP - CLIP_LONG / 2 - 0.3, ADAPTER_CLIP + CLIP_LONG / 2 + 0.3
    body += box(x0 - 2, x1 + 2, -half, half, 0, ADAPTER)
    body -= box(x0, x1, -34.3, 34.3, LOW, ADAPTER + 1)
    for way in (-1, 1):
        a, b = sorted((way * (OUTER / 2 - 3.6), way * (OUTER / 2 + 3.4)))
        body -= box(x0, x1, a, b, -1, ADAPTER)
        a, b = sorted((way * (INNER / 2 - SLOT_W / 2), way * (INNER / 2 + SLOT_W / 2)))
        for x in FIRST_CLIPS:
            body -= box(x - 5.3, x + 5.3, a, b, -1, ADAPTER + 1)
    return body


def in_place(part, x, up=0.0):
    return part.rotate((90, 0, 90)).translate((x - CLIP_LONG / 2, 0, up))


if __name__ == "__main__":
    print(f"{TOP:.0f} mm high, from {FRONT:.0f} to {BACK:.0f} mm behind the front edge; the chassis ends at {CHASSIS:.0f}")
    save("bob-back-holder.stl", holder().rotate((90, 0, 0)).translate((0, 0, WIDE / 2)))
    save("bob-slot-clip.stl", slot_clip())
    save("bob-front-deck.stl", deck().rotate((180, 0, 0)).translate((0, 0, DECK)))
    save("bob-wide-clip.stl", wide_clip())
    for name, longer, ticks in LONGER:                                        # with a printed part in between, the first clips didn't reach (the owner, 31 December 2026)
        save(f"bob-slot-clip-{name}.stl", slot_clip(longer, ticks))
        save(f"bob-wide-clip-{name}.stl", wide_clip(longer, ticks))
    save("bob-back-adapter.stl", adapter().rotate((180, 0, 0)).translate((0, 0, ADAPTER)))
