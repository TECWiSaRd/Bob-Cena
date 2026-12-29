"""What the Bob app talks to: pairing, paired devices, and the version-1 API's building blocks.

Pairing: you type /pair in Bob's console, which shows a one-time code (12 characters, good for 5 minutes). In the app you
enter the code. The code itself is NEVER sent over the network. Instead each side proves it knows it:

    app  -> Bob:  device name, a random nonce, and  HMAC(code, "pair-client|" + nonce + "|" + fingerprint the app saw)
    Bob  -> app:  a device token, and  HMAC(code, "pair-server|" + nonce + "|" + Bob's fingerprint + "|" + token)

The fingerprint is that of the HTTPS certificate. Somebody sitting in the middle presents a different certificate, so the
fingerprints differ and the proof fails; and they cannot work out the code from the proof (12 characters is about 59 bits).
The app then pins the fingerprint and uses the token (kept here only as a hash) on every request.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from pathlib import Path

import driveorder
import history
from identity import Identity, IdentityError, Principal

log = logging.getLogger("bob.appapi")

ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"        # no 0/O, 1/I/L: easy to read and type
CODE_LENGTH = 12
CODE_LIFETIME = 300.0
MAX_WRONG_PER_CODE = 8
MAX_DEVICES = 20


def normalize_code(text: str) -> str:
    return "".join(c for c in str(text).upper() if c.isalnum())


def show_code(code: str) -> str:
    return "-".join(code[i:i + 4] for i in range(0, len(code), 4))


class PairingRefused(Exception):
    """The proof was right but the person may not be registered under that name. The code is not used up."""


def _hmac(code: str, message: str) -> str:
    return hmac.new(code.encode(), message.encode(), hashlib.sha256).hexdigest()


def client_proof(code: str, nonce: str, fingerprint: str) -> str:
    return _hmac(normalize_code(code), f"pair-client|{nonce}|{fingerprint}")


def server_proof(code: str, nonce: str, fingerprint: str, token: str) -> str:
    return _hmac(normalize_code(code), f"pair-server|{nonce}|{fingerprint}|{token}")


def ble_id(ident: str, info: dict | None = None) -> str:
    """The short id a device goes by in Bluetooth messages. It comes from the name it was paired under and stays the same when the
    device is renamed: its app remembers it, and its key is filed under it."""
    from blecodec import short_id
    return str((info or {}).get("ble_id") or short_id(ident))


def ble_vault_name(ident: str, info: dict | None = None) -> str:
    """Where a device's Bluetooth key is filed in the vault: by its short id, since device names can hold any character."""
    return f"BLE_KEY:{ble_id(ident, info)}"


def tidy_device(name) -> str:
    """A device's name on one line, without control characters, at most 40 long ("" when nothing is left)."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(name)).split())[:40].strip()


class DeviceStore:
    """Paired devices. Only a hash of each token is kept, so reading the file doesn't let you act as a device."""

    def __init__(self, path: Path | None, clock=time.time):
        self.path, self._clock = (Path(path) if path else None), clock          # no path = kept in memory only (tests)
        self._lock = threading.Lock()
        self.devices: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            data = json.loads(self.path.read_text())
            self.devices = {str(k): dict(v) for k, v in data["devices"].items()}
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            bad = self.path.with_name(self.path.name + ".bad")
            try:
                os.replace(self.path, bad)
            except OSError:
                pass
            log.warning("devices.json was unreadable (%s): kept as %s; every device has to pair again", e, bad.name)

    def _save(self) -> None:
        if self.path is None:
            return
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"devices": self.devices}, f, indent=1)
        os.replace(tmp, self.path)

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def add(self, name: str, by: str = "", principal: Principal | None = None, shared: bool = False,
            driver: bool = False) -> tuple[str, str]:
        """(device id, token). The token is shown once and never stored. `principal` is the person it belongs to; a `shared`
        device (a tablet for everyone) belongs to nobody, and acts as whoever has switched in with their PIN (pins.py). A `driver`
        is a computer that suggests steering (selfdrive.py): it belongs to nobody, and handle_v1 lets it do nothing else."""
        name = tidy_device(name) or "device"
        with self._lock:
            if len(self.devices) >= MAX_DEVICES:
                raise ValueError(f"{MAX_DEVICES} devices are paired already; remove one first (/devices remove NAME)")
            base, n, ident = name, 2, name
            while any(k.lower() == ident.lower() for k in self.devices):
                ident, n = f"{base} ({n})", n + 1
            token = secrets.token_urlsafe(32)
            taken = {ble_id(k, v) for k, v in self.devices.items()}
            self.devices[ident] = {"token_hash": self._hash(token), "created": self._clock(), "last_seen": None, "by": by}
            if ble_id(ident) in taken:              # a renamed device was paired under this name: never share its Bluetooth key
                while (own := secrets.token_hex(4)) in taken:
                    pass
                self.devices[ident]["ble_id"] = own
            if driver:
                self.devices[ident]["driver"] = True
            elif shared:
                self.devices[ident]["shared"] = True
            elif principal is not None:
                self.devices[ident]["principal"] = principal.as_dict()
            self._save()
            return ident, token

    def check(self, token: str) -> str | None:
        """The device this token belongs to, or None. Compares against every device so timing reveals nothing."""
        if not token:
            return None
        given = self._hash(token)
        found = None
        with self._lock:
            for ident, info in self.devices.items():
                if hmac.compare_digest(given, info.get("token_hash", "")) and found is None:
                    found = ident
            if found:
                now = self._clock()
                if now - (self.devices[found].get("last_seen") or 0) > 60:          # not a disk write on every request
                    self.devices[found]["last_seen"] = now
                    try:
                        self._save()
                    except OSError:
                        pass
        return found

    def ble_key(self, ident: str) -> str | None:
        """The key this device signs its Bluetooth messages with (made the first time it is asked for, gone when it is unpaired). It is kept in
        the encrypted vault when there is one (vault.py), else with the device in devices.json. None if there is no such device."""
        import vault
        with self._lock:
            info = self.devices.get(ident)
            if info is None or info.get("shared") or info.get("driver"):
                return None
            v = vault.active()
            if v is not None:
                name = ble_vault_name(ident, info)
                key = v.get(name) or info.pop("ble_key", None)
                if not key:
                    key = secrets.token_hex(32)
                if v.get(name) != key:
                    v.set(name, key)
                    self._save()                                   # (a key that was still in devices.json has moved out of it)
                return key
            if not info.get("ble_key"):
                info["ble_key"] = secrets.token_hex(32)
                self._save()
            return info["ble_key"]

    def _ble_key_of(self, ident: str, info: dict) -> str | None:
        import vault
        v = vault.active()
        return (v.get(ble_vault_name(ident, info)) if v is not None else None) or info.get("ble_key")

    def ble_lookup(self, short: str) -> tuple[str, str] | None:
        """(device, key) for the short id used in Bluetooth messages, or None. Only devices that were given a key can be found."""
        with self._lock:
            for ident, info in self.devices.items():
                if info.get("shared") or info.get("driver"):       # a Bluetooth message can't say who has switched in on a shared tablet
                    continue
                key = self._ble_key_of(ident, info)
                if key and hmac.compare_digest(ble_id(ident, info).encode(), str(short).encode()):
                    return ident, key
        return None

    def ble_id_of(self, ident: str) -> str:
        with self._lock:
            return ble_id(ident, self.devices.get(ident))

    def holds(self, token: str) -> str | None:
        """The device this token belongs to now (it may have been renamed), without counting it as a use."""
        given = self._hash(token or "")
        with self._lock:
            return next((k for k, v in self.devices.items() if hmac.compare_digest(given, v.get("token_hash", ""))), None)

    def find(self, name: str) -> str | None:
        """The device with this name, however its capitals are typed."""
        with self._lock:
            return self._find(name)

    def _find(self, name: str) -> str | None:
        return next((k for k in self.devices if k.lower() == str(name).lower()), None)

    def rename(self, name: str, to: str) -> tuple[str, str]:
        """(the old name, the new one). Raises ValueError when it can't be done. The device keeps its token, its person and its Bluetooth key."""
        to = tidy_device(to)
        with self._lock:
            hit = self._find(name)
            if hit is None:
                raise ValueError(f"no paired device called {name}")
            if not to:
                raise ValueError("a device needs a name")
            other = self._find(to)
            if other is not None and other != hit:
                raise ValueError(f"there is already a device called {other}")
            info = self.devices[hit]
            info["ble_id"] = ble_id(hit, info)
            self.devices = {(to if k == hit else k): v for k, v in self.devices.items()}      # one step: a request never sees it missing
            self._save()
            return hit, to

    def claim(self, name: str, principal: Principal) -> str:
        """Say whose a device is, when it belongs to nobody yet. The device's name. Raises ValueError when it can't be done: a device that is
        already somebody's has to be removed and paired again, so nobody's phone quietly turns into someone else's."""
        with self._lock:
            hit = self._find(name)
            if hit is None:
                raise ValueError(f"no paired device called {name}")
            info = self.devices[hit]
            if info.get("driver"):
                raise ValueError(f"{hit} is a driving computer: it belongs to nobody")
            if info.get("shared"):
                raise ValueError(f"{hit} is a shared tablet: make it a personal device first (/devices share {hit} off)")
            now = Principal.from_dict(info.get("principal"))
            if now is not None:
                raise ValueError(f"{hit} is already for {now.display}: to give it to someone else, remove it and pair it again")
            info["principal"] = principal.as_dict()
            self._save()
            return hit

    def is_shared(self, ident: str) -> bool:
        with self._lock:
            return bool(self.devices.get(ident, {}).get("shared"))

    def is_driver(self, ident: str) -> bool:
        with self._lock:
            return bool(self.devices.get(ident, {}).get("driver"))

    def set_shared(self, name: str, on: bool) -> str | None:
        """Make a paired device a shared tablet (or a personal one again). The device's name, or None if there is no such device."""
        with self._lock:
            hit = self._find(name)
            if hit is None or self.devices[hit].get("driver"):     # (a driving computer never becomes a tablet)
                return None
            if on:
                self.devices[hit]["shared"] = True
                self.devices[hit].pop("ble_key", None)             # it was one person's: on a shared tablet it would act as them, locked or not
                import vault
                v = vault.active()
                if v is not None:
                    v.delete(ble_vault_name(hit, self.devices[hit]))
            else:
                self.devices[hit].pop("shared", None)
            self._save()
            return hit

    def principal_of(self, ident: str) -> Principal | None:
        """The person a device belongs to, or None for a device paired before people were recorded."""
        with self._lock:
            return Principal.from_dict(self.devices.get(ident, {}).get("principal"))

    def remove(self, name: str) -> bool:
        with self._lock:
            hit = self._find(name)
            if hit is None:
                return False
            info = self.devices.pop(hit)
            self._save()
        import vault
        v = vault.active()
        if v is not None:
            v.delete(ble_vault_name(hit, info))                    # its Bluetooth key goes with it
        return True

    def listing(self) -> list[dict]:
        """The paired devices for the app's editor: name, who they are for, whether shared, minutes since last use."""
        out = []
        with self._lock:
            for ident, info in sorted(self.devices.items()):
                seen = info.get("last_seen")
                who = Principal.from_dict(info.get("principal"))
                out.append({"name": ident, "shared": bool(info.get("shared")), "driver": bool(info.get("driver")), "person": who.display if who else None,
                            "kind": who.kind if who else None, "by": info.get("by") or "",
                            "minutes_ago": None if not seen else max(0, int((self._clock() - seen) / 60))})
        return out

    def describe(self) -> list[str]:
        out = []
        with self._lock:
            for ident, info in sorted(self.devices.items()):
                seen = info.get("last_seen")
                ago = "never used" if not seen else f"last used {max(0, int((self._clock() - seen) / 60))} min ago"
                who = Principal.from_dict(info.get("principal"))
                whose = "self-driving (a driving computer: it can only look and suggest)" if info.get("driver") else \
                    "everyone (a shared tablet: people switch in with their PIN)" if info.get("shared") else \
                    who.label if who else "nobody yet (paired before people were recorded)"
                out.append(f"{ident} for {whose}, "
                           f"paired by {info.get('by') or '?'}, {ago}")
        return out


class Pairing:
    def __init__(self, devices: DeviceStore, fingerprint: str, robot: str = "Bob", clock=time.monotonic,
                 identity: Identity | None = None):
        self.devices, self.fingerprint, self.robot, self._clock = devices, fingerprint, robot, clock
        self.identity = identity
        self._codes: dict[str, dict] = {}              # code -> {"expires", "by", "wrong"}
        self._lock = threading.Lock()

    def new_code(self, by: str, principal: Principal | None = None, shared: bool = False, driver: bool = False) -> str:
        """A one-time code. With a `principal`, it is an invite for that person: whoever uses it becomes them. A `shared` code
        pairs a tablet for everyone, which belongs to nobody (pins.py), and a `driver` code a computer that suggests steering (selfdrive.py)."""
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
        with self._lock:
            self._purge()
            if len(self._codes) >= 3:                           # a few at a time is plenty
                oldest = min(self._codes, key=lambda c: self._codes[c]["expires"])
                del self._codes[oldest]
            self._codes[code] = {"expires": self._clock() + CODE_LIFETIME, "by": by, "wrong": 0, "principal": None if shared or driver else principal,
                                "shared": shared, "driver": driver}
        return code

    def _purge(self) -> None:
        now = self._clock()
        for c in [c for c, v in self._codes.items() if v["expires"] < now or v["wrong"] >= MAX_WRONG_PER_CODE]:
            del self._codes[c]

    def open_codes(self) -> int:
        with self._lock:
            self._purge()
            return len(self._codes)

    def redeem(self, device: str, nonce: str, proof: str, user: str | None = None) -> dict | None:
        """The reply for the app, or None when the proof doesn't match any open code. `user` is the name typed in the app:
        it only counts for a code that wasn't made for a particular person, and never lets anyone take a real login."""
        if not (isinstance(nonce, str) and 8 <= len(nonce) <= 64 and isinstance(proof, str)):
            return None
        with self._lock:
            self._purge()
            match = None
            for code, info in self._codes.items():
                if hmac.compare_digest(client_proof(code, nonce, self.fingerprint), proof) and match is None:
                    match = code
            if match is None:
                for info in self._codes.values():
                    info["wrong"] += 1
                return None
            info = self._codes[match]
            person = info.get("principal")
            shared, driver = bool(info.get("shared")), bool(info.get("driver"))
            if person is None and user and self.identity is not None and not shared and not driver:
                try:
                    person = self.identity.resolve(user)
                except IdentityError as e:
                    raise PairingRefused(str(e))
                if person.kind != "app":
                    raise PairingRefused(f"{person.display} is a login on this Pi. Ask {self.identity.owner} (or {person.display}) "
                                         f"for an invite made for that name: /pair {person.display}")
            by = self._codes.pop(match)["by"]               # single use
        ident, token = self.devices.add(device, by, person, shared=shared, driver=driver)
        whose = "self-driving suggestions" if driver else "everyone (shared tablet)" if shared else person.label if person else "nobody in particular"
        history.record("device", f"paired {ident} for {whose}", by)
        log.info("Device paired: %s for %s (code from %s)", ident, whose, by)
        reply = {"token": token, "device": ident, "name": self.robot, "fingerprint": self.fingerprint,
                 "server_proof": server_proof(match, nonce, self.fingerprint, token)}
        if driver:
            reply["driver"] = True
        elif shared:
            reply["shared"] = True
        elif person is not None:
            reply["user"] = person.display
            reply["user_kind"] = person.kind
        return reply


# ---- the version-1 HTTP API (called from stream.py's request handler) -------------------------------------------------
API_VERSION = 1
MAX_BODY = 4096
ADMIN_MAX_BODY = 65536         # Manage Bob saves the whole profiles document at once


def _read_json(h, limit: int = MAX_BODY) -> dict | None:
    """The JSON object in the request body, or None after sending an error reply."""
    if "application/json" not in h.headers.get("Content-Type", ""):
        h._json({"error": "JSON only"}, 415)
        return None
    try:
        n = int(h.headers.get("Content-Length", ""))
    except ValueError:
        h.close_connection = True
        h._json({"error": "Content-Length required"}, 411)
        return None
    if n < 0 or n > limit:
        h.close_connection = True
        h._json({"error": "bad request size"}, 413 if n > limit else 400)
        return None
    try:
        text, h.body_read = h.rfile.read(n), True
        body = json.loads(text or b"{}")
        if not isinstance(body, dict):
            raise ValueError("not an object")
        return body
    except (ValueError, TypeError):
        h._json({"error": "bad request"}, 400)
        return None


def _bearer(h) -> str:
    value = h.headers.get("Authorization", "")
    return value[7:].strip() if value[:7].lower() == "bearer " else ""


def authenticate(h, server) -> tuple[str, bool] | None:
    """Who is calling, and whether it is a paired device (else it is a person with one of the older dashboard tokens). None after a 401.
    Which of the two is settled here, by the token: a device removed or renamed a moment later must never pass for a person of that name."""
    ip = h.client_address[0]
    if server.lockout.blocked(ip):
        h.close_connection = True
        h._json({"error": "too many wrong tries: wait a minute"}, 429)
        return None
    token = _bearer(h)
    who = server.devices.check(token) if token else None
    is_device = who is not None
    if who is None and token:
        who = server.policy.check(token, strong=True)
    if who is None:
        server.lockout.failed(ip)
        h._json({"error": "unauthorized"}, 401)
        return None
    server.note_user(who)
    return who, is_device


SESSION_HEADER = "X-Bob-Session"


def _is_owner(c, label: str | None, is_device: bool, who: str, server=None) -> bool:
    """Is this request from the owner? Judged by Bob's own profile code, the same as everything else. A device paired before people
    were recorded belongs to nobody in particular, so it is never the owner (re-pair it: /pair)."""
    profiles = getattr(c, "profiles", None)
    if profiles is None or label is None:
        return False
    if is_device and server is not None and not server.devices.is_shared(who) and server.devices.principal_of(who) is None:
        return False
    return bool(profiles.for_request(f"app:{label}" if is_device else str(who), "dashboard").owner)


def _admin(h, server, c, path: str, method: str, label: str | None, is_device: bool, who: str, query=None):
    """The app's Manage Bob: profiles, live settings, devices and PINs. Owner only (checked here, every time); each change goes through
    the same code the console commands use, so the same rules and limits apply. Claude has no way to reach any of this."""
    query = query or {}
    body = _read_json(h, ADMIN_MAX_BODY) if method == "POST" else {}      # (read first, or an unread body spoils the next request)
    if body is None:
        return None
    if not _is_owner(c, label, is_device, who, server):
        return h._json({"error": "only the owner can manage Bob"}, 403)
    if path == "/admin/profiles" and method == "GET":
        from profiles import FEATURES, default_key_name
        doc = c.profiles.document()
        doc["features"] = [{"word": w, "label": t} for w, t in FEATURES]
        doc["key_names"] = {p: default_key_name(p) for p in list(doc["people"]) + [doc["owner"]]}
        return h._json(doc)
    if path == "/admin/profiles" and method == "POST":
        try:
            message = c.profiles.save_document(body)
        except ValueError as e:
            return h._json({"error": str(e)}, 400)
        except OSError as e:
            log.error("couldn't write profiles.toml: %s", e)
            return h._json({"error": "Bob couldn't write profiles.toml (see his log); nothing changed"}, 500)
        log.info("ADMIN %s saved profiles.toml: %s", label, message)
        history.record("profile", f"profiles saved in the app: {message}", label)
        return h._json({"ok": True, "message": message})
    if path == "/admin/settings" and method == "GET":
        import config
        return h._json({"settings": config.setting_info(c.cfg)})
    if path == "/admin/settings" and method == "POST":
        import config
        key, value = str(body.get("key", "")), str(body.get("value", ""))
        section, _, setting = key.partition(".")
        if section in config.APP_HIDDEN_SECTIONS or (section, setting) not in config.LIVE_SETTINGS:
            return h._json({"error": f"{key} can't be changed from the app"}, 400)
        try:
            config.parse_setting(section, setting, value)
        except ValueError as e:
            return h._json({"error": str(e)}, 400)
        output = c.set_command(f"{key} {value}", "owner")
        log.info("ADMIN %s: %s", label, output)
        return h._json({"ok": True, "output": output})
    if path == "/admin/routines" and method == "GET":
        r = c.routines
        from routines import ACTIONS
        rows = [{**x.as_dict(), "next": (n.isoformat(timespec="minutes") if (n := r.next_time(x)) and x.enabled else None), "summary": r.summary(x)}
                for x in r.items]
        return h._json({"routines": rows, "actions": {k: {"label": v[0], "needs": v[1]} for k, v in ACTIONS.items()},
                        "timezone": getattr(r.tz, "key", None) or str(r.tz), "problem": r.problem, "enabled": r.cfg.enabled})
    if path == "/admin/routines" and method == "POST":
        r, op = c.routines, str(body.get("op", ""))
        found = r.find(str(body.get("id", ""))) if op in ("delete", "enable", "test", "run") else None
        if op in ("delete", "enable", "test", "run") and found is None:
            return h._json({"error": "there is no such routine"}, 404)
        try:
            if op == "save":
                saved = r.save(body.get("routine"), who=label)
                return h._json({"ok": True, "output": f"saved {saved.name}", "id": saved.id})
            if op == "delete":
                r.delete(found.id, who=label)
                return h._json({"ok": True, "output": f"deleted {found.name}"})
            if op == "enable":
                r.set_enabled(found.id, bool(body.get("on")), who=label)
                return h._json({"ok": True, "output": f"{found.name} is {'on' if body.get('on') else 'off'}"})
            if op == "test":
                return h._json({"ok": True, "output": r.dry_run(found)})
            if op == "run":
                history.record("routine", f"{found.name} run by hand", label)
                return h._json({"ok": True, "output": "\n".join(r.run(found, why="by hand"))})
        except ValueError as e:
            return h._json({"error": str(e)}, 400)
        return h._json({"error": "unknown operation"}, 400)
    if path == "/admin/history" and method == "GET":
        import time as _time
        words, kind, since = history.parse_query(" ".join(query.get("q", [""])), _time.time())
        kind = query.get("kind", [kind])[0] or None
        try:
            limit = max(1, min(500, int(query.get("limit", ["100"])[0])))
        except ValueError:
            limit = 100
        rows = c.history.search(words, kind if kind in history.KINDS else None, since, limit) if getattr(c, "history", None) else []
        return h._json({"rows": rows, "kinds": history.KINDS})
    if path == "/admin/devices" and method == "GET":
        return h._json({"devices": server.devices.listing(), "pins": server.pins.people(), "lock_after": int(server.sessions.idle),
                        "people": getattr(c, "known_people", list)()})
    if path == "/admin/devices" and method == "POST":
        op, device = str(body.get("op", "")), str(body.get("name", ""))
        if op in ("rename", "claim"):                                      # (not put together as a command: names can hold " to " and " for ")
            output = c.rename_device(device, str(body.get("to", ""))) if op == "rename" else c.claim_device(device, str(body.get("person", "")))
            log.info("ADMIN %s: %s", label, output)
            history.record("device", output, label)
            return h._json({"ok": True, "output": output})
        if op == "remove":
            command = f"/devices remove {device}"
        elif op == "share":
            command = f"/devices share {device} {'on' if body.get('on') else 'off'}"
        elif op == "clear_pin":
            command = f"/pin clear {device}"
        else:
            return h._json({"error": "unknown operation"}, 400)
        output = c.handle(command, by=None, role="owner")
        log.info("ADMIN %s: %s -> %s", label, command, output)
        return h._json({"ok": True, "output": output})
    if path == "/admin/pair" and method == "POST":
        person = "shared" if body.get("shared") else str(body.get("person", "")).strip()
        output = c.handle(f"/pair {person}".strip(), by=None, role="owner")
        log.info("ADMIN %s made a pairing code for %s", label, person or "the owner")
        return h._json({"output": output})
    return h._json({"error": "not found"}, 404)


def _locked_tablet(h, server, c, who: str, path: str, method: str):
    """What a shared tablet may do while nobody is switched in: see Bob's state, pick a person, and stop him. False = carry on
    with the request as usual; anything else means it has been answered."""
    if path in ("/status", "/me", "/people", "/switch", "/lock"):
        return False
    if path == "/cmd" and method == "POST":
        body = _read_json(h)
        if body is None:
            return None
        cmd = str(body.get("cmd", "")).strip()
        if cmd.lower() == "/estop":                                         # the emergency stop always works
            return h._json({"output": server.run_command(cmd, by=f"app:{who}")})
        return h._json({"error": "locked: choose who you are first", "locked": True}, 423)
    if path == "/drive" and method == "POST":
        body = _read_json(h)
        if body is None:
            return None
        c.drive.stop()                                                      # stopping is always allowed; moving isn't
        return h._json({"error": "locked: choose who you are first", "locked": True}, 423)
    return h._json({"error": "locked: choose who you are first", "locked": True}, 423)


def _switch(h, server, who: str, shared: bool):
    """POST /switch {"person", "pin"}: switch a shared tablet to someone, after their PIN."""
    ip = h.client_address[0]
    if server.lockout.blocked(ip):
        h.close_connection = True
        return h._json({"error": "too many wrong tries: wait a minute"}, 429)
    body = _read_json(h)
    if body is None:
        return None
    if not shared:
        return h._json({"error": "only a shared tablet switches between people (/pair shared)"}, 403)
    person, pin = str(body.get("person", "")), str(body.get("pin", ""))
    wait = server.pins.locked_for(person)
    if wait > 0:
        return h._json({"error": f"too many wrong PINs for {person}: try again in {int(wait // 60) + 1} min"}, 429)
    display = server.pins.display(person)
    if display is None or not server.pins.check(person, pin):
        server.lockout.failed(ip)
        if display is not None and server.pins.locked_for(person) > 0:
            history.record("tablet", f"too many wrong PINs for {display} on {who}: locked out for 5 minutes")
        log.info("Shared tablet %s: wrong PIN for %s", who, person or "?")
        return h._json({"error": "that PIN isn't right"}, 403)
    token = server.sessions.open(who, display)
    log.info("Shared tablet %s: %s switched in", who, display)
    history.record("tablet", f"{display} switched in on {who}")
    return h._json({"session": token, "person": display, "lock_after": int(server.sessions.idle)})


def _set_nickname(h, server, person: str | None):
    """POST /nickname {"nickname"}: what the app calls you (empty = your real name again). Only changes what is shown, never who you are."""
    body = _read_json(h)
    if body is None:
        return None
    if not person:
        return h._json({"error": "only a paired device that belongs to someone can set a nickname"}, 403)
    nick = server.nicknames.set(person, str(body.get("nickname", "")))
    log.info("Nickname for %s: %s", person, repr(nick) if nick else "cleared")
    history.record("device", f"{person} is shown as {nick}" if nick else f"{person} cleared their nickname")
    return h._json({"ok": True, "person": person, "nickname": nick or None})


def _set_pin(h, server, person: str | None):
    """POST /pin {"pin", "current"}: set or change your own PIN for shared tablets. Changing one needs the current PIN."""
    body = _read_json(h)
    if body is None:
        return None
    if not person:
        return h._json({"error": "only a paired device that belongs to someone can set a PIN"}, 403)
    if server.pins.has(person):
        wait = server.pins.locked_for(person)
        if wait > 0:
            return h._json({"error": f"too many wrong PINs: try again in {int(wait // 60) + 1} min"}, 429)
        if not server.pins.check(person, str(body.get("current", ""))):
            return h._json({"error": "your current PIN isn't right"}, 403)
    try:
        server.pins.set(person, str(body.get("pin", "")), display=person)
    except ValueError as e:
        return h._json({"error": str(e)}, 400)
    log.info("PIN set for %s (shared tablets)", person)
    history.record("tablet", f"{person} set their tablet PIN")
    return h._json({"ok": True, "person": person})


def _driving_computer(h, server, c, who: str, path: str, method: str, query):
    """Everything a driving computer may do (selfdrive.py, manual 37): read what it should suggest for, fetch the camera's picture and the route
    while the owner has it switched on, and send a suggestion. Nothing here moves Bob (he drives himself by his own memory only), and nothing else is
    answered."""
    sd = getattr(c, "selfdrive", None)
    if path == "/unpair" and method == "POST":
        h.close_connection = True
        return h._json({"removed": server.devices.remove(who)})
    if path != "/driver" and not path.startswith("/driver/"):
        h.close_connection = True                                            # (a refused request's body was never read)
        return h._json({"error": "a driving computer can only look and suggest"}, 403)
    if sd is None:
        h.close_connection = True
        return h._json({"error": "self-driving is off in Bob's settings ([selfdrive] enabled)"}, 503)
    sd.seen(who)
    if path == "/driver" and method == "GET":
        return h._json(sd.state())
    if path == "/driver/picture" and method == "GET":
        if not sd.wants_computer():                                          # (nor while Bob does it himself: then nobody else needs to look)
            return h._json({"error": "off"}, 409)
        stamp = sd.stamp()                                                   # before the picture, so it never looks newer than it is
        frame = server.hub.get()
        if frame is None:
            return h._json({"error": "camera off or unavailable"}, 503)
        return h._send(200, frame, "image/jpeg", [("X-Bob-Stamp", stamp)])
    if path == "/driver/route" and method == "GET":
        try:
            n = int(query.get("n", ["0"])[0])
        except ValueError:
            return h._json({"error": "bad request"}, 400)
        picture = sd.route_picture(query.get("name", [""])[0], n)
        return h._json({"error": "no such picture"}, 404) if picture is None else h._send(200, picture, "image/jpeg")
    if path == "/driver/suggest" and method == "POST":
        body = _read_json(h)
        if body is None:
            return None
        problem = sd.suggest(body)
        if problem == "bad request":
            return h._json({"error": problem}, 400)
        return h._json({**sd.state(), "taken": problem is None, "why": problem or ""})
    h.close_connection = True
    return h._json({"error": "not found"}, 404)


def handle_v1(h, server, method: str, url, query) -> None:
    """Route one /api/v1/... request."""
    path = url.path[len("/api/v1"):].rstrip("/") or "/"
    if not h.is_tls:
        return h._json({"error": "the app API only works over https (port %d)" % server.cfg.https_port}, 403)
    c = server.controller
    if path == "/info" and method == "GET":
        return h._json({"api": API_VERSION, "name": c.cfg.robot_name() if c and hasattr(c.cfg, "robot_name") else "Bob",
                        "version": server.version, "fingerprint": server.fingerprint})
    if path == "/pair" and method == "POST":
        ip = h.client_address[0]
        if server.lockout.blocked(ip):
            h.close_connection = True
            return h._json({"error": "too many wrong tries: wait a minute"}, 429)
        body = _read_json(h)
        if body is None:
            return
        user = body.get("user")
        try:
            reply = server.pairing.redeem(str(body.get("device", "device")), body.get("nonce"), body.get("proof"),
                                          user if isinstance(user, str) else None)
        except PairingRefused as e:
            return h._json({"error": str(e)}, 403)
        if reply is None:
            server.lockout.failed(ip)
            return h._json({"error": "that code didn't work (wrong, expired or already used)"}, 401)
        return h._json(reply)
    if c is None:
        return h._json({"error": "Bob is still starting"}, 503)
    caller = authenticate(h, server)
    if caller is None:
        return
    who, is_device = caller
    if is_device and who not in server.devices.devices:                      # renamed (or removed) in this very instant: look again
        who = server.devices.check(_bearer(h))
        if who is None:
            return h._json({"error": "unauthorized"}, 401)
    if is_device and server.devices.is_driver(who):                          # first of all: none of what follows is for a driving computer
        return _driving_computer(h, server, c, who, path, method, query or {})
    shared = is_device and server.devices.is_shared(who)
    if shared:
        # A tablet for everyone acts as whoever has switched in on it (pins.py); until someone does, it is locked.
        label = server.sessions.check(who, h.headers.get(SESSION_HEADER, "").strip())
    else:
        label = server.person_label(who) if is_device else str(who)
    if shared and label is None:
        refused = _locked_tablet(h, server, c, who, path, method)
        if refused is not False:
            return
    if path == "/status" and method == "GET":
        return h._json(server.status())
    if path == "/me" and method == "GET":
        # Who this device is for and what their profile lets them do, so the app can hide what they may not use (Bob still checks every command).
        profiles = getattr(c, "profiles", None)
        prof = None
        if profiles is not None and label is not None:
            prof = profiles.for_request(f"app:{label}" if is_device else str(who), "dashboard")
        reply = {"device": who if is_device else None,                      # (its name on Bob, which the owner can change)
                 "person": label, "owner": bool(prof.owner) if prof is not None else not shared,
                 "profile": prof.as_dict() if prof is not None else None,
                 "nickname": server.nicknames.get(label) if label else None,
                 "robot": c.cfg.robot_name() if c and hasattr(c.cfg, "robot_name") else "Bob"}  # the app keeps its saved name in step
        if shared:
            reply.update(shared=True, locked=label is None, lock_after=int(server.sessions.idle))
        return h._json(reply)
    if path.startswith("/admin/"):
        return _admin(h, server, c, path, method, label, is_device, who, query or {})
    if path == "/people" and method == "GET":
        names = server.pins.people()
        nicks = {n: server.nicknames.get(n) for n in names if server.nicknames.get(n)}
        return h._json({"people": names, "nicknames": nicks, "lock_after": int(server.sessions.idle)})
    if path == "/nickname" and method == "POST":
        return _set_nickname(h, server, label)
    if path == "/switch" and method == "POST":
        return _switch(h, server, who, shared)
    if path == "/lock" and method == "POST":
        if _read_json(h) is None:
            return
        return h._json({"locked": server.sessions.close(who) if shared else False})
    if path == "/pin" and method == "POST":
        return _set_pin(h, server, label if is_device else None)
    if path == "/cmd" and method == "POST":
        body = _read_json(h)
        if body is not None:
            h._json({"output": server.run_command(body.get("cmd", ""), by=f"app:{label}")})
        return
    if path == "/drive" and method == "POST":
        body = _read_json(h)
        if body is None:
            return
        reply = driveorder.handle(server.drive_order, c, f"device {who}" if is_device else f"web {who}", f"app:{label}", body)
        return h._json({"error": "bad request"}, 400) if reply is None else h._json(reply)
    if path == "/ble" and method == "POST":
        if _read_json(h) is None:                                           # (the body must be read, or it spoils the next request on this connection)
            return
        if who not in server.devices.devices:                               # an older dashboard token has no device to give a key to
            return h._json({"error": "only a paired device can use Bluetooth"}, 403)
        if shared:                                                          # Bluetooth messages can't say who has switched in
            return h._json({"error": "a shared tablet can't use Bluetooth control"}, 403)
        from blecodec import RX, SERVICE, TX
        ble = getattr(c.cfg, "ble", None)
        return h._json({"key": server.devices.ble_key(who), "device": server.devices.ble_id_of(who), "service": SERVICE, "rx": RX, "tx": TX,
                        "enabled": bool(ble and ble.enabled), "name": c.cfg.robot_name() if hasattr(c.cfg, "robot_name") else "Bob"})
    if path == "/snapshot" and method == "GET":
        frame = server.hub.get()
        if frame is None:
            return h._send(503, b"camera off or unavailable", "text/plain")
        return h._send(200, frame, "image/jpeg")
    if path == "/stream" and method == "GET":
        session, token = h.headers.get(SESSION_HEADER, "").strip(), _bearer(h)
        if shared:
            return h._stream(still_ok=lambda: server.devices.holds(token) == who and server.sessions.check(who, session) is not None)
        if is_device:
            return h._stream(still_ok=lambda: (now := server.devices.holds(token)) is not None and not server.devices.is_shared(now))
        return h._stream(still_ok=lambda: server.policy.check(token, strong=True) is not None)
    if path == "/unpair" and method == "POST":
        removed = server.devices.remove(who) if who in server.devices.devices else False
        return h._json({"removed": removed})
    h._json({"error": "not found"}, 404)
