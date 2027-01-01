"""Printed tags beside a route (AprilTags, manual 37): where Bob is, in centimetres, compared with where he was at a picture of the recorded drive.

Pictures alone say well which way he faces, but hardly how far beside the line he is (retrace.py). A tag of a known size says how far away it is and in
which direction. Seen from the route and seen now, that gives the distance between the two places. Nobody has to measure where a tag hangs: the recorded
drive has seen it. It must only stay where it is.

Nothing here can move him."""
from __future__ import annotations

import math
from dataclasses import dataclass

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = np = None

FIRST = 100                # route tags have this number or a higher one: lower ones are room tags (manual 19), which may be of another size
LEAST_PX = 18.0            # a tag that looks smaller than this is too far away to measure
EDGE_PX = 3.0              # one that touches the edge of the picture may be cut off
LOOK = 0.75                # looks from the top of the picture down to here: the tags hang about as high as the camera, and looking takes time
WINDOW = 23                # pixels: light and dark are told apart once, with this, not three times (57 ms for a picture on the Pi 4; now 12, and as good)


@dataclass(frozen=True)
class Mark:
    """A tag as the camera sees it: cm to the right of him and cm ahead (the height doesn't matter), and how wide it looks."""
    right: float
    ahead: float
    px: float


class Finder:
    """Finds tags in camera pictures. `cm`: the side of the black square; `fov`: how many degrees wide the camera sees."""

    def __init__(self, fov: float, cm: float):
        self.fov, self.cm = fov, cm
        words, new = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11), hasattr(cv2.aruco, "ArucoDetector")
        how = cv2.aruco.DetectorParameters() if new else cv2.aruco.DetectorParameters_create()
        how.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        how.adaptiveThreshWinSizeMin = how.adaptiveThreshWinSizeMax = WINDOW
        how.minMarkerPerimeterRate = 0.1
        self._detect = cv2.aruco.ArucoDetector(words, how).detectMarkers if new else lambda g: cv2.aruco.detectMarkers(g, words, parameters=how)
        h = cm / 2
        self._square = np.array([[-h, h, 0], [h, h, 0], [h, -h, 0], [-h, -h, 0]], np.float32)

    def see(self, jpeg: bytes) -> dict[int, Mark]:
        gray = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE) if jpeg else None
        return {} if gray is None else self.look(gray)

    def look(self, gray) -> dict[int, Mark]:
        h, w = gray.shape
        low = int(h * LOOK)
        corners, ids, _ = self._detect(gray[:low])
        if ids is None:
            return {}
        f = (w / 2) / math.tan(math.radians(self.fov / 2))
        lens, out, twice = np.array([[f, 0, (w - 1) / 2], [0, f, (h - 1) / 2], [0, 0, 1]], np.float32), {}, set()
        for quad, ident in zip(corners, ids.flatten()):
            pts, ident = quad.reshape(4, 2).astype(np.float32), int(ident)
            if ident < FIRST:
                continue
            if ident in out or ident in twice:                                # two of the same number: no telling which is which
                twice.add(ident)
                out.pop(ident, None)
                continue
            px = float(np.linalg.norm(pts - np.roll(pts, 1, 0), axis=1).max())
            if px < LEAST_PX or pts.min() < EDGE_PX or (pts[:, 0] > w - 1 - EDGE_PX).any() or (pts[:, 1] > low - 1 - EDGE_PX).any():
                continue
            ok, _, at = cv2.solvePnP(self._square, pts, lens, None, flags=cv2.SOLVEPNP_IPPE_SQUARE)
            if ok and at[2, 0] > 0:
                out[ident] = Mark(float(at[0, 0]), float(at[2, 0]), px)
        return out


def apart(there: dict[int, Mark], now: dict[int, Mark], off: float, but=()) -> tuple[float, float] | None:
    """(cm to the left of where the picture `there` was taken, cm further on), from the tags in both pictures. `off`: how many degrees he is turned to the
    left of it. `but`: tags to leave out. None if they share no tag."""
    a, total, left, on = math.radians(off), 0.0, 0.0, 0.0
    for ident in (there.keys() & now.keys()) - set(but):
        t, n = there[ident], now[ident]
        right, ahead = n.right * math.cos(a) - n.ahead * math.sin(a), n.right * math.sin(a) + n.ahead * math.cos(a)
        trust = 1 / max(t.ahead, n.ahead) ** 2                                # a near tag says it much better
        left, on, total = left + trust * (right - t.right), on + trust * (t.ahead - ahead), total + trust
    return (left / total, on / total) if total else None
