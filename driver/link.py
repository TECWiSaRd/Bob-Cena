"""The driving computer's connection to Bob: the same sign-in as the Bob app (a one-time code that is never sent, and Bob's own certificate
remembered from then on), but as a device that can only look and suggest (/pair driver, manual 37)."""
from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import secrets
import socket
import ssl
from pathlib import Path
from urllib.parse import quote

HOME = Path.home() / ".bob-driver"
SAVED = HOME / "link.json"


class LinkError(Exception):
    """Something to tell the person, in plain words."""


class Unpaired(LinkError):
    pass


def split_address(text: str) -> tuple[str, int]:
    host, _, port = text.strip().rpartition(":")
    if host and port.isdigit():
        return host, int(port)
    return text.strip(), 8443


def _proof(code: str, message: str) -> str:
    code = "".join(c for c in code.upper() if c.isalnum())
    return hmac.new(code.encode(), message.encode(), hashlib.sha256).hexdigest()


class Link:
    def __init__(self, host: str, port: int, fingerprint: str = "", token: str = "", timeout: float = 4.0):
        self.host, self.port, self.fingerprint, self.token, self.timeout = host, port, fingerprint, token, timeout
        self._conn: http.client.HTTPSConnection | None = None

    # ---- the connection --------------------------------------------------------------------------------------------
    def _open(self) -> http.client.HTTPSConnection:
        """A connection to the Bob we paired with, and nobody else: his certificate is checked before anything is sent."""
        if self._conn is not None:
            return self._conn
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE             # (he made it himself, so the fingerprint is what counts)
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout, context=ctx)
        conn.connect()
        seen = hashlib.sha256(conn.sock.getpeercert(True)).hexdigest()
        if self.fingerprint and not hmac.compare_digest(seen, self.fingerprint):
            conn.close()
            raise LinkError("whoever answered there is not the Bob this computer was paired with, so nothing was sent")
        conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)        # small messages go out at once
        self.seen, self._conn = seen, conn
        return conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, bytes, dict]:
        data = None if body is None else json.dumps(body).encode()
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        for fresh in (self._conn is None, True):
            try:
                conn = self._open()
                conn.request(method, "/api/v1" + path, body=data, headers=headers)
                reply = conn.getresponse()
                out = reply.status, reply.read(), dict(reply.headers)
                if reply.will_close:
                    self.close()
                break
            except (OSError, http.client.HTTPException) as e:
                self.close()
                if not fresh and isinstance(e, (ConnectionError, http.client.RemoteDisconnected, ssl.SSLEOFError)):
                    continue                                                   # he had hung up since the last request: call again, once
                raise LinkError(f"can't reach Bob at {self.host}:{self.port} ({e or type(e).__name__})") from None
        if out[0] == 401:
            raise Unpaired("Bob doesn't know this computer any more: pair it again")
        return out

    def json(self, method: str, path: str, body: dict | None = None) -> dict:
        code, data, _ = self.request(method, path, body)
        try:
            reply = json.loads(data)
        except ValueError:
            raise LinkError(f"Bob gave an answer that makes no sense ({code})") from None
        if code != 200:
            raise LinkError(str(reply.get("error", code)))
        return reply

    # ---- what a driving computer does ------------------------------------------------------------------------------
    def pair(self, code: str, name: str) -> dict:
        self._open()
        fingerprint, nonce = self.seen, secrets.token_urlsafe(16)
        reply = self.json("POST", "/pair", {"device": name, "nonce": nonce, "proof": _proof(code, f"pair-client|{nonce}|{fingerprint}")})
        token = str(reply.get("token", ""))
        if not hmac.compare_digest(str(reply.get("server_proof", "")), _proof(code, f"pair-server|{nonce}|{fingerprint}|{token}")):
            raise LinkError("whoever answered didn't know the code, so it isn't Bob")
        self.fingerprint, self.token = fingerprint, token
        if reply.get("driver") is not True:                                    # an ordinary code gives far more than this program should have
            self.json("POST", "/unpair", {})
            raise LinkError("that was a code for a person or a tablet. Make one with /pair driver")
        return reply

    def state(self) -> dict:
        return self.json("GET", "/driver")

    def picture(self) -> tuple[bytes, str] | None:
        """(what the camera sees, its stamp), or None while there is nothing to see."""
        code, data, headers = self.request("GET", "/driver/picture")
        return (data, headers.get("X-Bob-Stamp", "")) if code == 200 else None

    def route_picture(self, name: str, n: int) -> bytes:
        code, data, _ = self.request("GET", f"/driver/route?name={quote(name)}&n={n}")
        if code != 200:
            raise LinkError(f"couldn't fetch picture {n} of the route")
        return data

    def suggest(self, body: dict) -> dict:
        return self.json("POST", "/driver/suggest", body)

    # ---- remembering it --------------------------------------------------------------------------------------------
    def save(self, path: Path = SAVED) -> None:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"host": self.host, "port": self.port, "fingerprint": self.fingerprint, "token": self.token}, f)

    @classmethod
    def load(cls, path: Path = SAVED) -> "Link":
        try:
            d = json.loads(path.read_text())
            if not (d["fingerprint"] and d["token"]):
                raise ValueError
            return cls(str(d["host"]), int(d["port"]), str(d["fingerprint"]), str(d["token"]))
        except FileNotFoundError:
            raise LinkError("not paired yet: type /pair driver on Bob, then run  python -m driver pair ADDRESS") from None
        except (OSError, ValueError, KeyError, TypeError):
            raise LinkError(f"{path} is damaged: pair again") from None
