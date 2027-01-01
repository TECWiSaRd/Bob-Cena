"""A 1/4 inch camera screw (1/4"-20) in PLA, to hold the webcam on back_holder.py. Finger tight only: it is plastic.

    python3 prints/camera_screw.py

It prints lying on a flat side, as it lies, so that its layers run along it. Two thicknesses: try the thicker first.
"""
import math

from manifold3d import CrossSection, Manifold

from back_holder import HEAD_DEEP, ROOF
from carpet_wheel import circle, save

INCH, PITCH = 25.4, 25.4 / 20
IN_CAMERA = 5.5                          # how far it goes into the webcam
LONG = ROOF - HEAD_DEEP + IN_CAMERA
HEAD_D, HEAD_HIGH = 12.4, 3.5            # it must stay below the holder's roof: the power bank is right under it
FLAT = 2.0                               # cut flat this far from the middle, to lie on the bed


def thread(d, long, depth=0.6134 * PITCH):
    points = []
    for i in range(144):
        p = i / 144                       # once round is one pitch: a flat top, a slope, a flat bottom, a slope
        up = 1 if p < 1 / 8 else 1 - (p - 1 / 8) / (5 / 16) if p < 7 / 16 else 0 if p < 11 / 16 else (p - 11 / 16) / (5 / 16)
        r = d / 2 - depth * (1 - up)
        points.append((r * math.cos(2 * math.pi * p), r * math.sin(2 * math.pi * p)))
    return CrossSection([points]).extrude(long, int(long / PITCH * 48), 360 * long / PITCH)


def screw(smaller):
    d = INCH / 4 - smaller
    shaft = thread(d, LONG + 0.5) ^ (circle(d + 1).extrude(LONG - 0.7) + Manifold.cylinder(1.21, d / 2 + 0.1, d / 2 - 1.1, 64).translate((0, 0, LONG - 0.71)))
    body = shaft.translate((0, 0, HEAD_HIGH - 0.01)) + circle(HEAD_D).extrude(HEAD_HIGH)
    body -= Manifold.cube((2.0, 30, 1.8 * 2), True)                                              # a slot for a coin or a big screwdriver
    return body - Manifold.cube((40, 40, 60)).translate((-20, -40 - FLAT, -10))


def lying(body):
    return body.rotate((90, 0, 0)).translate((0, 0, FLAT))


if __name__ == "__main__":
    for name, smaller in (("snug", 0.15), ("loose", 0.35)):
        save(f"bob-camera-screw-{name}.stl", lying(screw(smaller)))
