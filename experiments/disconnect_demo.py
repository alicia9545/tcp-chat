#!/usr/bin/env python3
"""Experiment 3: three ways a client can go away. Capture on the server port while running each.

    python3 experiments/disconnect_demo.py --mode normal   # leave frame + orderly close  -> FIN/ACK exchange
    python3 experiments/disconnect_demo.py --mode abort    # SO_LINGER(1,0) + close       -> RST
    python3 experiments/disconnect_demo.py --mode hold     # stays connected; press Ctrl+C or `kill -9` it
                                                            # (the kernel closes the socket -> normally FIN, not RST)
Compare what the server log says for each ("peer closed (FIN, orderly)" vs
"connection reset by peer (RST)") and what Wireshark shows.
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
ap.add_argument("--mode", choices=["normal", "abort", "hold"], required=True)
ap.add_argument("--name", default=None)
a = ap.parse_args()

c = ChatClient(a.host, a.port).connect()
c.join(a.name or f"demo-{a.mode}")
print("welcome:", c.wait_type("welcome"))
print("local socket:", c.sock.getsockname(), "-> server:", c.sock.getpeername())
time.sleep(1)
if a.mode == "normal":
    c.send({"type": "leave"})
    time.sleep(0.5)
    c.close()
    print("sent leave, closed normally")
elif a.mode == "abort":
    c.close(abort=True)
    print("closed with SO_LINGER(1,0): kernel sends RST")
else:
    print("holding connection open; terminate me now (Ctrl+C or kill -9)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        c.close()
