"""Configuration: dataclass defaults, overridden by config.toml."""
from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path


@dataclass
class DriveConfig:
    type: str = "dc"             # "dc" (TB6612FNG + DC motors) or "servo" (continuous-rotation servos)
    pwm: str = "auto"            # servo only: auto | hardware | pigpio | software
    left_pin: int = 12           # BCM numbering
    right_pin: int = 13
    left_invert: bool = False    # servos are mirrored, so one side is usually inverted
    right_invert: bool = True
    left_trim: float = 0.0       # drift fix. DC: speed scale (+0.05 = that wheel 5% faster); servo: pulse shift
    right_trim: float = 0.0
    back_left_trim: float = 0.0  # the same drift fix for a wheel that is being driven BACKWARD (motors rarely behave the same both ways)
    back_right_trim: float = 0.0
    min_pulse_ms: float = 1.0
    max_pulse_ms: float = 2.0
    max_speed: float = 0.8       # hard cap applied to every command (0-1)
    max_move_seconds: float = 3.0
    # --- DC motors on a TB6612FNG (type = "dc"); BCM pin numbers ---
    dc_left_pwm: int = 12        # PWMA. GPIO12/13 use hardware PWM if the overlay is enabled
    dc_left_in1: int = 5         # AIN1
    dc_left_in2: int = 6         # AIN2
    dc_right_pwm: int = 13       # PWMB
    dc_right_in1: int = 16       # BIN1
    dc_right_in2: int = 20       # BIN2
    dc_standby: int = 21         # STBY: low cuts both motors; Bob drops it on E-stop
    dc_pwm_hz: int = 20000       # above hearing; software-PWM fallback is capped at 1 kHz
    dc_min_duty: float = 0.25    # lowest duty at which your motors actually turn
    dc_brake: bool = True        # stopped motors resist turning (False = coast)
    # --- four wheels, a second TB6612FNG (type = "dc"; manual 05). A side's two wheels always get the same command ---
    dc_wheels: int = 2           # 2, or 4 when a second TB6612FNG drives the rear wheels
    # "tank": a side's wheels always move together. "mecanum": each of four mecanum wheels gets its own speed, so Bob can strafe
    # sideways and turn cleanly (manual 29). Needs dc_wheels = 4 and BOTH rear wheels on their own pins (dc_rear_*).
    drive_style: str = "tank"
    # The rear driver's pins. Leave them -1 and Bob assumes its control wires are in PARALLEL with the front driver's (the same GPIO
    # pins feed both boards, no extra pins needed). Give a side all three of its pins to control its rear wheel separately instead.
    dc_rear_left_pwm: int = -1   # rear PWMA
    dc_rear_left_in1: int = -1   # rear AIN1
    dc_rear_left_in2: int = -1   # rear AIN2
    dc_rear_right_pwm: int = -1  # rear PWMB
    dc_rear_right_in1: int = -1  # rear BIN1
    dc_rear_right_in2: int = -1  # rear BIN2
    dc_rear_standby: int = -1    # rear STBY; -1 = joined to the front STBY wire
    rear_left_invert: bool = False    # flip a rear wheel that spins the wrong way compared with the front wheel on its side
    rear_right_invert: bool = False
    # Which motor channel is on which side (tank style). Empty = automatic: board 1's A and B are left and right, and board 2's A and B (if it
    # has its own pins) join them. Name channels "board1_a", "board1_b", "board2_a", "board2_b": for example a robot with one wheel on each
    # board's A channel is dc_left_wheels = ["board1_a"], dc_right_wheels = ["board2_a"] (manual 05). Board 2 needs its own pins (dc_rear_*).
    dc_left_wheels: list = field(default_factory=list)
    dc_right_wheels: list = field(default_factory=list)
    estop_button_pin: int = -1   # optional physical E-stop button to GND; -1 = none


@dataclass
class CameraConfig:
    source: str = "auto"         # "auto" (ribbon module, then USB), "csi" or "usb"
    device: int = 0              # USB camera: N for /dev/videoN (see v4l2-ctl --list-devices)
    width: int = 640
    height: int = 480
    jpeg_quality: int = 80
    rotate_180: bool = False
    usb_recover: bool = True     # Pi 4 only: if everything on USB drops out, reset the USB chip and carry on (manual 17). Needs ./install_usb_reset.sh once
    restart_after_s: float = 15.0   # if the camera driver hangs this long, stop the wheels and restart Bob (0 = never). Needs the service
    fov_deg: float = 62.0        # horizontal field of view: Pi Camera v2 ~62, Camera Module 3 ~66, most webcams 60-78


@dataclass
class StreamConfig:
    enabled: bool = True
    host: str = "0.0.0.0"        # use "127.0.0.1" to keep it local (e.g. behind an SSH tunnel)
    port: int = 8080
    fps: float = 10.0
    dashboard: bool = True       # phone control page at /dash; only active when BOB_STREAM_TOKEN is set
    https: bool = True           # the Bob app's secure port (a certificate is made on first start; pair with /pair). Needs openssl
    https_port: int = 8443
    tablet_lock_minutes: float = 5.0  # a shared tablet (/pair shared) goes back to its lock screen after this long unused
    bonjour: bool = True         # announce Bob on the local network so the app can find him (needs avahi-utils on the Pi)


@dataclass
class SensorConfig:
    enabled: bool = False        # the obstacle reflex: needs at least one of the sensors below (see sensors.py for wiring)
    ultrasonic: bool = True      # the HC-SR04 ultrasonic sensor
    tof: bool = False            # a VL53L1X laser sensor on I2C (needs: pip install vl53l1x, and I2C switched on)
    tof_bus: int = 1             # the Pi's I2C bus number
    tof_address: int = 0x29      # the VL53L1X's usual address
    trigger_pin: int = 23
    echo_pin: int = 24           # through a 1k/2k voltage divider: the sensor's ECHO is 5 V!
    stop_cm: int = 15            # the wheels refuse to go forward when something is closer than this
    max_cm: int = 200


@dataclass
class FollowConfig:
    distance_m: float = 1.0      # how far from the person Bob tries to stay (estimated from the size of their face)
    max_speed: float = 0.5       # top speed while following (the drive speed cap still applies on top)
    max_seconds: float = 60.0    # longest single follow session
    lost_after_s: float = 3.0    # give up this long after the face disappears
    turn_gain: float = 0.9
    forward_gain: float = 2.5
    deadzone: float = 0.12       # ignore a person this close to the centre line (0 = centre, 1 = frame edge)
    scan_speed: float = 0.35     # /find and find_person: how fast Bob turns on the spot while looking for a face
    scan_seconds: float = 25.0   # ... and how long he looks before giving up


@dataclass
class RobotConfig:
    name: str = ""               # this robot's name: what Claude calls himself, what the app and notifications show, and the word he listens for.
                                 # Empty = use [radio] name (which is "Bob" unless you changed it)


@dataclass
class AudioConfig:
    tts: str = "piper"           # "piper" (natural; falls back to espeak-ng if unavailable) or "espeak-ng"
    piper_model: str = "en_US-lessac-medium"  # voice name (in voices/) or a path to a .onnx file
    voice: str = "en-us"         # espeak-ng voice
    speed_wpm: int = 165         # espeak-ng speed
    device: str = ""             # aplay -D device; empty = system default
    player: str = "auto"         # "auto" (pw-play if PipeWire is running, else aplay), "pw-play" or "aplay". Needed so Bob's voice mixes with music


@dataclass
class MicConfig:
    enabled: bool = False        # start listening at boot (off by default: it is an always-on microphone)
    mode: str = "hands-free"     # "hands-free" (voice detection) or "push-to-talk" (Tab / /talk in the console)
    device: str = ""             # arecord -D device, e.g. "plughw:1,0" (see: arecord -l); empty = default
    model: str = "tiny.en"       # faster-whisper model: tiny.en (fastest), base.en (more accurate, ~2-3x slower)
    language: str = "en"
    threshold: float = 0.02      # loudness (0-1) that counts as speech; /listen shows the live level
    silence_ms: int = 800        # this much quiet ends an utterance
    max_seconds: float = 15.0    # longest single utterance
    after_speech_s: float = 1.0  # stay deaf this long after Bob stops talking (avoids hearing himself)
    pause_while_driving: bool = True  # motor noise would be transcribed as garbage
    cpu_threads: int = 3         # leave one of the Pi's four cores for everything else
    # --- wake word (hands-free mode only; push-to-talk never needs one) ---
    wake_engine: str = "openwakeword"  # "openwakeword" (audio model), "text" (match the transcript) or "off" (hear everything)
    wake_model: str = "hey_jarvis"     # pretrained: hey_jarvis, alexa, hey_mycroft, hey_rhasspy; or a path to a trained .onnx
    wake_threshold: float = 0.5        # 0-1; raise if it triggers by accident, lower if it misses you
    name_aliases: list = field(default_factory=lambda: ["mom", "bub", "bop", "mob", "bomb", "bobb"])   # what Whisper mishears the name as; fixed back to the name when it starts what you say
    initial_prompt: str = ""           # a hint to the speech model; empty = "The speaker is talking to a robot named Bob." (helps it hear the name)
    wake_word: str = "bob"             # for wake_engine = "text" (and the fallback if openwakeword isn't installed)
    wake_window_s: float = 20.0        # after waking, Bob keeps listening this long without needing the wake word again
    wake_verifier: str = ""            # a voice-specific verifier you trained with wakeword_tools.py (see README); empty = none
    wake_confirm: bool = False         # after the audio model fires, also check the transcript contains the name (cuts false wakes from look-alike words)


@dataclass
class RadioConfig:
    enabled: bool = False        # also needs BOB_RADIO_SECRET in .env (the same text on both robots)
    name: str = "Bob"            # this robot's name
    peer_name: str = "John"      # the other robot's name
    role: str = "listen"         # "listen" (wait for the other robot) or "connect" (call it): one of each
    transport: str = "bluetooth" # "bluetooth" or "wifi" (the same signed messages over your network or a VPN such as Tailscale)
    peer_address: str = ""       # the other robot's Bluetooth address, or (wifi) its host name or IP address; needed for role = "connect"
    channel: int = 3             # Bluetooth only: RFCOMM channel (1-30); both robots must use the same one
    port: int = 8765             # Wi-Fi only: the TCP port the listening robot opens; both robots must use the same one
    bind: str = "0.0.0.0"        # Wi-Fi only, for the listening robot: which address to listen on ("0.0.0.0" = every network)
    ai_max_per_minute: int = 6   # most messages Claude may send per minute (keeps robot chatter cheap)


@dataclass
class MusicConfig:
    enabled: bool = False        # a Bluetooth speaker + AirPlay receiver (run install_music.sh once first)
    bluetooth: bool = True
    airplay: bool = True
    airplay_bus: str = "session" # where shairport-sync's D-Bus interface lives; "session" for the user service install_music.sh sets up
    exclusive: bool = True       # a new source pauses the older one, so two phones don't play over each other
    initial_volume: float = 0.8  # each new music stream starts at this level (0-1); tuned for the small speaker, which is quieter than it sounds
    max_volume: float = 0.90     # the most Bob or the console may set (0-1). It does not limit the phone's own volume keys
    duck_level: float = 0.25     # while Bob speaks, the music falls to this fraction of its volume
    duck_hold_s: float = 0.8     # ...and returns this long after he finishes, so it doesn't bounce between sentences
    mic_deaf_while_playing: bool = True  # hands-free listening ignores the room while music plays (lyrics would be transcribed)
    poll_seconds: float = 1.0


@dataclass
class TimelineConfig:
    enabled: bool = False        # record what Bob saw, decided and did in logs/timeline (see manual 03, /timeline)
    thumbnails: bool = True      # keep small camera pictures too. They can show people
    thumb_every_s: float = 10.0  # at most one picture this often
    thumb_width: int = 320
    keep_days: float = 7.0       # older records are deleted
    max_mb: int = 200            # the folder never grows beyond this; the oldest files go first


@dataclass
class HomeConfig:
    enabled: bool = False        # let Bob turn the lights in his room on and off through Home Assistant (needs HA_TOKEN in .env)
    url: str = "http://homeassistant.local:8123"   # your Home Assistant, e.g. "http://192.168.1.20:8123"
    wifi: list = field(default_factory=list)       # Wi-Fi network names where Home Assistant exists, e.g. ["Adam's House"]. Empty = try everywhere
    rooms: list = field(default_factory=list)      # the Home Assistant areas Bob may control, e.g. ["Kitchen", "Living Room"]
    location_entity: str = ""    # a sensor whose state is the room Bob is in, e.g. "sensor.bob_area" (Bluetooth room tracking in HA)
    quiet_start: str = "22:00"   # between these times Bob may not turn lights ON (off is fine). Empty = no quiet hours
    quiet_end: str = "07:00"
    max_per_minute: int = 6      # most light changes Claude may make in a minute
    cooldown_s: float = 30.0     # least time between changes to the same room's lights, so he can't flicker them
    dark_below: float = 40.0     # camera brightness (0-255) under this counts as "dark"
    bright_above: float = 90.0   # ...and over this as "bright"; in between is "dim"
    # Room tags: printed AprilTags by each door that tell Bob which room he is in (see manual 19)
    tags: dict = field(default_factory=dict)   # tag number -> room, for example { 1 = "Kitchen", 2 = "Living Room" }
    tag_family: str = "tag36h11" # "tag36h11" (the standard AprilTag), "tag25h9" or "aruco4x4_50"
    tag_min_px: float = 40.0     # a tag must look at least this wide (pixels) to be believed: close to it, not seen through a door
    tag_valid_s: float = 300.0   # a sighting is trusted for this long
    tag_max_move_s: float = 20.0 # ...and until the wheels have run this many seconds since it (he can't feel leaving a room)
    tag_scan_hz: float = 3.0     # how often the camera is checked for tags
    tag_search_speed: float = 0.35   # /locate and find_my_room: how fast Bob turns on the spot looking for a tag
    tag_arrive_px: float = 180.0 # going to a room: he has arrived when its tag looks this wide in the picture (he is right at it)
    goto_speed: float = 0.35     # ...and how fast he approaches it (the speed cap still applies)
    goto_seconds: float = 90.0   # ...and how long he tries before giving up
    paths: dict = field(default_factory=dict)   # optional routes, room -> tag numbers to reach in order, e.g. { Kitchen = [5, 1] } (door tag 5, then the kitchen tag)
    tag_search_seconds: float = 25.0 # ...and how long he looks before giving up


@dataclass
class PowerConfig:
    enabled: bool = True         # people can power the Pi off with /shutdown (two steps; Claude cannot). Needs ./install_power.sh unless sudo is already open
    who: list = field(default_factory=lambda: ["owner", "operator"])   # which kinds of user: owner, operator (shared console), viewer (shared console), dashboard
    confirm_seconds: float = 30.0   # /shutdown confirm must follow within this time


@dataclass
class BatteryConfig:
    enabled: bool = False        # Bob runs on a Waveshare UPS HAT (E) and reads it (manual 38). Needs I2C switched on
    bus: int = 1                 # the Pi's I2C bus number
    address: int = 0x2D          # the board's address
    warn_percent: float = 20.0   # he says the battery is low at this many percent (5-60)...
    warn_cell_v: float = 3.4     # ...or when the weakest cell is below this many volts (3.2-3.8)
    shutdown: bool = True        # switch the Pi off cleanly before the battery is empty
    empty_cell_v: float = 3.15   # empty = the weakest cell below this (3.0-3.5)...
    empty_for_s: float = 60.0    # ...for this long, with nothing charging it (20-300)
    say: bool = True             # say the warnings out loud too (never in sleep mode, or while muted)


@dataclass
class GamepadConfig:
    enabled: bool = False        # drive with an Xbox controller (see manual 22)
    device: str = "auto"         # "auto" finds /dev/input/js*; or a path such as "/dev/input/js1"
    deadzone: float = 0.15       # stick wobble below this is ignored
    slow_factor: float = 0.4     # speed while the slow button (LB) is held
    axis_turn: int = 0           # left stick left/right   (the numbers below are the Xbox layout of Linux's xpad driver)
    axis_throttle: int = 1       # left stick up/down
    btn_talk: int = 0            # A
    btn_estop: int = 1           # B
    btn_resume: int = 3          # Y
    btn_slow: int = 4            # LB
    btn_back: int = 6            # Back / View (hold to release the e-stop)
    btn_drive: int = 7           # Start / Menu


@dataclass
class MicrobitConfig:
    enabled: bool = False        # drive with a BBC micro:bit (see manual 27)
    transport: str = "usb"       # "usb" (a cable, or the plugged-in bridge micro:bit) or "ble" (Bluetooth straight to a V2 micro:bit)
    device: str = "auto"         # usb: "auto" finds a micro:bit by its USB name; or a path such as "/dev/ttyACM0"
    ble_name: str = ""           # ble: the five letters in its name, e.g. "tupaz" for "BBC micro:bit [tupaz]" (empty = any micro:bit: not advised)
    ble_address: str = ""        # ble: or its Bluetooth address, which wins over the name
    baud: int = 115200
    deadzone: float = 0.2        # tilt below this (fraction of full tilt) is ignored
    speed: float = 0.6           # full tilt drives at this fraction of the speed cap (the cap still applies on top)
    drive: bool = True           # false = the micro:bit can only press the emergency stop
    key: str = ""                # a short word the micro:bit program also knows; without it, drive and talk lines are ignored. E-stop never needs it
    allow_clear: bool = False    # true = holding B on the micro:bit may release the emergency stop (off: use /clear)


@dataclass
class RemoteConfig:
    enabled: bool = False        # a shared console: friends with a Pi login attach with `bob-console` (see manual 20)
    socket: str = "/tmp/bob-console.sock"
    operators: list = field(default_factory=lambda: ["bobops"])   # Linux groups whose members may run commands
    viewers: list = field(default_factory=lambda: ["bobview"])    # Linux groups that may only watch (and press the emergency stop)
    deny: list = field(default_factory=lambda: ["quit"])          # commands only the owner may run
    max_clients: int = 4


@dataclass
class IndexConfig:
    enabled: bool = True         # a searchable index of the timeline, notes, people, radio, warnings and manuals (/search)
    interval_s: float = 5.0      # how often it reads new records
    keep_days: float = 30.0      # radio and warning records older than this are dropped (the timeline has its own limit)
    log_warnings: bool = True    # include WARNING and ERROR lines from logs/bob.log
    manuals: bool = True         # include the manuals and README
    max_rows: int = 200000       # a safety net on the size of the index
    ai: bool = False             # let Claude search past timeline and radio records (the recall tool). Live: /index ai on


@dataclass
class BrainConfig:
    model: str = "claude-opus-5-5"
    effort: str = "low"          # low | medium | high - low keeps reactions snappy
    max_tokens: int = 16000
    tick_seconds: float = 2.0    # pause between autonomous ticks (in "change" mode: the least time between thoughts)
    think_when: str = "interval" # "interval" = think every tick_seconds; "change" = only when something changed (cheaper, manual 04)
    idle_max_s: float = 60.0     # "change" mode: think at least this often even if nothing happened
    change_percent: float = 4.0  # "change" mode: think when this % of the picture changed noticeably
    change_distance_cm: float = 15.0   # "change" mode: ...or when the distance sensor moved this far
    max_steps_per_tick: int = 8  # tool rounds per tick before forcing a new tick
    fallbacks: bool = True       # server-side refusal fallback
    start_paused: bool = False
    goal: str = (
        "Explore your surroundings carefully, avoid bumping into things, and be a "
        "friendly companion to any people you meet."
    )


@dataclass
class AlertsConfig:
    enabled: bool = False        # needs HEARTBEAT_URL and/or NOTIFY_URL in .env (manual 23)
    heartbeat_every_s: float = 60.0   # how often Bob pings the dead man's switch
    cooldown_s: float = 300.0    # least time between two notifications of the same kind
    notify: list = field(default_factory=lambda: ["restart", "estop", "camera", "power", "battery", "update", "vitals"])   # which events send a notification; also: start, stopped


@dataclass
class UpdateConfig:
    channel: str = "commit"      # what /update follows: "commit" = the latest commit on main; "release" = the newest numbered release (manual 23)


@dataclass
class SleepConfig:
    enabled: bool = False        # follow the schedule below (/sleep on|off works either way)
    start: str = "23:00"         # asleep from...
    end: str = "07:00"           # ...until
    wake_for_s: float = 120.0    # someone speaking to him wakes him this long
    idle_max_s: float = 900.0    # asleep, he still takes a routine look this often
    change_percent: float = 15.0 # ...or when this % of the picture changes (a big change, not a passer-by)


@dataclass
class StartupConfig:
    stagger: bool = True         # start the heavy parts one at a time, waiting for the CPU to calm down, so boot doesn't overload the Pi
    calm_cpu_percent: float = 60.0   # a part starts once the CPU is below this busy for two checks in a row...
    max_wait_s: float = 25.0     # ...or after waiting this long
    step_pause_s: float = 2.0    # least pause between parts


@dataclass
class ColorsConfig:
    enabled: bool = True         # /color and Claude's see_colors tool: which colours the camera sees and where (manual 28). Only looks, never drives
    min_percent: float = 1.0     # a colour must fill at least this much of the picture (in one patch) to be reported
    min_saturation: int = 90     # 0-255. Duller colours than this are called grey/white/black, not a colour
    min_value: int = 60          # 0-255. Darker than this is not given a colour name
    white_saturation: int = 40   # white = this pale or paler...
    white_value: int = 190       # ...and at least this bright
    black_value: int = 45        # black = darker than this
    # /color follow COLOR: Bob turns toward the colour and drives up to it, until someone stops him (manual 28)
    follow_speed: float = 0.4    # top speed while following (the /speed cap still applies on top)
    follow_percent: float = 15.0 # he stops coming closer once the colour fills this much of the picture (how near he gets)
    follow_distance_cm: int = 0  # with a distance sensor: stop coming closer at this distance (cm). 0 = go by picture size only. Keep it above [sensor] stop_cm
    follow_search_speed: float = 0.0   # how fast he turns on the spot while looking for the colour (0-1). 0 = automatic: half of follow_speed
    follow_deadzone: float = 0.10   # ignore a colour this close to the centre line (0 = centre, 1 = edge)
    follow_turn_gain: float = 0.9
    follow_search_s: float = 0.0 # when the colour is out of sight he turns on the spot until he finds it. 0 = keep turning for as long as it takes;
                                 # otherwise give up after this many seconds, wait still and keep watching


@dataclass
class BleConfig:
    enabled: bool = False        # control Bob from the Bob app over Bluetooth LE when there is no Wi-Fi (manual 31). Needs: pip install bless, BlueZ, and the app paired once over the network
    open_estop: bool = True      # anyone nearby may send the emergency stop without a key (it only ever stops him)
    max_per_second: float = 20.0 # the most messages per second he will act on


@dataclass
class DanceConfig:
    enabled: bool = True         # /dance: a little routine of wiggles, spins and steps that keeps him roughly where he is (manual 30)
    speed: float = 0.5           # how fast the moves are (the /speed cap still applies on top)
    default_seconds: float = 30.0   # how long a dance lasts when you don't say
    max_seconds: float = 300.0   # the longest a single dance may last
    sounds: bool = True          # play beeps and chirps along with the moves


@dataclass
class RecordConfig:
    enabled: bool = True         # allow /record: pictures together with the steering, for a self-driving model (manual 35). It still only runs when you start it
    fps: float = 5.0             # pictures a second
    default_minutes: float = 5.0    # how long a recording lasts when you don't say
    max_minutes: float = 30.0    # the longest a single recording may last
    max_mb: int = 2000           # all recordings together; he stops when they reach this
    keep_free_mb: int = 1000     # and when the memory card has less than this left


@dataclass
class SelfDriveConfig:
    enabled: bool = False        # allow /selfdrive: something looks through the camera and says how to steer along a way you recorded (manual 37)
    model: str = "memory"        # "memory" (Bob himself), or "gnm" or "vint" on a driving computer. Live: /selfdrive model vint, or the app
    steer: bool = False          # true = with "memory", he really drives, for as long as somebody holds the button in the app and stays next to him
    pace: float = 0.6            # how fast then, as a part of the speed cap (0.2 to 1)
    expire_s: float = 0.8        # what was said counts for this long after its picture was taken
    extra_drives: int = 4        # memory also learns from this many other recordings of the same way, so he knows it from a little beside the line (0 = none)
    tag_cm: float = 15.0         # the size of the printed route tags (numbers from 100 up): the side of the black square in cm. 0 = doesn't look for any


@dataclass
class RoutinesConfig:
    enabled: bool = True         # run the routines you set up (/routine add, or Manage Bob in the app; manual 36). None until you add one
    timezone: str = ""           # e.g. "America/Los_Angeles"; empty = the Pi's own time zone


@dataclass
class FacesConfig:
    enabled: bool = False        # recognise people who asked to be remembered (manual 26). Off until you turn it on
    match_threshold: float = 0.40   # how alike two faces must be to count as the same person (SFace's own default is 0.363)
    margin: float = 0.05         # and how much better than the next person, so two lookalikes give "don't know"
    samples_to_take: int = 5     # pictures taken when someone is introduced
    sample_gap_s: float = 0.6    # pause between them
    confirm_seconds: float = 30.0   # time to type /face remember confirm
    max_people: int = 20
    max_samples: int = 8         # per person; when full, the newest replaces the most similar old one


@dataclass
class Config:
    drive: DriveConfig = field(default_factory=DriveConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)
    stream: StreamConfig = field(default_factory=StreamConfig)
    sensor: SensorConfig = field(default_factory=SensorConfig)
    follow: FollowConfig = field(default_factory=FollowConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    mic: MicConfig = field(default_factory=MicConfig)
    robot: RobotConfig = field(default_factory=RobotConfig)
    radio: RadioConfig = field(default_factory=RadioConfig)
    music: MusicConfig = field(default_factory=MusicConfig)
    timeline: TimelineConfig = field(default_factory=TimelineConfig)
    index: IndexConfig = field(default_factory=IndexConfig)
    home: HomeConfig = field(default_factory=HomeConfig)
    remote: RemoteConfig = field(default_factory=RemoteConfig)
    gamepad: GamepadConfig = field(default_factory=GamepadConfig)
    microbit: MicrobitConfig = field(default_factory=MicrobitConfig)
    power: PowerConfig = field(default_factory=PowerConfig)
    battery: BatteryConfig = field(default_factory=BatteryConfig)
    startup: StartupConfig = field(default_factory=StartupConfig)
    alerts: AlertsConfig = field(default_factory=AlertsConfig)
    update: UpdateConfig = field(default_factory=UpdateConfig)
    sleep: SleepConfig = field(default_factory=SleepConfig)
    faces: FacesConfig = field(default_factory=FacesConfig)
    colors: ColorsConfig = field(default_factory=ColorsConfig)
    dance: DanceConfig = field(default_factory=DanceConfig)
    record: RecordConfig = field(default_factory=RecordConfig)
    selfdrive: SelfDriveConfig = field(default_factory=SelfDriveConfig)
    routines: RoutinesConfig = field(default_factory=RoutinesConfig)
    ble: BleConfig = field(default_factory=BleConfig)
    brain: BrainConfig = field(default_factory=BrainConfig)

    def robot_name(self) -> str:
        """What this robot is called: [robot] name, else [radio] name, else Bob."""
        return " ".join((self.robot.name.strip() or self.radio.name.strip() or "Bob").split())[:30] or "Bob"


def _follow_the_name(cfg: Config) -> None:
    """A renamed robot listens for its new name: the wake word follows it unless you set one yourself, and Whisper's usual mishearings of
    "Bob" (mom, bub...) are dropped, since they are not mishearings of the new name."""
    name = cfg.robot_name()
    if name.lower() == "bob":
        return
    if cfg.mic.wake_word.strip().lower() == "bob":
        cfg.mic.wake_word = name.lower()
    if list(cfg.mic.name_aliases) == list(MicConfig().name_aliases):
        cfg.mic.name_aliases = []


# Settings that only make sense with certain words. A typo here must stop Bob, not quietly pick another behaviour
# (for example "dcc" would otherwise be treated as servo mode and drive the wrong hardware).
CHOICES = {
    ("selfdrive", "model"): ("memory", "gnm", "vint"),
    ("drive", "type"): ("dc", "servo"),
    ("drive", "pwm"): ("auto", "hardware", "pigpio", "software"),
    ("camera", "source"): ("auto", "csi", "usb"),
    ("audio", "tts"): ("piper", "espeak-ng"),
    ("audio", "player"): ("auto", "pw-play", "aplay"),
    ("mic", "mode"): ("hands-free", "handsfree", "auto", "push-to-talk", "ptt", "push"),
    ("mic", "wake_engine"): ("openwakeword", "text", "off"),
    ("radio", "role"): ("listen", "connect"),
    ("radio", "transport"): ("bluetooth", "wifi"),
    ("brain", "think_when"): ("interval", "change"),
    ("music", "airplay_bus"): ("session", "system"),
    ("home", "tag_family"): ("tag36h11", "tag25h9", "aruco4x4_50"),
    ("update", "channel"): ("commit", "release"),
    ("drive", "drive_style"): ("tank", "mecanum"),
    ("brain", "effort"): ("low", "medium", "high", "xhigh", "max"),
}


# Settings /set may change while Bob runs. Only ones that are read fresh every time they are used belong here (checked one by one),
# each with the range it may take. Pins, wheel counts, speed and move-time limits are NOT here: change those in config.local.toml
# and restart, so a typed command can never loosen a safety limit or point a motor at the wrong pin.
LIVE_SETTINGS = {
    ("colors", "min_percent"): (0.1, 50.0),
    ("colors", "min_saturation"): (0, 255),
    ("colors", "min_value"): (0, 255),
    ("colors", "white_saturation"): (0, 255),
    ("colors", "white_value"): (0, 255),
    ("colors", "black_value"): (0, 255),
    ("colors", "follow_speed"): (0.1, 1.0),
    ("colors", "follow_percent"): (1.0, 80.0),
    ("colors", "follow_distance_cm"): (0, 300),
    ("colors", "follow_search_s"): (0.0, 3600.0),
    ("colors", "follow_search_speed"): (0.0, 1.0),
    ("brain", "tick_seconds"): (0.5, 600.0),
    ("brain", "think_when"): None,
    ("brain", "idle_max_s"): (5.0, 3600.0),
    ("brain", "change_percent"): (0.1, 100.0),
    ("brain", "change_distance_cm"): (1.0, 400.0),
    ("brain", "max_steps_per_tick"): (1, 20),
    ("brain", "effort"): None,
    ("brain", "fallbacks"): None,
    ("selfdrive", "model"): None,
    ("drive", "left_invert"): None,
    ("drive", "right_invert"): None,
}


# Live settings the app's editor leaves out: wheel inversion is permanent hardware set-up, not a preference.
APP_HIDDEN_SECTIONS = {"drive"}


# What each one is, in plain words, for the app's editor (a test checks none is missing).
SETTING_LABELS = {
    "selfdrive.model": "Self-driving: who finds the way (GNM and ViNT need another computer)",
    "colors.min_percent": "Smallest colour patch to notice (% of the picture)",
    "colors.min_saturation": "How strong a colour must be",
    "colors.min_value": "How bright a colour must be",
    "colors.white_saturation": "White: most colour allowed",
    "colors.white_value": "White: how bright it must be",
    "colors.black_value": "Black: how dark it must be",
    "colors.follow_speed": "Following a colour: speed",
    "colors.follow_percent": "Following a colour: stop when it fills this % of the picture",
    "colors.follow_distance_cm": "Following a colour: stop this far away (cm, 0 = off)",
    "colors.follow_search_s": "Following a colour: how long to look for it (seconds, 0 = until he finds it)",
    "colors.follow_search_speed": "Following a colour: turning speed while looking (0 = automatic)",
    "brain.tick_seconds": "Pause between Bob's thoughts (seconds)",
    "brain.think_when": "When Bob thinks: all the time, or when something changes",
    "brain.idle_max_s": "Longest he goes without thinking when nothing changes (seconds)",
    "brain.change_percent": "How much the picture must change to count (%)",
    "brain.change_distance_cm": "How much the distance must change to count (cm)",
    "brain.max_steps_per_tick": "Most steps in one thought",
    "brain.effort": "How hard Claude thinks (more costs more)",
    "brain.fallbacks": "Try another Claude model when one can't answer",
}


def setting_info(cfg) -> list[dict]:
    """The live settings for the app's editor: key, a plain label, current value, kind (bool, int, number, text, choice) and its limits."""
    rows = []
    for (section, key), bounds in LIVE_SETTINGS.items():
        if section in APP_HIDDEN_SECTIONS:
            continue
        default = getattr(getattr(Config(), section), key)
        kind = "bool" if isinstance(default, bool) else "int" if isinstance(default, int) else \
            "number" if isinstance(default, float) else "text"
        choices = CHOICES.get((section, key))
        name = f"{section}.{key}"
        row = {"key": name, "label": SETTING_LABELS.get(name, name), "value": getattr(getattr(cfg, section), key), "kind": "choice" if choices else kind}
        if bounds:
            row["min"], row["max"] = bounds
        if choices:
            row["choices"] = list(choices)
        rows.append(row)
    return rows


def parse_setting(section: str, key: str, text: str):
    """The typed value for `/set section.key text`. Raises ValueError with a plain sentence if it can't be used."""
    if (section, key) not in LIVE_SETTINGS:
        raise ValueError(f"{section}.{key} can't be changed while Bob runs. Edit config.local.toml and restart him "
                         f"(/set works on: {', '.join(f'{s}.{k}' for s, k in LIVE_SETTINGS)})")
    default = getattr(getattr(Config(), section), key)
    text = text.strip()
    if isinstance(default, bool):
        if text.lower() not in ("true", "false", "on", "off", "yes", "no"):
            raise ValueError(f"{section}.{key} is on or off")
        value = text.lower() in ("true", "on", "yes")
    elif isinstance(default, int):
        try:
            value = int(text)
        except ValueError:
            raise ValueError(f"{section}.{key} should be a whole number") from None
    elif isinstance(default, float):
        try:
            value = float(text)
        except ValueError:
            raise ValueError(f"{section}.{key} should be a number") from None
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError(f"{section}.{key} should be a number")
    else:
        value = text
    allowed = CHOICES.get((section, key))
    if allowed and str(value).lower() not in allowed:
        raise ValueError(f"{section}.{key} should be one of: {', '.join(allowed)}")
    bounds = LIVE_SETTINGS[(section, key)]
    if bounds and not bounds[0] <= value <= bounds[1]:
        raise ValueError(f"{section}.{key} should be between {bounds[0]:g} and {bounds[1]:g}")
    return value


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return repr(value)


def save_local(path: Path, section: str, key: str, value) -> None:
    """Put `key = value` under [section] in config.local.toml, keeping the rest of the file (and its comments) as it is."""
    text = path.read_text() if path.exists() else ""
    lines = text.splitlines()
    header = re.compile(rf"^\s*\[{re.escape(section)}\]\s*(#.*)?$")
    any_header = re.compile(r"^\s*\[")
    new_line = f"{key} = {_toml_value(value)}"
    start = next((i for i, l in enumerate(lines) if header.match(l)), None)
    if start is None:
        lines += ([""] if lines and lines[-1].strip() else []) + [f"[{section}]", new_line]
    else:
        end = next((i for i in range(start + 1, len(lines)) if any_header.match(lines[i])), len(lines))
        found = next((i for i in range(start + 1, end) if re.match(rf"^\s*{re.escape(key)}\s*=", lines[i])), None)
        if found is not None:
            lines[found] = new_line
        else:
            at = end
            while at > start + 1 and not lines[at - 1].strip():      # after the section's last real line, not after its blank gap
                at -= 1
            lines.insert(at, new_line)
    out = "\n".join(lines) + "\n"
    tomllib.loads(out)                                               # never write a file Bob could not read back
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(out)
    os.replace(tmp, path)


def load(path: Path) -> Config:
    """config.toml, then config.local.toml beside it (your own choices; not committed) on top."""
    cfg = Config()
    for source in (path, path.with_name("config.local.toml")):
        if source.exists():
            _apply(cfg, source)
    _follow_the_name(cfg)
    return cfg


def _apply(cfg: Config, path: Path) -> None:
    data = tomllib.loads(path.read_text())
    sections = {f.name for f in fields(cfg)}
    for name in data:
        if name not in sections:
            raise ValueError(f"{path}: unknown section [{name}] (known: {', '.join(sorted(sections))})")
    for section in fields(cfg):
        values = data.get(section.name, {})
        target = getattr(cfg, section.name)
        known = {f.name: f for f in fields(target)}
        for key, value in values.items():
            if key not in known:
                raise ValueError(f"{path}: unknown setting [{section.name}] {key}")
            default = getattr(target, key)
            if isinstance(default, float) and isinstance(value, int):
                value = float(value)
            if type(value) is not type(default):
                raise ValueError(f"{path}: [{section.name}] {key} should be {type(default).__name__}")
            allowed = CHOICES.get((section.name, key))
            if allowed and str(value).lower() not in allowed:
                raise ValueError(f"{path}: [{section.name}] {key} = {value!r} isn't one of: {', '.join(allowed)}")
            setattr(target, key, value)
