"""Profiles: what Bob lets each person do (manual 32).

One file on Bob, profiles.toml (next to config.toml; never copied by deploy.sh, never in git). A section for everyone, and one per person:

    [everyone]                       # anyone who has no profile of their own
    deny = ["shutdown", "set", "calibrate", "update"]
    max_speed = 0.5

    [person.kai]                     # a Pi login, or the name an app device was paired for (case doesn't matter)
    max_speed = 0.35                 # only ever LOWERS Bob's own /speed cap
    deny = ["shutdown", "set", "calibrate", "music"]
    claude_model = "haiku"           # Claude, when he is answering Kai
    daily_usd = 0.50                 # Kai's Claude spending per day (0 = no limit)
    api_key = "ANTHROPIC_API_KEY_KAI" # the NAME of a secret in the vault (vault.py set ANTHROPIC_API_KEY_KAI): Kai's own key, billed to it
    about = "Kai is 9 and loves dinosaurs. Keep it simple and kind."
    goal = "Play hide and seek."

    [claude]
    per_person_keys_only = true      # no shared Anthropic key at all: see below

A person's section only needs what is different: everything else comes from [everyone]. The owner (the account Bob runs as) is never limited:
his profile can only set the Claude settings, the key, `about` and `goal`.

With per_person_keys_only, every chat uses the speaker's own key (their `api_key`, else ANTHROPIC_API_KEY_<NAME>), and Bob's own
thinking (nobody speaking) uses the owner's. ANTHROPIC_API_KEY is never used. No key means a spoken "ask the owner" (or a quiet skip).

What the words in `commands` / `deny` mean: any console command without its slash ("dance", "color", "music", "shutdown"...), plus
    drive   driving by hand (the app's stick, W A S D, /fwd /back /left /right /move /strafe /drive, Bluetooth), AND Claude moving while he answers them
    follow, goto, music, lights, radio   the command AND Claude's matching tool while he answers them
The emergency stop, /help and /me always work. Permanent things (pins, wheel inversion, trims, the wheel set-up) are not in profiles at all.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import threading
import time
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

log = logging.getLogger("bob.profiles")

OWNER = "(owner)"
ALWAYS = {"estop", "help", "me", "record", "selfdrive"}                         # nobody can be stopped from stopping Bob, or from asking what they may do
ALIASES = {"stop": "estop", "h": "help", "?": "help", "whoami": "me", "hush": "pause", "go": "resume", "auto": "resume",
           "tell": "ask", "colour": "color", "colors": "color", "colours": "color", "cam": "camera", "mic": "listen",
           "vault": "secrets", "bluetooth": "ble", "profiles": "profile", "cost": "usage",
           "faces": "face", "sensor": "range", "unmute": "mute", "exit": "quit", "nickname": "nick", "nicknames": "nick", "pins": "pin",
           "home": "lights", "find": "follow", "wheels": "calibrate", "routines": "routine",              # the command and the feature it belongs to
           "fwd": "drive", "back": "drive", "left": "drive", "right": "drive", "move": "drive", "strafe": "drive"}
# Claude's tools that a profile can take away while he is answering that person (tool -> the word in `deny`).
TOOL_FEATURE = {"drive": "drive", "set_wheels": "drive", "follow_person": "follow", "find_person": "follow", "music": "music",
                "home": "lights", "find_my_room": "goto", "go_to_room": "goto", "radio_send": "radio", "recall": "recall"}
EFFORTS = {"", "low", "medium", "high", "xhigh", "max"}


@dataclass(frozen=True)
class Profile:
    name: str = "everyone"
    commands: tuple = ("*",)          # what they may use; "*" = everything they could already use
    deny: tuple = ()                  # taken away again (wins over `commands`)
    max_speed: float = 1.0            # 0-1: a ceiling under Bob's own /speed cap (1 = no extra limit)
    chat: bool = True                 # may talk to Claude
    claude_model: str = ""            # "" = Bob's own; or "haiku" / "sonnet" / "opus" / a model id
    claude_effort: str = ""           # "" = Bob's own
    daily_usd: float = 0.0            # Claude spending per day for this person (0 = no limit)
    api_key: str = ""                 # the name of a vault secret with this person's own Anthropic key ("" = Bob's)
    about: str = ""                   # told to Claude when he answers them
    goal: str = ""
    owner: bool = False               # the owner: limits never apply

    def allows(self, word: str) -> bool:
        w = ALIASES.get(word.lower(), word.lower())
        if self.owner or w in ALWAYS:
            return True
        if w in self.deny:
            return False
        return "*" in self.commands or w in self.commands

    def allows_tool(self, tool: str) -> bool:
        feature = TOOL_FEATURE.get(tool)
        return feature is None or self.allows(feature)

    def speed_scale(self, global_cap: float) -> float:
        """How much to shrink a move so it never goes above this person's ceiling (1.0 = untouched)."""
        if self.owner or self.max_speed >= 1.0 or global_cap <= 0:
            return 1.0
        return max(0.0, min(1.0, self.max_speed / global_cap))

    def summary(self) -> str:
        if self.owner:
            return "the owner: no limits" + (f"; Claude {self.claude_model}" if self.claude_model else "")
        parts = [f"may use {'everything' if '*' in self.commands else ', '.join(self.commands) or 'nothing'}"]
        if self.deny:
            parts.append(f"except {', '.join(self.deny)}")
        if self.max_speed < 1.0:
            parts.append(f"top speed {self.max_speed:g}")
        if not self.chat:
            parts.append("no talking to Claude")
        if self.claude_model or self.claude_effort:
            parts.append(f"Claude {self.claude_model or 'default'}/{self.claude_effort or 'default'}")
        if self.daily_usd:
            parts.append(f"${self.daily_usd:.2f} a day")
        if self.api_key:
            parts.append(f"own API key ({self.api_key})")
        return "; ".join(parts)

    def as_dict(self) -> dict:
        return {"name": self.name, "owner": self.owner, "commands": list(self.commands), "deny": list(self.deny), "max_speed": self.max_speed,
                "chat": self.chat, "daily_usd": self.daily_usd}


# What the app's editor offers as on/off switches: (the word, what it means). Taking one away puts it in `deny`.
FEATURES = [
    ("drive", "Drive Bob by hand, and let Claude move him for them"),
    ("follow", "Follow me and find a person"),
    ("goto", "Go to a room"),
    ("music", "Music and Bluetooth speaker"),
    ("lights", "Home lights"),
    ("radio", "Radio to other robots"),
    ("dance", "Dance"),
    ("color", "Colour finding and following"),
    ("camera", "Camera on and off"),
    ("listen", "Microphone on and off"),
    ("say", "Make Bob say things"),
    ("sleep", "Sleep mode"),
    ("pause", "Pause the AI"),
    ("resume", "Start the AI again after a pause"),
    ("speed", "Change the speed cap"),
    ("goal", "Change Bob's goal"),
    ("recall", "Let Claude look back through Bob's history for them"),
    ("usage", "See what Claude costs"),
    ("check", "Run the self-check"),
    ("trim", "Wheel trims"),
    ("calibrate", "Calibration and the wheel test"),
    ("face", "Face recognition"),
    ("shutdown", "Shut Bob down"),
]                                                        # (/set and /update are not here: only the owner can use them anyway)
PERSON_NAME = re.compile(r"[^\x00-\x1f\x7f\"\\]{1,40}")


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(float(value)) if isinstance(value, float) else str(value)
    if isinstance(value, (list, tuple)):
        if not all(isinstance(v, str) for v in value):
            raise ValueError("a list in a profile should hold only words")
        return "[" + ", ".join(json.dumps(v, ensure_ascii=False) for v in value) + "]"
    if not isinstance(value, str):                         # null, an object...: refuse, rather than save its text as if it were the value
        raise ValueError("a profile setting should be a number, true/false, text or a list of words")
    return json.dumps(value, ensure_ascii=False)


def render(doc: dict) -> str:
    """profiles.toml text for a document {"keys_only", "everyone", "people"} (what Profiles.document() gives). Raises ValueError for
    names that can't be written. The text is checked by Bob's own loader before it replaces anything (Profiles.save_document)."""
    READ_ONLY = {"problem", "owner", "features", "key_names", "rev"}      # what document() adds for the editor to look at; ignored when saving
    if not isinstance(doc, dict) or set(doc) - {"keys_only", "everyone", "people"} - READ_ONLY:
        raise ValueError("a profiles document has: keys_only, everyone, people")
    out = ["# Written by the Bob app (More, Manage Bob). Comments aren't kept; the file before the last save is profiles.toml.bak.", ""]
    if doc.get("keys_only"):
        out += ["[claude]", "per_person_keys_only = true", ""]
    def section(header: str, values) -> None:
        if not isinstance(values, dict):
            raise ValueError(f"{header} should be a set of settings")
        if values or header != "[everyone]":
            out.append(header)
            for key, value in values.items():
                if not re.fullmatch(r"[a-z_]+", str(key)):
                    raise ValueError(f"'{key}' isn't a setting name")
                out.append(f"{key} = {_toml_value(value)}")
            out.append("")
    for part in ("everyone", "people"):
        if doc.get(part) is not None and not isinstance(doc.get(part), dict):
            raise ValueError(f"'{part}' should be a set of settings")
    if doc.get("keys_only") is not None and not isinstance(doc.get("keys_only"), bool):
        raise ValueError("'keys_only' should be true or false")
    section("[everyone]", doc.get("everyone") or {})
    seen = set()
    for name, values in (doc.get("people") or {}).items():
        key = " ".join(str(name).lower().split())
        if not PERSON_NAME.fullmatch(key) or key in ("everyone", "(owner)"):
            raise ValueError(f"'{name}' can't be used as a person's name")
        if key in seen:
            raise ValueError(f"{name} is in the list twice")
        seen.add(key)
        section(f"[person.{json.dumps(key, ensure_ascii=False)}]", values)
    return "\n".join(out).rstrip() + "\n"


LOCKED = Profile(name="locked", commands=(), chat=False)    # what everyone but the owner gets while profiles.toml is broken
_FIELDS = {f.name: f for f in fields(Profile) if f.name not in ("name", "owner")}


def _check(section: str, data: dict) -> dict:
    out = {}
    for key, value in data.items():
        if key not in _FIELDS:
            raise ValueError(f"[{section}] has an unknown setting '{key}' (known: {', '.join(sorted(_FIELDS))})")
        if key in ("commands", "deny"):
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"[{section}] {key} should be a list of words, like [\"dance\", \"music\"]")
            value = tuple(ALIASES.get(v.lower().lstrip("/"), v.lower().lstrip("/")) for v in value)
        elif key in ("max_speed", "daily_usd"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"[{section}] {key} should be a number")
            value = float(value)
            if not math.isfinite(value):
                raise ValueError(f"[{section}] {key} should be an ordinary number")
            if key == "max_speed" and not 0.0 <= value <= 1.0:
                raise ValueError(f"[{section}] max_speed should be between 0 and 1")
            if key == "daily_usd" and value < 0:
                raise ValueError(f"[{section}] daily_usd can't be below 0")
        elif key == "chat":
            if not isinstance(value, bool):
                raise ValueError(f"[{section}] chat should be true or false")
        else:
            if not isinstance(value, str):
                raise ValueError(f"[{section}] {key} should be text in quotes")
            if key == "claude_effort" and value not in EFFORTS:
                raise ValueError(f"[{section}] claude_effort should be one of: {', '.join(sorted(EFFORTS - {''}))}")
            if key in ("about", "goal"):
                value = " ".join(value.split())[:600]                  # one tidy paragraph: a profile can't smuggle in extra prompt lines
        out[key] = value
    return out


def default_key_name(person: str) -> str:
    """The vault secret a person's Claude key is kept under unless their profile says otherwise: ANTHROPIC_API_KEY_KAI for kai."""
    return "ANTHROPIC_API_KEY_" + (re.sub(r"[^A-Z0-9]+", "_", person.upper()).strip("_") or "PERSON")


class Profiles:
    def __init__(self, path: Path | None, owner: str, clock=time.time, spend_path: Path | None = None):
        self.path, self.owner_name = (Path(path) if path else None), owner.lower()
        self.per_person_keys_only = False        # [claude] per_person_keys_only: no shared Anthropic key at all
        self._clock = clock
        self._lock = threading.Lock()
        self.everyone = Profile()
        self.people: dict[str, Profile] = {}
        self._raw_everyone: dict = {}                       # the sections as written, for the app's editor
        self._raw_people: dict[str, dict] = {}
        self._rev = ""                                      # fingerprint of the file as last read, so an edit made elsewhere isn't overwritten
        self._save_lock = threading.Lock()
        self.problem = ""
        self.spend_path = Path(spend_path) if spend_path else None
        self._spend: dict = {}
        self.load()
        self._load_spend()

    # ---- the file ---------------------------------------------------------------------------------------------------
    def load(self) -> str:
        """Read profiles.toml again. A broken file locks everyone but the owner out (fails closed) until it is fixed."""
        with self._lock:
            if self.path is None or not self.path.exists():
                self.everyone, self.people, self.problem = Profile(), {}, ""
                self._raw_everyone, self._raw_people, self._rev = {}, {}, ""
                self.per_person_keys_only = False
                return "no profiles.toml: everyone may do what their role allows (manual 32)"
            try:
                raw = self.path.read_bytes()
                self._rev = self._fingerprint(raw)
                everyone, people, raw_everyone, raw_people, keys_only = self._parse(raw.decode())
                self.everyone, self.people, self.problem = everyone, people, ""
                self._raw_everyone, self._raw_people, self.per_person_keys_only = raw_everyone, raw_people, keys_only
                return (f"profiles: everyone + {len(people)} people ({', '.join(sorted(people)) or 'none'})"
                        + ("; Claude keys: each person's own, no shared key" if keys_only else ""))
            except (OSError, ValueError, TypeError) as e:
                self.problem = str(e)
                log.error("profiles.toml is broken (%s): everyone but the owner is limited to the emergency stop until it is fixed", e)
                return f"PROFILES BROKEN: {e}. Only the owner can do anything until profiles.toml is fixed (/profile reload)"

    @staticmethod
    def _fingerprint(raw: bytes) -> str:
        return hashlib.sha256(raw).hexdigest()[:16]

    def _parse(self, text: str) -> tuple[Profile, dict, dict, dict, bool]:
        """(everyone, people, the [everyone] section, the people's sections, keys only) from the file's text. Raises ValueError."""
        data = tomllib.loads(text)
        for section in data:
            if section not in ("everyone", "person", "claude"):
                raise ValueError(f"unknown section [{section}]: use [everyone], [person.NAME] and [claude]")
        claude = data.get("claude", {})
        if not isinstance(claude, dict) or set(claude) - {"per_person_keys_only"}:
            raise ValueError("[claude] only has: per_person_keys_only = true or false")
        keys_only = claude.get("per_person_keys_only", False)
        if not isinstance(keys_only, bool):
            raise ValueError("[claude] per_person_keys_only should be true or false")
        def as_written(section: dict, checked: dict) -> dict:             # with command words under their one real name, as the editor knows them
            return {k: list(checked[k]) if k in ("commands", "deny") else v for k, v in section.items()}
        shared = data.get("everyone", {})
        if not isinstance(shared, dict):
            raise ValueError("[everyone] should be a section")
        checked = _check("everyone", shared)
        everyone, raw_everyone = Profile(name="everyone", **checked), as_written(shared, checked)
        people, raw_people = {}, {}
        if not isinstance(data.get("person", {}), dict):
            raise ValueError("[person.NAME] should be a section")
        for name, sect in data.get("person", {}).items():
            if not isinstance(sect, dict):
                raise ValueError(f"[person.{name}] should be a section")
            key, checked = name.lower(), _check(f"person.{name}", sect)
            # The owner doesn't follow [everyone]: notes, a model or a key meant for guests are not his.
            people[key] = replace(Profile() if key == self.owner_name else everyone, name=key, **checked)
            raw_people[key] = as_written(sect, checked)
        return everyone, people, raw_everyone, raw_people, keys_only

    # ---- editing (the app's Manage Bob) -----------------------------------------------------------------------------
    def document(self) -> dict:
        """What the editor shows: the sections as written in profiles.toml (a person's section holds only what differs from everyone's)."""
        with self._lock:
            return {"keys_only": self.per_person_keys_only, "everyone": json.loads(json.dumps(self._raw_everyone)),
                    "people": json.loads(json.dumps(self._raw_people)), "problem": self.problem, "owner": self.owner_name, "rev": self._rev}

    def save_document(self, doc: dict) -> str:
        """Replace profiles.toml with this document, but only if Bob's own rules accept it and nobody else has changed the file since: the
        old file is kept as profiles.toml.bak (or profiles.toml.broken when it couldn't be read, so a later save can't overwrite it).
        Raises ValueError otherwise, with nothing changed. Returns the same sentence load() does."""
        if self.path is None:
            raise ValueError("there is no profiles.toml to write to")
        text = render(doc)
        self._parse(text)                                                 # (the same checks as load: raises if anything is wrong)
        raw = text.encode()
        with self._save_lock:
            old = self.path.read_bytes() if self.path.exists() else None
            if (self._fingerprint(old) if old is not None else "") != self._rev:
                raise ValueError("profiles.toml was edited on the Pi and Bob hasn't read it yet. Type /profile reload on his console, then open this again")
            if doc.get("rev") is not None and doc["rev"] != self._rev:
                raise ValueError("the profiles were changed somewhere else while you had this open. Open it again and redo your change")
            if old is not None:
                self._write(self.path.with_name(self.path.name + (".broken" if self.problem else ".bak")), old)
            self._write(self.path, raw)
            return self.load()

    @staticmethod
    def _write(path: Path, raw: bytes) -> None:
        tmp = path.with_name(path.name + ".new")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    # ---- who is this -----------------------------------------------------------------------------------------------
    def person_for(self, by: str | None, role: str = "owner") -> str:
        """The person behind a request: the owner for the local console (by=None), a Pi login for the shared console, the person an app
        device was paired for ("app:NAME"), or a dashboard token's name. Lower case."""
        if by is None:
            return OWNER if role == "owner" else "someone"
        name = str(by).strip()
        from_app = name.startswith("app:")
        if from_app:
            name = name[4:]
        name = name.lower()
        if name == self.owner_name:
            return OWNER
        # The owner's dashboard token, and Bob's own controls (the gamepad, the micro:bit, the local console). These names only ever come
        # from Bob himself or the owner's own token: a person paired in the app is never one of them, whatever they are called.
        if not from_app and name in ("owner", "console", "gamepad", "microbit"):
            return OWNER
        return name or "someone"

    def for_person(self, person: str) -> Profile:
        with self._lock:
            if person == OWNER or person == self.owner_name:
                mine = self.people.get(self.owner_name)
                base = mine or Profile(name=self.owner_name)
                return replace(base, name=self.owner_name, commands=("*",), deny=(), max_speed=1.0, chat=True, owner=True)
            if self.problem:
                return replace(LOCKED, name=person)
            return self.people.get(person) or replace(self.everyone, name=person)

    def for_request(self, by: str | None, role: str = "owner") -> Profile:
        return self.for_person(self.person_for(by, role))

    def key_name(self, profile: Profile) -> str:
        """The vault secret holding this person's Anthropic key."""
        return profile.api_key or default_key_name(profile.name)

    def describe(self) -> str:
        with self._lock:
            if self.problem:
                return f"profiles.toml is BROKEN ({self.problem}): only the owner can do anything"
            lines = ["Claude keys: each person's own (no shared key)" if self.per_person_keys_only else "Claude keys: the shared key, unless a person has their own"]
            lines.append(f"everyone: {self.everyone.summary()}")
            lines += [f"{name}: {p.summary()}" for name, p in sorted(self.people.items())]
        return "\n".join(lines)

    # ---- spending -----------------------------------------------------------------------------------------------------
    def _today(self) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(self._clock()))

    def _load_spend(self) -> None:
        if self.spend_path and self.spend_path.exists():
            try:
                data = json.loads(self.spend_path.read_text())
                self._spend = data if isinstance(data, dict) else {}
            except (OSError, ValueError):
                self._spend = {}

    def spent_today(self, person: str) -> float:
        with self._lock:
            return float(self._spend.get(self._today(), {}).get(person, 0.0))

    def add_spend(self, person: str, usd: float) -> None:
        with self._lock:
            today = self._today()
            self._spend = {today: self._spend.get(today, {})}                 # only today is kept
            self._spend[today][person] = round(self._spend[today].get(person, 0.0) + usd, 6)
            if self.spend_path:
                try:
                    tmp = self.spend_path.with_name(self.spend_path.name + ".tmp")
                    tmp.write_text(json.dumps(self._spend))
                    tmp.replace(self.spend_path)
                except OSError:
                    pass

    def over_budget(self, profile: Profile) -> bool:
        return bool(profile.daily_usd) and not profile.owner and self.spent_today(profile.name) >= profile.daily_usd
