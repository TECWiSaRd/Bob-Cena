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
- `follow`, `goto`, `music`, `lights`, `radio`, `recall`: the command **and** Claude's matching tool while he answers them.

The emergency stop, `/help` and `/me` always work for everyone.

## How it behaves

- A refused command says so plainly: `/music isn't allowed for kai (their profile, manual 32)`.
- **Claude answering someone** uses their profile: when Kai says something, that tick uses Kai's model, effort, key and budget, Claude is told
  Kai's `about` and `goal`, and the tools Kai may not use answer "blocked" (Claude is told to say so kindly). Ticks with nobody speaking use Bob's own settings.
- **The app** asks Bob what its person may do (`/api/v1/me`) and hides the switches they can't use, says when driving or chatting is off, and
  shows "You are Kai" on the More page. Bob checks every command anyway: hiding is only so the screen makes sense.
- **A broken `profiles.toml` fails safe:** until it is fixed, everyone except you can only use the emergency stop. `/check` and the log say why.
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
