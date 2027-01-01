"""Retracing a drive: going along a way Bob was driven once, by comparing what he sees with the pictures of that drive (manual 37).

Laid out by angle, a picture slides sideways when he turns. Sliding it over a picture of the route therefore says how alike the two places look AND how
many degrees he is turned away. Near things slide more than far ones when he is beside the line, which says how far. And a piece of the view straight
ahead that fits nowhere is something that wasn't there before.

It needs no model and no other computer: a picture takes Bob's own Pi 4 about 30 ms. Nothing here can move him, it only says how to steer; selfdrive.py
decides whether anybody listens."""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from . import marks as tags

try:
    import cv2
    import numpy as np
except ImportError:                          # (a computer without OpenCV can still use the rest)
    cv2 = np = None

STEP = 0.5                                   # degrees for each column of a laid-out picture
ROWS, BOTTOM = 60, 0.75                      # its rows, from the top of the picture down to here: the floor at his feet looks the same everywhere
PLACE, FAR, NEAR = slice(0, 50), slice(0, 40), slice(40, 60)      # the rows that say where he is, the ones above the horizon, the ones below
SOFT = 1.5                                   # how much a picture is softened first, in columns: fine detail is never in the same place twice
SIZES = (1.0, 0.88, 0.94, 1.065, 1.135)      # a few cm further on or back, near things look larger or smaller: a picture is tried at each of these sizes
MANY = 60                                    # of a longer route, only this many likely pictures are tried at every size
EVEN = 9                                     # rows and columns over which light and shade are evened out
WIDEST = 40.0                                # degrees: turned further than this from the route, he doesn't recognise it
JUMP = 0.3                                   # less alike than this, two pictures say nothing about the turn between them
LITTLE = 0.15                                # a picture with less detail than this (bare walls, or the dark) looks the same wherever he is
MOST_VIEWS = 600                             # a route is remembered with this many pictures at the most (75 MB)


@dataclass
class View:
    """A picture, ready to be compared."""
    flat: "np.ndarray"                       # laid out by angle, light and shade evened out
    waves: "np.ndarray"                      # the same as waves along each row (sliding is quick that way)
    sums: dict                               # for each band of rows: the strength of its columns, added up from the left
    detail: float = 1.0                      # how much there is to see in it: 0.2 to 0.5 in an ordinary room, about 0.1 before a bare wall
    light: float = 128.0                     # how bright it is: 0 to 255
    marks: dict = field(default_factory=dict)      # the printed tags in it (marks.py): number -> where
    sizes: "list[View]" = field(default_factory=list)      # the same picture at the other SIZES (only of what he sees now, not of a route)


class Eye:
    """Makes Views of camera pictures. `fov` is how many degrees wide the camera sees."""

    def __init__(self, fov: float, tag_cm: float = 0.0):
        """`tag_cm`: the size of the printed tags beside the route; 0 = doesn't look for any."""
        self.finder = tags.Finder(fov, tag_cm) if tag_cm > 0 else None
        self.fov, self.columns = fov, int(fov / STEP) // 2 * 2
        self._maps, self._shape = None, None
        most = int(min(WIDEST / STEP, self.columns * 0.6))
        s = self._slides = np.arange(-most, most + 1)
        self._from, self._to = np.maximum(s, 0), self.columns + np.minimum(s, 0)

    def _lay_out(self, shape) -> None:
        h, w = shape
        f = (w / 2) / math.tan(math.radians(self.fov / 2))
        angle = np.radians((np.arange(self.columns) - (self.columns - 1) / 2) * STEP)
        middle = (h - 1) / 2
        y = (np.linspace(0, BOTTOM * (h - 1), ROWS)[:, None] - middle) / np.cos(angle)[None]
        x = np.broadcast_to(f * np.tan(angle), y.shape)
        self._maps = [cv2.convertMaps(((w - 1) / 2 + x / size).astype(np.float32), (middle + y / size).astype(np.float32), cv2.CV_16SC2) for size in SIZES]
        self._soft = SOFT * w / self.columns                                  # (a column of a laid-out picture is this many of the picture's)
        self._shape = shape

    def see(self, jpeg: bytes, sizes: bool = False) -> View | None:
        """None if it isn't a picture. `sizes`: also at the other SIZES, for `find`."""
        gray = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_REDUCED_GRAYSCALE_2) if jpeg else None
        if gray is None:
            return None
        if gray.shape != self._shape:
            self._lay_out(gray.shape)
        sharp = self._even(gray, 0)
        detail = float((sharp[PLACE] ** 2).sum()) / (PLACE.stop - PLACE.start) / self.columns
        soft = cv2.GaussianBlur(gray, (0, 0), self._soft)
        views = []
        for i in range(len(SIZES) if sizes else 1):
            v = self._even(soft, i)
            strength = v * v
            sums = {band.start * 100 + band.stop: np.concatenate([[0.0], np.cumsum(strength[band].sum(0), dtype=np.float64)]) for band in (PLACE, FAR, NEAR)}
            views.append(View(v, np.fft.rfft(v, 2 * self.columns, axis=1).astype(np.complex64), sums, detail, float(gray.mean())))
        views[0].sizes = views[1:]
        if self.finder is not None:
            views[0].marks = self.finder.see(jpeg)
        return views[0]

    def _even(self, gray, size: int):
        """Laid out by angle at one of the SIZES, light and shade evened out."""
        v = cv2.remap(gray, *self._maps[size], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
        window = (2 * EVEN + 1, 2 * EVEN + 1)
        mean = cv2.blur(v, window, borderType=cv2.BORDER_REPLICATE)
        spread = np.sqrt(np.maximum(cv2.blur(v * v, window, borderType=cv2.BORDER_REPLICATE) - mean * mean, 0))
        return (v - mean) / (spread + 4.0)

    def find(self, now: View, others: list[View]):
        """Like `compare`, at whichever size `now` fits each of them best: (degrees, how alike, `now` at that size)."""
        off, alike = (np.array(a, float) for a in self.compare(now, others))
        which = [now] * len(others)
        some = np.argsort(-alike)[:MANY]
        for view in now.sizes:
            o, a = self.compare(view, [others[i] for i in some])
            for i, turned, like in zip(some, o, a):
                if like > alike[i]:
                    off[i], alike[i], which[i] = turned, like, view
        return off, alike, which

    def compare(self, now: View, others: list[View], band: slice = PLACE):
        """(degrees he is turned to the left of each, how alike each looks: 1 = the same)"""
        cross = np.stack([(np.conj(o.waves[band]) * now.waves[band]).sum(0) for o in others])
        s, key = self._slides, band.start * 100 + band.stop
        score = np.fft.irfft(cross, 2 * self.columns, axis=1)[:, s]
        mine = now.sums[key][self._to] - now.sums[key][self._from]
        theirs = np.stack([o.sums[key][self._to - s] - o.sums[key][self._from - s] for o in others])
        score = score / np.sqrt(np.maximum(mine * theirs, 1e-6))
        best, rows = np.argmax(score, axis=1), np.arange(len(others))
        inner = np.clip(best, 1, len(s) - 2)                                  # the top of the curve lies between two columns
        a, b, c = score[rows, inner - 1], score[rows, inner], score[rows, inner + 1]
        bend = a - 2 * b + c
        part = np.where((bend < 0) & (inner == best), 0.5 * (a - c) / np.where(bend == 0, 1, bend), 0.0)
        return (s[best] + part) * STEP, score[rows, best]

    PIECE, LOOSE = 20, 34                                                     # columns: a piece is 10 degrees wide, and may slide 17 on its own
    ROWS_OF_PIECES = ((20, 35), (32, 47), (43, 58))                           # from a little above the horizon down to the floor

    def news(self, now: View, others: list[View], turned) -> float:
        """How much of the view ahead isn't in these pictures of the route: 0 = nothing. Every small piece of it is looked for near where it should
        be. One that shows a lot and fits nowhere counts most (so a plain bit of carpet never does), and one that shows nothing where there was
        something counts too: that has been covered up. `turned`: how far he is turned from each picture."""
        total, middle = 0.0, self.columns // 2
        strength = lambda part: float((part * part).mean())
        for top, bottom in self.ROWS_OF_PIECES:
            for x in range(middle - 30, middle + 11, 10):
                piece = now.flat[top:bottom, x:x + self.PIECE]
                shows, fits, showed = strength(piece), [], []
                for o, off in zip(others, turned):
                    there = x - int(round(off / STEP))
                    left, right = max(0, there - self.LOOSE), min(self.columns, there + self.PIECE + self.LOOSE)
                    if right - left >= 2 * self.PIECE:                        # (less than that is too little to say)
                        fits.append(float(cv2.matchTemplate(o.flat[top - 4:min(ROWS, bottom + 4), left:right], piece, cv2.TM_CCOEFF_NORMED).max()))
                    if 0 <= there <= self.columns - self.PIECE:
                        showed.append(strength(o.flat[top:bottom, there:there + self.PIECE]))
                if fits:
                    total += min(1.5, shows) * min(1.0, 1.0 - max(fits)) ** 3
                if showed and min(showed) > 2 * shows:
                    total += 0.1 * min(1.5, min(showed)) * (1.0 - 2 * shows / min(showed)) ** 2
        return total


@dataclass
class Seen:
    """A picture from another drive along the same way: where on the route it was taken, which way he faced, and how far beside the line (cm)."""
    view: View
    place: float
    heading: float
    beside: float


class Route:
    """A recorded drive to go along again: views of the way, which way he faced at each (degrees, more = further left), when, and how hard the
    wheels were pushed."""

    GAUGED = 0.8

    def __init__(self, views: list[View], heading, seconds, power):
        self.more: list[Seen] = []                                            # from other drives: they help to know the place, never what belongs there
        self.views, self.floor = views, None                                  # `floor`: (grip, pull) as this drive showed them, if it did
        self.heading, self.seconds, self.power = (np.asarray(a, float) for a in (heading, seconds, power))

    def __len__(self) -> int:
        return len(self.views)

    def facing(self, place: float) -> float:
        return float(np.interp(place, np.arange(len(self)), self.heading))

    def around(self, place: float, back: float, on: float, most: int = 12):
        """(views, their places, their headings, which of `more` or None) from `back` before a place to `on` after it."""
        low, high = max(0, int(place) - int(back)), min(len(self), int(place) + int(on) + 1)
        near = sorted((s for s in self.more if low <= s.place <= high - 1), key=lambda s: abs(s.place - place))[:most]
        return ([*self.views[low:high], *(s.view for s in near)], np.array([*range(low, high), *(s.place for s in near)], float),
                np.array([*self.heading[low:high], *(s.heading for s in near)]), [None] * (high - low) + near)

    def learn_from(self, eye: Eye, pictures, wheels: "Wheels", every: float = 0.5) -> list[Seen]:
        """What another drive adds: `pictures` gives (JPEG, seconds since the one before, left, right). Empty if it went another way: he must have known
        where he was for most of it, on most of this route. Doesn't change the route: put the answer into `more`."""
        alone = Route(self.views, self.heading, self.seconds, self.power)
        alone.floor = self.floor
        guide, out, now, since, known, count = Retracer(eye, alone, wheels), [], 0.0, every, 0, 0
        for jpeg, gap, left, right in pictures:
            now, since, count = now + gap, since + gap, count + 1
            if not guide.see(jpeg, now, left, right) or not guide.found or guide.alike < Retracer.FOUND:
                if count >= 25 and known < 0.3 * count:
                    return []                                                 # (another way: no need to look at all of it)
                continue
            known += 1
            if since >= every - 1e-6 and guide.gauged >= Route.GAUGED:        # (taken for the line itself, a drive beside it would lead him past it)
                view, since = guide._past[-1][1], 0.0
                out.append(Seen(View(view.flat, view.waves, view.sums, view.detail, view.light, view.marks), guide.at, self.facing(guide.at) + guide.off, guide.beside))
        long = bool(out) and max(s.place for s in out) - min(s.place for s in out) >= 0.5 * (len(self) - 1)
        return out if long and known >= 0.6 * count else []

    @classmethod
    def load(cls, eye: Eye, pictures, every: float = 0.5, tell=None) -> "Route":
        """`pictures` gives (JPEG, seconds of driving since the one before, power, and if known how much more the right wheel was pushed than the
        left) for the whole drive; a view is kept about `every` so many seconds.
        `tell` hears about every picture (check.py): (view or None, seconds of driving so far, degrees turned since the last, how alike it is)."""
        kept, last, facing, at, since, pushed, turns = [], None, 0.0, 0.0, 0.0, None, []
        for jpeg, gap, power, *more in pictures:
            view = eye.see(jpeg)
            if view is None:
                if tell:
                    tell(None, at, 0.0, 1.0)
                continue
            at, since = at + gap, since + gap
            turned, alike = eye.compare(view, [last]) if last is not None else ([0.0], [1.0])
            if last is not None and alike[0] > JUMP:
                facing += float(turned[0])
                if pushed is not None and 0.02 < gap < 0.5:
                    turns.append((pushed, float(turned[0]) / gap, gap))
            if tell:
                tell(view, at, float(turned[0]), float(alike[0]))
            last, row, pushed = view, (view, facing, at, power), more[0] if more else None
            if not kept or since >= every - 1e-6:
                kept.append(row)
                since = 0.0
        if kept and kept[-1][0] is not last:
            kept.append(row)
        route = cls(*([r[i] for r in kept] for i in range(4)))
        route.floor = Floor.shown_by(turns)
        return route

    @property
    def usual(self) -> float:
        """How hard the wheels were pushed for most of it."""
        return float(np.median(self.power)) if len(self.power) else 1.0

    @classmethod
    def read(cls, eye: Eye, folder: Path, rows: list[dict], least: float, tell=None) -> "Route":
        """From a recording: its rows as route.forward gives them, and the power that just turns his wheels (dc_min_duty)."""
        gaps = [min(max(b["t"] - a["t"], 0.0), 0.5) for a, b in zip(rows[:1] + rows, rows)]      # (a pause in the drive is not driving)

        def pictures():
            for row, gap in zip(rows, gaps):
                w = Wheels(least, row.get("cap", 1.0))
                yield (Path(folder) / row["file"]).read_bytes(), gap, max(0.0, (w.power(row["left"]) + w.power(row["right"])) / 2), w.power(row["right"]) - w.power(row["left"])
        return cls.load(eye, pictures(), max(0.5, sum(gaps) / MOST_VIEWS), tell)


class Wheels:
    """Wheel speeds (0 to 1, as Drive takes them) and the power they give: a wheel that turns at all gets at least `least` of the motor's power."""

    def __init__(self, least: float, cap: float):
        self.least, self.cap = min(max(least, 0.0), 0.95), min(max(cap, 0.05), 1.0)

    def power(self, speed: float) -> float:
        return 0.0 if abs(speed) < 1e-3 else math.copysign(self.least + (1 - self.least) * min(1.0, abs(speed)) * self.cap, speed)

    def speed(self, power: float) -> float:
        return 0.0 if power <= 0 else min(1.0, max(0.01, (power - self.least) / ((1 - self.least) * self.cap)))

    def steer(self, pace: float, difference: float) -> tuple[float, float]:
        """(left, right) that go on at about `pace` with this difference in power, right less left. Never backward, so never on the spot: gentle turns
        are what works on carpet."""
        usual, most, least = self.power(pace), self.power(1.0), self.least
        size = min(abs(difference), most)
        if size <= usual - least:
            outer, inner = usual, usual - size                                # slow one wheel down
        elif size <= most - least:
            outer, inner = least + size, least                                # and push the other one harder
        elif size - (most - least) < least - size:
            outer, inner = most, least
        else:
            outer, inner = max(size, least), 0.0                              # or turn around a wheel that stands still
        fast, slow = self.speed(outer), self.speed(inner)
        return (slow, fast) if difference > 0 else (fast, slow)


class Floor:
    """How this floor turns him: `grip`, in degrees a second for a full difference between the wheels, and `pull`, how fast he turns when both do the
    same. (On Adam's carpet "straight" turned him 4 degrees a second to the left, December 2026.) Learned from the pictures whenever he drives, whoever
    steers, starting from what the recorded drive showed: so it follows a change of carpet or a tired battery too. (Starting from a guess of 40, when it was
    really 104, he turned far too hard and was lost after a second: the real Bob, 2026-12-31.)"""
    GRIP, LEAST, MOST = 40.0, 4.0, 150.0
    NEARLY = 0.75                                                             # never believes that he turns much less than the recorded drive showed
    LAG = 0.25                                                                # seconds before he does what the wheels were told
    ROUGH, CHANGES = 4.0, (2.0, 1.0)                                          # how far off one measurement may be; how much both may change in a second

    def __init__(self, shown: tuple[float, float] | None = None):
        self.grip, self.pull = shown or (self.GRIP, 0.0)
        self._pushed = 0.0
        self._least = self.grip * self.NEARLY if shown else self.LEAST        # (late pictures make him seem to turn less than he does; then he overdoes it)
        self._doubt = np.diag([(self.grip / 5 if shown else 30.0) ** 2, 6.0 ** 2])

    @classmethod
    def shown_by(cls, turns) -> tuple[float, float] | None:
        """(grip, pull) that explain a whole drive best: [(difference in power, degrees a second, seconds)]. None if there is too little to go by."""
        if len(turns) < 10:
            return None
        pushed, x = 0.0, []
        for difference, _, seconds in turns:
            pushed += (difference - pushed) * min(1.0, seconds / cls.LAG)
            x.append((pushed, 1.0))
        x, y, trust = np.array(x), np.array([t[1] for t in turns]), np.ones(len(turns))
        guess = np.array([cls.GRIP, 0.0])
        doubt = np.diag([1 / 60.0 ** 2, 1 / 6.0 ** 2])                        # (a drive with hardly a bend in it says little: then it stays near the guess)
        for _ in range(8):                                                    # a few wrong measurements must not count for much
            w = trust / cls.ROUGH ** 2
            found = np.linalg.solve((x * w[:, None]).T @ x + doubt, (x * w[:, None]).T @ y + doubt @ guess)
            trust = 1 / np.maximum(1.0, np.abs(y - x @ found) / cls.ROUGH)
        return min(cls.MOST, max(cls.LEAST, float(found[0]))), min(15.0, max(-15.0, float(found[1])))

    def learn(self, difference: float, rate: float, seconds: float) -> None:
        """For the last `seconds` the wheels had this difference in power (right less left), and he turned this fast (degrees a second)."""
        self._pushed += (difference - self._pushed) * min(1.0, seconds / self.LAG)
        x = np.array([self._pushed, 1.0])
        self._doubt += np.diag(np.square(self.CHANGES)) * seconds             # what was true a while ago may not be now
        surprise = max(-40.0, min(40.0, rate - self.grip * x[0] - self.pull))
        believe = self._doubt @ x / (x @ self._doubt @ x + self.ROUGH ** 2)
        self._doubt -= np.outer(believe, x) @ self._doubt
        self.grip = min(self.MOST, max(self._least, self.grip + float(believe[0]) * surprise))
        self.pull += float(believe[1]) * surprise

    @property
    def turning(self) -> float:
        """How fast he turns by now after what the wheels were told lately: a picture shows it only later."""
        return self.grip * self._pushed + self.pull

    def difference(self, rate: float) -> float:
        """The difference in power that turns him this fast."""
        return (rate - self.pull) / self.grip


class Retracer:
    """Follows a Route. Give it every picture, with what the wheels did since the one before; it knows how to steer, or why not (`trouble`)."""
    FOUND, SURE = 0.55, 0.5                                                   # alike enough to be sure of the place, and to stay sure of it
    AGREE = 3                                                                 # pictures in a row that must say the same thing
    DOUBT_S = 0.8                                                             # unsure for longer than this: lost
    BACK, ON = 3, 7                                                           # route pictures to look at, behind and ahead of where he was
    AHEAD_S = 0.9                                                             # steer for where the route is this much further on
    HASTE = 0.6                                                               # how fast he turns back when he points the wrong way (a second)
    LATE_S = 0.3                                                              # until what he decides now has an effect: he steers for where he faces then
    FASTEST = 35.0                                                            # never asks for a quicker turn than this (degrees a second)
    PER_CM, HOME, SLANT = 0.32, 1.6, 14.0                                     # near things slide this many degrees more for each cm beside the line; he
    NEW, ASIDE = 0.10, 7.0                                                    # heads back to it at HOME degrees for each cm, SLANT at the most
    TAG, TAG_CM = 0.2, 15.0                                                   # a tag where it should be counts this much toward knowing the place, and less
    # when it says he is this many cm further on or back
    ASTRAY = (4.0, 55.0)                                                      # the more alike a place looks, the nearer he is to it (12 cm beside it: about
    # 0.54, 18 cm: 0.41). A tag that says he is further from it than these, the second for a place nothing like it, was moved
    CLOSE = 0.65                                                              # a place this much alike is no more than about 10 cm away
    STILL, STUCK_S = 0.975, 1.5                                               # pictures this alike for this long, with the wheels on: he isn't moving

    def __init__(self, eye: Eye, route: Route, wheels: Wheels, floor: Floor | None = None):
        if len(route) < 3:
            raise ValueError("that drive is too short for a route")
        self.eye, self.route, self.wheels, self.floor = eye, route, wheels, floor or Floor(route.floor)
        self.at, self.found = 0.0, False
        self.off = self.beside = self.alike = 0.0      # degrees turned to the left of the route, cm to the left of its line, how alike the place looks
        self.blocked = self.stuck = self.bare = False
        self.gauged = 0.0                              # how well `beside` is measured: 1 = in each of the last pictures, 0 = it is only a guess
        self._turning = 0.0                            # how fast he is turning by now, as far as he knows (degrees a second)
        self.seen: set[int] = set()                    # the tags in the last picture
        self.moved: set[int] = set()                   # tags that no longer are where the recorded drive saw them: he leaves them out
        self._odd_tags: dict[int, int] = {}
        self._strange = 0
        self._guesses: list[int] = []
        self._sure_at = float("-inf")
        self._past: deque = deque()                                           # (when, view, were the wheels on until then)

    def see(self, jpeg: bytes, now: float, left: float = 0.0, right: float = 0.0) -> bool:
        """One picture, taken at `now`. False if it can't be used."""
        view = self.eye.see(jpeg, sizes=True)
        if view is None:
            return False
        self.seen = set(view.marks)
        pl, pr = self.wheels.power(left), self.wheels.power(right)
        pushed = swung = self._turning = 0.0
        if self._past and 0.02 < (gap := now - self._past[-1][0]) < 1.0:
            turned, alike = self.eye.compare(view, [self._past[-1][1]])
            swung = float(turned[0]) if alike[0] > JUMP else 0.0
            if (pl or pr) and alike[0] > JUMP:
                self.floor.learn(pr - pl, float(turned[0]) / gap, gap)
                self._turning = self.floor.turning
            pushed = gap * max(0.0, (pl + pr) / 2)
        else:
            self._past.clear()                                                # a gap: the pictures before it say nothing about now
        self._past.append((now, view, bool(pl or pr)))
        self._stuck(view, now)
        self._place(view, now, pushed, swung)
        return True

    def _stuck(self, view: View, now: float) -> None:
        while len(self._past) > 2 and now - self._past[1][0] >= self.STUCK_S:
            self._past.popleft()
        then, first, _ = self._past[0]
        self.stuck = False
        if now - then >= self.STUCK_S and all(on for _, _, on in list(self._past)[1:]):
            turned, alike = self.eye.compare(view, [first])
            self.stuck = bool(alike[0] > self.STILL and abs(turned[0]) < 0.4)

    def _place(self, view: View, now: float, pushed: float, swung: float) -> None:
        route, n = self.route, len(self.route)
        self.bare = view.detail < LITTLE                                      # (one bare wall is as good as another: he would feel sure, and wander off)
        if not self.found:
            if self.bare:
                self.alike, self.blocked, self._strange, self._guesses = 0.0, False, 0, []
                return
            more = route.more
            places = np.array([*range(n), *(s.place for s in more)], float)
            every = [*route.views, *(s.view for s in more)]
            off, alike, _ = self.eye.find(view, every)
            alike, aside = self._with_tags(view, every, off, alike)
            best, early = int(np.argmax(alike)), int(np.argmax(np.where(places < n // 2, alike, -1.0)))
            if places[best] >= n - 4 and alike[early] > max(self.FOUND, alike[best] - 0.2):
                best = early                                                  # a round trip, where both ends fit: he is at the beginning
            self.alike, self.blocked, self._strange = float(alike[best]), False, 0
            self._guesses = (self._guesses + [float(places[best])])[-self.AGREE:] if self.alike >= self.FOUND else []
            if len(self._guesses) == self.AGREE and max(self._guesses) - min(self._guesses) <= 3:
                self.found, self.at, self._sure_at, self._guesses = True, float(places[best]), now, []
                faced = route.heading[best] if best < n else more[best - n].heading
                self.off, self.beside = float(faced + off[best]) - route.facing(self.at), 0.0 if best < n else more[best - n].beside
                if aside[best] is not None:
                    self.beside, self.gauged = self.beside + aside[best], 1.0
            return
        faces = lambda: route.facing(self.at)
        facing = self.off + faces() + swung
        i = min(n - 2, int(self.at))                                          # first go by the wheels: about how far they have taken him
        self.at = min(n - 1.0, self.at + pushed / max(0.2, route.power[i]) / max(0.05, route.seconds[i + 1] - route.seconds[i]))
        views, places, headings, others = route.around(self.at, self.BACK, self.ON)
        off, looks, fits = self.eye.find(view, views)
        alike, aside = self._with_tags(view, views, off, looks)
        best = int(np.argmax(alike - 0.01 * np.abs(places - self.at)))
        mine = sum(s is None for s in others)                                 # so many are the route's own
        self.alike = 0.0 if self.bare else float(alike[best])
        if self.alike < self.SURE:
            self.found = now - self._sure_at <= self.DOUBT_S
            self.off = facing - faces()                                       # (until then he still knows how he has turned himself)
            return
        self._sure_at, place = now, float(places[best])
        if 0 < best < mine - 1:                                               # between two pictures: where the curve through these three is highest
            a, b, c = alike[best - 1], alike[best], alike[best + 1]
            if a - 2 * b + c < 0:
                place += 0.5 * (a - c) / (a - 2 * b + c)
        self.at += max(-1.0, min(1.0, 0.5 * (place - self.at)))
        facing = float(headings[best] + off[best])
        self.off = facing - faces()
        own = int(np.argmax(alike[:mine] - 0.01 * np.abs(places[:mine] - self.at)))      # the line he follows is the route's own, so that one goes first
        if others[best] is None or alike[own] >= self.SURE:
            k, already = own, 0.0
        else:
            k, already = best, others[best].beside
        if aside[k] is not None:                                              # a tag knows it to a few cm, pictures alone hardly
            self.beside += 0.5 * (already + aside[k] - self.beside)
            self.gauged = 1.0
        else:
            self._beside(fits[k], views[k], already)
        here = int(places[best]) if others[best] is None else int(round(place))
        near = range(max(0, here - 1), min(n, here + 4))                      # what belongs here, only the route itself says: in another drive there may
        # have been a chair in his way, and he was driven around it
        new = self.eye.news(view, [route.views[k] for k in near], [facing - route.heading[k] for k in near])
        close = abs(self.beside) < self.ASIDE or looks[best] >= self.CLOSE    # (from far beside the way, near things look new anyway; but a tag may be
        odd = new > self.NEW and close                                        # wrong about that, and never must it make him blind)
        self._strange = min(self.AGREE, self._strange + 1) if odd else max(0, self._strange - 1)
        self.blocked = self._strange >= self.AGREE or (self.blocked and self._strange > 0)

    def _with_tags(self, view: View, others: list[View], off, alike):
        """How alike, now that the tags have been asked too: there is only one tag of each number, so one that is where it should be says that this is the
        place. And for each of `others` the cm to the left of it, or None without a tag."""
        alike, aside = np.array(alike, float), [None] * len(others)
        if not view.marks:
            return alike, aside
        best, most = int(np.argmax(alike)), self.ASTRAY[0] + self.ASTRAY[1] * (1 - alike)
        if alike[best] >= self.SURE:
            for ident in view.marks.keys() & others[best].marks.keys():
                left, on = tags.apart({ident: others[best].marks[ident]}, {ident: view.marks[ident]}, float(off[best]))
                count = self._odd_tags[ident] = max(0, self._odd_tags.get(ident, 0) + (1 if math.hypot(left, on) > most[best] else -1))
                if count >= self.AGREE:
                    self.moved.add(ident)
                    self._odd_tags[ident] = self.AGREE
                elif not count:
                    self.moved.discard(ident)                                 # (somebody put it back)
        for k, other in enumerate(others):
            found = tags.apart(other.marks, view.marks, float(off[k]), self.moved) if alike[k] > JUMP else None
            if found is not None and abs(found[0]) <= most[k] and abs(found[1]) <= 3 * self.TAG_CM:
                aside[k] = found[0]
                alike[k] = min(1.0, alike[k] + self.TAG * math.exp(-(found[1] / self.TAG_CM) ** 2))
        return alike, aside

    def _beside(self, view: View, there: View, already: float = 0.0) -> None:
        (far,), _ = self.eye.compare(view, [there], FAR)
        (near,), (alike,) = self.eye.compare(view, [there], NEAR)
        if alike > self.FOUND and abs(near - far) < 12:
            self.beside += 0.2 * (already + (near - far) / self.PER_CM - self.beside)
            self.gauged = min(1.0, self.gauged + 0.2)
        else:
            self.beside += 0.05 * (already - self.beside)                     # nothing near to go by
            self.gauged = max(0.0, self.gauged - 0.2)

    @property
    def arrived(self) -> bool:
        return self.found and self.at >= len(self.route) - 1.3

    @property
    def trouble(self) -> str:
        """Why he shouldn't go on: "bare", "lost", "end", "stuck" or "blocked". Empty when he can."""
        return ("bare" if self.bare else "lost") if not self.found else "end" if self.arrived else "stuck" if self.stuck else "blocked" if self.blocked else ""

    def steer(self, pace: float) -> tuple[float, float]:
        """(left, right), 0 to 1, to go on along the route; both 0 when there is trouble."""
        return (0.0, 0.0) if self.trouble else self.wheels.steer(pace, self.difference(pace))

    def difference(self, pace: float) -> float:
        """The difference in power between the wheels (right less left) that keeps him on the route."""
        r, places = self.route, np.arange(len(self.route))
        t, facing, power = (float(np.interp(self.at, places, a)) for a in (r.seconds, r.heading, r.power))
        bend = float(np.interp(min(t + self.AHEAD_S, r.seconds[-1]), r.seconds, r.heading)) - facing
        faster = min(2.0, self.wheels.power(pace) / max(0.2, power))          # than on the recorded drive
        back = max(-self.SLANT, min(self.SLANT, self.HOME * self.beside))
        bends = bend / self.AHEAD_S * faster
        soon = self.off + self.LATE_S * (self._turning - bends if self._turning else 0.0)
        rate = bends - self.HASTE * (soon + back)
        return self.floor.difference(max(-self.FASTEST, min(self.FASTEST, rate)))

    def pace(self, most: float) -> float:
        """How fast to go: no faster than the person drove, and no faster than `most` (speeds, 0.2 to 1)."""
        return min(1.0, max(0.2, min(most, self.wheels.speed(self.route.usual))))
