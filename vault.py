#!/usr/bin/env python3
"""Bob's secrets, kept encrypted instead of in plain text (manual 33).

What goes in: the Anthropic API key(s), the dashboard and stream tokens (the people's "passwords"), the radio secret, the Home Assistant token,
the alert addresses, the micro:bit key and the app's Bluetooth keys. Settings that are not secret stay in config.toml / config.local.toml / .env.

How it is protected:
  * The secrets are encrypted (AES-256-GCM) in ~/.config/bob/vault.json, outside the Bob folder, so a deploy, git, or a copy of the Bob folder
    never carries them, and the file alone is useless.
  * The key that opens it is SEALED TO THIS PI with systemd's own credential store (systemd-creds): it lives in /etc/credstore.encrypted, which
    only root can read, and is encrypted with a secret that never leaves this Pi. Bob's service receives it when it starts (ImportCredential=
    in bob.service); Bob started by hand asks sudo to unseal it.
  * A RECOVERY CODE, shown once when the vault is made, opens it too: for a new Pi, a re-flashed card, or a lost seal. Keep it somewhere safe,
    not on the Pi. `python3 vault.py recover` uses it to seal the vault to the Pi you are on.

Commands (run on the Pi, in the Bob folder):
    python3 vault.py status                 is there a vault, is it sealed to this Pi, can Bob open it
    python3 vault.py migrate                move the secrets out of .env and config.local.toml into the vault, safely
    python3 vault.py list                   the names in the vault (never the values)
    python3 vault.py set NAME               add or change one (typed without being shown; --stdin to pipe it in)
    python3 vault.py delete NAME
    python3 vault.py recover                open the vault with the recovery code and seal it to this Pi
    python3 vault.py new-recovery-code      replace the recovery code (the old one stops working)

Claude has no way to read or change any of this.
"""
from __future__ import annotations

import base64
import getpass
import hashlib
import hmac
import json
import logging
import os
import re
import secrets as _random
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("bob.vault")

VERSION = 1
CRED_NAME = "bob-vault"                                  # the systemd credential's name (also used by ImportCredential= in bob.service)
DATA_AAD = b"bob-vault-v1"
WRAP_AAD = b"bob-vault-recovery-v1"
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"        # no 0/O, 1/I/L: easy to read back from paper
CODE_LENGTH = 30                                         # about 148 bits
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1}                  # 32 MB and well under a second on a Pi 3

# What `migrate` moves out of .env (plus every TOKEN_<NAME> line, and ANTHROPIC_API_KEY_<NAME> for per-person keys).
SECRET_NAMES = ("ANTHROPIC_API_KEY", "BOB_STREAM_TOKEN", "BOB_RADIO_SECRET", "HA_TOKEN", "HEARTBEAT_URL", "NOTIFY_URL")
SECRET_PREFIXES = ("TOKEN_", "ANTHROPIC_API_KEY_")
NAME_RE = re.compile(r"^[A-Za-z0-9_:.\- ]{1,80}$")


class VaultError(Exception):
    """Something a person can act on, in plain words."""


def vault_dir() -> Path:
    return Path(os.environ.get("BOB_VAULT_DIR") or Path.home() / ".config" / "bob")


def cred_path() -> Path:
    return Path(os.environ.get("BOB_VAULT_CRED") or f"/etc/credstore.encrypted/{CRED_NAME}")


def is_secret_name(name: str) -> bool:
    return name in SECRET_NAMES or name.startswith(SECRET_PREFIXES)


# ---- the encryption --------------------------------------------------------------------------------------------------
def _aes():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as e:
        raise VaultError("the 'cryptography' package is missing: sudo apt install python3-cryptography "
                         "(or .venv/bin/pip install cryptography)") from e
    return AESGCM


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode())


def encrypt(key: bytes, plain: bytes, aad: bytes) -> dict:
    nonce = os.urandom(12)
    return {"nonce": _b64(nonce), "data": _b64(_aes()(key).encrypt(nonce, plain, aad))}


def decrypt(key: bytes, box: dict, aad: bytes) -> bytes:
    from cryptography.exceptions import InvalidTag
    try:
        return _aes()(key).decrypt(_unb64(box["nonce"]), _unb64(box["data"]), aad)
    except (InvalidTag, KeyError, ValueError) as e:
        raise VaultError("the vault could not be opened with this key (wrong key, or the file was changed)") from e


def new_recovery_code() -> str:
    return "".join(_random.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def show_code(code: str) -> str:
    return "-".join(code[i:i + 5] for i in range(0, len(code), 5))


def normalize_code(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def code_key(code: str, salt: bytes, params: dict) -> bytes:
    return hashlib.scrypt(normalize_code(code).encode(), salt=salt, n=params["n"], r=params["r"], p=params["p"],
                          maxmem=128 * 1024 * 1024, dklen=32)


# ---- where the vault's key is sealed ---------------------------------------------------------------------------------
def _run(args, data: bytes | None = None, timeout: float = 30.0):
    return subprocess.run(args, input=data, capture_output=True, timeout=timeout)


class SystemdSeal:
    """The vault key sealed with systemd-creds (host key; root only), in /etc/credstore.encrypted."""

    kind = "sealed to this Pi (systemd-creds)"

    def __init__(self, path: Path | None = None, run=_run, interactive: bool = False):
        self.path, self._run, self.interactive = path or cred_path(), run, interactive

    @staticmethod
    def available() -> bool:
        return shutil.which("systemd-creds") is not None

    def _sudo(self) -> list[str]:
        if os.geteuid() == 0:
            return []
        return ["sudo"] if self.interactive else ["sudo", "-n"]

    def exists(self) -> bool:
        if (Path(os.environ.get("CREDENTIALS_DIRECTORY", "/nonexistent")) / CRED_NAME).exists():
            return True
        r = self._run([*self._sudo(), "test", "-f", str(self.path)])
        return r.returncode == 0

    def seal(self, key: bytes) -> None:
        r = self._run([*self._sudo(), "mkdir", "-p", "-m", "0700", str(self.path.parent)])
        if r.returncode != 0:
            raise VaultError(f"couldn't prepare {self.path.parent} (sudo needed): {r.stderr.decode(errors='replace').strip()}")
        r = self._run([*self._sudo(), "systemd-creds", "encrypt", "--with-key=host", f"--name={CRED_NAME}", "-", str(self.path)],
                      data=key.hex().encode())
        if r.returncode != 0:
            raise VaultError(f"systemd-creds couldn't seal the key: {r.stderr.decode(errors='replace').strip()}")

    def unseal(self) -> bytes:
        # 1. Bob's service: systemd already unsealed it into the service's own private credentials folder.
        for folder in (os.environ.get("CREDENTIALS_DIRECTORY"), "/run/credentials/bob.service"):
            if folder:
                try:
                    return bytes.fromhex((Path(folder) / CRED_NAME).read_text().strip())
                except (OSError, ValueError):
                    pass
        # 2. Started by hand: ask systemd-creds, through sudo.
        r = self._run([*self._sudo(), "systemd-creds", "decrypt", f"--name={CRED_NAME}", str(self.path), "-"])
        if r.returncode != 0:
            err = r.stderr.decode(errors="replace").strip()
            if "password" in err.lower() and not self.interactive:
                raise VaultError("the vault key needs sudo to unseal (start Bob with the service, or run this where sudo can ask)")
            raise VaultError(f"couldn't unseal the vault key: {err or 'no sealed key on this Pi'}. "
                             "If this is a new Pi or a re-flashed card, run: python3 vault.py recover")
        try:
            return bytes.fromhex(r.stdout.decode().strip())
        except ValueError as e:
            raise VaultError("the sealed key isn't what Bob wrote") from e

    def remove(self) -> None:
        self._run([*self._sudo(), "rm", "-f", str(self.path)])


class FileSeal:
    """The vault key in an owner-only file. Only for tests and for computers without systemd-creds: weaker, because anyone with a copy of the
    whole disk could open the vault. `status` says so."""

    kind = "a key file (weaker: not sealed to this Pi)"

    def __init__(self, path: Path):
        self.path = Path(path)

    @staticmethod
    def available() -> bool:
        return True

    def exists(self) -> bool:
        return self.path.exists()

    def seal(self, key: bytes) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _write_private(self.path, key.hex().encode())

    def unseal(self) -> bytes:
        try:
            return bytes.fromhex(self.path.read_text().strip())
        except (OSError, ValueError) as e:
            raise VaultError(f"no usable key file at {self.path}") from e

    def remove(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass


def default_seal(interactive: bool = False):
    key_file = os.environ.get("BOB_VAULT_KEYFILE")
    if key_file:
        return FileSeal(Path(key_file))
    return SystemdSeal(interactive=interactive)


# ---- files -----------------------------------------------------------------------------------------------------------
def _write_private(path: Path, data: bytes) -> None:
    """Write a file only this account can read, all at once (a power cut leaves the old one or the new one, never half)."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def scrub_and_replace(path: Path, new_text: str) -> None:
    """Replace a file that held secrets: write the new one, overwrite the old bytes with zeros, then swap them in. On an SD card the old
    blocks may survive in the card's own spare area, so this is a best effort, not a guarantee; that is why the secrets are also checked
    in the vault BEFORE this runs, and why changing old keys afterwards is the only certain cure."""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    tmp = path.with_name(path.name + ".new")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode & 0o600 or 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(new_text)
        f.flush()
        os.fsync(f.fileno())
    if path.exists():
        size = path.stat().st_size
        with open(path, "r+b") as f:
            f.write(b"\0" * size)
            f.flush()
            os.fsync(f.fileno())
    os.replace(tmp, path)


# ---- the vault -------------------------------------------------------------------------------------------------------
class Vault:
    def __init__(self, path: Path, key: bytes, values: dict[str, str], doc: dict):
        self.path, self._key, self._values, self._doc = Path(path), key, dict(values), doc
        self._lock = threading.Lock()

    # making, opening
    @classmethod
    def create(cls, path: Path, seal, values: dict[str, str] | None = None) -> tuple["Vault", str]:
        """A new vault: returns it and its recovery code (show the code once; it is never stored)."""
        if Path(path).exists():
            raise VaultError(f"there is already a vault at {path}")
        key = os.urandom(32)
        code = new_recovery_code()
        v = cls(path, key, values or {}, {"v": VERSION, "created": time.strftime("%Y-%m-%d %H:%M")})
        v._set_recovery(code)
        v.save()
        seal.seal(key)
        return v, code

    @classmethod
    def open(cls, path: Path, seal) -> "Vault":
        doc = cls._read(path)
        key = seal.unseal()
        return cls._from_key(path, doc, key)

    @classmethod
    def open_with_code(cls, path: Path, code: str) -> "Vault":
        doc = cls._read(path)
        rec = doc.get("recovery")
        if not rec:
            raise VaultError("this vault has no recovery code")
        try:
            params = {k: int(rec[k]) for k in ("n", "r", "p")}
            key = decrypt(code_key(code, _unb64(rec["salt"]), params), rec, WRAP_AAD)
        except (VaultError, KeyError, ValueError, TypeError) as e:
            raise VaultError("that recovery code doesn't open this vault") from e
        return cls._from_key(path, doc, key)

    @staticmethod
    def _read(path: Path) -> dict:
        try:
            doc = json.loads(Path(path).read_text())
        except FileNotFoundError as e:
            raise VaultError(f"there is no vault at {path} (python3 vault.py migrate makes one)") from e
        except (OSError, ValueError) as e:
            raise VaultError(f"the vault file {path} can't be read: {e}") from e
        if not isinstance(doc, dict) or doc.get("v") != VERSION or not isinstance(doc.get("secrets"), dict):
            raise VaultError(f"{path} isn't a vault this version of Bob understands")
        return doc

    @classmethod
    def _from_key(cls, path: Path, doc: dict, key: bytes) -> "Vault":
        values = json.loads(decrypt(key, doc["secrets"], DATA_AAD))
        if not isinstance(values, dict):
            raise VaultError("the vault's contents aren't what Bob wrote")
        return cls(path, key, {str(k): str(v) for k, v in values.items()}, doc)

    # the recovery code
    def _set_recovery(self, code: str) -> None:
        salt = os.urandom(16)
        box = encrypt(code_key(code, salt, SCRYPT), self._key, WRAP_AAD)
        self._doc["recovery"] = {"salt": _b64(salt), **SCRYPT, **box}

    def new_recovery_code(self) -> str:
        code = new_recovery_code()
        with self._lock:
            self._set_recovery(code)
            self._save_locked()
        return code

    def reseal(self, seal) -> None:
        """Seal this vault's key to the Pi we are on (after opening it with the recovery code)."""
        seal.seal(self._key)

    # reading and changing
    def get(self, name: str, default: str | None = None) -> str | None:
        with self._lock:
            return self._values.get(name, default)

    def names(self) -> list[str]:
        with self._lock:
            return sorted(self._values)

    def set(self, name: str, value: str) -> None:
        if not NAME_RE.match(name):
            raise VaultError("a secret's name may only use letters, digits, spaces and _ : . -")
        with self._lock:
            self._values[name] = str(value)
            self._save_locked()

    def update(self, values: dict[str, str]) -> None:
        with self._lock:
            self._values.update({str(k): str(v) for k, v in values.items()})
            self._save_locked()

    def delete(self, name: str) -> bool:
        with self._lock:
            if name not in self._values:
                return False
            del self._values[name]
            self._save_locked()
            return True

    def save(self) -> None:
        with self._lock:
            self._save_locked()

    def _save_locked(self) -> None:
        self._doc["v"] = VERSION
        self._doc["secrets"] = encrypt(self._key, json.dumps(self._values).encode(), DATA_AAD)
        self._doc["changed"] = time.strftime("%Y-%m-%d %H:%M")
        _write_private(self.path, json.dumps(self._doc, indent=1).encode())


# ---- the one Bob uses while running ------------------------------------------------------------------------------------
_active: Vault | None = None
_problem = ""


def open_for_bob(path: Path | None = None, seal=None) -> str:
    """Open the vault when Bob starts. Returns a sentence for the log. Without a vault, Bob carries on with .env as before."""
    global _active, _problem
    path = Path(path) if path else vault_dir() / "vault.json"
    if not path.exists():
        _active, _problem = None, ""
        return "no secret vault: secrets come from .env (python3 vault.py migrate moves them into an encrypted vault, manual 33)"
    try:
        _active = Vault.open(path, seal or default_seal())
        _problem = ""
        return f"secret vault open: {len(_active.names())} secrets"
    except VaultError as e:
        _active, _problem = None, str(e)
        return f"SECRET VAULT NOT OPEN: {e}. Secrets still in .env are used; the rest are missing"


def set_active(v: Vault | None) -> None:
    """For tests and the migration: use this vault from now on."""
    global _active, _problem
    _active, _problem = v, ""


def active() -> Vault | None:
    return _active


def secret(name: str, default: str = "") -> str:
    """A secret by name: from the vault when it is open, else from the environment (.env), else `default`."""
    if _active is not None:
        value = _active.get(name)
        if value is not None:
            return value
    return os.environ.get(name, default)


def secrets_with_prefix(prefix: str) -> dict[str, str]:
    """Every secret whose name starts with `prefix`, from the vault and from the environment (the vault wins)."""
    out = {k: v for k, v in os.environ.items() if k.startswith(prefix)}
    if _active is not None:
        out.update({k: v for k in _active.names() if k.startswith(prefix) and (v := _active.get(k)) is not None})
    return out


def describe() -> str:
    """For /secrets: where the secrets come from. Never a value."""
    if _active is not None:
        return f"encrypted vault at {_active.path} (open): {', '.join(_active.names()) or 'empty'}"
    if _problem:
        return f"the vault exists but is NOT open ({_problem}); secrets come from .env"
    return "no vault: secrets come from .env, in plain text (python3 vault.py migrate on the Pi moves them into an encrypted vault)"


# ---- moving the secrets out of .env and config into the vault -----------------------------------------------------------
ENV_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def _unquote(text: str) -> str:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        return text[1:-1]
    return text


def split_env(text: str) -> tuple[dict[str, str], str]:
    """(the secrets in a .env file, the same file without them)."""
    found: dict[str, str] = {}
    kept: list[str] = []
    for raw in text.splitlines():
        m = ENV_LINE.match(raw)
        if m and is_secret_name(m.group(1)) and _unquote(m.group(2)):
            found[m.group(1)] = _unquote(m.group(2))
            continue
        kept.append(raw)
    return found, "\n".join(kept).rstrip("\n") + "\n"


MICROBIT_KEY = re.compile(r'^(\s*key\s*=\s*)"([^"]*)"(.*)$')


def split_microbit_key(text: str) -> tuple[str, str]:
    """(the [microbit] key in a config.local.toml, the file with it emptied). Other sections are left exactly as they were."""
    out, key, section = [], "", ""
    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1].strip()
        m = MICROBIT_KEY.match(raw) if section == "microbit" else None
        if m and m.group(2):
            key = m.group(2)
            raw = f'{m.group(1)}""   # moved to the encrypted vault as MICROBIT_KEY (manual 33)'
        out.append(raw)
    return key, "\n".join(out) + ("\n" if text.endswith("\n") else "")


def migrate(base: Path, seal, vault_path: Path | None = None, devices_path: Path | None = None, say=print) -> tuple[Vault, str | None, list[str]]:
    """Move every secret into the vault, check it reads back from a fresh open, and only then remove the plain copies.

    Returns (the vault, its recovery code when a new vault was made else None, the names moved)."""
    base = Path(base)
    vault_path = Path(vault_path) if vault_path else vault_dir() / "vault.json"
    env_path, local_path = base / ".env", base / "config.local.toml"
    devices_path = Path(devices_path) if devices_path else base / "devices.json"

    env_text = env_path.read_text() if env_path.exists() else ""
    from_env, env_left = split_env(env_text)
    local_text = local_path.read_text() if local_path.exists() else ""
    mb_key, local_left = split_microbit_key(local_text)
    moving = dict(from_env)
    if mb_key:
        moving["MICROBIT_KEY"] = mb_key
    ble: dict[str, str] = {}
    devices_doc = None
    if devices_path.exists():
        try:
            devices_doc = json.loads(devices_path.read_text())
            for ident, info in devices_doc.get("devices", {}).items():
                if info.get("ble_key"):
                    from appapi import ble_vault_name
                    ble[ble_vault_name(ident, info)] = info["ble_key"]
        except (OSError, ValueError, AttributeError):
            devices_doc = None
    moving.update(ble)

    # 1. into the vault (a new one, or the one already here)
    code = None
    if vault_path.exists():
        v = Vault.open(vault_path, seal)
        v.update(moving)
        say(f"Added {len(moving)} secrets to the vault that was already here.")
    else:
        if not seal.available():
            raise VaultError("this computer has no systemd-creds, so the vault can't be sealed to it")
        v, code = Vault.create(vault_path, seal, moving)
        say(f"Made an encrypted vault at {vault_path} and sealed its key to this Pi ({seal.kind}).")

    # 2. check: open it again from scratch, through the seal, and compare every value
    again = Vault.open(vault_path, seal)
    wrong = [name for name, value in moving.items() if again.get(name) != value]
    if wrong:
        raise VaultError(f"the vault didn't read back correctly ({', '.join(wrong)}): nothing was removed from .env or config")
    if code is not None:
        check = Vault.open_with_code(vault_path, code)
        if any(check.get(n) != val for n, val in moving.items()):
            raise VaultError("the recovery code didn't open the vault correctly: nothing was removed")

    # 3. only now remove the plain copies
    if from_env:
        header = f"# Secrets moved to the encrypted vault on {time.strftime('%Y-%m-%d')} (python3 vault.py list; manual 33)\n"
        scrub_and_replace(env_path, header + env_left)
        say(f"Removed from .env: {', '.join(sorted(from_env))}")
    if mb_key:
        scrub_and_replace(local_path, local_left)
        say("Removed the micro:bit key from config.local.toml")
    if ble and devices_doc is not None:
        for info in devices_doc.get("devices", {}).values():
            info.pop("ble_key", None)                  # appapi.DeviceStore finds them in the vault from now on
        scrub_and_replace(devices_path, json.dumps(devices_doc, indent=1))
        say(f"Moved {len(ble)} Bluetooth key{'s' * (len(ble) != 1)} out of devices.json")
    return v, code, sorted(moving)


# ---- the command line -------------------------------------------------------------------------------------------------
def _cli(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="vault.py", description="Bob's encrypted secrets (manual 33)")
    ap.add_argument("command", choices=["status", "migrate", "list", "set", "delete", "recover", "new-recovery-code"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--stdin", action="store_true", help="set: read the value from standard input instead of asking")
    ap.add_argument("--yes", action="store_true", help="migrate: don't ask to confirm the recovery code was written down")
    ap.add_argument("--base", default=str(Path(__file__).resolve().parent), help="the Bob folder (default: this one)")
    a = ap.parse_args(argv)
    base = Path(a.base)
    path = vault_dir() / "vault.json"
    seal = default_seal(interactive=sys.stdin.isatty())
    try:
        if a.command == "status":
            print(f"vault file: {path} ({'present' if path.exists() else 'none yet'})")
            print(f"key: {seal.kind}; {'sealed copy present' if seal.exists() else 'NOT sealed on this computer'}")
            if path.exists():
                try:
                    v = Vault.open(path, seal)
                    print(f"opens: yes, {len(v.names())} secrets")
                except VaultError as e:
                    print(f"opens: NO ({e})")
            env = base / ".env"
            if env.exists():
                left, _ = split_env(env.read_text())
                print(f".env still holds {len(left)} secret{'s' * (len(left) != 1)} in plain text" + (": run migrate" if left else ""))
            return 0
        if a.command == "migrate":
            v, code, moved = migrate(base, seal, path)
            if code:
                print("\nRECOVERY CODE (shown once; write it down and keep it OFF this Pi):\n\n    " + show_code(code) + "\n")
                print("It opens the vault on a new Pi or after a re-flash: python3 vault.py recover")
                if not a.yes:
                    for _ in range(3):
                        typed = normalize_code(input("To show it is written down, type its LAST group: "))
                        if typed == code[-5:]:
                            break
                        print("That isn't it; look again.")
            print(f"\nDone: {len(moved)} secrets are in the vault. Restart Bob so he reads them from there "
                  "(and, once, ./install.sh --service && sudo systemctl daemon-reload, so the service unseals the key).")
            print("Anything copied before (backups of .env, old SD-card images) still holds the old values: changing those keys is the only "
                  "certain cure.")
            return 0
        v = Vault.open(path, seal) if a.command != "recover" else None
        if a.command == "list":
            for n in v.names():
                print(n)
            return 0
        if a.command == "set":
            if not a.name:
                ap.error("set needs a NAME")
            value = sys.stdin.read().strip() if a.stdin else getpass.getpass(f"Value for {a.name} (not shown): ")
            if not value:
                print("Nothing typed: nothing changed.")
                return 1
            v.set(a.name, value)
            print(f"{a.name} saved. Restart Bob to use it.")
            return 0
        if a.command == "delete":
            if not a.name:
                ap.error("delete needs a NAME")
            print(f"{a.name} deleted." if v.delete(a.name) else f"There is no {a.name}.")
            return 0
        if a.command == "new-recovery-code":
            code = v.new_recovery_code()
            print("NEW RECOVERY CODE (the old one no longer works):\n\n    " + show_code(code) + "\n")
            return 0
        if a.command == "recover":
            code = getpass.getpass("Recovery code (not shown): ")
            v = Vault.open_with_code(path, code)
            v.reseal(seal)
            print(f"The vault opened ({len(v.names())} secrets) and is now sealed to this Pi. Restart Bob.")
            return 0
    except VaultError as e:
        print(f"vault: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    sys.exit(_cli(sys.argv[1:]))
