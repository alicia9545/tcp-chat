#!/usr/bin/env python3
"""Experiment 4 (flow control): a client that stops reading while another floods the room.

The slow client uses a tiny SO_RCVBUF and never calls recv(), so its advertised TCP
receive window shrinks to zero. In Wireshark look for  tcp.analysis.zero_window  and
tcp.window_size_value.  On the server the writer thread for that client blocks, its
outbound queue fills, and the server disconnects it ("slow consumer") instead of
letting it stall everyone else.

    python3 experiments/slow_reader.py --host 127.0.0.1 --port 5555
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from chat.client import ChatClient

ap = argparse.ArgumentParser()
ap.add_argument("--host", default="127.0.0.1")
ap.add_argument("--port", type=int, default=5555)
ap.add_argument("--rcvbuf", type=int, default=2048, help="SO_RCVBUF for the slow client (bytes)")
ap.add_argument("--count", type=int, default=3000, help="messages the flooder sends")
ap.add_argument("--size", type=int, default=900, help="characters per flood message")
ap.add_argument("--hold", type=float, default=10.0, help="seconds to keep the slow client alive afterwards")
a = ap.parse_args()

slow = ChatClient(a.host, a.port, rcvbuf=a.rcvbuf)
slow.connect()
slow.join("slowpoke")
# NOTE: we deliberately read nothing from here on; the reader thread of ChatClient is
# paused by detaching it, so the kernel receive buffer fills up.
slow._closing = True
slow._reader_thread.join(1.0)
print("slow client effective SO_RCVBUF:", slow.sock.getsockopt(1, 8))

flood = ChatClient(a.host, a.port).connect()
flood.join("flooder")
payload = "f" * a.size
t0 = time.time()
for i in range(a.count):
    flood.say(payload)
    if i % 500 == 0:
        print(f"  flooder sent {i}")
print(f"flooder sent {a.count} x {a.size} chars in {time.time() - t0:.1f}s")
time.sleep(a.hold)
total, state = 0, "still connected (no EOF within 3 s)"
slow.sock.settimeout(3)
try:
    while True:
        data = slow.sock.recv(65536)
        if not data:
            state = "server closed the connection (EOF) - it was dropped as a slow consumer"
            break
        total += len(data)
except ConnectionResetError:
    state = "connection reset by server (RST)"
except OSError as e:
    state = f"{state} [{e}]"
print(f"slow client drained {total} buffered bytes, then: {state}")
flood.send({"type": "leave"})
time.sleep(0.3)
flood.close()
slow.close()
print("now check the server log for 'slow consumer'")
