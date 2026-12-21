"""Self-calibration: Bob measures his own motion with the camera.

Comparing a picture taken before and after a move tells how far the view shifted sideways, and
with the camera's field of view that becomes degrees turned. That gives three things:

  * turn rates: how many degrees per second a spin really produces at a few speeds, each way, and how long he takes
    to get going, which Claude then uses to plan turns instead of guessing;
  * straight-line drift: how much the view veers while driving forward, from which a /trim
    correction is worked out, tried, and kept only if he really goes straighter;
  * the lowest motor power that turns the wheels.

It needs a reasonably textured scene (a room with furniture is fine; a blank wall is not) and,
for the straight test, about a metre of clear floor. It is started by the operator only.
"""
from __future__ import annotations

import logging
import math
import statistics
import time

log = logging.getLogger("bob.calibrate")

WIDTH = 320            # pictures are compared at this width
MIN_TRACKS = 8         # fewest well-tracked points needed for a trustworthy answer
RANSAC_PX = 3.0        # followed points this close to the best-fit movement count as agreeing with it
SETTLE_S = 1.0         # let the camera and the robot stop shaking before taking the "after" picture
TRIES = 3              # a straight-line run that can't be measured is repeated this many times before giving up
SHORTER = 0.7          # ...and each repeat drives for this fraction of the previous time (the view changes less)
MIN_RUN_S = 0.4        # but never shorter than this
AGREE_DPS = 1.5        # two drift measurements further apart than this (deg/s) get a third, and the middle one counts
GOOD_DPS = 1.0         # drifting less than this is as straight as the camera can tell
MOVED_DEG = 0.8        # the view must turn this much to count as "the wheel moved him"
POWER_MARGIN = 0.05    # added to the lowest power that worked


def _gray_small(bgr):
    import cv2
    h, w = bgr.shape[:2]
    return cv2.cvtColor(cv2.resize(bgr, (WIDTH, max(1, int(h * WIDTH / w)))), cv2.COLOR_BGR2GRAY)


def focal_px(fov_deg: float, width_px: float = WIDTH) -> float:
    return (width_px / 2) / math.tan(math.radians(fov_deg) / 2)


def estimate_motion(a_bgr, b_bgr, fov_deg: float):
    """How the view moved from picture A to picture B, or None if the scene couldn't be measured (see explain_motion for why).

    Returns a dict: yaw_deg (positive = the camera turned LEFT), scale (> 1 when moving forward),
    tracks (how many points agreed; 0 if only the whole-picture shift could be used).

    Two steps: phase correlation finds the overall sideways shift even when it is large, then the
    shifted picture is aligned and tracked point-by-point for an accurate answer that ignores moving
    objects and the zoom of driving forward."""
    return explain_motion(a_bgr, b_bgr, fov_deg)[0]


def explain_motion(a_bgr, b_bgr, fov_deg: float):
    """Like estimate_motion, but returns (result, reason): the reason is a plain sentence saying why there is no result."""
    import cv2
    import numpy as np

    a, b = _gray_small(a_bgr), _gray_small(b_bgr)
    h, w = a.shape
    if a.std() < 6 or b.std() < 6:
        return None, f"the picture is too plain or too dark (contrast {min(a.std(), b.std()):.1f}, needs 6)"
    window = cv2.createHanningWindow((w, h), cv2.CV_32F)
    (dx, dy), response = cv2.phaseCorrelate(np.float32(a), np.float32(b), window)
    if response < 0.05:
        dx = dy = 0.0   # no clear overall shift (for example the picture zoomed while driving): track points directly
    focal = focal_px(fov_deg, w)
    coarse = {"yaw_deg": math.degrees(math.atan(dx / focal)), "scale": 1.0, "tracks": 0}
    fallback = (coarse, "") if response >= 0.1 else None
    aligned = cv2.warpAffine(b, np.float32([[1, 0, -dx], [0, 1, -dy]]), (w, h), borderMode=cv2.BORDER_REFLECT)
    pts = cv2.goodFeaturesToTrack(a, maxCorners=250, qualityLevel=0.01, minDistance=8)
    if pts is None or len(pts) < MIN_TRACKS:
        return fallback or (None, f"only {0 if pts is None else len(pts)} corners to track in the picture (needs {MIN_TRACKS}): point him at something with more detail")
    nxt, ok, _ = cv2.calcOpticalFlowPyrLK(a, aligned, pts, None, winSize=(21, 21), maxLevel=3)
    ok = ok.ravel() == 1
    if ok.sum() < MIN_TRACKS:
        return fallback or (None, f"only {int(ok.sum())} points could be followed between the two pictures (needs {MIN_TRACKS}): "
                                  "the picture may be blurred or the view changed too much")
    src, dst = pts[ok].reshape(-1, 2), nxt[ok].reshape(-1, 2)
    m, inliers = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=RANSAC_PX)
    if m is None or int(inliers.sum()) < MIN_TRACKS:
        return fallback or (None, f"only {0 if m is None else int(inliers.sum())} followed points agreed on how the view moved (needs {MIN_TRACKS}): "
                                  "something may have moved in front of the camera, or part of Bob (a wheel, a cable) is in its view")
    cx, cy = w / 2, h / 2
    residual = float((m @ np.array([cx, cy, 1.0]))[0] - cx)        # what the aligned picture still moved
    # Content moving RIGHT in the picture means the camera turned LEFT.
    return {"yaw_deg": math.degrees(math.atan((dx + residual) / focal)),
            "scale": float(math.hypot(m[0, 0], m[1, 0])), "tracks": int(inliers.sum())}, ""


def fit_turns(samples) -> dict:
    """Rates and start-up delay from (speed, "left"/"right", seconds, degrees) measurements, as degrees = rate x (seconds - lag).

    The delay belongs to the motors, so one value is shared by every speed and direction. Each measurement counts by how far it is off in
    proportion to its size (a degree matters more on a small turn). The one worst measurement is dropped if it is clearly off (a wheel slipped)."""
    groups = sorted({(s, w) for s, w, _, _ in samples})

    def solve(rows, lag):
        rates, err = {}, 0.0
        for g in groups:
            mine = [(t - lag, d, 1.0 / max(3.0, abs(d))) for s, w, t, d in rows if (s, w) == g]
            top, bottom = sum(k * k * t * d for t, d, k in mine), sum(k * k * t * t for t, _, k in mine)
            rates[g] = top / bottom if bottom else 0.0
            err += sum((k * (rates[g] * t - d)) ** 2 for t, d, k in mine)
        return err, rates

    def fit(rows):
        spread = max(max(t for s, w, t, _ in rows if (s, w) == g) / min(t for s, w, t, _ in rows if (s, w) == g) for g in groups)
        shortest = min(t for _, _, t, _ in rows)
        lags = [i / 200 for i in range(-20, 61) if i / 200 < shortest * 0.8] if spread >= 1.5 else [0.0]     # can't tell delay from speed without it
        lag = min(lags, key=lambda x: solve(rows, x)[0])
        return lag, solve(rows, lag)[1]

    rows = list(samples)
    lag, rates = fit(rows)
    def off(row):
        s, w, t, d = row
        return abs(rates[(s, w)] * (t - lag) - d) / max(3.0, abs(d))
    worst = max(rows, key=off)
    if off(worst) > 0.25 and sum((s, w) == worst[:2] for s, w, _, _ in rows) >= 4:
        rows.remove(worst)
        lag, rates = fit(rows)
    return {"turn": {f"{s:g}": round(rates[(s, w)], 1) for s, w in groups if w == "left"},
            "turn_right": {f"{s:g}": round(rates[(s, w)], 1) for s, w in groups if w == "right"}, "lag": round(lag, 3)}


class Calibrator:
    """Runs the power, turn and straight tests. Blocking: call from a worker thread."""

    def __init__(self, camera, drive, ranger, fov_deg: float, say=log.info, clock=time.monotonic, sleep=time.sleep, save_failed=None):
        self.camera, self.drive, self.ranger, self.fov = camera, drive, ranger, fov_deg
        self.save_failed = save_failed      # a folder: pictures of a run that couldn't be measured are saved there, to see what the camera saw
        self.say, self._sleep = say, sleep
        self.cancel = False
        self.last_reason = ""       # why the last measurement gave no answer

    def _pic(self):
        """A steady picture: the later of two grabs, to skip a stale buffered frame."""
        self.camera.grab_bgr()
        self._sleep(0.1)
        return self.camera.grab_bgr()

    def _check(self):
        if self.cancel or self.drive.estop.is_set():
            raise RuntimeError("calibration stopped")
        if self.camera.grab_bgr() is None:
            raise RuntimeError("no camera picture")

    def _measure_move(self, left: float, right: float, seconds: float):
        """Drive for `seconds`, and return (what the view did, how long the wheels really ran)."""
        before = self._pic()
        ran = self.drive.move(left, right, seconds)
        self._sleep(SETTLE_S)
        after = self._pic()
        result, self.last_reason = explain_motion(before, after, self.fov)
        if result is None and self.save_failed:
            self._save_pair(before, after)
        return result, ran

    def _save_pair(self, before, after) -> None:
        """Keep the pictures of a failed measurement (only the latest pair, so the folder never fills up)."""
        try:
            import cv2
            from pathlib import Path
            folder = Path(self.save_failed)
            folder.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(folder / "calib-failed-before.jpg"), before)
            cv2.imwrite(str(folder / "calib-failed-after.jpg"), after)
            self.say(f"CALIB: saved the pictures it couldn't measure to {folder}/calib-failed-before.jpg and calib-failed-after.jpg")
        except Exception as e:
            log.warning("couldn't save the failed calibration pictures (%s)", e)

    def power(self, start: float = 0.10, top: float = 0.70, step: float = 0.05, seconds: float = 0.5) -> dict:
        """Find the lowest motor power that really turns the wheels, one side at a time. Returns {"min_duty", "left", "right"}.

        Each side alone pushes him round a little when it turns, so the camera can tell. The answer is what the weaker side needs, plus a
        little, so he still moves on a slightly flat battery. DC motors only."""
        self._check()
        cfg = self.drive.cfg
        base, found, tiny = cfg.dc_min_duty, {}, 0.02                        # so small a command gives almost exactly the lowest power
        try:
            for side, (left, right) in (("left", (-tiny, 0.0)), ("right", (0.0, tiny))):      # either one turns him to the left
                duty, misses = start, 0
                while duty <= top + 1e-9:
                    cfg.dc_min_duty = round(duty, 3)
                    moved = []
                    for _ in range(2):                                      # twice: a single twitch doesn't count
                        self._check()
                        motion, _ran = self._measure_move(left, right, seconds)
                        self.drive.move(-left, -right, seconds)
                        self._sleep(SETTLE_S)
                        misses += motion is None
                        if misses >= 4:
                            raise RuntimeError(f"couldn't measure the {side} side: {self.last_reason} (point Bob at a textured area)")
                        moved.append(motion is not None and motion["tracks"] > 0 and motion["yaw_deg"] >= MOVED_DEG)
                        if not moved[-1]:
                            break
                    if all(moved):
                        break
                    duty += step
                else:
                    raise RuntimeError(f"the {side} side didn't turn him even at {top:.0%} power: check its wiring (/wheels test) and the battery")
                found[side] = round(duty, 3)
                self.say(f"CALIB power: the {side} side starts turning at {duty:.0%}")
        finally:
            cfg.dc_min_duty = base
        return {"min_duty": round(min(0.9, max(found.values()) + POWER_MARGIN), 3), **found}

    def turn(self, speeds=(0.4, 0.7, 1.0), probe_s=0.15, small_deg=6.0, big_deg=16.0) -> dict:
        """Measure how he turns. Returns {"turn": {"0.4": 38.0, ...}, "turn_right": {...}, "lag": 0.06}: degrees per second to the left and to
        the right, and the seconds lost getting going, so that angle = rate x (seconds - lag).

        Every spin out is followed by the same spin back, and both are measured, so one pair gives both directions. After a short probe each speed
        gets a small and a big turn, twice. Short spins alone would make him look slower than he is, because of the time lost at the start."""
        self._check()
        samples = []                                                       # (speed, "left" / "right", seconds, degrees)
        for speed in speeds:
            durations = [probe_s]
            attempt = smaller = 0
            while attempt < 5:
                self._check()
                duration, pair = durations[attempt], []
                for way, direction in (("left", -1), ("right", 1)):
                    motion, ran = self._measure_move(direction * speed, -direction * speed, duration)
                    yaw = -direction * motion["yaw_deg"] if motion else 0.0
                    if motion is None or abs(yaw) > self.fov * 0.4:
                        if way == "left":
                            self.drive.move(speed, -speed, duration)       # he is still turned away: bring him back first
                        break
                    if ran < duration * 0.6:
                        raise RuntimeError(f"Bob was stopped early ({self.drive.stop_reason or 'blocked'})")
                    self.say(f"CALIB speed {speed:g} {way}: {ran:.2f}s turned {yaw:.1f} deg ({motion['tracks']} points)")
                    pair.append((speed, way, ran, yaw))
                if len(pair) < 2:
                    smaller += 1
                    if smaller > 2 or duration <= 0.1:
                        raise RuntimeError(f"couldn't measure the turn: {self.last_reason} (point Bob at a textured area)" if motion is None else
                                           "the turn was too big to measure safely; lower /speed and try again")
                    self.say(f"CALIB speed {speed:g}: that turn was too big or too blurred to measure; trying a smaller one")
                    durations[attempt:] = [max(0.1, d * 0.7) if d >= duration else d for d in durations[attempt:]]
                    continue
                samples += pair
                if attempt == 0:
                    for _, way, ran, yaw in samples[-2:]:
                        if yaw / ran <= 0.5:
                            raise RuntimeError(f"Bob didn't turn {way} at speed {speed:g} (a wheel reversed, or too weak to move that briefly?)")
                    rate = max(yaw / ran for _, _, ran, yaw in samples[-2:])
                    durations.append(max(0.1, min(0.5, small_deg / rate)))
                elif attempt == 1:
                    # The time lost at the start makes short spins look slow, so size the big one from how much MORE the longer spin turned.
                    (t0, y0), (t1, y1) = sorted((sum(r for _, _, r, _ in pair) / 2, sum(y for _, _, _, y in pair) / 2)
                                                for pair in (samples[-4:-2], samples[-2:]))
                    # (Two spins of nearly the same length say little about that, so never assume he starts quicker than in about 0.05 s; for two
                    # very short ones assume 0.1 s. Guessing him too fast only makes the big spin smaller, which is safe.)
                    steady = (y1 - y0) / (t1 - t0) if t1 - t0 >= 0.05 else y1 / max(0.03, t1 - 0.10)
                    steady = max(steady, y1 / (t1 - 0.05))
                    big = max(durations[1], min(0.9, t1 + (big_deg - y1) / steady))
                    durations += [big, durations[1], big]
                attempt += 1
            # One way is usually a little stronger, so he creeps round. Turn him back by what the pairs at this speed added up to.
            mine = [x for x in samples if x[0] == speed]
            crept = sum(y if way == "left" else -y for _, way, _, y in mine)
            back = "right" if crept > 0 else "left"
            _, _, ran, yaw = max((x for x in mine if x[1] == back), key=lambda x: x[3])
            if abs(crept) > 4:
                turn = 1 if back == "right" else -1
                self.drive.move(turn * speed, -turn * speed, min(0.9, ran * abs(crept) / yaw))
                self._sleep(SETTLE_S)
        return fit_turns(samples)

    def _drift(self, speed: float, seconds: float, forward: bool = True) -> float:
        """Heading drift in degrees per second while driving forward (or, with forward=False, backward). Positive = his heading turns left.

        A run that can't be measured (a blurred or too-plain picture, or the view changing too much) is repeated, each time a little
        shorter. After every run Bob drives back to where he started, for as long as he went out."""
        way = 1 if forward else -1
        label = "straight" if forward else "backing up"
        reason = ""
        run_s = seconds
        for attempt in range(1, TRIES + 1):
            self._check()
            motion, ran = self._measure_move(way * speed, way * speed, run_s)
            self.drive.move(-way * speed, -way * speed, run_s)             # return to the start (for as long as he went out)
            self._sleep(SETTLE_S)
            if ran < run_s * 0.6:
                raise RuntimeError(f"Bob was stopped early ({self.drive.stop_reason or 'blocked'}); clear some floor "
                                   f"{'in front of' if forward else 'behind'} him")
            if motion is not None:
                drift = motion["yaw_deg"] / ran
                self.say(f"CALIB {label}: {ran:.1f}s {'forward' if forward else 'backward'}, view turned {motion['yaw_deg']:+.1f} deg "
                         f"({drift:+.1f} deg/s, {motion['tracks']} points)")
                return drift
            reason = self.last_reason
            if attempt < TRIES:
                run_s = max(MIN_RUN_S, run_s * SHORTER)             # the view may have changed too much: a shorter run changes it less
                self.say(f"CALIB {label}: couldn't measure that run ({reason}); trying again, shorter ({attempt}/{TRIES}, {run_s:.1f}s)")
        raise RuntimeError(f"couldn't measure the drift{'' if forward else ' backing up'}: {reason}")

    def _drift_mean(self, speed: float, seconds: float, forward: bool, repeats: int) -> float:
        """The drift measured `repeats` times. If two don't agree, a third decides."""
        runs = [self._drift(speed, seconds, forward) for _ in range(repeats)]
        if repeats >= 2 and max(runs) - min(runs) > AGREE_DPS:
            self.say("CALIB those two didn't agree, so once more")
            runs.append(self._drift(speed, seconds, forward))
        return statistics.median(runs)

    def _solve(self, speed: float, seconds: float, probe: float, forward: bool, repeats: int = 1, verify: bool = False) -> dict:
        """Find the right-wheel trim (for going forward, or the back_ trim for going backward) that cancels the drift.

        With `verify` he drives again with the new trim (and once more with a better one if it isn't straight yet), and the trim that really
        drifted least is the answer: that can be the one he already had ("kept")."""
        cfg = self.drive.cfg
        key = "right_trim" if forward else "back_right_trim"
        base = getattr(cfg, key)
        def drift_with(trim: float) -> float:
            setattr(cfg, key, trim)
            return self._drift_mean(speed, seconds, forward, repeats)
        try:
            d0 = drift_with(base)
            if verify and abs(d0) < GOOD_DPS / 2:
                return {key: round(base, 3), "drift_before": round(d0, 2), "drift_probe": round(d0, 2), "drift_after": round(d0, 2), "kept": True}
            d1 = drift_with(base + probe)                                    # nudge the right wheel faster and measure again
            slope = (d1 - d0) / probe                                        # deg/s of extra drift per unit of right-wheel trim
            # A faster right wheel turns his heading LEFT going forward, but RIGHT going backward, so the slope has opposite signs.
            if (slope if forward else -slope) < 3:
                raise RuntimeError(f"the probe changed the {'' if forward else 'backing-up '}drift by too little (or the wrong way) to be sure "
                                   f"({d0:+.1f} -> {d1:+.1f} deg/s); try again on a textured floor and wall")
            fix = max(-0.4, min(0.4, base - d0 / slope))
            out = {"drift_before": round(d0, 2), "drift_probe": round(d1, 2)}
            if verify:
                tried = [(abs(d0), base, d0)]
                for _ in range(2):
                    d = drift_with(fix)
                    tried.append((abs(d), fix, d))
                    if abs(d) < GOOD_DPS:
                        break
                    fix = max(-0.4, min(0.4, fix - d / slope))
                _, fix, after = min(tried, key=lambda x: x[0])
                out["drift_after"] = round(after, 2)
                if fix == base:
                    out["kept"] = True
        finally:
            setattr(cfg, key, base)
        return {key: round(fix, 3), **out}

    def straight(self, speed: float = 0.6, seconds: float = 1.2, probe: float = 0.08, reverse: bool = True, forward: bool = True,
                 repeats: int = 1, verify: bool = False) -> dict:
        """Work out the right-wheel trims that cancel the drift going forward, and (with reverse=True) going backward too.

        Returns {"left_trim", "right_trim", "drift_before", "drift_probe"} and, when reversing, "back_left_trim", "back_right_trim",
        "back_drift_before". If only the backward part can't be measured, the forward answer is still returned, with "back_error".
        `repeats` measures each step more than once; `verify` drives again with the new trim and keeps whichever trim was really straightest, adding
        "drift_after" / "back_drift_after" (and "kept" / "back_kept" when that is the trim he already had).
        With forward=False only the backward part is done (the forward trims are returned as they are, and without "drift_before")."""
        self._check()
        cfg = self.drive.cfg
        if not forward and not reverse:
            raise RuntimeError("nothing to calibrate")
        if forward and self.ranger and self.ranger.enabled and (self.ranger.distance_cm or 999) < 80:
            raise RuntimeError("less than 80 cm of clear floor ahead")
        out = {"left_trim": cfg.left_trim, "right_trim": cfg.right_trim}
        if forward:
            fwd = self._solve(speed, seconds, probe, True, repeats, verify)
            out.update(right_trim=fwd["right_trim"], drift_before=fwd["drift_before"], drift_probe=fwd["drift_probe"],
                       **{k: fwd[k] for k in ("drift_after", "kept") if k in fwd})
        if reverse:
            out["back_left_trim"] = cfg.back_left_trim
            out["back_right_trim"] = cfg.back_right_trim                      # unchanged unless the backward part works
            try:
                back = self._solve(speed, seconds, probe, False, repeats, verify)
                out["back_right_trim"] = back["back_right_trim"]
                out["back_drift_before"] = back["drift_before"]
                out.update({f"back_{k}": back[k] for k in ("drift_after", "kept") if k in back})
            except RuntimeError as e:
                if not forward or self.cancel or self.drive.estop.is_set():
                    raise                                                     # backing up was all he was asked to do: say it failed
                out["back_error"] = str(e)
                self.say(f"CALIB backing up: {e}")
        return out
