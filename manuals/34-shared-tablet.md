# Manual 34: A shared tablet (one dashboard, everyone's profile)

A tablet on the kitchen counter that everybody uses to control Bob. It belongs to nobody: it opens on a **lock screen** that asks
"Who's using Bob?". You tap your name and type your PIN, and the tablet then acts as **you**: your profile (manual 32), your speed limit,
your Claude key. After a few minutes with nobody touching it, or when you tap **Lock**, it goes back to the lock screen.

> **Status:** the PINs, and locking by itself when nobody uses it, work on a real tablet with the real Bob (22 December 2026). The rest is tested
> in simulation: the PINs, sessions and API against the real server code, and the app against the real Python server.

## Setting it up

1. **Pair the tablet as shared.** On Bob's console (owner only):

   ```
   /pair shared
   ```

   In the Bob app on the tablet, choose Add Bob and enter the code. (A device that's already paired can become shared instead:
   `/devices share NAME on`. `/devices share NAME off` makes it personal again; if it was paired as a shared tablet it is then nobody's, so say whose it is:
   `/devices claim NAME for PERSON`.)

2. **Give people PINs** (4 to 8 digits). Each person sets their own:
   - on **their own** phone or computer, in the Bob app: **More, Tablet PIN**; or
   - on the tablet, once switched in: **More, Tablet PIN** (changing a PIN always needs the old one).

   The owner can also set anyone's PIN on the Pi (it asks for the PIN without showing it):

   ```bash
   cd ~/bob
   python3 pins.py set Kai
   python3 pins.py list
   ```

   PINs are never typed into Bob's console, because they would show there.

3. Everyone with a PIN appears on the lock screen.

## Using it

- **Switch in:** tap your name, then type your PIN. The tablet shows your name at the top right.
- **Lock:** tap **your name · Lock** (or More, Switch person). It also locks by itself after **5 minutes** with nobody touching it. Change
  the time with `tablet_lock_minutes` under `[stream]` in `config.local.toml`.
- **The emergency stop is always on screen**, even when locked. While locked, it's the only thing the tablet can do.
- Restarting Bob locks every tablet.

## Nicknames

In the app, **More, Your name** sets a **nickname**: the name the app shows for you in the greeting, on the lock screen and next to Lock.
Leave it empty to go back to your real name. It is kept **on Bob** (`nicknames.json`, never in git), so it follows you to every device and
to the shared tablet.

It only changes what is **shown**. Bob still knows you by your real name for your profile, limits and Claude key, in the log and in `/devices`,
so a nickname can't make you someone else. The owner can see them with `/nick` and remove one with `/nick NAME clear`.

## Managing people and tablets from the app

The owner can pair tablets and people, make a device shared, and clear PINs from **More, Manage Bob, Devices** (manual 32). On a shared
tablet that only works while switched in as the owner.

## Keeping it safe

| What | How |
|---|---|
| PINs | stored only as a salted scrypt hash in `pins.json` (never in git, never copied by `deploy.sh`) |
| Guessing | 5 wrong PINs lock that person out of every tablet for 5 minutes; Bob's usual lockout for the tablet's address applies too |
| Sessions | kept in Bob's memory only, tied to that one tablet, and ended after the idle time even if the app is closed |
| Locked tablet | only Bob's state, the list of names, and the emergency stop; no camera, no commands, no driving (a drive request just stops the wheels) |
| Your PIN cleared | `/pin clear NAME` (owner) removes it and locks any tablet that person is switched in on |
| Claude | has no way to see, set or use PINs, or to switch the tablet |

A shared tablet can't use Bluetooth control (manual 31), because a Bluetooth message can't say who is switched in. Making a device shared
takes its Bluetooth key away.

When it locks, anything left open (Manage Bob, a pairing code) closes too. If it can't reach Bob it stays on the lock screen and says so.

A 4-digit PIN keeps the kids off your profile. It does not protect against someone determined who watches you type it. **Your own profile
(the owner) has no limits**, so give it a longer PIN, and think about whether to switch in as the owner on a shared tablet at all.

## Commands

| Command | Who | What |
|---|---|---|
| `/pair shared` | owner | a pairing code for a shared tablet |
| `/devices share NAME on\|off` | owner | make a paired device shared, or personal again |
| `/pin` | owner | who has a PIN |
| `/pin clear NAME` | owner | remove someone's PIN (and lock tablets they are on) |
| `/nick`, `/nick NAME clear` | owner | list the nicknames people chose, or remove one |
| `python3 pins.py set\|clear\|list` | on the Pi | set a PIN (asked for privately), remove one, list them |
