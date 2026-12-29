"""Eight little sticks for measuring a narrow gap when there is no millimetre ruler. Prints flat, no supports.

    python3 prints/gap_gauge.py

The number on a stick is the width of its plain end in mm; the end with the round dimple is half a millimetre wider. The widest end that slides
in without force is the width of the gap. The lines across each end are 2 mm apart, starting from the tip, for reading how deep it went.
"""
from manifold3d import CrossSection, Manifold, OpType

from carpet_wheel import save

END, HANDLE, WIDE, THICK = 25.0, 20.0, 14.0, 6.0      # length of each end, the middle part, and how thick (along the gap)
CUT = 0.8                                             # how deep the numbers and lines are cut
SEGMENTS = {"2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg"}


def box(x, y, w, h):
    return CrossSection.square((w, h)).translate((x, y))


def digit(n, w=6.0, h=10.0, t=1.4):
    bars = {"a": (0, h - t, w, t), "b": (w - t, h / 2, t, h / 2), "c": (w - t, 0, t, h / 2), "d": (0, 0, w, t),
            "e": (0, 0, t, h / 2), "f": (0, h / 2, t, h / 2), "g": (0, h / 2 - t / 2, w, t)}
    shape = CrossSection()
    for s in SEGMENTS[str(n)]:
        shape += box(*bars[s])
    return shape.translate((-w / 2, -h / 2))


def stick(n):
    """Lies along y, with the plain end (n mm) at the bottom and the end with the dimple (n + 0.5 mm) at the top."""
    long = 2 * END + HANDLE
    flat = box(-n / 2, 0, n, END + 1) + box(-WIDE / 2, END, WIDE, HANDLE) + box(-(n + 0.5) / 2, long - END - 1, n + 0.5, END + 1)
    marks = digit(n).translate((0, END + 8.5)) + CrossSection.circle(1.6, 32).translate((0, END + HANDLE - 3.2))
    for i in range(2, 21, 2):
        marks += box(-WIDE, i - 0.3, 2 * WIDE, 0.6) + box(-WIDE, long - i - 0.3, 2 * WIDE, 0.6)
    return flat.extrude(THICK) - marks.extrude(CUT + 1).translate((0, 0, THICK - CUT))


if __name__ == "__main__":
    sticks = [stick(n).translate(((n - 2) * (WIDE + 3), 0, 0)) for n in range(2, 10)]
    save("bob-gap-gauge.stl", Manifold.batch_boolean(sticks, OpType.Add), pieces=len(sticks))
