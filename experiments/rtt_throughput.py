#!/usr/bin/env python3
"""Experiment 4: chat message round-trip time and throughput against a running server.

The server echoes every chat message back to its sender, so one client can time
send -> server -> echo without clock synchronisation.

    python3 experiments/rtt_throughput.py --host 127.0.0.1 --port 5555 --condition baseline
    sudo experiments/netem.sh delay 100
    python3 experiments/rtt_throughput.py --host 127.0.0.1 --port 5555 --condition delay100
    sudo experiments/netem.sh clear
"""
import argparse
import csv
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from chat.client import ChatClient


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5555)
    ap.add_argument("--condition", required=True)
    ap.add_argument("--rtt-count", type=int, default=200)
    ap.add_argument("--bulk-count", type=int, default=1000)
    ap.add_argument("--bulk-size", type=int, default=500, help="characters per bulk message")
    ap.add_argument("--csv", default="results/rtt_throughput.csv")
    ap.add_argument("--tls", action="store_true")
    ap.add_argument("--cafile")
    a = ap.parse_args()

    name = f"bench{os.getpid() % 10000}"
    c = ChatClient(a.host, a.port, tls=a.tls, cafile=a.cafile).connect()
    c.join(name)
    assert c.wait_type("welcome"), "join failed"

    rtts = []
    for i in range(a.rtt_count):                      # one message in flight at a time
        tag = f"rtt-{i}"
        t0 = time.perf_counter()
        c.say(tag)
        if not c.wait_type("msg", timeout=10, text=tag):
            raise SystemExit(f"no echo for {tag}")
        rtts.append((time.perf_counter() - t0) * 1000)

    payload = "x" * a.bulk_size
    t0 = time.perf_counter()
    for i in range(a.bulk_count):                     # pipelined: as fast as TCP lets us
        c.say(f"bulk-{i}-{payload}"[:a.bulk_size])
    got = 0
    while got < a.bulk_count:
        if not c.wait_for(lambda m: m.get("type") == "msg" and m["text"].startswith("bulk-"), timeout=20):
            break
        got += 1
    dt = time.perf_counter() - t0
    c.send({"type": "leave"})
    time.sleep(0.2)
    c.close()

    rtts.sort()
    row = {
        "condition": a.condition, "rtt_samples": len(rtts),
        "rtt_mean_ms": round(statistics.mean(rtts), 3), "rtt_median_ms": round(statistics.median(rtts), 3),
        "rtt_p95_ms": round(rtts[int(0.95 * (len(rtts) - 1))], 3), "rtt_max_ms": round(rtts[-1], 3),
        "bulk_sent": a.bulk_count, "bulk_echoed": got, "bulk_seconds": round(dt, 3),
        "msgs_per_s": round(got / dt, 1), "kB_per_s": round(got * a.bulk_size / 1000 / dt, 1),
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.csv)), exist_ok=True)
    new = not os.path.exists(a.csv)
    with open(a.csv, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)
    for k, v in row.items():
        print(f"{k:>14}: {v}")


if __name__ == "__main__":
    main()
