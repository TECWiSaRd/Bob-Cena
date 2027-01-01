# Manual 37: Self-driving

> **Status:** an experiment, and off until you switch it on. On 2026-12-31 the real Bob drove himself along a recorded way of 9 seconds on carpet, once.
> Everything else here was tested in simulation only, route tags too. Stand right next to him.

Drive Bob along a way once while he records it. After that he can look through his camera and work out how to go the same way again. The app shows
what he would do. If you allow it, he also does it, **for as long as you hold a button**.

Three things can find the way, and you can switch between them in the app at any moment:

| | Memory | GNM | ViNT |
|---|---|---|---|
| What it is | Bob himself, comparing what he sees with the pictures of your drive | an AI model on another computer | a bigger one |
| Can it drive him? | yes, while you hold the button | no, it only suggests | no, it only suggests |
| Needs another computer | no | yes | yes |
| Time for one picture | about 65 ms on Bob's Pi 4 (12 of them for the tags) | about 14 ms on a ThinkCentre M720q | about 64 ms there |

Memory is the one to use. In a simulation made from one of Bob's own recordings, GNM and ViNT steered too weakly and usually left the way within 20
seconds, and Memory followed it to the end. They are still there to compare with.

## What he can and can't do

- He goes along **one way you drove**, forward, from its start to its end. He can't make up a way of his own, or choose a room to go to.
- He steers back to the line when he drifts off it, and learns how your floor turns him while he drives.
- He stops by himself when he doesn't recognise the place, when something new stands in front of him, when his wheels turn but he isn't getting
  anywhere, and at the end.
- He also stops where there is too little to see: in the dark, or with only a bare wall in front of him.
- **He can miss things.** In simulation he noticed 188 of 192 new things in his way. The other four were lower than his camera, about 5 inches
  tall, and he ran into them. A shoe, a cable, a toy, a pet or the edge of a stair may not stop him. **You are the one who watches the floor.**
- Don't use it near stairs, or near small children and pets.

## Setting it up, once

Put this in `config.local.toml` on Bob, and restart him:

```toml
[selfdrive]
enabled = true
steer = true       # leave this out to see suggestions only
```

`steer` can only be changed in that file, not from the app. How fast he goes is `pace`: 0.6 of the speed cap, unless you change it (0.2 to 1). He never goes faster than you did when you recorded the way.

## The first time, step by step

1. **Record the way.** `/record on`, drive him along it once, `/record off` (manual 35). Go steadily and forward, with gentle turns, and start and end
   where he should. A bit of tape on the floor marks the start.
2. **In the app**, on the Drive page, under **Self-driving**: choose that recording and pick **Memory**. Under it you see whether it is a good route
   (see below). If it is, switch it on. He needs a second or two to learn the way.
3. **Put him back at the start**, facing the same way, within about 2 inches of where he was.
4. **Drive him along it by hand first**, and watch the arrow. It should point the way you are steering, and the place on the route should count up. If
   he often says that he doesn't recognise the place, record the way again before you go on.
5. **Now let him.** Put him back at the start and switch **AI** thinking off (two can't steer at once). Stand next to him, and hold **Hold to let him
   drive**. Let go, and he stops.

Try the stops early on: let go halfway, press the emergency stop, and put a big box in his way.

The same from the console, except the button:

```
/selfdrive                             what it is doing, and the latest suggestion
/selfdrive route 2026-12-20_101500     use that recording as the route (none = forget it)
/selfdrive model memory                or gnm, or vint; he remembers it
/selfdrive on                          and off
/selfdrive check                       is it a good route? (or: /selfdrive check 2026-12-20_101500)
```

## Several drives along the same way

With one recording he knows the way only from close to the line you drove. So record the same way two or three times more: once again along the middle, once
about 2 to 3 inches further left, and once as much further right. Start at the same tape mark each time, a little to the side of it.

Then choose the drive down the middle as the route and switch him on. He looks through his newest recordings by himself and uses those that go the same way.
That takes him a few seconds for each; the app then says "He knows this way from 3 drives", and his log names them. Drives that went another way are left alone.

- He still follows the drive you chose. The others only help him to know where he is.
- Something that stood in the way in one of the other drives still counts as new, and he stops for it.
- Much further to the side than 3 inches is no use: he can't tell well enough how far beside the line that was, so he leaves it out.
- In simulation, starting 5 inches beside the line, he reached the end 31 times of 36 with three drives, and 25 times of 36 with one.
- `extra_drives` in `[selfdrive]` is how many he may use (4; 0 = only the route itself).

## Route tags: printed signs that say where he is

From pictures alone he can hardly tell how far beside the line he is. A printed square of a known size tells him to within about an inch. You don't have to
measure where you put them: the drive you record sees them too. **They only have to stay where they are.**

1. **Print three or four**, on Letter paper, at 100% ("actual size", not "fit to page"). On Bob, in his folder:

   ```bash
   .venv/bin/python tag_tools.py route 100 101 102 103
   ```

   The sheets are in the folder `tags`. The black square is 15 cm (5.9 inches) wide. Use each number only once in the house. Room tags (manual 19) are
   something else: they have numbers below 100.
2. **Put them up along the way**, flat, the whole white sheet, with the middle about as high as his camera:
   - so that they face him as he comes, on the front of furniture or on a wall ahead of him. A wall he drives along shows him a tag only from the side
   - about 1 to 2 feet to the side of the line, never in his way
   - one about every 2 feet, and one he can see from the start, about 3 feet ahead. He can read them from about 2 to 5 feet away, and while he turns
     quickly only from about 3
3. **Then record the way**, or record it again. A drive from before the tags went up doesn't know them.
4. The route check names the tags it saw: "route tags: 100, 101, 102, in view at 12 of 17 places".

- **If a tag is moved** by a foot or so, he usually notices, leaves it out, and the app says which one. One that was moved by 6 inches or less can lead him
  just as far beside the line before he stops. So if one falls down or you move the furniture it is on, record the way again.
- They help him find his place. They don't replace your eyes: he looks for things in his way as before.
- Printed at another size? Put the width of the black square in `config.local.toml`: `tag_cm = 12` under `[selfdrive]`. 0 = he doesn't look for tags.
- In simulation, in eight made-up rooms with tags about every 2 feet: starting 5 inches beside the line, he reached the end 15 times of 16 with tags, and
  8 times of 16 without.

## Is it a good route?

After every recording Bob looks through his pictures and tells you if the drive would make a good route. It takes him about a fifth of the time you
drove. He names the weak places with the same numbers that count up in the app while he drives:

| What he says | What it means |
|---|---|
| **good** | nothing in the recording would get him lost |
| **usable** | he should manage, but watch him in the places he names |
| **record again** | he would probably stop or go wrong there. You can still try it |

What he looks for:

- **Dark places and bare walls.** With nothing to see, he can't tell where he is.
- **Turning on the spot.** He can only make gentle turns by himself, so take corners in a wide bend.
- **Backing up.** By himself he only goes forward.
- **The view changing all at once**, because of a fast turn or something in front of the camera.
- **A view that changes too quickly**, because of fast driving or things very close to the camera. He then has to be close to the same spot to know those places. This is only a caution.
- **A start that looks like another place** on the way.

He can only judge the recording. "Good" doesn't mean the floor is clear, and it says nothing about what has changed in the room since. The limits were
set with made-up rooms and a few real drives, so trust your own eyes first.

## When he stops by himself

The app says why, and a phone buzzes. That press is over then: **he never sets off again by himself**, even if the reason has gone. Let go, and press again.

| What it says | What to do |
|---|---|
| he can't see enough here to know where he is | switch a light on. If it is a bare wall, put something in his view and record the way again |
| he doesn't recognise this place | put him back on the way, facing along it. A few centimetres or a few degrees off is fine. If it keeps happening there, the light or the furniture has changed: record the way again |
| something ahead looks different from the drive he remembers | look what it is. Move it, or drive him past it by hand. If it is there to stay, record the way again |
| the wheels are on but he isn't getting anywhere | he is stuck on something, or the battery is low |
| this is the end of the route | he is there |
| he can't see anything at the moment | check that the camera is on (manual 07) |
| Claude is awake, and two can't steer at once | switch AI off in the app, or `/pause` |
| the connection was gone for a moment | press again; if it happens often, get closer to the Wi-Fi |
| somebody stopped him, or somebody took over the driving | ask them first |

## Everything that stops him

- **Letting go.** Leaving the page or the app counts too. If the phone loses its connection, he stops within half a second.
- The **emergency stop**, from anywhere, and anybody touching a stick, a controller or the arrow keys.
- `/pause`, `/selfdrive off` and `/motion off`.
- Your voice does **not** stop him: he is deaf while his wheels turn (manual 16).

The speed cap, the distance sensor (if he has one) and each person's profile count here just as when somebody drives him by hand. Somebody whose profile
doesn't let them drive has no button.

## Which is best on your floor?

Record the same way **twice**, copy both recordings to a computer (manual 35 shows how) together with Bob's `driver` folder, and run this in the folder
that holds it:

```bash
python -m pip install -r driver/requirements.txt
python -m driver compare THE-SECOND-DRIVE THE-FIRST-DRIVE
```

The table shows how often each one turned the same way as you did, whether it went straight when you did, whether it found the end, and, for Memory, how
often he would have stopped. Bends matter: a drive that is nearly all straight says little. GNM and ViNT are left out until you fetch them (below).

If you record while he drives himself, each picture also keeps where he thought he was and what he wanted to do. That is the best way to find out why he
stopped.

## GNM and ViNT, on another computer

They are too heavy for the Pi. On Windows, Mac or Linux with Python 3.12 or newer, copy Bob's `driver` folder there. In the folder that holds it:

```bash
python -m pip install -r driver/requirements.txt
python -m driver get-models
python -m driver pair BOBS-ADDRESS:8443
python -m driver run
```

`pair` asks for a code. Get it by typing `/pair driver` on Bob's console, and type it into the other computer yourself. It is good for five minutes and
for one computer. The very first `run` can take some minutes while the graphics chip gets ready. Then pick GNM or ViNT in the app: the arrow shows which
way it would have gone.

That computer may look and suggest, nothing else. Bob refuses everything else it asks: driving, commands, settings, even stopping him. Take it away again
with `/devices remove NAME`.

| What you see | What to do |
|---|---|
| "No driving computer is connected" | start `python -m driver run` there, and check it reaches Bob's address |
| "Waiting for a suggestion..." | it needs a second or two of pictures first; check the camera is on |
| "whoever answered there is not the Bob this computer was paired with" | Bob's certificate changed: pair again, but only if you know why it changed |

## Good to know

- **Who sees the pictures:** with Memory, nobody: nothing leaves Bob. With GNM or ViNT, the other computer gets what the camera sees and the pictures of
  the route while it is on. It keeps them in its memory only.
- **Only the owner** can set it up and switch it on. Anyone can switch it off, and anyone who may drive can hold the button. It is always off after Bob
  restarts. Claude has nothing to do with it.
- **A new camera, or one that was moved, means recording the way again.** `fov_deg` under `[camera]` has to be about right as well.
- **Light:** a darker or lighter picture didn't bother him in simulation. Real evenings and sunny floors haven't been tried.
- What he sees counts for under a second (`expire_s`), measured from when the picture was taken. After that he stops.

GNM and ViNT were made at UC Berkeley ([their project](https://github.com/robodhruv/visualnav-transformer), MIT licence). The converted files come from
[the authors of a 2026 test with other robots](https://arxiv.org/html/2603.25937) ([files](https://huggingface.co/LearningMae/vnm_zeroshot_eval)), and the
program checks they are exactly the ones used here.
