"""A made-up room for the self-driving tests: what a camera on a small robot would see in it, and wheels on a floor that pulls to one side.

The walls and the floor have random patterns and there is furniture beside the way, so every place looks different. Distances are in centimetres;
`heading` is in degrees, more = further left."""
from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
import numpy as np

FOV, WIDTH, HEIGHT = 87.0, 192, 108
HIGH = 15.0                                  # the camera is this far above the floor
LEAST = 0.45                                 # the power that just turns the wheels
FAST = 14.0                                  # cm a second with both wheels at full power
WALLS = ((-90.0, 120.0), (-60.0, 420.0))     # the room, from left to right and from back to front


def _pattern(rng, h: int, w: int) -> np.ndarray:
    """Blobs of all sizes, like furniture and pictures on a wall."""
    out = np.zeros((h, w), np.float32)
    for size in (4, 9, 20, 45):
        small = rng.uniform(-1, 1, (h // size + 2, w // size + 2)).astype(np.float32)
        out += cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC) * size ** 0.4
    return np.clip(128 + 30 * out, 0, 255)


class Room:
    def __init__(self, seed: int = 1, plain: tuple[float, float] | None = None, wide: int = WIDTH, tags=()):
        """`wide`: how many pixels wide his pictures are (tags need 640). `tags`: [(number, x, z, cm)], printed tags that stand facing him, the middle
        as high as the camera. `plain`: between these two distances from the start there is nothing to see, only bare walls and an even floor."""
        rng = np.random.default_rng(seed)
        self.sides = [_pattern(rng, 250, 520) for _ in range(4)]
        self.floor = _pattern(rng, 520, 260) * 0.35 + 90                      # (floors are duller than walls)
        self.furniture = [(side * rng.uniform(32, 55), z, rng.uniform(14, 40), rng.uniform(20, 90), rng.uniform(20, 235))      # on both sides of the way
                          for z in range(30, 330, 42) for side in (-1, 1)]
        if plain:
            a, b = (int(z - WALLS[1][0]) for z in plain)
            for side in self.sides[:2]:
                side[:, a:b] = 150
            if plain[1] >= WALLS[1][1]:
                self.sides[2][:] = 150
            self.floor[a:b] = 100
            self.furniture = [f for f in self.furniture if not plain[0] - 10 < f[1] < plain[1] + 10]
        self.thing = None                                                     # something that wasn't there: (x, z, width, height, shade)
        self.tags = []
        for number, x, z, cm in tags:
            black = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11), number, 80)
            self.tags.append((x, z, cm * 1.4, cv2.copyMakeBorder(black, 16, 16, 16, 16, cv2.BORDER_CONSTANT, value=235)))      # (with its white margin)
        high, f = wide * HEIGHT // WIDTH, (wide / 2) / math.tan(math.radians(FOV / 2))
        self._right, self._down = np.meshgrid((np.arange(wide) - (wide - 1) / 2) / f, (np.arange(high) - (high - 1) / 2) / f)

    def look(self, x: float, z: float, heading: float, light: float = 1.0) -> np.ndarray:
        a = math.radians(heading)
        dx, dz = self._right * math.cos(a) - math.sin(a), self._right * math.sin(a) + math.cos(a)     # each point of the picture is a ray
        far, shade = np.full(dx.shape, 1e9), np.zeros(dx.shape, np.float32)
        (left, right), (back, front) = WALLS
        with np.errstate(divide="ignore", invalid="ignore"):
            for pattern, t, along in ((self.sides[0], (left - x) / dx, 1), (self.sides[1], (right - x) / dx, 1),
                                      (self.sides[2], (front - z) / dz, 0), (self.sides[3], (back - z) / dz, 0)):
                place = (z + t * dz - back) if along else (x + t * dx - left)
                high = HIGH - t * self._down
                hit = (t > 0) & (t < far) & (high > 0)
                far[hit] = t[hit]
                shade[hit] = pattern[np.clip(high[hit], 0, 249).astype(int), np.clip(place[hit], 0, 519).astype(int)]
            t = HIGH / self._down
            hit = (self._down > 0) & (t < far)
            far[hit] = t[hit]
            shade[hit] = self.floor[np.clip((z + t * dz - back)[hit], 0, 519).astype(int), np.clip((x + t * dx - left)[hit], 0, 259).astype(int)]
            for tx, tz, wide, tall, grey in self.furniture + ([self.thing] if self.thing else []):
                t = (tz - z) / dz
                high = HIGH - t * self._down
                hit = (t > 0) & (t < far) & (np.abs(x + t * dx - tx) < wide / 2) & (high > 0) & (high < tall)
                far[hit], shade[hit] = t[hit], grey
            for tx, tz, side, picture in self.tags:
                t = (tz - z) / dz
                across, down = (x + t * dx - tx) / side + 0.5, t * self._down / side + 0.5
                hit = (t > 0) & (t < far) & (across >= 0) & (across < 1) & (down >= 0) & (down < 1)
                far[hit] = t[hit]
                shade[hit] = picture[(down[hit] * 112).astype(int), (across[hit] * 112).astype(int)]
        return np.clip(shade * light, 0, 255).astype(np.uint8)

    def picture(self, x: float, z: float, heading: float, light: float = 1.0) -> bytes:
        return cv2.imencode(".jpg", self.look(x, z, heading, light), [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()


def power(speed: float, cap: float) -> float:
    return 0.0 if abs(speed) < 1e-3 else math.copysign(LEAST + (1 - LEAST) * min(1.0, abs(speed)) * cap, speed)


class Robot:
    """Bob in the room. `grip`: degrees a second for a full difference between the wheels; `pull`: how he turns when both do the same."""

    def __init__(self, room: Room, x=0.0, z=0.0, heading=0.0, grip=45.0, pull=0.0, cap=0.8, light=1.0, noise=0.0, shutter=0.0):
        self.room, self.x, self.z, self.heading, self.grip, self.pull, self.cap, self.light = room, x, z, heading, grip, pull, cap, light
        self.noise, self.shutter, self._rng = noise, shutter, np.random.default_rng(0)      # grain (shades of grey); how long a picture takes (seconds)
        self.wheels, self.until, self.t = (0.0, 0.0), 0.0, 0.0
        self._turning = self._going = 0.0

    def drive(self, left: float, right: float, seconds: float) -> None:
        self.wheels, self.until = (left, right), self.t + seconds

    def stop(self) -> None:
        self.until = self.t

    @property
    def moving(self) -> bool:
        return self.t < self.until

    def pass_time(self, seconds: float) -> None:
        left, right = (power(v, self.cap) for v in (self.wheels if self.moving else (0.0, 0.0)))
        on = min(1.0, seconds / 0.2)                                          # he needs a moment to do as he is told
        self._turning += (self.grip * (right - left) + (self.pull if self.moving else 0.0) - self._turning) * on
        self._going += ((left + right) / 2 * FAST - self._going) * on
        self.heading += self._turning * seconds
        self.x -= math.sin(math.radians(self.heading)) * self._going * seconds
        self.z += math.cos(math.radians(self.heading)) * self._going * seconds
        self.t += seconds

    def picture(self) -> bytes:
        if not self.noise and not self.shutter:
            return self.room.picture(self.x, self.z, self.heading, self.light)
        look = self.room.look(self.x, self.z, self.heading, self.light).astype(np.float32)
        smear = int(abs(self._turning) * self.shutter * WIDTH / FOV)          # turning while the picture is taken blurs it sideways
        if smear > 1:
            look = cv2.blur(look, (smear, 1))
        look = np.clip(look + self._rng.normal(0, self.noise or 1e-6, look.shape), 0, 255).astype(np.uint8)
        return cv2.imencode(".jpg", look, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()


def drive_by_hand(room: Room, folder: Path, name: str, seconds: float = 14.0, fps: int = 5, wanted=lambda t: 14 * math.sin(t / 2.2), wheels=lambda t: None, **robot):
    """A person drives him along a bend and it is recorded, as recorder.py does. Returns the way he went: [(x, z)]. `wheels` can take over: it gives
    (left, right) for this moment, or None."""
    path = Path(folder) / name
    path.mkdir(parents=True)
    bob, rows, went = Robot(room, **robot), [], []
    for i in range(int(seconds * fps)):
        turn = max(-1.0, min(1.0, (wanted(bob.t) - bob.heading) / 12))
        left, right = 0.6 - 0.4 * max(0.0, turn), 0.6 + 0.4 * min(0.0, turn)
        left, right = wheels(bob.t) or (left, right)
        file = f"{i + 1:06d}.jpg"
        (path / file).write_bytes(bob.picture())
        rows.append({"t": round(bob.t, 3), "left": round(left, 3), "right": round(right, 3), "strafe": 0, "cap": bob.cap, "by": "hand", "dist": None, "file": file})
        went.append((bob.x, bob.z))
        bob.drive(left, right, 0.4)
        for _ in range(4):
            bob.pass_time(1 / fps / 4)
    (path / "frames.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return went


def off_the_way(went, x: float, z: float) -> float:
    """How far (cm) this is from the nearest place on the way."""
    return min(math.hypot(x - a, z - b) for a, b in went)
