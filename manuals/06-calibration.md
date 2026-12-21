# Manual 06: Calibration

Bob can measure his own movement with his camera. Calibration answers three questions:

1. **How much power do his motors need before they turn at all?** So slow moves really move him.
2. **Does he drift when driving straight?** So the drift can be cancelled with a trim.
3. **How far does a spin really turn him?** So Claude can plan "turn 90 degrees" instead of guessing.

> **Status:** tested on hundreds of simulated Bobs with slow starts, uneven wheels, shaky measurements and slipping wheels: a 90-degree turn planned
> from the result was typically 2 degrees out (worst 1 in 20: about 5). **The improved version has not been tried on the real Bob yet.**

## The easy way: all of it

```
/pause
/calibrate auto        explains what will happen; nothing moves yet
/calibrate auto go     starts (about 4 minutes)
```

He finds the lowest motor power, fixes his drift forward and backward, then measures his turns: in that order, because each one depends on the one
before. **`/calibrate undo`** puts everything back as it was before the last calibration (until Bob restarts). The parts below can also be run one at a time.

---

## Before you start

- **Pause Bob.** Calibration needs the wheels to itself and refuses to run while the AI is running:
  `/pause`.
- **The camera must be on** and seeing a room with some detail: furniture, pictures, a bookshelf. A blank
  wall or a plain floor gives it nothing to measure against.
- **Clear floor.** For turns, room around him. For straight, about a metre in front of him.
- **Set the speed cap you normally use.** Turn rates are measured at the current `/speed`. If you change
  the cap later, re-run the turn calibration (Claude is told when they no longer match).
- Keep a finger on **Space**. It stops calibration like it stops everything else.

## Finding the lowest motor power (DC motors)

```
/calibrate power go
```

He gives the left wheels alone a little power, then more and more, until the camera sees him turn; then the same for the right. The weaker side
decides, plus 5% to spare. It becomes `/minduty`. If a side never turns him he says so: check it with `/wheels test` ([manual 35](35-wiring-check-and-drive-recorder.md)).

## Measuring turns

```
/calibrate turn        explains what will happen; nothing moves yet
/calibrate turn go     starts
```

**What happens:** at three speeds (0.4, 0.7 and 1.0), Bob spins left and back right, five times, with short and longer spins of up to about
16 degrees. Both ways are measured, because most robots turn one way a little faster. He ends up roughly where he started.

**How it measures:** before and after each spin he takes a picture and works out how far the view slid
sideways. Using the camera's field of view (`fov_deg`), that becomes degrees.

**Result:** the log says, for example:

```
CALIB done: turn rates (deg/s at command speed): left 0.4: 39.9, 0.7: 75.2, 1: 110.2; right 0.4: 37.1, 0.7: 70.3, 1: 103.0; 0.06s to get going - saved, and Bob has been told
```

So at speed 0.7 he turns left at about 75 degrees a second once he is going, after losing 0.06 seconds at the start: a 90-degree turn needs
90 / 75 + 0.06 = about 1.26 seconds. This goes into every status report Claude sees.

## Measuring straight-line drift

```
/calibrate straight go
```

**What happens:** Bob drives forward about half a metre at speed 0.6, then reverses back. He measures this
twice as he is, and twice with the right wheel nudged slightly faster (and a third time if two measurements disagree). From how the view turned,
he works out the trim that cancels the drift. Then he **drives again with the new trim to check it**, and keeps whichever trim really drifted
least, even if that is the old one. **Then he does the same going backward**, because
many motors drift differently backward than forward, and sets a separate set of trims for backing up. He needs about a metre of clear floor
**behind** him as well as ahead (his distance sensor can't see behind). You can also run the parts separately: `/calibrate straight go forward` does only the forward part and `/calibrate straight go back` only the backing-up part
(add a run length too, like `/calibrate straight go 0.6 back`). A part that you didn't run leaves its saved trims exactly as they were, and each run saves
its own results, so doing them one after the other gives the same result as doing both at once.
If only the backing-up measurement fails, the forward trim is still saved, and the log says so: set the reverse trim by hand with `/trim back left` or `/trim back right`.

**Result:** the log says, for example:

```
CALIB done: going forward he drifted +3.4 deg/s, now +0.3; trims now left +0.000, right -0.076 - saved. Try /fwd 3
```

A second line says the same for backing up.

Check it worked: `/speed 0.6`, then `/fwd 3` and `/back 3`. He should now go straight. If not, run it again, or fine-tune
by hand with `/trim` ([manual 05](05-driving-and-motors.md)).

**A shorter run:** if it says it couldn't measure the drift, the view may be changing too much while he drives. `/calibrate straight go 0.6` makes each run 0.6 seconds instead of the usual
1.2 (between 0.4 and 2 is allowed). If a run can't be measured, Bob also repeats it by himself, each time a bit shorter, and always drives back by the same amount he went out.

## Other commands

| Command | Effect |
|---|---|
| `/calibrate show` | the saved turn rates, current trims and lowest motor power |
| `/calibrate undo` | puts back the values from before the last calibration |
| `/calibrate cancel` | stops a run in progress |

## Where results are saved

In `tuning.json` on the Pi, together with `/trim` and `/minduty`. They survive restarts and copying code
from your Mac. Delete `tuning.json` to start over.

## Getting good results

- **Set `fov_deg` correctly** under `[camera]`. Every measurement depends on it. Typical values: Pi Camera
  Module v2 about 62, Camera Module 3 about 66, most USB webcams 60-78 (check your camera's specifications).
  A wrong value makes every measured angle wrong by the same proportion.
- **Use a textured view** with things at different distances.
- **Nothing should move in view** while it runs: no people walking past, no pets.
- **Use fresh batteries.** Weak batteries make the motors slower, and the rates won't hold later.
- **Re-run after changes:** new batteries, a new floor surface, new wheels, a different speed cap.

## When it refuses or fails

Calibration never changes anything unless it got a clear measurement. Messages you might see:

| Message | Meaning | Fix |
|---|---|---|
| `pause Bob first` | the AI is running | `/pause` |
| `E-stop active` | the emergency stop is on | `/clear` |
| `calibration needs the camera` | the camera is off or missing | `/camera on` |
| `the left side didn't turn him even at 70% power` | that side's motors got no power, or not enough | check the wiring (`/wheels test`) and the battery |
| `couldn't measure the drift: ...` or `couldn't measure the turn: ...` | the picture couldn't be measured. The message says why: too plain or too dark, too few corners to track, points that couldn't be followed (blurred, or the view changed too much), or points that disagreed (something moved in front of the camera). A straight run that can't be measured is retried up to three times, and Bob drives back to where he started after each | point him at furniture or a bookshelf 2 to 3 metres away with the lights on, not a blank wall or a close wall |
| `the turn was too big to measure safely` | he turns very fast | lower `/speed` and try again |
| `Bob didn't turn left at speed 0.4` | a wheel is reversed, or too weak to move in a short burst | check `/left 0.5`; raise `/minduty` |
| `Bob was stopped early` | something blocked the straight run | clear the floor in front of him |
| `less than 80 cm of clear floor ahead` | the distance sensor sees something | clear the path |
| `the probe changed the drift by too little` | the measurement was too noisy to trust | try a more textured scene, and run it again |

**If the camera is upside down or mirrored,** left and right swap and the drift can't be fixed: he says the probe changed it "the wrong way" and changes nothing. Set `rotate_180` under `[camera]`.
