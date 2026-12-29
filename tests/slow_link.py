"""Bob's real server, watched and driven the way the app does it, over whatever connection this runs on. test_slow_connection.py runs it inside a
throwaway network that has been made slow (`tc netem`): only a real connection shows what becomes of small pieces and full queues.

    python slow_link.py PICTURE_KB SECONDS   ->   {"turning": 0.97, "message_ms": 310, "pictures": 9.5, "picture_s": 0.21}

that is: the part of the time the wheels turned while the stick was held, how long a drive message took there and back, how many pictures arrived
a second, and how old they were (the middle one). The wheels are pretend ones.
"""
import asyncio
import json
import os
import random
import ssl
import struct
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
import driveorder  # noqa: E402
import stream  # noqa: E402

TICK_S, PATIENCE_S = 0.25, 1.5                              # as in the app: the Drive page's timer, and DriveSender's patience
moved: list[float] = []


def bob(base: Path, picture_kb: float):
    """(his secure port, a paired device's token)"""
    cfg = config.StreamConfig()
    cfg.host, cfg.port, cfg.https_port, cfg.bonjour = "127.0.0.1", 0, 0, False
    camera = SimpleNamespace(capture_jpeg=lambda: struct.pack("d", time.monotonic()) + random.randbytes(int(picture_kb * 1024)))
    srv = stream.StreamServer(cfg, camera, base=base)
    srv.controller = SimpleNamespace(cfg=config.Config(), drive=SimpleNamespace(stop=lambda: None),
                                     manual=lambda *a, **k: moved.append(time.monotonic()) or "moved")
    srv.status = lambda: {"clock": srv.drive_order.now(), "log": ["x" * 90] * 25}
    srv.start()
    return srv._httpsd.server_address[1], srv.devices.add("Phone")[1]


class App:
    def __init__(self, port: int, token: str):
        self.port, self.token = port, token
        self.idle: list = []                                # connections kept open for the next message, as Dart's HttpClient keeps them
        self.clock: list[float] = []
        self.pictures: list[tuple[float, float]] = []       # (when it came, how old it was)
        self.took: list[float] = []

    async def connect(self):
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        return await asyncio.open_connection("127.0.0.1", self.port, ssl=ctx)

    async def ask(self, method: str, path: str, body: dict | None = None) -> dict:
        r, w = self.idle.pop() if self.idle else await self.connect()
        data = json.dumps(body).encode() if body else b""
        w.write(f"{method} /api/v1{path} HTTP/1.1\r\nHost: bob\r\nAuthorization: Bearer {self.token}\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(data)}\r\n\r\n".encode() + data)
        head = (await r.readuntil(b"\r\n\r\n")).lower()
        reply = json.loads(await r.readexactly(int(head.split(b"content-length:")[1].split(b"\r\n")[0])))
        self.idle.append((r, w))
        self.clock.append(reply.get("clock", -1e9) - time.monotonic())
        return reply

    async def poll(self):
        while True:
            await asyncio.gather(self.ask("GET", "/status"), asyncio.sleep(1))

    async def watch(self):
        r, w = await self.connect()
        w.write(f"GET /api/v1/stream HTTP/1.1\r\nHost: bob\r\nAuthorization: Bearer {self.token}\r\n\r\n".encode())
        while True:
            await r.readuntil(b"Content-Length: ")
            picture = await r.readexactly(int(await r.readuntil(b"\r\n\r\n")))
            self.pictures.append((time.monotonic(), time.monotonic() - struct.unpack("d", picture[:8])[0]))

    async def hold_the_stick(self, seconds: float):
        """One move at a time, and the next as soon as it is answered, but only when the page's timer has asked for one since."""
        start, n, asked = time.monotonic(), 0, -1
        while (now := time.monotonic() - start) < seconds:
            if int(now / TICK_S) == asked:                  # answered before the timer went off again
                await asyncio.sleep((asked + 1) * TICK_S - now)
                continue
            asked, n, sent = int(now / TICK_S), n + 1, time.monotonic()
            try:
                await asyncio.wait_for(self.ask("POST", "/drive", {"left": 0.5, "right": 0.5, "s": "phone", "n": n, "sent": sent + max(self.clock)}), PATIENCE_S)
                self.took.append(time.monotonic() - sent)
            except (asyncio.TimeoutError, asyncio.IncompleteReadError, OSError):
                pass


async def main(base: Path, picture_kb: float, seconds: float) -> dict:
    app = App(*bob(base, picture_kb))
    others = [asyncio.ensure_future(app.poll()), asyncio.ensure_future(app.watch())]
    await asyncio.sleep(3)                                  # the picture is up before anyone drives
    start = time.monotonic()
    await app.hold_the_stick(seconds)
    end = time.monotonic()
    for other in others:
        other.cancel()
    turning = sum(max(0.0, min(t + driveorder.MOVE_S, later, end) - t) for t, later in zip(moved, moved[1:] + [end]))
    came = [old for at, old in app.pictures if at >= start]
    middle = lambda values: sorted(values)[len(values) // 2] if values else None      # noqa: E731
    return {"turning": round(turning / (end - start), 3), "message_ms": round(1000 * (middle(app.took) or PATIENCE_S)),
            "pictures": round(len(came) / (end - start), 1), "picture_s": round(middle(came) or 99, 2)}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(asyncio.run(main(Path(folder), float(sys.argv[1]), float(sys.argv[2])))), flush=True)
    os._exit(0)                                             # (his server's threads are still waiting for the app)
