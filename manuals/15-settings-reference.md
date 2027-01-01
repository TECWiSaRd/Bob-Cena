# Manual 15: Settings reference

Every setting Bob has, in one place. Most live in **`config.toml`**. Passwords live in **`.env`**. Tuning you
do from the console is saved in **`tuning.json`**.

---

## How settings work

**Where a value comes from**, in order (later ones win):

1. The built-in default (in `config.py`).
2. `config.toml`. Anything you leave out uses the default.
3. `tuning.json` on the Pi, for `left_trim`, `right_trim`, `back_left_trim`, `back_right_trim`, `dc_min_duty`, `tag_min_px` and calibration results.
4. Console commands such as `/speed` or `/model`, until Bob restarts.

**Editing `config.toml`:**
- **Edit it on your Mac**, then copy the project over and restart Bob. A copy from the Mac replaces the Pi's
  version, so changes made only on the Pi get lost.
- Text goes in double quotes: `model = "claude-opus-5-5"`.
- `true` and `false` are lower case, without quotes.
- A setting that's a decimal number can be written without a decimal point (`max_speed = 1` is fine), but
  whole-number settings must stay whole (`port = 8080`, not `8080.0`).
- Lines starting with `#` are comments.
- **A misspelled setting stops Bob from starting**, with a message naming it, such as
  `unknown setting [drive] max_sped`. The same goes for a misspelled `[section]` and for a word that isn't
  allowed, such as `type = "dcc"` (it must be `"dc"` or `"servo"`). That's deliberate, so typos don't go unnoticed.

**Changing a few settings without restarting: `/set`.** The owner can type `/set` to list the settings that can change while Bob runs,
and `/set SECTION.KEY VALUE` to change one, for example `/set colors.min_saturation 70` or `/set brain.tick_seconds 5`. It applies at once and
saves the value in **`config.local.toml`** on the Pi, so it is still there after a restart. Add `once` (`/set brain.effort high once`) to
change it only until Bob restarts. These can be changed this way: `colors.*` thresholds and colour-following settings (`follow_speed`, `follow_percent`, `follow_distance_cm`, `follow_search_s`), `brain.tick_seconds`, `think_when`, `idle_max_s`,
`change_percent`, `change_distance_cm`, `max_steps_per_tick`, `effort`, `fallbacks`, and `drive.left_invert` / `right_invert`.
Numbers must stay inside a sensible range, and a bad value changes nothing.

Everything else, including pins, speed and move-time limits, the wheel set-up, remote access and alerts, still needs `config.local.toml` and a
restart: a typed command can never loosen a safety limit or send a motor to the wrong pin. Only the owner can use `/set`, and Claude has no
way to change settings. `./deploy.sh` never copies `config.local.toml`, so what you save with `/set` on the Pi is kept across deploys.

**Your settings that differ from the defaults** are marked ★ below.

---

## `[drive]`: motors and movement

See [Driving and motors](05-driving-and-motors.md).

| Setting | Default | What it does |
|---|---|---|
| `type` | `"dc"` | `"dc"` = DC motors on a TB6612FNG; `"servo"` = continuous-rotation servos |
| `max_speed` | 0.8 | the speed cap, from 0 to 1. Every movement is scaled by it. Live: `/speed` |
| `max_move_seconds` | 3.0 | the longest any single movement can last |
| `left_invert` | false | reverse the left wheel's direction |
| `right_invert` | true | reverse the right wheel's direction (motors are mirrored, so one side is usually reversed) |
| `left_trim` | 0.0 | drift fix. DC: +0.05 = left wheel 5% faster. Servo: shifts the pulse. Live: `/trim` |
| `right_trim` | 0.0 | the same for the right wheel |
| `dc_left_pwm` | 12 | GPIO for the driver's PWMA (left speed) |
| `dc_left_in1` | 5 | GPIO for AIN1 (left direction) |
| `dc_left_in2` | 6 | GPIO for AIN2 (left direction) |
| `dc_right_pwm` | 13 | GPIO for PWMB (right speed) |
| `dc_right_in1` | 16 | GPIO for BIN1 (right direction) |
| `dc_right_in2` | 20 | GPIO for BIN2 (right direction) |
| `dc_standby` | 21 | GPIO for STBY. Bob pulls it low on an emergency stop, cutting both motors |
| `dc_pwm_hz` | 20000 | how fast the motor power switches. Above hearing, so no whine |
| `dc_min_duty` | 0.25 | the lowest power that actually turns the wheels. Live: `/minduty` |
| `dc_brake` | true | `true` = stopped motors resist turning; `false` = they coast |
| `dc_left_wheels`, `dc_right_wheels` | empty | tank style: name which channels are on each side (`"board1_a"`, `"board1_b"`, `"board2_a"`, `"board2_b"`). Empty = automatic (manual 05) |
| `drive_style` | tank | `tank`, or `mecanum`: each of four mecanum wheels gets its own speed and Bob can strafe (needs `dc_wheels = 4` and both rear wheels on their own pins; manual 29) |
| `dc_wheels` | 2 | `2`, or `4` when a second TB6612FNG drives the rear wheels (manual 01). A side's two wheels move together |
| `dc_rear_left_pwm` / `_in1` / `_in2`, `dc_rear_right_pwm` / `_in1` / `_in2` | -1 | the rear wheels' own pins. All -1 = the second board is wired in parallel with the first. Give a side all three or none |
| `dc_rear_standby` | -1 | the second board's STBY pin; -1 = joined to the first board's |
| `rear_left_invert` / `rear_right_invert` | false | flip a rear wheel that turns the wrong way |
| `estop_button_pin` | -1 | GPIO of a physical stop button (to ground). -1 = none |
| `pwm` | `"auto"` | servo only: `"auto"`, `"hardware"`, `"pigpio"` or `"software"` |
| `left_pin`, `right_pin` | 12, 13 | servo only: GPIO for each servo's signal wire |
| `min_pulse_ms`, `max_pulse_ms` | 1.0, 2.0 | servo only: the pulse lengths for full reverse and full forward |

## `[camera]`

See [Camera, stream and dashboard](07-camera-stream-and-dashboard.md).

| Setting | Default | What it does |
|---|---|---|
| `source` | `"auto"` | `"auto"` (camera module first, then USB), `"csi"` or `"usb"` |
| `device` | 0 | USB only: the N in `/dev/videoN` |
| `width`, `height` | 640, 480 | picture size |
| `jpeg_quality` | 80 | picture compression, 1-100 |
| `rotate_180` | false | turn the picture upside down (for a camera mounted that way) |
| `usb_recover` | true | Pi 4 only: if everything on USB drops out, reset the USB chip and carry on without restarting. Needs `./install_usb_reset.sh` once ([troubleshooting](17-troubleshooting.md)) |
| `restart_after_s` | 15.0 | if the camera driver hangs this long, Bob stops the wheels and restarts himself (only when started by the service; 0 = never) |
| `fov_deg` | 62.0 | the camera's horizontal field of view in degrees. Used by following and calibration |

## `[stream]`: video and dashboard

| Setting | Default | What it does |
|---|---|---|
| `enabled` | true | the web server for video and the dashboard |
| `host` | `"0.0.0.0"` | `"0.0.0.0"` = reachable on your network, but only when `BOB_STREAM_TOKEN` is set (without one Bob uses `"127.0.0.1"` and logs a warning); `"127.0.0.1"` = only through an SSH tunnel |
| `port` | 8080 | the port in the web address |
| `fps` | 10.0 | video pictures per second |
| `dashboard` | true | the phone control page. Only works with `BOB_STREAM_TOKEN` (8+ characters) in `.env` |

## `[sensor]`: distance sensor

See [Distance sensor](09-distance-sensor.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | false | switch the obstacle reflex on (needs a sensor below) |
| `ultrasonic` | true | use the HC-SR04 |
| `tof` | false | use a VL53L1X laser sensor on I2C (the nearer reading wins) |
| `tof_bus` | 1 | the Pi's I2C bus |
| `tof_address` | 0x29 | the laser sensor's I2C address |
| `trigger_pin` | 23 | GPIO for TRIG |
| `echo_pin` | 24 | GPIO for ECHO (through a voltage divider!) |
| `stop_cm` | 15 | forward moves are refused or stopped inside this distance. Live: `/range stop` |
| `max_cm` | 200 | readings beyond this count as "clear" |

## `[follow]`: follow me

See [Follow me](08-follow-me.md).

| Setting | Default | What it does |
|---|---|---|
| `distance_m` | 1.0 | how far from the person to stay |
| `max_speed` | 0.5 | top speed while following (the overall cap still applies) |
| `max_seconds` | 60.0 | the longest single follow |
| `lost_after_s` | 3.0 | give up this long after losing the face |
| `turn_gain` | 0.9 | how strongly he turns toward the person. Lower it if he swings side to side |
| `forward_gain` | 2.5 | how strongly he closes the distance. Lower it if he lurches |
| `scan_speed` | 0.35 | `/find` and `find_person`: how fast he turns on the spot while looking for a face |
| `scan_seconds` | 25.0 | `/find`: how long he looks before giving up |
| `deadzone` | 0.12 | how far off-centre still counts as "straight ahead" (0 = centre, 1 = edge) |

## `[audio]`: voice

See [Voice and sounds](10-voice-and-sounds.md).

| Setting | Default | What it does |
|---|---|---|
| `tts` | `"piper"` | `"piper"` (natural voice) or `"espeak-ng"` (robotic). Falls back to espeak-ng automatically |
| `piper_model` | `"en_US-lessac-medium"` | Piper voice name (in `voices/`) or a path to a `.onnx` voice |
| `voice` | `"en-us"` | espeak-ng voice (fallback only) |
| `speed_wpm` | 165 | espeak-ng speed in words per minute (fallback only) |
| `device` | `""` | sound output for `aplay`; empty = the Pi's default |
| `player` | `"auto"` | `"auto"`, `"pw-play"` or `"aplay"`. Auto uses PipeWire when it's running, so speech mixes with music |

## `[mic]`: microphone and wake word

See [Microphone and wake word](11-microphone-and-wake-word.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | false | start listening when Bob starts |
| `mode` | `"hands-free"` | `"hands-free"` or `"push-to-talk"` |
| `device` | `""` | ★ yours: `"plughw:CARD=Device,DEV=0"`. The microphone (`arecord -l` lists them) |
| `model` | `"tiny.en"` | speech recognition model: `"tiny.en"` (fast) or `"base.en"` (better, slower) |
| `language` | `"en"` | the language you speak |
| `threshold` | 0.02 | loudness (0-1) that counts as speech |
| `silence_ms` | 800 | this much quiet ends a sentence |
| `max_seconds` | 15.0 | the longest single recording |
| `after_speech_s` | 1.0 | deaf this long after Bob stops talking |
| `pause_while_driving` | true | deaf while the wheels turn |
| `cpu_threads` | 3 | processor cores speech recognition may use (the Pi has 4) |
| `wake_engine` | `"openwakeword"` | `"openwakeword"` (audio model), `"text"` (look for the word in the transcript) or `"off"` |
| `wake_model` | `"hey_jarvis"` | ★ yours: `"wakewords/hey_bob.onnx"`. A pretrained word (`hey_jarvis`, `alexa`, `hey_mycroft`, `hey_rhasspy`) or a model file |
| `wake_threshold` | 0.5 | how sure the wake word model must be (0-1) |
| `wake_word` | `"bob"` | the word for the `"text"` engine |
| `name_aliases` | `["mom", "bub", "bop", "mob", "bomb", "bobb"]` | mishearings of the name; put back to "Bob" when one opens an utterance |
| `initial_prompt` | `""` | hint for the speech model; empty = "The speaker is talking to a robot named Bob." |
| `wake_window_s` | 20.0 | after waking, listen this long without needing the wake word again |
| `wake_confirm` | false | ★ yours: `true`. Double-check the name appears in the transcript |
| `wake_verifier` | `""` | experimental: a filter trained on your own voice |

## `[radio]`: link to John

See [Radio to John](13-radio-to-john.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | false | switch the radio on (also needs `BOB_RADIO_SECRET`) |
| `name` | `"Bob"` | this robot's name |
| `peer_name` | `"John"` | the other robot's name |
| `role` | `"listen"` | `"listen"` (wait) or `"connect"` (call) |
| `transport` | `"bluetooth"` | `"bluetooth"` or `"wifi"` (manual 13); the same on both robots |
| `peer_address` | `""` | the other robot's Bluetooth address, or (Wi-Fi) its host name or IP, for `"connect"` |
| `channel` | 3 | Bluetooth channel; the same on both robots |
| `port` | 8765 | Wi-Fi TCP port; the same on both robots |
| `bind` | `"0.0.0.0"` | Wi-Fi, listener only: the address to listen on |
| `ai_max_per_minute` | 6 | messages Claude may send per minute |

## `[music]`: Bluetooth and AirPlay

See [Sound system](12-sound-system.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | false | switch the music system on (run `install_music.sh` first) |
| `bluetooth` | true | allow Bluetooth music |
| `airplay` | true | allow AirPlay music |
| `airplay_bus` | `"session"` | where the AirPlay receiver's controls are (leave as is) |
| `exclusive` | true | the newest source pauses the older one |
| `initial_volume` | 0.5 | each new music stream starts at this volume (0-1) |
| `max_volume` | 0.85 | the most Bob or the console may set |
| `duck_level` | 0.25 | music volume while Bob talks, as a fraction |
| `duck_hold_s` | 0.8 | how long after Bob stops talking the music returns |
| `mic_deaf_while_playing` | true | the microphone ignores the room while music plays |
| `poll_seconds` | 1.0 | how often Bob checks what's playing |

## `[timeline]`: event record

See [Memory and people](14-memory-and-people.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | false | record what Bob saw, decided and did in `logs/timeline/`. Live: `/timeline on` |
| `thumbnails` | true | also keep small camera pictures. **They can show people** |
| `thumb_every_s` | 10.0 | at most one picture this often |
| `thumb_width` | 320 | picture width in pixels |
| `keep_days` | 7.0 | older records are deleted |
| `max_mb` | 200 | the folder never grows past this; the oldest files go first |

## `[home]`: Home Assistant lights

See [Home Assistant](19-home-assistant.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | false | let Bob switch the lights in his room (also needs `HA_TOKEN` in `.env`) |
| `url` | `"http://homeassistant.local:8123"` | your Home Assistant |
| `rooms` | `[]` | the Home Assistant areas Bob may control, such as `["Kitchen", "Living Room"]` |
| `location_entity` | `""` | a sensor whose state is the room Bob is in, such as `"sensor.bob_area"` |
| `tags` | `{}` | room tags: tag number to room name, such as `{ 1 = "Kitchen", 2 = "Living Room" }` |
| `tag_family` | `"tag36h11"` | `"tag36h11"` (standard AprilTag), `"tag25h9"` or `"aruco4x4_50"` |
| `tag_min_px` | 40.0 | a tag must look this wide (pixels) to be believed, so he must be close |
| `tag_valid_s` | 300.0 | how long a tag sighting is trusted |
| `tag_max_move_s` | 20.0 | ...and until the wheels have run this many seconds since it |
| `tag_scan_hz` | 3.0 | how often the camera is checked for tags |
| `tag_search_speed` | 0.35 | how fast he turns on the spot when looking for a tag (`/locate`) |
| `tag_search_seconds` | 25.0 | how long he looks before giving up |
| `quiet_start`, `quiet_end` | `"22:00"`, `"07:00"` | Bob may not turn lights **on** between these times. Empty = no quiet hours |
| `max_per_minute` | 6 | the most light changes Claude may make in a minute |
| `cooldown_s` | 30.0 | the least time between changes to the same room |
| `dark_below`, `bright_above` | 40.0, 90.0 | camera brightness (0-255) cut-offs for "dark" and "bright" |

## `[power]`: powering the Pi off

See [Powering off](21-powering-off.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | true | allow `/shutdown` (two steps; Claude cannot do it) |
| `who` | `["owner", "operator", "dashboard"]` | which kinds of user may: `owner` (the console), `operator` (shared console), `dashboard` (anyone with a token), `viewer` (watch-only shared console) |
| `confirm_seconds` | 30.0 | how long you have to type `/shutdown confirm` |

## `[battery]`: a battery Bob can read

Every setting is in [A battery Bob can read](38-battery.md). It is off (`enabled = false`) until a Waveshare UPS HAT (E) is under the Pi.

## `[remote]`: shared console

See [Shared console](20-shared-console.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | false | open the shared console (also run `./install_remote.sh` once) |
| `socket` | `"/tmp/bob-console.sock"` | where it listens |
| `operators` | `["bobops"]` | Linux groups whose members may run commands |
| `viewers` | `["bobview"]` | Linux groups that may only watch (and press the emergency stop) |
| `deny` | `["quit"]` | commands only the owner (the account Bob runs as) may run |
| `max_clients` | 4 | how many people may be attached at once |

## `[selfdrive]`: driving a way he was shown

See [manual 37](37-self-driving.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | false | allow `/selfdrive`: something looks through the camera and says how to steer along a way you recorded |
| `model` | `"memory"` | `"memory"` (Bob himself), or `"gnm"` or `"vint"` on another computer. Live: the app, or `/selfdrive model` |
| `steer` | false | with `"memory"`: he really drives, for as long as somebody holds the button in the app and stays next to him |
| `pace` | 0.6 | how fast then, as a part of the speed cap (0.2 to 1) |
| `expire_s` | 0.8 | what was said counts for this many seconds after its picture was taken |
| `extra_drives` | 4 | `"memory"` also learns from this many other recordings of the same way, so he knows it from a little beside the line too (0 = none) |
| `tag_cm` | 15.0 | the size of the printed route tags (manual 37): the width of the black square in cm. 0 = he doesn't look for any |

## `[index]`: search index

See [Memory and people](14-memory-and-people.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | true | keep a searchable index (`logs/index.db`) of the timeline, notes, people, radio, warnings and manuals |
| `interval_s` | 5.0 | how often it reads new records |
| `keep_days` | 30.0 | radio and warning records older than this are dropped from the index |
| `log_warnings` | true | include WARNING and ERROR lines from `logs/bob.log` |
| `manuals` | true | include the manuals and README (so `/search` can answer "how do I...") |
| `max_rows` | 200000 | a safety net on the index's size; the oldest history goes first |
| `ai` | false | let Claude search past timeline and radio records (`recall`). Live: `/index ai on` |

## `[update]`: what `/update` installs

See [Alerts, versions and updates](23-alerts-and-updates.md).

| Setting | Default | What it does |
|---|---|---|
| `channel` | commit | `commit` installs the latest commit on `main`; `release` installs only the newest numbered release (26.11, 26.12, ...). Either way Bob only moves forward |

## `[robot]`: what he is called

| Setting | Default | What it does |
|---|---|---|
| `name` | empty | this robot's name, for example `"Lyra"`. Claude introduces himself with it ("Hi, I'm Lyra"), the app and phone notifications show it, the radio uses it as the sender, and the wake word follows it. Empty = `"Bob"` (or the old `[radio] name`) |

The name sets the wake word for the **text** wake engine (`wake_engine = "text"`) unless you set `[mic] wake_word` yourself, and drops the "mom, bub..." mishearings that only
make sense for Bob (set `name_aliases` yourself for your name if Whisper mishears it). The default `openwakeword` model is trained on "hey Bob" and can't be renamed: for a
renamed robot use `wake_engine = "text"`, or train a model for the new name (`TRAINING_HEY_BOB.md` shows how). Changing the name needs a restart.

## `[faces]`: recognising people who agreed

See [Face recognition](26-face-recognition.md).

| Setting | Default | What it does |
|---|---|---|
| `enabled` | false | switch face recognition on |
| `match_threshold` | 0.40 | how alike two faces must be to count as the same person |
| `margin` | 0.05 | the best match must beat the next person by this much |
| `samples_to_take` | 5 | pictures taken when someone is introduced |
| `sample_gap_s` | 0.6 | pause between them |
| `confirm_seconds` | 30 | time to confirm an introduction |
| `max_people` | 20 | how many people he can know |
| `max_samples` | 8 | samples kept per person |

## `[brain]`: Claude

See [The brain](04-brain-and-claude.md).

| Setting | Default | What it does |
|---|---|---|
| `model` | `"claude-opus-5-5"` | which Claude model. Others: `"claude-sonnet-5-5"`, `"claude-haiku-5-5"`. Live: `/model` |
| `effort` | `"low"` | how hard Claude thinks per request: `"low"`, `"medium"`, `"high"`, `"xhigh"`, `"max"`. Live: `/effort` |
| `max_tokens` | 16000 | the longest response Claude may give in one request |
| `tick_seconds` | 2.0 | pause between thinking rounds (in `"change"` mode: the least time between thoughts). Longer = cheaper |
| `think_when` | `"interval"` | `"change"` = think only when something changed: much cheaper. See manual 04 |
| `idle_max_s` | 60.0 | `"change"` mode: think at least this often even if nothing happens |
| `change_percent` | 4.0 | `"change"` mode: think when this % of the picture changed noticeably. Lower = more sensitive |
| `change_distance_cm` | 15.0 | `"change"` mode: ...or when the distance sensor moved this far |
| `max_steps_per_tick` | 8 | how many rounds of tools Claude may use in one tick |
| `fallbacks` | true | if a request is declined, the API retries on another model (Opus and Sonnet only) |
| `start_paused` | false | start with the AI paused. Recommended `true` if Bob starts at boot |
| `goal` | explore carefully, be friendly | Bob's mission. Live: `/goal` |

---

## `.env`: private keys and passwords

On the Pi only, readable only by you. Edit with `nano ~/bob/.env`, then restart Bob.

| Line | Needed for |
|---|---|
| `ANTHROPIC_API_KEY=` | **required**: your Claude API key |
| `BOB_STREAM_TOKEN=` | a password for the video page; needed (8+ characters) for the dashboard |
| `HA_TOKEN=` | Home Assistant lights: a long-lived access token (see [Home Assistant](19-home-assistant.md)) |
| `TOKEN_NAME=` | a dashboard token for one person (8+ characters), such as `TOKEN_KAI=...` |
| `WIFI[Network name]=NAME` | which person's token works while Bob is on that Wi-Fi, such as `WIFI[Kai's House]=KAI` |
| `BOB_RADIO_SECRET=` | the radio link to John (16+ characters, identical on both robots) |

`BOB_AIRPLAY_PASSWORD` isn't in `.env`: it's given to `install_music.sh` when you run it.

## `tuning.json`: saved tuning

Written by Bob on the Pi. You don't normally edit it.

| Key | Set by | Limits |
|---|---|---|
| `left_trim`, `right_trim` | `/trim`, `/calibrate straight` | -0.5 to 0.5 |
| `dc_min_duty` | `/minduty` | 0 to 0.9 |
| `tag_min_px` | `/tags min` | 15 to 400 (overrides `[home] tag_min_px`; `/tags min reset` removes it) |
| `calibration` | `/calibrate turn` | measured turn rates and the speed cap they were measured at |

Delete `tuning.json` to go back to the `config.toml` values. If it's damaged, Bob ignores it and logs a warning.
