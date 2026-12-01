"""Integration tests: a real server on an ephemeral port, real TCP sockets."""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from chat.client import ChatClient
from chat.server import ChatServer, Config, setup_logging


class ServerCase(unittest.TestCase):
    cfg_overrides = {}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.logfile = os.path.join(self.tmp, "server.log")
        cfg = Config(host="127.0.0.1", port=0, log_file=self.logfile, **self.cfg_overrides)
        setup_logging(cfg, console=False)
        self.server = ChatServer(cfg)
        self.server.bind()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.clients = []

    def tearDown(self):
        for c in self.clients:
            c.close()
        self.server.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def client(self, name=None, **kw):
        c = ChatClient("127.0.0.1", self.server.port, **kw).connect()
        self.clients.append(c)
        if name:
            c.join(name)
            self.assertIsNotNone(c.wait_type("welcome"), f"{name} not welcomed")
        return c

    def log_text(self):
        with open(self.logfile, encoding="utf-8") as f:
            return f.read()

    def wait_log(self, needle, timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if needle in self.log_text():
                return True
            time.sleep(0.05)
        return False


class ChatTests(ServerCase):
    def test_three_clients_group_chat(self):
        a, b, c = self.client("alice"), self.client("bob"), self.client("carol")
        a.say("hello all")
        for cl in (a, b, c):                       # sender gets an echo too
            m = cl.wait_type("msg", **{"from": "alice"})
            self.assertEqual(m["text"], "hello all")
        b.say("hi alice")
        self.assertEqual(a.wait_type("msg", **{"from": "bob"})["text"], "hi alice")

    def test_join_announced_and_roster(self):
        a = self.client("alice")
        b = self.client("bob")
        self.assertIsNotNone(a.wait_type("joined", username="bob"))
        b.send({"type": "users"})
        self.assertEqual(b.wait_type("users")["users"], ["alice", "bob"])

    def test_direct_message_is_private(self):
        a, b, c = self.client("alice"), self.client("bob"), self.client("carol")
        a.dm("bob", "secret")
        self.assertEqual(b.wait_type("dm")["text"], "secret")
        self.assertEqual(a.wait_type("dm")["to"], "bob")
        self.assertIsNone(c.wait_type("dm", timeout=0.5))

    def test_username_validation_and_uniqueness(self):
        self.client("alice")
        for bad in ("alice", "ALICE", "bad name", "admin", ""):
            c = self.client()
            c.join(bad)
            self.assertIsNotNone(c.wait_type("error"), f"{bad!r} should be rejected")

    def test_must_join_first(self):
        c = self.client()
        c.say("hi")
        self.assertEqual(c.wait_type("error")["message"], "join first")

    def test_combined_frames_over_socket(self):
        a, b = self.client("alice"), self.client("bob")
        a.send_raw(b'{"type":"msg","text":"one"}\n{"type":"msg","text":"two"}\n{"type":"msg","text":"three"}\n')
        got = [b.wait_type("msg")["text"] for _ in range(3)]
        self.assertEqual(got, ["one", "two", "three"])

    def test_split_frame_over_socket(self):
        a, b = self.client("alice"), self.client("bob")
        raw = b'{"type":"msg","text":"split me"}\n'
        for i in range(0, len(raw), 5):
            a.send_raw(raw[i:i + 5])
            time.sleep(0.03)
        self.assertEqual(b.wait_type("msg")["text"], "split me")

    def test_multibyte_char_split_over_socket(self):
        a, b = self.client("alice"), self.client("bob")
        raw = '{"type":"msg","text":"caf\u00e9 \u4f60\u597d"}\n'.encode("utf-8")
        cut = raw.index("\u00e9".encode("utf-8")) + 1
        a.send_raw(raw[:cut])
        time.sleep(0.2)
        a.send_raw(raw[cut:])
        self.assertEqual(b.wait_type("msg")["text"], "caf\u00e9 \u4f60\u597d")

    def test_malformed_input_does_not_crash_server(self):
        a, b = self.client("alice"), self.client("bob")
        for junk in (b"garbage\n", b"123\n", b"[1,2]\n", b"\xff\xfe\n", b'{"type":"nope"}\n', b'{"type":"msg","text":5}\n'):
            b.send_raw(junk)
            self.assertIsNotNone(b.wait_type("error"), f"no error for {junk!r}")
        b.say("still alive")                                   # same connection still works
        self.assertEqual(a.wait_type("msg")["text"], "still alive")
        self.client("carol")                                   # server still accepts new users
        self.assertIn("bad input", self.log_text())

    def test_oversized_frame_closes_only_that_client(self):
        a, b = self.client("alice"), self.client("bob")
        b.send_raw(b"A" * 10000)                               # no newline, over the 4096 cap
        self.assertEqual(b.wait_type("error")["message"], "frame too long")
        self.assertIsNotNone(b.wait_type("_closed"))
        self.assertIsNotNone(a.wait_type("left", username="bob"))
        a.say("fine")
        self.assertIsNotNone(a.wait_type("msg"))

    def test_too_many_errors_disconnects(self):
        self.server.cfg.max_strikes = 3
        b = self.client("bob")
        for _ in range(3):
            b.send_raw(b"junk\n")
        self.assertIsNotNone(b.wait_type("_closed"))

    def test_graceful_leave_announced_exactly_once(self):
        a, b = self.client("alice"), self.client("bob")
        b.send({"type": "leave"})
        self.assertIsNotNone(a.wait_type("left", username="bob"))
        self.assertIsNone(a.wait_type("left", username="bob", timeout=0.7), "duplicate left event")

    def test_abrupt_disconnect_rst_cleaned_up(self):
        a, b = self.client("alice"), self.client("bob")
        b.close(abort=True)                                    # SO_LINGER 0 -> RST
        self.assertIsNotNone(a.wait_type("left", username="bob"))
        self.assertIsNone(a.wait_type("left", username="bob", timeout=0.7))
        a.send({"type": "users"})
        self.assertEqual(a.wait_type("users")["users"], ["alice"])
        self.assertTrue(self.wait_log("connection reset by peer (RST)"))

    def test_reconnect_while_others_stay_connected(self):
        a, b, c = self.client("alice"), self.client("bob"), self.client("carol")
        c.send({"type": "leave"})
        self.assertIsNotNone(a.wait_type("left", username="carol"))
        c2 = self.client("carol")                              # same name is free again
        self.assertIsNotNone(a.wait_type("joined", username="carol"))
        c2.say("back")
        self.assertEqual(a.wait_type("msg", **{"from": "carol"})["text"], "back")
        self.assertEqual(b.wait_type("msg", **{"from": "carol"})["text"], "back")

    def test_name_reusable_after_abrupt_drop(self):
        a = self.client("alice")
        a.close(abort=True)
        time.sleep(0.3)
        self.client("alice")

    def test_ping_pong(self):
        a = self.client("alice")
        a.send({"type": "ping", "ts": 42})
        self.assertEqual(a.wait_type("pong")["ts"], 42)

    def test_log_records_lifecycle(self):
        a = self.client("alice")
        a.send({"type": "leave"})
        self.assertTrue(self.wait_log("client sent leave"))
        text = self.log_text()
        for needle in ("connect 127.0.0.1", "join user=alice", "disconnect"):
            self.assertIn(needle, text)


class LimitTests(ServerCase):
    cfg_overrides = {"max_clients": 2}

    def test_server_full(self):
        self.client("alice")
        self.client("bob")
        c = self.client()
        self.assertIn("full", c.wait_type("error")["message"])


class TimeoutTests(ServerCase):
    cfg_overrides = {"join_timeout": 0.5}

    def test_anonymous_connection_times_out(self):
        c = self.client()
        self.assertIsNotNone(c.wait_type("_closed", timeout=3))
        self.assertTrue(self.wait_log("timeout before join"))


@unittest.skipUnless(shutil.which("openssl"), "openssl not installed")
class TlsTests(unittest.TestCase):
    def test_tls_roundtrip(self):
        tmp = tempfile.mkdtemp()
        cert, key = os.path.join(tmp, "c.pem"), os.path.join(tmp, "k.pem")
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert,
                        "-days", "1", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
                       check=True, capture_output=True)
        cfg = Config(host="127.0.0.1", port=0, log_file="", tls_cert=cert, tls_key=key)
        setup_logging(cfg, console=False)
        srv = ChatServer(cfg)
        srv.bind()
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            a = ChatClient("127.0.0.1", srv.port, tls=True, cafile=cert).connect()
            b = ChatClient("127.0.0.1", srv.port, tls=True, cafile=cert).connect()
            a.join("alice"); b.join("bob")
            self.assertIsNotNone(b.wait_type("welcome"))
            a.say("encrypted hello")
            self.assertEqual(b.wait_type("msg")["text"], "encrypted hello")
            a.close(); b.close()
            # a plain-TCP client must not be able to chat with a TLS server
            p = ChatClient("127.0.0.1", srv.port).connect()
            p.join("eve")
            self.assertIsNone(p.wait_type("welcome", timeout=1.0))
            p.close()
            # a TLS client that does not trust the cert must fail verification
            with self.assertRaises(Exception):
                ChatClient("127.0.0.1", srv.port, tls=True).connect()
        finally:
            srv.shutdown()
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
