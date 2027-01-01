# CLAUDE.md: Bob (Claude-driven Raspberry Pi robot)

Read this first. It is the working memory for this repository: what Bob is, how the code is laid out, how to test and ship it, the
decisions already made, and what is and is not verified. Keep it current when something here changes.

## What this is

**Bob** is a small robot (Raspberry Pi 4B, DC motors on a TB6612FNG, camera, mic, speaker, optional HC-SR04 distance sensor, Xbox
controller, Bluetooth speaker) whose mind is a Claude model. A Python program on the Pi (`bob.py`) runs a "tick" loop: take a camera
picture, build a status report, call Claude with tools (drive, speak, look, remember, radio, music, lights, go to a room...), run what it
asks, repeat. People talk to him by voice, console, a shared console, a phone-style web dashboard and the **Bob app** (`app/`, Flutter,
Mac and Android).

- Owner: Adam (the Pi account Bob runs as is `adam`; Mac at `/Users/Adam/Documents/Bob Cena`; the Pi is reachable as `bob`).
- Repo: `github.com/TECWiSaRd/Bob-Cena` (GitHub reports it PUBLIC, so release downloads and the releases API need no login) (branch `main`; `self-driving` is `main` plus the 27.0 experiment, so every change goes to both). Releases: `26.10`, `26.10.1` ("Hindsight"), `26.11` ("Wide Awake", 2026-11-07), `26.12` ("House Rules", 2026-12-29); old tag `1.0.0`. **Next: Room Intelligence (`temp/ROADMAP.md`).**
- Friends share one Bob across houses (some with Home Assistant, some without). Another robot, **John**, is a friend's; they talk over a signed radio.
- No licence file on purpose ("no licence for now").

**App updates:** More, App updates checks GitHub's latest release (`app_update.dart`; `appVersion` must equal `pubspec.yaml`'s version and
`version.py`'s `__version__`; a test checks pubspec) and installs it itself (26.12: in-app download, checksum check; Android hands the APK to the system installer, the Mac app runs with the sandbox OFF by the owner's decision and swaps itself via a detached shell script). (Android
CI builds are signed with the fixed release key from the `BOB_KEY*` GitHub secrets (kept in `~/.bob-signing/` on the owner's Mac: never in the repo, never lose it) and a rising build number, so APKs update in place. 26.11 itself used a throw-away key).

**Releasing** (ask the owner first): set the version in those three files, run all the tests, push, build `main` by hand (`gh workflow run
build-app.yml --ref main`, about 16 minutes) and check the files (version, signing key, the Mac app's signature). Then `gh release create NN.N
Bob-android.apk Bob-mac.zip --target main --title "NN.N: Name" --notes-file ...`. Publishing starts the same build again, which would swap the files for new ones
later: cancel it, or an app that has already read the old checksum refuses the update. When GitHub has no free Mac machine it cancels that job after 15 minutes: ask again with
`gh run rerun ID --failed`.

On Android the download lands in the app's code cache, which can't be shared, so `MainActivity.kt` moves it to `cache/updates/` for Android's installer. The Dart
tests use a pretend installer: try a change to this on a real or virtual Android 7 and a new one (both were broken until 2026-12-29).

**Wiki:** the GitHub wiki is generated from `manuals/` by `tools/make_wiki.py` (published by `.github/workflows/wiki.yml` on every push to
main). Edit the manuals, never the generated wiki pages; hand-made wiki pages and uploads are left alone. A dead link in a manual stops the build.

## Rules that matter most

1. **Safety limits live in code, never in prompts.** Claude can ask for anything; `hardware.Drive` and the overrides decide. Overrides
   (e-stop, /pause, /motion off, sleep, `/speed` cap, distance-sensor reflex) are checked at *action time*. Claude has **no** tool for
   `/shutdown`, `/update`, `/pair`, `/devices`, `/alerts`, quitting, or anything administrative. Tests assert this ("Claude has no way to ...").
2. **Never claim hardware behaviour is verified.** The owner tests everything on the real Pi themselves. Say "tested in simulation / with
   fakes" until they confirm. Offer a short real-Pi checklist per feature.
3. **Don't commit or push unless asked.** When asked: run the tests first, scan the diff for secrets, then commit with the trailer
   `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` and push to `main`. The owner usually says "commit and push".
4. **Secrets never go in the repo**: `.env`, `certs/`, `devices.json`, `usage.json`, `memory.json`, `people.json`, `tuning.json`,
   `config.local.toml`, `logs/`, `.bob-running`, `temp/` are all gitignored. `.env.example` holds placeholders only.
5. **Do not track `temp/`.** The owner keeps the release plan (`temp/26.11.md`) and the roadmap (`temp/ROADMAP.md`) there on purpose. Don't move them.
6. Match the surrounding code (comment density, naming, idiom). Plain, friendly wording in user-facing text and manuals; the audience is
   the owner and non-expert friends.

## Repository map

Python (top level, stdlib + `anthropic`; hardware libs come from apt on the Pi and are imported lazily so tests run on a Mac):

| File | Role |
|---|---|
| `bob.py` | `Controller` (all `/commands` in `handle()`), `main()`, console `/help`, env/tuning loading, startup order |
| `brain.py` | the Claude tick loop, tools, prompts, `Controls` (operator state), `Memory`, `People`, cost accounting |
| `config.py` / `config.toml` / `config.local.toml` | dataclass defaults, shipped safe defaults, the owner's untracked overrides (read after `config.toml`). Unknown keys/sections raise. |
| `hardware.py` | `Drive` (DC/servo, 4 wheels, mecanum `drive_style` + strafe (manual 29; fakes only), trims, speed cap, estop, reflex), `Camera` (stall guard, watchdog), `Audio` (Piper/espeak) |
| `listen.py` | mic: hands-free/push-to-talk, openWakeWord, faster-whisper, name-mishearing fix ("Mom" to "Bob") |
| `vision.py` / `calibrate.py` / `sensors.py` | follow-me/find-person, turn calibration, distance sensor |
| `home.py` / `tags.py` / `tag_tools.py` | Home Assistant lights, room awareness, AprilTag detection, `/locate`, `/goto` (TagFinder, TagGoer) |
| `stream.py` | HTTP + HTTPS server: MJPEG, web dashboard (`DASH_PAGE`), app API routing, status JSON |
| `appapi.py` / `certs.py` / `bonjour.py` | `/api/v1` handlers, pairing (mutual proofs), device store (hashed tokens), self-signed cert, `_bob._tcp` announcement |
| `access.py` | per-person Wi-Fi-scoped tokens (`TOKEN_NAME`, `WIFI[ssid]=NAME`), lockout |
| `remote.py` / `console.py` | shared console over a unix socket (SO_PEERCRED + groups `bobops`/`bobview`); curses UI; stderr capture |
| `power.py` / `update.py` / `version.py` | two-step `/shutdown`; `/update` from GitHub (git checkout, rollback); code fingerprints |
| `blecodec.py` / `blelink.py` | Bluetooth LE control for the app (manual 31; app side in `app/lib/src/ble_link.dart` + `ble_codec.dart` + `ble_panel.dart` with `universal_ble`; tested against each other over a pipe). Signed messages (HMAC with a per-device key from `POST /api/v1/ble`), 0.4 s drive pulses, open e-stop; `bless` on top of BlueZ. The owner tried it on the real Bob on 2026-12-28: works well (range not measured) |
| `vault.py` | encrypted secrets (AES-GCM, `~/.config/bob/vault.json`), key sealed with `systemd-creds` in `/etc/credstore.encrypted/bob-vault` (+ `ImportCredential=` in bob.service) and a recovery code (scrypt); `vault.secret(name)` (vault, then env); `python3 vault.py migrate|status|list|set|delete|recover|new-recovery-code` (manual 33). Seal/unseal and ImportCredential verified on a real Pi 3 (Lyra); migration with fakes |
| `profiles.py` | per-person profiles from `profiles.toml` (untracked; `[everyone]`, `[person.NAME]`): commands/deny, `max_speed` (lower only), chat, Claude model/effort/daily budget/own API key (vault name), about/goal; `[claude] per_person_keys_only` = no shared key (chats use the speaker's `ANTHROPIC_API_KEY_<NAME>`, Bob's own thinking the owner's); enforced in `Controller.handle`/`manual(by=)`, Claude's tools and speed in `Brain._for_person`; fails closed when broken; app hides via `/api/v1/me` + `AppState.may` (checked word for word against Python) (manual 32) |
| `pins.py` | shared tablets (manual 34): `/pair shared` pairs a device that belongs to nobody (`DeviceStore` `shared`); `PinStore` (scrypt-hashed 4–8 digit PINs in `pins.json`, 5 wrong = 5 min lockout per person, re-read each check so `python3 pins.py set NAME` works live) and `Sessions` (in memory, per device, idle expiry `[stream] tablet_lock_minutes`). API `/people`, `/switch`, `/lock`, `/pin`, header `X-Bob-Session`; a locked tablet gets 423 for everything but status/me/people/switch/lock and `/estop`. App: `lock_screen.dart` (picker + PIN pad), `AppState.locked/tabletPerson/noteActivity` (idle lock), More, Tablet PIN. PINs are never typed into the console |
| `manage_screen.dart` / `profile_form.dart` | the app's **Manage Bob** (owner only): People (edits `profiles.toml` via `Profiles.document()`/`save_document()`: written beside the file, loaded by Bob's own loader, swapped in only if valid, old file kept as `.bak`, comments not kept; `rev` refuses a save over someone else's change; a broken file is kept as `.broken`), Settings (`config.setting_info`, same `parse_setting`/`/set` path; `drive.*` hidden on purpose), Devices (`/devices`, `/pair`, `/pin` commands). API `/api/v1/admin/*` checks `_is_owner` on every call; Claude has no tool for any of it. The editor keeps a person's section to only what differs from "everyone" |
| `wheelcheck.py` | `/wheels` (the pins he expects, with header places, and clashes) and `/wheels test go` (`WheelTest`: one motor at a time through `Drive.start_one`); console only, no Claude tool (manual 35; fakes only) |
| `recorder.py` | `/record` (`DriveRecorder`): pictures + `frames.jsonl` with `Drive.command` in `recordings/` (never in git or deploys), only while moving, size and free-space limits; the owner starts and deletes, anyone may stop (`record` is in `profiles.ALWAYS`); status field `recording`. The first step of the 27.0 self-driving plan; no Claude tool (manual 35; fakes only) |
| `routines.py` | 26.12 phase B: `Routines` from `routines.json` (untracked): time + days + up to 8 safe actions (say, music, sleep, pause, goal, lights: never movement), each run as an owner console command via `Controller.handle`; `[routines] timezone`; never run late (`GRACE_S`), a clock jump reschedules without running (`JUMP_S`), DST-safe; `/routines`, `/routine add NAME at HH:MM [days] do A; B`, test/run/on/off/delete; API `/api/v1/admin/routines`; app Manage Bob, Routines; no Claude tool (manual 36) |
| `selfdrive.py` + `driver/` | 27.0 (branch `self-driving`, manual 37): along a recorded drive (`driver/route.py` thins it), one of three says how to steer: `memory` (`driver/retrace.py`, on the Pi, 5 pictures a second), or `gnm`/`vint` on a driving computer. `SelfDrive` holds on/off (off at start), the route, the latest suggestion (expires in `expire_s`, aged on Bob's own clock) and who holds the button. It is never given `Drive`: **`Controller.self_move` is the only way from it to the wheels** (a test lists every reader of a suggestion), only for `memory`, only with `[selfdrive] steer = true` (settings file only, not live), only while "Hold to let him drive" is held in the app: `{"self": press}` through `driveorder`, so numbered and timed, 0.4 s each. A press that is over stays over, and any stop from anywhere ends it (`Drive.stops` counts them). `/pair driver` makes a `driver` device that `appapi._driving_computer` lets do nothing but `/driver`, `/driver/picture`, `/driver/route`, `/driver/suggest`, `/unpair`. `/selfdrive on|off|model|route` (owner; anyone may switch off; no Claude tool). `python -m driver get-models|pair|run|compare` runs on the other computer (`models.py` follows the makers' navigate.py; OpenVINO at one fixed batch size, since a new size means minutes of compiling). App: `self_drive_card.dart` (`HoldToDrive`) on the Drive page |
| `driver/retrace.py` | how `memory` works: pictures laid out by angle, so turning is a slide sideways. `Eye` compares two of them (how far turned, how alike) and `news()` finds something that wasn't there; `Route` is the recorded drive; `Retracer` keeps his place, how far he is beside the line, and why he should stop (`trouble`: lost, end, stuck, blocked); `Floor` learns how the carpet turns him. The numbers were tuned in simulation, and on 2026-12-31 on three of Bob's recordings: his 640x360 pictures have fine detail the made-up room lacks, so he only knew a place from the very same spot (`SOFT` softens a picture first, `SIZES` tries it a little larger and smaller; softer than 1.5 and wrong places look too much alike; they reach about 0.46 in one room, so `SURE` is 0.5). Judge a change on real recordings too: one drive's pictures against the other's route, and whether he says "lost" where the two ways part. The first time he drove himself, that evening, he turned far too hard and was lost after 1.25 s: he guessed 40 degrees a second for a full difference between the wheels and it is about 104. Now the recorded drive shows it (`Floor.shown_by`), he allows for late pictures (`LATE_S`), goes no faster than the person drove (`pace`), and every press leaves a line "SELF-DRIVE steered" in the log, numbers only. Test with late pictures and grip 104, or the made-up room hides the swinging. Other recordings of the same way help him know the place (`Route.learn_from`, `Seen`, `[selfdrive] extra_drives`; found in the background by `Memory._learn_more`): the chosen drive stays the line he follows, and `news()` looks only at that one, so a chair from another drive is still in his way. He sees only a half to a quarter of how far beside the line he is, so a picture counts only when that was measured (`gauged`); without it he drove beside the line, sure he was on it, and hit things. Change them with `tests/pretend_room.py` (a made-up room with exact geometry), many rooms and starts, and count both unneeded stops and things he runs into |
| `driver/marks.py` | route tags (manual 37): printed AprilTags 36h11, numbers from 100 up (lower ones are room tags, `tags.py`), `[selfdrive] tag_cm`, made with `tag_tools.py route 100 101`. Nobody measures where they hang: `apart()` compares a tag in a route picture with the same tag now and gives cm beside and further on. In `Retracer._with_tags` a tag where it should be adds `TAG` to how alike the place looks; `ASTRAY` limits what it may claim by how alike the pictures are, else it counts as moved (`moved`) and is left out. Never let a tag switch off the look for things in his way (`CLOSE`). 12 ms a picture on the Pi 4 with one threshold window; OpenCV's usual three take 57. Made-up rooms only so far (`tests/test_marks.py`; `pretend_room.Room(wide=640, tags=...)`) |
| `routecheck.py` + `driver/check.py` | is a recorded drive a good route for `memory`? (`/selfdrive check [NAME]`, by itself after a recording and when a route is chosen; status fields `checks`, `check`; also `python -m driver check FOLDER`). A separate `nice` program, so it can't slow a stop; the answer is `check.json` beside the pictures (raise `VERSION` when check.py judges differently). It only advises. Limits set with `tests/pretend_room.py` and two real drives (an ordinary real picture has `View.detail` 0.22 or more, a bare wall about 0.1: below `retrace.LITTLE` he stops, "bare", because he used to feel sure there and wander off) |
| `usbguard.py` + `bob-usb-reset.sh` | the Pi 4's USB fault (everything on USB gone at a cold start, 2026-12-22 and 12-28): when the soldered hub `2109:3431` has been missing for a minute, stop the wheels, reset the USB chip through the root helper `/usr/local/sbin/bob-usb-reset` (no arguments, checks everything itself, one sudoers rule from `install_usb_reset.sh`), wake the microphone. **Never by restarting Bob: that releases the e-stop.** At most 3 an hour; `[camera] usb_recover`; `/check` "usb rescue"; no Claude tool. The webcam heals by itself: `_UsbSource`'s reader lets go of a lost webcam (else Linux renumbers it) and looks for it (manual 17). Seen working on the real Bob on 2026-12-28 with the hub removed on purpose (`echo 1 > /sys/bus/usb/devices/1-1/remove`; 68 s, e-stop kept); and with the real cold-start fault on 2026-12-29 (about 65 s, first try); not yet the microphone part |
| `battery.py` | `[battery]` (off by default, manual 38): reads a Waveshare UPS HAT (E) over I2C (0x2D, `smbus2`) on its own thread: `/battery`, `/check`, status field `battery`, a line for Claude (read only, no tool), alert kind `battery`. Low = one warning. Empty = the weakest **cell voltage** under 3.15 V for a minute while nothing charges it (never the percentage; a failed, old or senseless reading is "don't know" and never switches him off) -> `Controller._battery_empty` -> `PowerControl.at_once` -> the normal clean stop; `main()` then writes 0x55 (the board cuts the power after 30 s and starts the Pi when a charger is in) just before the power-off, and not after a person's `/shutdown` with the charger in, since that would start him again. No motor limit: his motors get 5 V, not the battery's. Driving with the cable in isn't blocked yet. Fakes only; the owner hasn't bought the board yet |
| `driveorder.py` | drive messages from the app and the dashboard: obeyed only in order and on time, a stop always (see "How the pieces behave") |
| `history.py` | the activity history (`logs/history`, rotating, about 2 MB): `history.record(kind, text, who)` from anywhere (no-op until `Controller` opens it). Kinds routine, profile, device, tablet, owner, alert, safety. `Controller.handle` records `AUDITED` commands (never a pairing code); `/history [words] [kind:x] [since:2d]`; API `/api/v1/admin/history`; app Manage Bob, History; owner only (manual 36) |
| `nicknames.py` | display-only nicknames kept on Bob (`nicknames.json`, by real name, case-insensitive, tidied, 30 chars): `/me` `nickname`, `/people` `nicknames`, `POST /nickname`, `/nick` (owner lists/clears). The app shows `AppState.shown(name)`; identity, profiles, keys, logs and `/devices` always use the real name (manual 34) |
| `dance.py` | `/dance`: `Dancer` runs out-and-back steps and in-place spins (each unit balanced, never cut in half by the clock), with sounds; operator-only, no Claude tool (manual 30; fakes only) |
| `colors.py` | named colour patches in the camera picture (HSV masks, biggest blob per colour, bearing); `/color`, Claude's read-only `see_colors` tool, `/color follow COLOR` (`ColorFollower`: drives toward a colour until stopped; operator-only, no Claude tool) (manual 28; tested with synthetic pictures only) |
| `microbit.py` | drive with a BBC micro:bit over USB serial, a radio bridge, or Bluetooth LE (`BleLink`, bleak, Nordic UART): `D x y` while A held, `M`, `E`, `T`, `C`; optional key; programs in `microbit/` (manual 27; not tested on hardware) |
| `faces.py` | opt-in face recognition (SFace via OpenCV): embeddings only in `faces.json`, two-step `/face remember`, `/face improve`, no Claude tool (manual 26) |
| `identity.py` | who a person is: owner / Pi login / app-only, case-insensitive; who may invite whom (household owners are still to come) |
| `alerts.py` | heartbeat (dead man's switch) + ntfy-style push messages; unclean-stop detection |
| `sleepmode.py` / `change.py` / `usage.py` / `startup.py` / `timeline.py` / `index.py` / `selfcheck.py` / `gamepad.py` / `music.py` / `radio.py` | sleep mode; think-only-on-change gate; all-time cost ledger; staggered startup; event timeline; SQLite FTS5 search; `/check`; Xbox controller; Bluetooth/AirPlay; Bluetooth/Wi-Fi robot-to-robot link |

3D prints: `prints/` (carpet wheel for TT motors with a TPU tyre and a shaft-fit test; a carpet skid replacing the ball caster, including a no-nuts version for #6 self-tappers in slots). Each STL comes from the `.py` next to it (`manifold3d`, `trimesh`); change a number and rerun. The owner printed the 50.8 mm no-nuts skid (December 2026): it holds, but its dome is rough on carpet, so `slider_mount.py --gap 3.5 --deep 6.35 --base 3.2 --foam 11.1` makes a mount for the owner's 5 inch furniture slider instead (its test ring fits. The first mount hit the chassis' two empty front motor flaps on 2026-12-29; the new one has flat sides and a narrow back leg, needs supports "on build plate only"; tried on 2026-12-30: only a little of the slider touches the floor, because with his 2 inch wheels it is about 4 mm too tall). `swap_wheels.py` (a mount glued on each motor shaft, wheels of 60 mm for carpet and for hard floors, a nut done up by hand) and `tilting_slider.py` (the slider on a hinge, so it lies flat with either size of wheel) were designed on 2026-12-30: the mounts (printed lying down; standing up they broke loose), nuts and carpet wheels are printed in PLA and drive well on carpet; the hard-floor wheels and the hinged slider mount are not printed yet. `back_holder.py` (printed and on Bob since 2026-12-31, its first version on an adapter plate) moved the battery box, power bank and webcam from the front to over the wheels, which were spinning for lack of weight, and the Pi goes to the front; its two kinds of clip are printed and fit. The end of the chassis with four long slots and the big round hole is Bob's FRONT; the back, with the wheels, has only the two outer slots. Their height comes from the maker's photo: the axle is about 21 mm (give or take 1.5) under the chassis. The chassis is the small plate of Hiwonder's Mecanum Wheel Smart Chassis, without its large platform. `gap_gauge.py` makes sticks for measuring a gap: the owner has no millimetre ruler, so ask for inches.
Camera: libcamera lists USB webcams too, so `_CsiSource` takes only a ribbon camera (`_ribbon_camera`) and a webcam goes to `_UsbSource`. In December 2026 Bob runs a Lenovo Essential FHD webcam at 640x360 with `fov_deg = 87` (from its 95 degree diagonal, not measured) in his `config.local.toml`, until a new Camera Module arrives.

Scripts: `install.sh` (+ `--service`), `install_remote.sh`, `install_power.sh`, `install_usb_reset.sh`, `install_music.sh`, `install_vitals.sh` (recorder + hardware
watchdog), `setup_updates.sh` (deploy key + git checkout on the Pi), `deploy.sh` (Mac to Pi; `.rsync-exclude`), `bob.service` (tmux + restart loop).
Docs: `README.md`, `manuals/00..25` (00 is the index), `JOHN_PROMPT.md` (embeds `radio.py`; a test keeps them identical), `TRAINING_HEY_BOB.md`.
Tests: `tests/` (Python), `app/test/` (Dart). CI: `.github/workflows/build-app.yml` (tests, the signed Android app, the Mac app).

## Running things

Python tests (a Mac venv needs `anthropic`, `numpy`, `opencv-contrib-python-headless`; some tests skip without OpenCV):

```bash
python3 -m venv /tmp/bobtest && /tmp/bobtest/bin/pip install -r requirements.txt numpy opencv-contrib-python-headless
/tmp/bobtest/bin/python -m unittest discover -s tests      # about 460 tests, about 1 minute
```

To keep the Mac fast the Python suite can run on a spare Pi instead: `tools/remote_tests.sh adam@HOST [unittest args]` copies the project to `~/bob-tests` there (never `~/bob`) and runs it (the Dart tests stay on the Mac).

Flutter (the owner's SDK is at `/Users/Adam/Documents/Documents - David and Adam's MacBook Pro/flutter`, where iCloud moved it in December 2026; add it to PATH):

```bash
export PATH="$PATH:/Users/Adam/Documents/Documents - David and Adam's MacBook Pro/flutter/bin"
cd app && flutter analyze && BOB_PYTHON=python3 flutter test          # 59 tests; against_python_test.dart starts the REAL Python server
FLUTTER_XCODE_ARCHS=arm64 flutter build macos --release               # the universal build fails on the macOS 27 preview
dart format lib test && dart fix --apply                              # keep analyze clean
```

Android: releases come from GitHub Actions (they need the key). A test build works on this Mac with Java 17 (Android Studio's own Java is too new for this Gradle):
`cd app/android && JAVA_HOME=/Library/Java/JavaVirtualMachines/temurin-17.jdk/Contents/Home ./gradlew assembleDebug -Ptarget=lib/main.dart -Ptarget-platform=android-arm64`.
Android icon: `python3 app/tool/make_android_icon.py LOGO.png` (needs Pillow; adaptive, with a one-colour version).
Mac icon: `python3 app/tool/make_mac_icon.py LOGO.png` (needs Pillow); the Liquid Glass `.icon` lives at `app/macos/Runner/AppIcon.icon`.
The 1024 x 1024 logo isn't in the repository: ask the owner for it.

Deploy to the Pi: `./deploy.sh` (never the old long rsync; it would send the 1 GB `app/` folder and `.git`), then `sudo systemctl restart bob`.
After pulling: `./install.sh --service && sudo systemctl daemon-reload` if `bob.service` changed.

## How the pieces behave (things easy to get wrong)

- **Config layering:** `config.toml` (shipped, everything personal/risky OFF) then `config.local.toml` (owner's) then `tuning.json` (live `/trim`,
  calibration, `tag_min_px`). `save_tuning` must keep other keys (`extra`).
- **Roles** for commands: `owner` (the account Bob runs as; local console), `operator` / `viewer` (shared console groups), `dashboard`
  (web dashboard and app devices). `Controller.handle(line, by=None, role="owner")`. `/shutdown` for `dashboard` is off by default (`[power] who`).
- **Manual drive is per person:** `drive_users` (names; the local console is `"console"`, the Xbox controller is `"gamepad"`);
  `/drive all` means everyone attached at that moment. Leaving or disconnecting removes only that person.
- **Driving over a network is numbered and timed** (`driveorder.py`; app `drive_sender.dart`; dashboard JS between `drive:begin`/`drive:end`, which a
  test runs in node). Moves from the app and the dashboard carry `s` (run), `n` (goes up) and `sent` (Bob's clock, learned from `clock` in replies and
  `/status`); Bob refuses one that is older than 0.7 s, overtaken, or without numbers (apps before 26.12). A stop always stops, and cancels moves
  sent before it. The sender has one move in flight, newest wins, and a stop doesn't wait. Why: on 2026-12-22 a phone on mobile data piled moves up and
  Bob drove on for about 10 s after the stick was let go (the owner confirmed on the real Bob on 2026-12-29 that he now stops at once). Any new way
  to drive over a network must go through this (Bluetooth has its own order).
- **On a slow connection nothing may wait or queue** (`stream.py`). Every reply is one write with Nagle off (`_send`, `disable_nagle_algorithm`): in
  two writes the second waits a whole trip there and back, a move (0.4 s) then runs out before the next one is sent, and Bob stuttered from a phone on
  mobile data (2026-12-29; the owner confirmed it smooth on the real Bob the same day). And `_stream` skips pictures while the connection is behind (`backlog` reads Linux's `TCP_INFO`; `QUEUE_S`), or they queue
  up in front of the driving. Only a real slow connection shows this: `tests/test_slow_connection.py` makes one with `unshare -rn` and `tc netem`
  (Linux, no root, skipped on a Mac), so run it on a Pi after touching any of this.
- **`/set SECTION.KEY VALUE`** (owner only) changes a setting live and saves it to `config.local.toml`; only keys in `config.LIVE_SETTINGS` (read fresh every time, each with a range)
  are allowed. Pins, speed/move-time limits and the wheel set-up are deliberately NOT live. `deploy.sh` never copies `config.local.toml` (the Pi keeps its own).
- **Trims are per wheel and per direction:** `left_trim`/`right_trim` going forward, `back_left_trim`/`back_right_trim` for a wheel commanded backward (judged before the left/right
  invert). `/trim`, `/trim back ...`; `/calibrate straight go [SECONDS] [forward|back]` measures each part and saves only the part it ran. Tank/mecanum/layout (`dc_left_wheels`,
  `dc_right_wheels`) live in `hardware.Tb6612`; all of it is tested with fakes only.
- **Calibration** (`calibrate.py`, manual 06): `/calibrate auto go` = power (lowest duty, one side at a time), straight (each step twice, then driven again with the
  new trim; keeps the trim that really drifts least), turn (both ways; `angle = rate x (seconds - lag)`, so `calibration` holds `turn`, `turn_right`, `lag`).
  `/calibrate undo`. `tests/test_calibrate_auto.py` has a pretend Bob with slow starts, noise and slips: use it for any change here.
- **Secrets** come from `vault.secret(NAME)` (the open vault, else the environment from `.env`): never read them with `os.environ` directly. The owner moves them with `python3 vault.py migrate` (verifies before removing anything).
- **Profiles:** every way a person reaches Bob passes who they are: `handle(line, by, role)`, `manual(..., by=)` (app `app:LABEL`, shared console login, dashboard token name, Bluetooth `app:LABEL`); `Controls.post(text, person)` so Claude's tick follows the speaker's profile. The owner (`identity.owner`, "owner" token, local console/voice/gamepad/micro:bit) is never limited.
- **Names and the owner (security review, 2026-12):** an app-only person can never be called `owner`, `console`, `gamepad`, `microbit`,
  `everyone`, `someone` or `nobody` (`identity.RESERVED`); `Profiles.person_for` only treats those as Bob's own when they do NOT come from an
  app device (`app:` prefix); a device with no recorded person is never the owner (`appapi._is_owner`), and one named like the owner reads as
  `device NAME`. Reply bodies: the app API accepts 4 KB, Manage Bob's admin routes 64 KB. `/pair` output goes only to the person who asked
  (`remote.PRIVATE_OUTPUT`; on Bob's own console through `LogBuffer.show`, which writes to `screen` and not `lines`), never to the log (every
  paired app shows the log). A new name for a command must go in `profiles.ALIASES` and the app's copy, or a profile can be dodged (a test reads
  the names from `bob.py`). The owner's profile never inherits `[everyone]`. Drive numbers are checked for NaN/infinity BEFORE clamping.
- **Device names:** a paired device can be renamed (`DeviceStore.rename`), so never file anything lasting under its name. Its Bluetooth short id and
  key stay those of the name it was paired under (`ble_id`), and a new device that takes a freed name gets an id of its own. A device that is
  nobody's is judged by its own name, so it can't be renamed to a person's: that is `/devices claim NAME for PERSON` (only for devices that are nobody's).
  Whether a caller is a device is settled in `authenticate` by the token, never by looking its name up again. Both are owner only; no Claude tool.
- **Shared tablets:** the acting person on a shared device is the session's person (`app:NAME`), never the device; with no session it may only
  stop Bob. Pages opened on top of the home screen close when it locks (`HomeScreen`), touches anywhere count as use (`main.dart`), and every full
  page shows `EstopButton`. Anything new in `handle_v1` must go below the locked-tablet check, and Bluetooth stays refused for shared devices.
- **Robot name:** `[robot] name` (empty = `[radio] name`, then "Bob") via `Config.robot_name()`: Claude's system prompt (`brain.system_prompt(name)`), alerts, app/pairing name, radio sender, and (in `config.load`) the text wake word and the mishearing aliases follow it. The openwakeword model is trained on "hey Bob" and does not.
- **Think only on change:** `[brain] think_when = "change"` uses `ChangeGate` (picture change %, distance, mail, heartbeat). Sleep mode uses
  stricter thresholds and blocks the AI's driving.
- **Camera hangs:** `Camera._take` never queues behind a stuck capture; `watch()` fires `camera_stuck` which stops the wheels and, only under
  the service (`BOB_SUPERVISED=1`), exits 75 so the tmux loop restarts Bob.
- **Streaming responses on HTTP/1.1** must end by closing the connection (`close_connection = True`).
- **POST bodies need a Content-Length** (the server refuses chunked). The Dart client sets it explicitly. Code that reads a body sets `h.body_read = True`; after an
  answer that never read one, `Handler.handle_one_request` reads past it, or it would be taken for the start of the next request.
- **App security model:** HTTPS with a self-made certificate (pinned by SHA-256 in the app), one-time 12-character pairing code that is never
  sent (HMAC proofs bound to the certificate fingerprint; vectors are shared in `tests/test_app_vectors.py` and `app/test/protocol_test.dart`),
  per-device tokens stored hashed, lockout on bad tries. `/api/v1/*` refuses plain HTTP; the HTTPS port serves nothing else unless a token is set.
- **Status JSON** (`StreamServer.status()`) feeds the web dashboard and the app: mode, auto, follow, sleep, going, usage, vitals, events, rooms,
  room, operators, log. Adding a field means: Python, the Dart reader, a test on each side.
- **`FrameHub.get()` only streams a new picture when the bytes object is new**; test fakes must return fresh objects.
- **Flutter:** fonts are bundled (`app/assets/fonts`, open licences). Widget tests render text as boxes unless fonts are loaded; use
  `AppState(autoConnect: false)` in tests that must not touch the network; the home page is a scroll-driven scene (`home_page.dart`).
  macOS deployment target is 12.0 (Podfile and project).
- **Python tests use fakes, real sockets and a fake Home Assistant**, never hardware. A real unix socket, a real TLS server and a pty run of the
  curses client are used where it matters. Keep that style: write the test with the change.

## Decisions already made (do not re-litigate)

- **Identity (26.12):** people are identified by their **Pi (Linux) username, compared case-insensitively**. The global owner / head admin is the
  account Bob runs as. A name with no matching login may still register as an "app-only" person (warn, don't block); a name that matches a real
  account is that account; an app-only name cannot take a real username without an invite from that user or the owner. Household owners come from
  the existing `.env` mapping (`TOKEN_NAME`, `WIFI[ssid]=NAME`) using usernames.
- **macOS app signing:** "Sign to Run Locally" (ad-hoc), which the owner says supports the Keychain. Verify with a real write/read test in the built
  app and keep a fallback. Friends open the Mac app via System Settings, Privacy & Security, Open Anyway. Android: sideload the APK; Android 17
  developer verification may block unregistered APKs, so `adb install` or the advanced flow (a stable release key is a future improvement).
- **Faces:** Bob remembers a face only when explicitly asked. No automatic enrolment; unknown people are never stored.
- **Fonts and look of the app:** peach `#FFE6CB`, white pill cards, BOB in Rubik Distressed, script greeting, heavy name; emergency stop is
  always on screen (deliberately not in the reference design). Light, Dark and Auto appearance; on/off toggles for AI, follow, sleep, sound,
  camera and emergency stop.
- **Home Assistant** is optional and tied to named Wi-Fi networks (`[home] wifi`), so friends' houses without it are left alone.
- **Updates:** `/update` pulls from GitHub into a git checkout made by `setup_updates.sh` (read-only deploy key); owner only.
- **Branching:** one `main` branch; the app and server share a protocol, so keep them together. Short-lived feature branches for risky work.
- **Future (after 26.12):** Waveshare **ESP32-S3-Matrix** (8x8 WS2812 on GPIO14, QMI8658 IMU, Wi-Fi/BLE, USB-C) as an expression display and
  lift/tilt sensor; keep Bob working without it. Confirm pins on Waveshare's wiki first.

## What 26.11 contains (decided 2026-10-29: ship what is built, after testing)

Everything since 26.10.1: alerts (heartbeat + ntfy), `/version` and `/update`, sleep mode, `/goto` rooms, usage ledger, staggered start, vitals
recorder, per-person manual drive, Xbox controller fixes, Wi-Fi radio to John, think-on-change, the secure Bob app (Mac + Android) with
pairing, redesign, toggles, light/dark and the in-app update button, laser + ultrasonic distance sensors, opt-in face recognition, the
GitHub wiki, and the review fixes. Checklist for the owner's testing: `temp/26.11-checklist.md` (untracked).

## 26.12 (released 2026-12-29)

- **Phase B (built 2026-12-21, seen working on the real Bob 2026-12-22):** routines and the activity history (above). Also: `Controller.handle` turns a
  ValueError into a plain answer ("/speed fast" used to crash the caller), and `Drive.start` refuses NaN/infinity (they came out of every clamp as full speed).
- **Phase A:** `identity.py`; `/pair [NAME]` makes an invite bound to a person (owner can invite anyone, others only
  themselves); devices store their person; a typed real login without an invite is refused (403, code not used up); app-only names register.
  The app sends the typed name and shows the name Bob returns. Device management (`/devices rename|claim|remove`, last use) is built too. **Next:** household
  owners from `.env`, role by person.
- Android release signing key is done (secrets `BOB_KEY*`, key in `~/.bob-signing/`).

## The plan 26.12 came from (full text in `temp/26.11.md`, untracked; the file keeps its old name)

26.12 shipped A and B, without household owners and profiles per Wi-Fi, connection diagnostics and secure storage in the app. Those, and C and D, are
still to do.

"Portable Household Companion + Flagship Intelligence." Foundations: global owner plus Wi-Fi-specific household owners; per-household
profiles (goals, personality, routines, quiet/sleep, approved HA rooms); safe network transitions (stop wheels, switch profile, pause AI);
owner-issued pairing invites binding devices to a principal; device management (list, rename, revoke, claim legacy, recent use); routines
with timezone-aware schedules and no replay after restart; app and console editors; direct pairing over Tailscale; connection diagnostics;
secure credential storage; searchable activity history; safer drive lifecycle; Android parity and CI artifacts. Then **Room Intelligence**
(supported: mapping wizard, named missions on taught routes only, bounded unsupervised missions that are explicitly armed, a guardian that stops
and never self-resumes). Then **Visual Memory** and **Multi-Bob Teamwork** (experimental, opt-in). Suggested order: A identity and devices,
B routines and history, C Room Intelligence, D the two previews. If it slips, ship A+B first and C+D after. Planned pace: about one phase or feature a week, each followed by a Pi test. Household profiles must never
change hardware pins, safety distances, speed caps, certificates, secrets or e-stop behaviour.

## Status: what is verified and what is not

Verified by tests here (simulation, fakes, real local sockets/TLS, Dart against the real Python server): everything in the repo test suites.

**Confirmed by the owner on the real Bob:** starting by himself, `/check`, the emergency stop (space bar, `/estop`, the app, the controller), manual drive, the Xbox controller, think-on-change, speech
latency, a USB webcam, `/record`, routines running on time, the history, and the app on a Mac, an Android phone and an Android tablet (pairing, picture,
driving on Wi-Fi, on mobile data and over Bluetooth, PINs, Manage Bob), and driving himself along a recorded way with `memory` (2026-12-31: a whole route of 9 seconds on carpet, once; the pictures scored 0.50 to 0.98, other places up to 0.52).
**Not yet confirmed there (the owner will test):** the camera stall guard and self-restart; the Wi-Fi radio between two robots; the distance sensors; `/goto`
and sleep mode; alerts (heartbeat/ntfy); `/update` and `setup_updates.sh` against real GitHub; faces; a routine heard through the speaker; `/wheels test`; the USB rescue with the microphone on; renaming and claiming devices; the app updating itself; the
micro:bit, four wheels, mecanum, colour following and dancing.
**Known open problems:** the Pi sometimes freezes or loses power (cause not found; the vitals recorder `install_vitals.sh [--watchdog]` is the tool for it),
and at a cold start a Pi 4 sometimes loses everything on USB (`usbguard.py`). `flutter build macos --release` fails on the owner's Mac for both processor
types (use the arm64 form); GitHub's build works.

## Working style that has worked

Small verified steps: write the change, write tests with fakes, run the whole suite, render/inspect UI when it matters (a throwaway test with
fonts loaded can screenshot Flutter screens), then summarise honestly including what was NOT tested. Fix review findings with tests that fail
without the fix. When the owner pastes errors from the Pi, diagnose from the logs first (`logs/bob.log`, `logs/stderr.log`,
`/var/log/bob-vitals.log`, `journalctl -u bob`) and ask for the specific output you need.
