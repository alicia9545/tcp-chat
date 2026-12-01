"""Multi-user TCP chat server (thread-per-connection, raw sockets, optional TLS).

Threads per client:  reader (recv + dispatch)  and  writer (drains an outbound queue).
The writer thread means one slow client can never block the others; if its
queue fills up (TCP window closed, peer not reading) it is disconnected.
"""
import logging
import os
import queue
import signal
import socket
import ssl
import sys
import threading
import time
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler

from . import protocol as P

log = logging.getLogger("chat.server")


@dataclass
class Config:
    host: str = "0.0.0.0"
    port: int = 5555
    max_clients: int = 50
    join_timeout: float = 30.0     # seconds a new connection may stay anonymous
    idle_timeout: float = 300.0    # seconds of silence before a joined user is dropped
    out_queue: int = 256           # frames buffered per client before it counts as "slow"
    max_strikes: int = 10          # protocol errors tolerated per connection
    log_file: str = "logs/server.log"
    log_level: str = "INFO"
    tls_cert: str = ""
    tls_key: str = ""

    @classmethod
    def from_env(cls):
        e = os.environ.get
        d = cls()
        return cls(
            host=e("CHAT_HOST", d.host), port=int(e("CHAT_PORT", d.port)),
            max_clients=int(e("CHAT_MAX_CLIENTS", d.max_clients)),
            join_timeout=float(e("CHAT_JOIN_TIMEOUT", d.join_timeout)),
            idle_timeout=float(e("CHAT_IDLE_TIMEOUT", d.idle_timeout)),
            out_queue=int(e("CHAT_OUT_QUEUE", d.out_queue)),
            max_strikes=int(e("CHAT_MAX_STRIKES", d.max_strikes)),
            log_file=e("CHAT_LOG_FILE", d.log_file), log_level=e("CHAT_LOG_LEVEL", d.log_level),
            tls_cert=e("CHAT_TLS_CERT", ""), tls_key=e("CHAT_TLS_KEY", ""),
        )


def setup_logging(cfg, console=True):
    root = logging.getLogger("chat")
    root.setLevel(getattr(logging, cfg.log_level.upper(), logging.INFO))
    for h in list(root.handlers):
        root.removeHandler(h)
        h.close()
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s")
    if console:
        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(fmt)
        root.addHandler(h)
    if cfg.log_file:
        os.makedirs(os.path.dirname(os.path.abspath(cfg.log_file)), exist_ok=True)
        h = RotatingFileHandler(cfg.log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        h.setFormatter(fmt)
        root.addHandler(h)


class Conn:
    """One client connection: socket, username, outbound queue."""

    def __init__(self, sock, addr, qsize):
        self.sock, self.addr = sock, addr
        self.peer = f"{addr[0]}:{addr[1]}"
        self.name = None
        self.leaving = False
        self.strikes = 0
        self.outq = queue.Queue(maxsize=qsize)
        self.closed = threading.Event()
        self.finishing = False                 # final frame queued; flush then close
        self.writer_done = threading.Event()
        self._close_lock = threading.Lock()

    def send(self, obj):
        """Queue a frame. False if closed or queue full (slow consumer)."""
        if self.closed.is_set():
            return False
        try:
            self.outq.put_nowait(P.encode(obj))
            return True
        except queue.Full:
            return False

    def finish(self):
        """Flush queued frames, then close (used after sending a final error)."""
        self.finishing = True
        try:
            self.outq.put_nowait(None)
        except queue.Full:
            self.close()

    def writer(self):
        graceful = False
        try:
            while True:
                data = self.outq.get()
                if data is None:
                    graceful = self.finishing and not self.closed.is_set()
                    break
                self.sock.sendall(data)
        except OSError:
            pass
        finally:
            if graceful:
                try:
                    self.sock.shutdown(socket.SHUT_WR)   # send FIN after the last frame
                except OSError:
                    pass
                self.writer_done.set()
            else:
                self.writer_done.set()
                self.close()

    def linger(self, seconds=1.0):
        """After a final frame: wait for the flush, then swallow the peer's unread
        input briefly so close() sends FIN, not RST (RST can destroy unread data)."""
        self.writer_done.wait(2.0)
        end = time.monotonic() + seconds
        try:
            self.sock.settimeout(0.2)
            while time.monotonic() < end and not self.closed.is_set():
                try:
                    if not self.sock.recv(4096):
                        break
                except socket.timeout:
                    continue
        except OSError:
            pass

    def close(self):
        with self._close_lock:
            if self.closed.is_set():
                return
            self.closed.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)   # wakes the reader thread
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        try:
            self.outq.put_nowait(None)
        except queue.Full:
            pass


class ChatServer:
    def __init__(self, cfg):
        self.cfg = cfg
        self.users = {}            # lowercase username -> Conn (joined users)
        self.conns = set()         # every live connection, joined or not
        self.lock = threading.Lock()
        self.sock = None
        self.port = None
        self._stop = threading.Event()
        self.ctx = None
        if cfg.tls_cert and cfg.tls_key:
            self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            self.ctx.load_cert_chain(cfg.tls_cert, cfg.tls_key)

    # ---- lifecycle ---------------------------------------------------------
    def bind(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((self.cfg.host, self.cfg.port))
        self.sock.listen(128)
        self.port = self.sock.getsockname()[1]
        log.info("listening on %s:%d (tls=%s, max_clients=%d)", self.cfg.host, self.port,
                 "on" if self.ctx else "off", self.cfg.max_clients)

    def serve_forever(self):
        self.sock.settimeout(1.0)
        while not self._stop.is_set():
            try:
                csock, addr = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(csock, addr), daemon=True).start()
        log.info("accept loop stopped")

    def shutdown(self):
        self._stop.set()
        try:
            self.sock.close()
        except (OSError, AttributeError):
            pass
        with self.lock:
            conns = list(self.conns)
        for c in conns:
            c.close()

    # ---- per-connection ----------------------------------------------------
    def _handle(self, sock, addr):
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(self.cfg.join_timeout)
            if self.ctx:
                sock = self.ctx.wrap_socket(sock, server_side=True)   # TLS handshake
        except (OSError, ssl.SSLError) as e:
            log.warning("handshake failed from %s:%s: %s", addr[0], addr[1], e)
            try:
                sock.close()
            except OSError:
                pass
            return

        conn = Conn(sock, addr, self.cfg.out_queue)
        with self.lock:
            full = len(self.conns) >= self.cfg.max_clients
            if not full:
                self.conns.add(conn)
                active = len(self.conns)
        if full:
            log.warning("rejecting %s: server full", conn.peer)
            try:
                sock.sendall(P.encode({"type": "error", "message": "server full"}))
            except OSError:
                pass
            sock.close()
            return

        log.info("connect %s (active=%d)", conn.peer, active)
        threading.Thread(target=conn.writer, daemon=True).start()
        decoder = P.FrameDecoder()
        reason = "closed"
        try:
            while not conn.leaving:
                data = sock.recv(4096)
                if not data:
                    reason = ("closed by server (slow consumer / shutdown)" if conn.closed.is_set()
                              else "peer closed (FIN, orderly)")
                    break
                try:
                    lines = decoder.feed(data)
                except P.FrameTooLong:
                    log.warning("frame too long from %s (user=%s)", conn.peer, conn.name)
                    conn.send({"type": "error", "message": "frame too long"})
                    conn.finish()
                    reason = "frame too long"
                    break
                for line in lines:
                    if conn.leaving or conn.closed.is_set():
                        break
                    self._dispatch(conn, line)
                if conn.name and not conn.leaving:
                    sock.settimeout(self.cfg.idle_timeout)
            else:
                reason = "client sent leave"
        except socket.timeout:
            reason = "timeout before join" if not conn.name else "idle timeout"
            conn.send({"type": "error", "message": "timeout"})
            conn.finish()
        except ConnectionResetError:
            reason = "connection reset by peer (RST)"
        except OSError as e:
            reason = ("closed by server (slow consumer / shutdown)" if conn.closed.is_set()
                      else f"socket error: {e}")
        finally:
            if conn.finishing:
                conn.linger()
            self._remove(conn, reason)

    def _dispatch(self, conn, line):
        try:
            msg = P.parse_line(line)
            kind = msg["type"]
            if kind == "join":
                self._join(conn, msg)
            elif not conn.name:
                raise P.ProtocolError("join first")
            elif kind == "msg":
                text = P.validate_text(msg.get("text"))
                log.info("msg from %s (%d chars)", conn.name, len(text))
                self._broadcast({"type": "msg", "from": conn.name, "text": text, "ts": time.time()})
            elif kind == "dm":
                self._dm(conn, msg)
            elif kind == "users":
                conn.send({"type": "users", "users": self._roster()})
            elif kind == "ping":
                conn.send({"type": "pong", "ts": msg.get("ts")})
            elif kind == "leave":
                conn.leaving = True
        except P.ProtocolError as e:
            conn.strikes += 1
            log.warning("bad input from %s (user=%s, strike %d/%d): %s",
                        conn.peer, conn.name, conn.strikes, self.cfg.max_strikes, e)
            conn.send({"type": "error", "message": str(e)})
            if conn.strikes >= self.cfg.max_strikes:
                conn.send({"type": "error", "message": "too many errors"})
                conn.finish()
                conn.leaving = True

    def _join(self, conn, msg):
        if conn.name:
            raise P.ProtocolError("already joined")
        name = P.validate_username(msg.get("username"))
        with self.lock:
            if name.lower() in self.users:
                raise P.ProtocolError("username already taken")
            self.users[name.lower()] = conn
            conn.name = name
            roster = sorted(c.name for c in self.users.values())
        log.info("join user=%s from %s", name, conn.peer)
        conn.send({"type": "welcome", "username": name, "users": roster})
        self._broadcast({"type": "joined", "username": name}, exclude=conn)

    def _dm(self, conn, msg):
        text = P.validate_text(msg.get("text"))
        to = msg.get("to")
        with self.lock:
            target = self.users.get(to.lower()) if isinstance(to, str) else None
        if target is None:
            raise P.ProtocolError("no such user")
        frame = {"type": "dm", "from": conn.name, "to": target.name, "text": text, "ts": time.time()}
        log.info("dm %s -> %s (%d chars)", conn.name, target.name, len(text))
        for c in {conn, target}:
            self._deliver(c, frame)

    def _roster(self):
        with self.lock:
            return sorted(c.name for c in self.users.values())

    def _deliver(self, c, frame):
        if not c.send(frame) and not c.closed.is_set():
            log.warning("slow consumer %s (user=%s): outbound queue full, disconnecting", c.peer, c.name)
            c.close()

    def _broadcast(self, frame, exclude=None):
        with self.lock:
            targets = [c for c in self.users.values() if c is not exclude]
        for c in targets:               # send outside the lock
            self._deliver(c, frame)

    def _remove(self, conn, reason):
        with self.lock:
            if conn not in self.conns:      # idempotent: "left" is announced exactly once
                return
            self.conns.discard(conn)
            name = conn.name
            if name and self.users.get(name.lower()) is conn:
                del self.users[name.lower()]
            active = len(self.conns)
        conn.close()
        log.info("disconnect %s user=%s reason=%s (active=%d)", conn.peer, name, reason, active)
        if name:
            self._broadcast({"type": "left", "username": name})


def main():
    cfg = Config.from_env()
    setup_logging(cfg)
    server = ChatServer(cfg)
    server.bind()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: server.shutdown())
    server.serve_forever()
    log.info("server stopped")


if __name__ == "__main__":
    main()
