# Manual 35: Checking the wheels, and recording a drive

> **Status:** the recorder has been used on the real Bob (22 December 2026). The wheel test was tested with pretend pins only. **It has not yet been tried
> on the real Bob.**

## Is he wired the way he thinks he is?

After moving or rewiring Bob, type this on his console:

```
/wheels
```

He lists every pin he expects to use, with its place on the Pi's 40-pin header, and says so if two things are set to share a pin. Compare it with
the real wires. (It reads his settings: he can't see the wires themselves.)

Then check each wheel:

1. **Prop Bob up so no wheel touches the ground.**
2. `/wheels test` shows the order. `/wheels test go` starts it.
3. He turns one wheel at a time: about a second forward, then a second backward. He says which one out loud and in the log.

| What you see | What it means |
|---|---|
| A different wheel turns | its wires are on the wrong motor channel, or the sides need setting (`dc_left_wheels`, `dc_right_wheels`, manual 05) |
| The right wheel turns backward first | swap that motor's two wires, or flip its invert setting (`left_invert`, `right_invert`, `rear_left_invert`, `rear_right_invert`) |
| One wheel doesn't turn | check its PWM wire, then STBY, then the motor's own two wires |
| Nothing turns at all | check the battery (VM), the ground shared between the Pi and the board, and STBY |
| Two wheels turn together | right if the two boards share their control wires; then each side is tested as one |

Space, `/stop`, `/wheels off` or driving by hand ends the test. The speed cap, the emergency stop and the distance sensor still apply. Only someone at
a console can start it: not the app, and not Claude.

## Recording a drive

Bob can keep pictures together with how he was being steered. Self-driving follows such a drive (manual 37), and it is handy for looking back at one.

```
/record on          record for 5 minutes
/record on 10       or say how many (up to 30)
/record off         stop
/record             is he recording, and what is kept
/record delete 2026-12-20_143000
/record delete all
```

In the app the owner has a **Record drives** switch under More. He only keeps pictures **while he moves**, about 5 a second.

**Good to know**

- **Anyone in view is in the pictures, so tell them.** He says out loud when he starts, every app shows "Recording" while it runs, and anyone who can
  give him commands can stop it. Only the owner can start one, or see and delete what is kept. Claude can't do any of it.
- **Everything stays on the Pi**, in the `recordings` folder. It is never put in git or copied by a deploy.
- **It can't fill the card:** he stops at 2000 MB in all, or when less than 1000 MB is free. Change that, the picture rate and the times under `[record]`
  in `config.local.toml`.

To copy recordings to another computer, run this on that computer (with Bob's address):

```bash
rsync -av adam@BOB:bob/recordings/ ./bob-recordings/
```

**What is in a recording:** `info.json` (when, how long, why it ended, what the camera sees and the least power the motors need), the pictures, and `frames.jsonl` with one line per picture:

| Field | Meaning |
|---|---|
| `t` | seconds since the recording started |
| `file` | the picture |
| `left`, `right`, `strafe` | what the wheels were told, -1 to 1, before the speed cap |
| `cap` | the speed cap at that moment |
| `by` | who was steering: `hand`, `self` (he drove himself, manual 37), `claude`, `follow`, `goto`, `dance`... (empty = rolling to a stop) |
| `dist` | the distance sensor in cm, or `null` |
| `suggested` | only while self-driving is on: how it would steer, and for Memory also where he thought he was and why he would stop |

For teaching a model, use your own driving (`"by": "hand"`): slow, smooth, several times along the same route, in different light.

## Real-Pi checklist

1. `/wheels` matches your wiring and shows no PROBLEM.
2. `/wheels test go`, propped up: each wheel it names is the one that turns, forward first. Try `/stop` halfway.
3. `/record on 1`, drive around, `/record`: there are pictures, and the app showed "Recording".
4. Copy it to the Mac and check that a few pictures match their steering.
5. From a friend's phone: they can stop a recording but not start one.
