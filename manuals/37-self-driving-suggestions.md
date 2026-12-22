# Manual 37: Self-driving suggestions

> **Status:** an experiment, and off until you switch it on. The driver program was tested on the M720q with the real models and a pretend Bob with
> made-up pictures. **Not yet tried on the real Bob**, so nobody knows yet how well it steers. It only suggests: **it can't move him.**

Another computer looks through Bob's camera and says how it would steer along a route you drove once. The app shows what it says, so you can see
whether it is any good before anything like this is ever allowed near the wheels.

The thinking is too heavy for the Pi, so it runs on a computer with more power (Adam's is a ThinkCentre M720q). Two models can do it, and you can
switch between them at any moment:

| | GNM | ViNT |
|---|---|---|
| Time to answer on the M720q (250 ms is fast enough) | about 14 ms | about 64 ms |
| Crashes in a cluttered 28 m office loop, in a [2026 test on another robot](https://arxiv.org/html/2603.25937) | 5 of 10 runs | 1 of 10 runs |
| Crashes in a short corridor, same test | 0 of 3 | 0 of 3 |

Neither has been tried on Bob, and neither is good at avoiding things: they follow a way they were shown.

## Setting it up, once

**On Bob**, put this in `config.local.toml` and restart him:

```toml
[selfdrive]
enabled = true
```

**On the driving computer** (Windows, Mac or Linux, with Python 3.12 or newer), copy Bob's `driver` folder there. In the folder that holds it:

```bash
python -m pip install -r driver/requirements.txt
python -m driver get-models
python -m driver pair BOBS-ADDRESS:8443
```

The last one asks for a code. Get it by typing `/pair driver` on Bob's console, and type it into the driving computer yourself. It is good for five
minutes and for one computer.

## Using it

1. **Record the way.** `/record on`, drive him along it once, `/record off` (manual 35). Drive steadily, forward, with gentle turns.
2. **Start the program** on the driving computer: `python -m driver run`. The very first start can take some minutes while the graphics chip gets ready.
3. **In the app**, on the Drive page, under **Self-driving suggestions**: choose the recording as the route, pick GNM or ViNT, and switch it on.
4. Put Bob at the start of the route and **drive him along it yourself**. The arrow shows which way the model would have gone.

The same from the console:

```
/selfdrive                             what it is doing, and the latest suggestion
/selfdrive route 2026-12-20_101500     use that recording as the route (none = forget it)
/selfdrive model vint                  or gnm; he remembers it
/selfdrive on                          and off
```

## Which model is better on your floor?

Record the same way **twice**. Copy both recordings to the driving computer (manual 35 shows how), then:

```bash
python -m driver compare THE-SECOND-DRIVE THE-FIRST-DRIVE
```

The table shows how often each model turned the same way as you did, whether it went straight when you did, and whether it found the end. Bends matter:
a drive that is nearly all straight says little. If you record while suggestions are on, each picture also keeps what was suggested.

## Good to know

- **Who sees the pictures:** while it is on, the driving computer gets what the camera sees and the pictures of the route. It keeps them in its memory
  only, and forgets the route when you switch it off. Switched off, Bob gives it nothing.
- **Only the owner** can set it up and switch it on. Anyone can switch it off. It is always off after Bob restarts. Claude has nothing to do with it.
- **What the driving computer may do:** look, and suggest. Bob refuses everything else it asks: driving, commands, settings, even stopping him.
  Take it away again with `/devices remove NAME`.
- **A suggestion lasts under a second** (`expire_s`), counted from when the picture was taken.
- **The camera matters.** These models were made with wide-angle cameras. A camera that sees less makes it harder for them to know where they are.

| What you see | What to do |
|---|---|
| "No driving computer is connected" | start `python -m driver run` there, and check it reaches Bob's address |
| "Waiting for a suggestion..." | it needs a second or two of pictures first; check the camera is on |
| "whoever answered there is not the Bob this computer was paired with" | Bob's certificate changed: pair again, but only if you know why it changed |
| The place on the route hardly moves | start nearer the beginning of the route, facing the same way; the light should be much as it was |

GNM and ViNT were made at UC Berkeley ([their project](https://github.com/robodhruv/visualnav-transformer), MIT licence). The converted files come from
[the authors of the 2026 test](https://huggingface.co/LearningMae/vnm_zeroshot_eval), and the program checks they are exactly the ones used here.
