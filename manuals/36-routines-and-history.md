# Manual 36: Routines, and the activity history

> **Status:** a routine ran on time on the real Bob, and the history showed it (22 December 2026). The clocks changing, restarts and a clock that jumps
> were tested in simulation. **Nobody has heard a routine speak through the speaker yet.**

## Routines

A routine is something Bob does by himself at a set time: "every weekday at 7:30, say good morning and start the music", or "every night at
21:30, go into sleep mode".

**In the app:** More, Manage Bob, **Routines**. Add a routine, give it a name and a time, pick the days, and choose what he does. "What would it
do?" shows the commands without doing anything; "Run it now" does it for real.

**On the console:**

```
/routines                                                       list them, with when each runs next
/routine add Good morning at 7:30 weekdays do say Good morning!; music play
/routine add Bedtime at 21:30 daily do sleep on
/routine test good morning                                      what it would do (nothing happens)
/routine run good morning                                       do it now
/routine off good morning      /routine on good morning         /routine delete good morning
```

Days can be `daily`, `weekdays`, `weekends`, or a list like `mon,wed,fri`.

**What a routine can do:**

| Action | Example | Runs |
|---|---|---|
| say | `say Good morning!` | `/say` |
| music | `music play` (or pause, next, previous) | `/music` |
| sleep | `sleep on` (or off, auto) | `/sleep` |
| pause | `pause` | `/pause` (the AI stops thinking) |
| goal | `goal Keep an eye on the cat` | `/goal` |
| lights | `lights on` (or off) | `/home` (manual 18) |

**Nothing that moves him.** Going to a room on a schedule waits for armed missions (Room Intelligence, planned). Each action runs as your own
console command, so every usual limit applies, and only you can make or change routines. Claude can't see or change them.

**Times and missed routines**

- Times are in the Pi's time zone (`timedatectl` shows it), or `[routines] timezone` in `config.local.toml`, like `"America/Los_Angeles"`.
- **A routine is never run late.** If Bob was off, restarting, or busy for more than two minutes when it was due, it is skipped and the history
  says so. Restarting Bob never repeats one that already ran.
- The Pi has no clock battery, so its clock can jump just after it starts. When it jumps, nothing due in between is run.
- When the clocks go forward an hour, a time that doesn't exist that night (say 02:30) runs at 03:30. When they go back, it runs once.

## The activity history

Bob keeps a record of things you'd want to look back on: routines that ran or were skipped, profile changes, paired and removed devices, people
switching in on a shared tablet (and too many wrong PINs), owner commands such as `/set`, `/update` and `/speed`, alerts that were sent, and every
emergency stop.

```
/history                       the latest
/history kai                   with "kai" in it
/history kind:tablet           only one kind: routine, profile, device, tablet, owner, alert, safety
/history kai since:2d          the last two days (or 30m, 6h)
```

In the app: More, Manage Bob, **History**, with a search box and a button for each kind.

- **It is always on, owner only, and stays on the Pi** (`logs/history`, never in git or copied by a deploy). Claude can't read it.
- **It never keeps a secret:** no PINs, pairing codes or keys, just who did what.
- **It can't fill the card:** it keeps about the last 2 MB, many thousands of lines, and drops the oldest.

This is separate from the timeline (manual 21), which records everything Bob sees and does for tuning, and is off unless you turn it on.

## Real-Pi checklist

1. `/routine add Test at HH:MM do say It works` with a time two minutes from now. He says it on time, once.
2. Restart Bob just after it ran: it doesn't run again. Restart him a minute before it is due and let the time pass while he starts: it is
   skipped, and `/history kind:routine` says why.
3. Make one in the app, use "What would it do?", then "Run it now".
4. `/history`: your `/routine` changes and the emergency stops are there.
