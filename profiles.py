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

import json
import logging
import re
import threading
import time
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

log = logging.getLogger("bob.profiles")

OWNER = "(owner)"
ALWAYS = {"estop", "help", "me"}                         # nobody can be stopped from stopping Bob, or from asking what they may do
ALIASES = {"stop": "estop", "h": "help", "?": "help", "whoami": "me", "hush": "pause", "go": "resume", "auto": "resume",
           "tell": "ask", "colour": "color", "colors": "color", "colours": "color", "cam": "camera", "mic": "listen",
           "vault": "secrets", "bluetooth": "ble", "profiles": "profile", "cost": "usage",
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
                self.per_person_keys_only = False
                return "no profiles.toml: everyone may do what their role allows (manual 32)"
            try:
                data = tomllib.loads(self.path.read_text())
                for section in data:
                    if section not in ("everyone", "person", "claude"):
                        raise ValueError(f"unknown section [{section}]: use [everyone], [person.NAME] and [claude]")
                claude = data.get("claude", {})
                if not isinstance(claude, dict) or set(claude) - {"per_person_keys_only"}:
                    raise ValueError("[claude] only has: per_person_keys_only = true or false")
                keys_only = claude.get("per_person_keys_only", False)
                if not isinstance(keys_only, bool):
                    raise ValueError("[claude] per_person_keys_only should be true or false")
                everyone = Profile(name="everyone", **_check("everyone", data.get("everyone", {})))
                people = {}
                for name, sect in (data.get("person") or {}).items():
                    if not isinstance(sect, dict):
                        raise ValueError(f"[person.{name}] should be a section")
                    key = name.lower()
                    people[key] = replace(everyone, name=key, **_check(f"person.{name}", sect))
                self.everyone, self.people, self.problem = everyone, people, ""
                self.per_person_keys_only = keys_only
                return (f"profiles: everyone + {len(people)} people ({', '.join(sorted(people)) or 'none'})"
                        + ("; Claude keys: each person's own, no shared key" if keys_only else ""))
            except (OSError, ValueError, TypeError) as e:
                self.problem = str(e)
                log.error("profiles.toml is broken (%s): everyone but the owner is limited to the emergency stop until it is fixed", e)
                return f"PROFILES BROKEN: {e}. Only the owner can do anything until profiles.toml is fixed (/profile reload)"

    # ---- who is this -----------------------------------------------------------------------------------------------
    def person_for(self, by: str | None, role: str = "owner") -> str:
        """The person behind a request: the owner for the local console (by=None), a Pi login for the shared console, the person an app
        device was paired for ("app:NAME"), or a dashboard token's name. Lower case."""
        if by is None:
            return OWNER if role == "owner" else "someone"
        name = str(by).strip()
        if name.startswith("app:"):
            name = name[4:]
        name = name.lower()
        if name in ("owner", self.owner_name, "console", "gamepad", "microbit"):  # the owner's token, the owner's login, and Bob's own controls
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
