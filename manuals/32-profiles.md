# Manual 32: Profiles (what each person may do)

One Bob, shared by you and your friends, with a **profile per person**: which commands and features they may use, how fast they may drive him,
whether they may talk to Claude, and how Claude behaves for them (model, effort, a daily budget, their own API key, and notes about them).
**You (the owner, the account Bob runs as) are never limited.** Permanent things (pins, wheel inversion, trims, the wheel set-up) are not in
profiles at all: they stay the same for everyone.

> **Status:** built and tested with pretend hardware, on Python and in the app (the app's decisions are checked word for word against Bob's).
> Not yet tried with real friends on a real Bob.

## Setting it up

1. On the Pi, in the Bob folder: `cp profiles.example.toml profiles.toml`, then edit `profiles.toml` (`nano profiles.toml`).
2. In Bob's console: `/profile reload`. It says how many people it read, or exactly what is wrong.
3. `/profile` lists everyone; `/profile kai` shows one person. Anyone can type `/me` to see their own.

`profiles.toml` stays on the Pi: `./deploy.sh` never copies it and it never goes into git.

```toml
[everyone]                        # anyone without a section of their own
deny = ["shutdown", "set", "calibrate"]
max_speed = 0.6

[person.kai]                      # only what is different from [everyone]
max_speed = 0.35
deny = ["shutdown", "set", "calibrate", "music"]
claude_model = "haiku"
daily_usd = 0.50
api_key = "ANTHROPIC_API_KEY_KAI"
about = "Kai is 9 and loves dinosaurs."
goal = "Play hide and seek."
```

**Who is who:** a person's name is their Pi login (shared console), or the name their app device was paired for (`/pair kai`, manual 25),
or the name after `TOKEN_` for a dashboard token. Upper or lower case doesn't matter.

## The settings

| Setting | What it does | Default |
|---|---|---|
| `commands` | what they may use: a list of words (below), or `["*"]` for everything their role already allows | `["*"]` |
| `deny` | taken away again; wins over `commands` | none |
| `max_speed` | 0 to 1: a ceiling **under** Bob's own `/speed` cap, for their driving and for Claude's while he answers them. It can only make him slower | `1` (no extra limit) |
| `chat` | may they talk to Claude (typing, `/ask`, the app's chat box) | `true` |
| `claude_model` | `haiku`, `sonnet`, `opus` or a model id, while Claude answers them | Bob's own |
| `claude_effort` | `low` ... `max` | Bob's own |
| `daily_usd` | their Claude spending per day; when it's used up Claude tells them kindly and isn't called | `0` (no limit) |
| `api_key` | the **name** of a secret in the vault holding their own Anthropic key, so their chats are billed to it (manual 33). If it's missing, Claude tells them, and your key is **not** used instead | Bob's own key |
| `about` | told to Claude when he answers them (one paragraph) | none |
| `goal` | what Claude should aim for while talking with them | none |

**The words in `commands` and `deny`:** any console command without its slash (`dance`, `color`, `music`, `sleep`, `shutdown`, `set`...), plus
- `drive`: driving by hand (the app's stick, W A S D, `/fwd` `/back` `/left` `/right` `/move` `/strafe` `/drive`, Bluetooth), **and** Claude
  moving while he answers them;
- `follow` (with `/find`), `lights` (that is `/home`), `goto`, `music`, `radio`, `recall`: the command **and** Claude's matching tool while he
  answers them. Other names of a command count too: `face` also covers `/faces`.

The emergency stop, `/help` and `/me` always work for everyone.

## How it behaves

- A refused command says so plainly: `/music isn't allowed for kai (their profile, manual 32)`.
- **Claude answering someone** uses their profile: when Kai says something, that tick uses Kai's model, effort, key and budget, Claude is told
  Kai's `about` and `goal`, and the tools Kai may not use answer "blocked" (Claude is told to say so kindly). Ticks with nobody speaking use Bob's own settings.
- **The app** asks Bob what its person may do (`/api/v1/me`) and hides the switches they can't use, says when driving or chatting is off, and
  shows "You are Kai" on the More page. Bob checks every command anyway: hiding is only so the screen makes sense.
- **A broken `profiles.toml` fails safe:** until it is fixed, everyone except you can only use the emergency stop. `/check` and the log say why.
- **You don't follow `[everyone]`.** Its notes, model and key are for guests; only your own section counts for you.
- The voice (the microphone), the Xbox controller, the micro:bit and the local console count as the owner.

## Real-Pi checklist

1. Make a profile for a friend's app device with `max_speed = 0.3` and `deny = ["music"]`; `/profile reload`.
2. On their phone: the More page says "You are ..."; driving is slower than yours; `/music` in the chat says it isn't allowed.
3. Set `chat = false`: the app's chat box says chatting is off.
4. Give them `daily_usd = 0.01`, talk to Bob from their phone twice: the second time Bob says the budget is used up.
5. Break the file on purpose (a missing quote), `/profile reload`: they can only stop Bob; fix it and reload.

## No shared key: everyone uses their own

If you don't want one Anthropic key paying for everybody, add this to `profiles.toml`:

```toml
[claude]
per_person_keys_only = true
```

Then:

- A person's chats use **their own** key: the secret named in their `api_key`, or `ANTHROPIC_API_KEY_` plus their name in capitals (Kai: `ANTHROPIC_API_KEY_KAI`). Set it with `python3 vault.py set ANTHROPIC_API_KEY_KAI` (manual 33).
- Bob's own thinking, when nobody is talking to him, uses **your** key (`ANTHROPIC_API_KEY_` plus your Pi login in capitals). With no key for you he stays quiet instead of thinking.
- The shared `ANTHROPIC_API_KEY` is never used, and a friend with no key is told to ask you.
- If a friend's key is refused, only that friend's chats stop (Bob tells them); if yours is refused, Bob's AI pauses and the log names the secret to replace.
- `/check` shows whether your own key is in place.

## Managing it from the app (Manage Bob)

You can also do all of this in the Bob app, without editing a file. As the **owner**, open **More, Manage Bob**:

- **People:** everyone with a profile, plus "Everyone else" (what people with no profile get). Tap one to switch features on and off, set a
  top speed, allow or stop talking to Claude, pick the Claude model and effort, set a daily budget, and write "about" and "goal" notes.
  **Add a person** creates a profile; **Remove this profile** deletes it. The "Everyone uses their own Claude key" switch is the
  `per_person_keys_only` setting above.
- **Settings:** the same live settings `/set` changes (manual 15): tap one to change it. They apply at once and are kept for next time.
  Wheel inversion, pins, speed caps and move times are **not** here, on purpose: they stay in `config.local.toml` on the Pi.
- **Devices:** paired devices (make one a shared tablet, or remove it), **Pair a person** and **Pair a shared tablet** (shows the code
  to type into the other device), and who has a tablet PIN (with **Clear PIN**).

How it stays safe:

- **Only the owner.** Bob checks who is asking on every call, so a friend who somehow opened the screen could change nothing. On a shared
  tablet it only works switched in as the owner. Claude has no way to reach any of it.
- **Checked before it is saved.** Bob writes your change beside the real file, loads it with his own rules, and only swaps it in if it is
  fine. A bad value is refused with the reason and nothing changes. The file before the save is kept as `profiles.toml.bak`.
- **It won't undo someone else's change.** If the file was edited on the Pi, or saved from another screen, since you opened the page, Bob
  refuses and tells you what to do.
- **If the file is broken,** the app can't show what was in it. Saving asks first, because anyone's limits that aren't shown are lost, and keeps
  the broken file as `profiles.toml.broken`.
- **Comments in `profiles.toml` are not kept** when the app saves it (the app rewrites the file). Keep notes in the "about" box, or in the
  `.bak` copy. If you like hand-editing the file, you still can: `/profile reload` picks it up.
- **A person's section holds only what makes them different** from "Everyone else", so changing everyone's setting later still reaches them.
- **Claude keys are not typed into the app.** Store them on the Pi with `python3 vault.py set ANTHROPIC_API_KEY_NAME` (manual 33); the app
  shows the name each person's key goes under.
