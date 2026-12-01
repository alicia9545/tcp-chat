"""Chat client library + interactive CLI.   python -m chat.client HOST PORT USERNAME [--tls --cafile cert.pem]"""
import argparse
import queue
import select
import socket
import ssl
import struct
import sys
import threading
import time

from . import protocol as P

SERVER_TYPES = {"welcome", "joined", "left", "msg", "dm", "users", "pong", "error"}


class ChatClient:
    def __init__(self, host, port, tls=False, cafile=None, insecure=False, rcvbuf=None, on_message=None):
        self.host, self.port = host, port
        self.tls, self.cafile, self.insecure, self.rcvbuf = tls, cafile, insecure, rcvbuf
        self.on_message = on_message
        self.inbox = queue.Queue()
        self.history = []
        self.sock = None
        self._send_lock = threading.Lock()
        self._decoder = P.FrameDecoder(max_line=64 * 1024)
        self._closing = False
        self._reader_thread = None

    def connect(self):
        raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if self.rcvbuf:                      # must be set before connect() to affect the TCP window
            raw.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, self.rcvbuf)
        raw.settimeout(10)
        raw.connect((self.host, self.port))
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if self.tls:
            ctx = ssl.create_default_context(cafile=self.cafile)
            if self.insecure:
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            raw = ctx.wrap_socket(raw, server_hostname=self.host)
        raw.settimeout(None)
        self.sock = raw
        self._reader_thread = threading.Thread(target=self._reader, daemon=True)
        self._reader_thread.start()
        return self

    def _emit(self, msg):
        if self.on_message:
            self.on_message(msg)
        else:
            self.history.append(msg)
            self.inbox.put(msg)

    def _reader(self):
        # Poll with select() so close() can stop this thread *before* the socket is
        # closed. (close() while another thread is blocked in recv() does not
        # release the kernel socket, so no FIN/RST would be sent.)
        reason = "closed"
        try:
            while not self._closing:
                ready, _, _ = select.select([self.sock], [], [], 0.2)
                if not ready and not (self.tls and self.sock.pending()):
                    continue
                data = self.sock.recv(4096)
                if not data:
                    reason = "server closed connection"
                    break
                for line in self._decoder.feed(data):
                    try:
                        self._emit(P.parse_line(line, allowed=SERVER_TYPES))
                    except P.ProtocolError:
                        pass
        except (OSError, ValueError) as e:
            reason = str(e)
        self._emit({"type": "_closed", "reason": reason})

    # ---- sending -----------------------------------------------------------
    def send(self, obj):
        self.send_raw(P.encode(obj))

    def send_raw(self, data):
        with self._send_lock:
            self.sock.sendall(data)

    def join(self, username):
        self.send({"type": "join", "username": username})

    def say(self, text):
        self.send({"type": "msg", "text": text})

    def dm(self, to, text):
        self.send({"type": "dm", "to": to, "text": text})

    # ---- receiving (tests / scripts) ---------------------------------------
    def wait_for(self, pred, timeout=3.0):
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return None
            try:
                m = self.inbox.get(timeout=left)
            except queue.Empty:
                return None
            if pred(m):
                return m

    def wait_type(self, kind, timeout=3.0, **fields):
        return self.wait_for(lambda m: m.get("type") == kind and all(m.get(k) == v for k, v in fields.items()), timeout)

    def close(self, abort=False):
        """abort=True sets SO_LINGER(on, 0) so close() sends RST instead of FIN."""
        self._closing = True
        t = self._reader_thread
        if t and t is not threading.current_thread():
            t.join(1.0)
        try:
            if abort:
                self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            self.sock.close()
        except OSError:
            pass


def _show(m):
    t = m.get("type")
    if t == "msg":
        print(f"<{m['from']}> {m['text']}")
    elif t == "dm":
        print(f"[dm {m['from']} -> {m['to']}] {m['text']}")
    elif t == "welcome":
        print(f"* connected as {m['username']}. online: {', '.join(m['users'])}")
    elif t == "joined":
        print(f"* {m['username']} joined")
    elif t == "left":
        print(f"* {m['username']} left")
    elif t == "users":
        print(f"* online: {', '.join(m['users'])}")
    elif t == "error":
        print(f"! {m['message']}")
    elif t == "_closed":
        print(f"* disconnected ({m['reason']})")


def main():
    ap = argparse.ArgumentParser(description="TCP chat client")
    ap.add_argument("host")
    ap.add_argument("port", type=int)
    ap.add_argument("username")
    ap.add_argument("--tls", action="store_true", help="connect with TLS")
    ap.add_argument("--cafile", help="PEM file of the server certificate / CA to trust")
    ap.add_argument("--insecure", action="store_true", help="TLS without certificate verification (testing only)")
    a = ap.parse_args()
    c = ChatClient(a.host, a.port, a.tls, a.cafile, a.insecure, on_message=_show).connect()
    c.join(a.username)
    print("commands: /dm USER TEXT   /users   /quit   (anything else is sent to everyone)")
    try:
        for line in sys.stdin:
            line = line.rstrip("\n")
            if line == "/quit":
                c.send({"type": "leave"})
                break
            elif line == "/users":
                c.send({"type": "users"})
            elif line.startswith("/dm "):
                parts = line.split(" ", 2)
                if len(parts) == 3:
                    c.dm(parts[1], parts[2])
                else:
                    print("usage: /dm USER TEXT")
            elif line:
                c.say(line)
    except (KeyboardInterrupt, BrokenPipeError):
        pass
    time.sleep(0.2)
    c.close()


if __name__ == "__main__":
    main()
