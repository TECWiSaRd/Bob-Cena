"""Driving and watching over a slow connection (stream.py). On 2026-12-29 Bob stuttered when driven from a phone on mobile data: each reply went out
in two pieces, and the second waited until the phone had confirmed the first, so every drive message took twice as long as it had to. And a picture
bigger than the connection could carry queued up in front of the driving."""
import http.client
import json
import re
import shutil
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config  # noqa: E402
import stream  # noqa: E402
from access import AccessPolicy  # noqa: E402


class ServerCase(unittest.TestCase):
    password = ""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0
        cfg = config.StreamConfig()
        cfg.host, cfg.port, cfg.https_port, cfg.bonjour = "127.0.0.1", 0, 0, False
        self.srv = stream.StreamServer(cfg, SimpleNamespace(capture_jpeg=self.picture), policy=AccessPolicy(self.password), base=Path(self.tmp.name))
        self.srv.controller = SimpleNamespace(cfg=config.Config(), manual=lambda *a, **k: "moved", drive=SimpleNamespace(stop=lambda: None))
        self.srv.status = lambda: {"mode": "AUTO", "log": ["a line of the log"] * 50}
        self.srv.hub.interval = 0.01
        self.srv.start()
        self.addCleanup(self.srv.stop)
        self.token = self.srv.devices.add("Phone")[1]

    def picture(self):
        self.n += 1
        return b"\xff\xd8picture %d\xff\xd9" % self.n

    def connect(self):
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        c = http.client.HTTPSConnection("127.0.0.1", self.srv._httpsd.server_address[1], timeout=10, context=ctx)
        self.addCleanup(c.close)
        return c

    def watch(self):
        """A viewer's response, read picture by picture with next_picture."""
        c = self.connect()
        c.request("GET", "/api/v1/stream", headers={"Authorization": f"Bearer {self.token}"})
        return c.getresponse()

    @staticmethod
    def next_picture(r) -> int:
        while not (line := r.readline()).startswith(b"Content-Length"):
            if not line:
                raise EOFError("the stream ended")
        r.readline()
        return int(r.read(int(line.split(b":")[1])).split(b" ")[1].split(b"\xff")[0])

    def until(self, what, seconds=5):
        end = time.monotonic() + seconds
        while not what():
            self.assertLess(time.monotonic(), end, "waited too long")
            time.sleep(0.01)


class ReplyTests(ServerCase):
    def test_every_reply_is_written_in_one_piece(self):
        writes, write = [], socketserver._SocketWriter.write
        with mock.patch.object(socketserver._SocketWriter, "write", lambda w, b: (writes.append(bytes(b)), write(w, b))[1]):
            for port, tls in ((self.srv._httpsd.server_address[1], True), (self.srv._httpd.server_address[1], False)):
                c = self.connect() if tls else http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                self.addCleanup(c.close)
                for method, path, body in (("GET", "/api/v1/status", None), ("GET", "/api/v1/nothing-here", None), ("GET", "/", None),
                                           ("POST", "/api/v1/drive", {"left": 0.5, "right": 0.5, "s": "a", "n": 1, "sent": 1.0})):
                    writes.clear()
                    c.request(method, path, body=json.dumps(body) if body else None,
                              headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
                    r = c.getresponse()
                    text = r.read()
                    self.assertEqual(len(writes), 1, (path, tls, [w[:60] for w in writes]))
                    self.assertTrue(writes[0].startswith(b"HTTP/1.1 ") and writes[0].endswith(text), path)

    def test_nothing_is_held_back_to_fill_a_packet(self):
        seen = []
        handle = stream.appapi.handle_v1

        def look(h, *a):
            seen.append((h.is_tls, h.connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY)))
            return handle(h, *a)

        with mock.patch.object(stream.appapi, "handle_v1", look):
            for c in (self.connect(), http.client.HTTPConnection("127.0.0.1", self.srv._httpd.server_address[1], timeout=10)):
                c.request("GET", "/api/v1/info")
                c.getresponse().read()
                c.close()
        self.assertEqual([tls for tls, _ in seen], [True, False])
        self.assertTrue(all(at_once for _, at_once in seen), seen)

    def test_a_message_nobody_read_does_not_spoil_the_next_one(self):
        """After an answer that never looked at what came with the request (unpairing, or a refusal), the leftover "{}" was taken for the start of
        the next request on that connection. (Hanging up instead is no good: on something unread, that can lose the answer.)"""
        ports = ((self.connect, "/api/v1/info"), (lambda: http.client.HTTPConnection("127.0.0.1", self.srv._httpd.server_address[1], timeout=10), "/"))
        for path in ("/unpair", "/nothing-here", "/cmd", "/drive", "/ble", "/lock"):
            for token in (self.srv.devices.add(f"Phone {path}")[1], "wrong"):
                self.srv.lockout = stream.Lockout()                            # (so many wrong tokens would be locked out)
                c = self.connect()
                with self.subTest(path=path, right_token=token != "wrong"):
                    c.connect()
                    line = c.sock
                    for _ in range(2):
                        c.request("POST", "/api/v1" + path, body="{}", headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
                        r = c.getresponse()
                        r.read()
                        self.assertIn(r.status, (200, 401, 404))
                    c.request("GET", "/api/v1/info")
                    self.assertEqual(json.loads(c.getresponse().read())["api"], 1)
                    self.assertIs(c.sock, line)                                # all on the one connection
        for connect, path in ports:                                            # and for a page that expects nothing to come with the request
            c = connect()
            self.addCleanup(c.close)
            for _ in range(2):
                c.request("GET", path, body="GET / HTTP/1.1\r\n\r\n")
                r = c.getresponse()
                r.read()
                self.assertEqual(r.status, 200)

    def test_a_message_too_big_to_read_past_ends_the_connection_and_says_so(self):
        for headers, body in (({"Content-Length": "9000000"}, b"x" * 100), ({"Transfer-Encoding": "chunked"}, b"5\r\nhello\r\n0\r\n\r\n")):
            c = self.connect()
            c.putrequest("POST", "/api/v1/drive")
            for name, value in {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json", **headers}.items():
                c.putheader(name, value)
            c.endheaders()
            c.send(body)
            r = c.getresponse()
            r.read()
            self.assertIn(r.status, (411, 413))
            self.assertEqual(r.getheader("Connection"), "close")

    def test_an_ordinary_connection_stays_open_for_the_next_message(self):
        c = self.connect()
        for n in range(1, 4):
            c.request("POST", "/api/v1/drive", body=json.dumps({"left": 0, "right": 0, "s": "a", "n": n}),
                      headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
            line = c.sock
            r = c.getresponse()
            r.read()
            self.assertEqual((r.status, r.getheader("Connection")), (200, None))
            self.assertIs(c.sock, line)                                        # a new one would cost a slow phone two more trips


class PasswordTests(ServerCase):
    password = "correct-horse"

    def test_a_wrong_password_is_answered_once(self):
        """The camera page answered it twice, and the second answer was taken for the one to the next request on that connection."""
        at = self.srv._httpd.server_address
        for path in ("/", "/snapshot.jpg", "/stream", "/dash", "/api/status"):
            self.srv.lockout = stream.Lockout()
            for code in [b"401"] * 8 + [b"429"] * 2:                           # wrong, then wrong too often
                with socket.create_connection(at, timeout=10) as s:
                    s.sendall(f"GET {path}?token=wrong HTTP/1.1\r\nHost: bob\r\nConnection: close\r\n\r\n".encode())
                    self.assertEqual(re.findall(rb"HTTP/1\.1 (\d+)", b"".join(iter(lambda: s.recv(65536), b""))), [code], path)
        self.srv.lockout = stream.Lockout()
        c = http.client.HTTPConnection(*at, timeout=10)
        self.addCleanup(c.close)
        for password, code in (("wrong", 401), (self.password, 200)):
            c.request("GET", f"/snapshot.jpg?token={password}")
            line = c.sock
            r = c.getresponse()
            r.read()
            self.assertEqual(r.status, code)
            self.assertIs(c.sock, line)


class PictureTests(ServerCase):
    def test_pictures_are_skipped_while_the_last_ones_are_still_on_their_way(self):
        behind = [False]
        with mock.patch.object(stream, "backlog", lambda conn: (behind[0], stream.QUEUE_S * 2)):
            r = self.watch()
            self.next_picture(r)
            behind[0] = True
            time.sleep(0.2)
            asked = self.n
            time.sleep(0.4)                                                    # (forty pictures' worth)
            self.assertEqual(self.n, asked)                                    # none taken for it, so none can be queueing
            self.assertEqual(self.srv.clients, 1)                              # and the viewer is kept
            self.srv.hub.get()
            behind[0] = False
            last = 0
            while last < asked + 2:                                            # what comes after what was already sent is new
                last = self.next_picture(r)

    def test_a_connection_that_is_only_busy_gets_every_picture(self):
        with mock.patch.object(stream, "backlog", lambda conn: (True, stream.QUEUE_S * 0.9)):
            r = self.watch()
            self.assertGreaterEqual(self.next_picture(r) + 5, self.n - 5)
            self.assertLess(self.next_picture(r), self.next_picture(r))
        with mock.patch.object(stream, "backlog", lambda conn: (False, 9.0)):  # nothing on its way: slow or not, there is nothing to wait for
            r = self.watch()
            self.assertLess(self.next_picture(r), self.next_picture(r))

    def test_a_viewer_who_vanished_is_let_go(self):
        self.srv._httpsd.RequestHandlerClass.timeout = 0.5
        with mock.patch.object(stream, "backlog", lambda conn: (True, 60.0)):
            self.watch()
            self.until(lambda: self.srv.clients == 1)
            self.until(lambda: self.srv.clients == 0)


class BacklogTests(unittest.TestCase):
    @staticmethod
    def conn(unconfirmed=0, quiet_ms=0, trip_us=0, unsent=0, best_us=0):
        info = bytearray(152)
        for at, value in ((24, unconfirmed), (56, quiet_ms), (68, trip_us), (144, unsent), (148, best_us)):
            struct.pack_into("I", info, at, value)
        return SimpleNamespace(getsockopt=lambda *a: bytes(info))

    def backlog(self, **k):
        with mock.patch.object(socket, "TCP_INFO", 11, create=True):
            return stream.backlog(self.conn(**k))

    def test_it_reads_what_linux_says(self):
        self.assertEqual(self.backlog(), (False, 0.0))
        self.assertEqual(self.backlog(unconfirmed=3, trip_us=290_000, best_us=240_000), (True, 0.05))
        self.assertEqual(self.backlog(unsent=9000, trip_us=700_000, best_us=200_000), (True, 0.5))
        self.assertEqual(self.backlog(unconfirmed=1, trip_us=200_000, best_us=200_000, quiet_ms=1200), (True, 1.0))    # it has stopped altogether
        self.assertEqual(self.backlog(unconfirmed=1, best_us=0xFFFFFFFF, quiet_ms=50), (True, 0.0))                    # nothing measured yet

    def test_not_knowing_never_holds_anything_back(self):
        def fails(*a):
            raise OSError("not supported")
        for conn in (SimpleNamespace(getsockopt=fails), SimpleNamespace(getsockopt=lambda *a: b"short"), object()):
            with mock.patch.object(socket, "TCP_INFO", 11, create=True):
                self.assertEqual(stream.backlog(conn), (False, 0.0))
        a, b = socket.socketpair()                                             # a real one that isn't TCP
        self.assertEqual(stream.backlog(a), (False, 0.0))
        a.close()
        b.close()

    def test_a_quick_connection_is_not_behind(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            a = socket.create_connection(server.getsockname())
            b, _ = server.accept()
            a.sendall(b"hello")
            b.recv(5)
            self.assertLess(stream.backlog(a)[1], stream.QUEUE_S)
            a.close()
            b.close()


def slow_network(command: list[str], netem: str = "delay 1ms") -> list[str]:
    """`command` inside a network of its own, whose loopback is slow. It needs no root, and it is gone when the command ends."""
    setup = f"PATH=$PATH:/usr/sbin:/sbin; ip link set lo up mtu 1280 && ip link set lo gso_max_segs 1 && tc qdisc add dev lo root netem {netem} && exec \"$@\""
    return ["unshare", "-rn", "sh", "-c", setup, "sh", *command]


def slow_network_works() -> bool:
    return bool(sys.platform == "linux" and shutil.which("unshare") and
                subprocess.run(slow_network(["true"]), capture_output=True, timeout=20).returncode == 0)


@unittest.skipUnless(slow_network_works(), "needs Linux, and permission to make a slow network to try it on")
class RealSlowConnectionTests(unittest.TestCase):
    """A quarter of a second and more there and back, like the owner's phone on 2026-12-29. Before the fixes: turning 0.62 of the time with small
    pictures and 0.04 with ordinary ones, on the first of these; never moving at all on the second, with pictures more than two seconds old."""

    def drive(self, mbit: int, picture_kb: int) -> dict:
        done = subprocess.run(slow_network([sys.executable, "-B", str(Path(__file__).parent / "slow_link.py"), str(picture_kb), "8"],
                                           f"delay 146ms 25ms 25% distribution normal rate {mbit}mbit"), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        return json.loads(done.stdout.splitlines()[-1])

    def test_he_drives_smoothly_from_a_phone_far_away(self):
        got = self.drive(mbit=5, picture_kb=4)
        self.assertGreater(got["turning"], 0.9, got)
        self.assertLess(got["message_ms"], 450, got)                           # one trip there and back, not two

    def test_ordinary_pictures_leave_room_for_driving(self):
        got = self.drive(mbit=2, picture_kb=26)                                # ten of these a second don't fit
        self.assertGreater(got["turning"], 0.7, got)
        self.assertLess(got["picture_s"], 0.6, got)                            # and what is seen is what is happening
        self.assertGreater(got["pictures"], 1.5, got)


if __name__ == "__main__":
    unittest.main()
