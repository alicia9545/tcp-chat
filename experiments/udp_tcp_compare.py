#!/usr/bin/env python3
"""Send N numbered messages over UDP and over TCP and record what arrives.

Both runs use the same host, the same 64-byte record, the same pacing.
Run it once per network condition (apply the condition with netem.sh first) and
give each run a --condition label; every run appends two rows to the CSV.

    python3 experiments/udp_tcp_compare.py --condition baseline
    sudo experiments/netem.sh loss 5
    python3 experiments/udp_tcp_compare.py --condition loss5
    sudo experiments/netem.sh clear

Record layout (64 bytes): !I seq | !d send_time (perf_counter) | 52 bytes padding.
TCP has no message boundaries, so the TCP receiver reassembles fixed 64-byte records.
"""
import argparse
import csv
import os
import socket
import statistics
import struct
import threading
import time

REC = struct.Struct("!Id")
SIZE = 64


def record(seq):
    return REC.pack(seq, time.perf_counter()).ljust(SIZE, b"x")


def run_udp(n, interval, port, settle):
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", port))
    rx.settimeout(settle)
    got = []

    def receiver():
        try:
            while True:
                data, _ = rx.recvfrom(2048)
                seq, t0 = REC.unpack(data[:REC.size])
                got.append((seq, (time.perf_counter() - t0) * 1000))
        except socket.timeout:
            pass

    th = threading.Thread(target=receiver)
    th.start()
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    start = time.perf_counter()
    for seq in range(n):
        tx.sendto(record(seq), ("127.0.0.1", port))
        time.sleep(interval)
    th.join()
    rx.close()
    tx.close()
    return got, time.perf_counter() - start


def run_tcp(n, interval, port, settle):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(1)
    got = []

    def receiver():
        conn, _ = srv.accept()
        conn.settimeout(settle)
        buf = b""
        try:
            while len(got) < n:
                data = conn.recv(4096)
                if not data:
                    break
                buf += data
                while len(buf) >= SIZE:                  # framing: fixed-size records
                    rec, buf = buf[:SIZE], buf[SIZE:]
                    seq, t0 = REC.unpack(rec[:REC.size])
                    got.append((seq, (time.perf_counter() - t0) * 1000))
        except socket.timeout:
            pass
        conn.close()

    th = threading.Thread(target=receiver)
    th.start()
    tx = socket.create_connection(("127.0.0.1", port))
    tx.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    start = time.perf_counter()
    for seq in range(n):
        tx.sendall(record(seq))
        time.sleep(interval)
    th.join()
    tx.close()
    srv.close()
    return got, time.perf_counter() - start


def summarise(proto, condition, n, got, elapsed):
    seqs = [s for s, _ in got]
    lat = [l for _, l in got]
    highest, ooo = -1, 0
    for s in seqs:
        if s < highest:
            ooo += 1
        highest = max(highest, s)
    uniq = len(set(seqs))
    row = {
        "condition": condition, "protocol": proto, "sent": n, "received_unique": uniq,
        "delivery_pct": round(100 * uniq / n, 1), "duplicates": len(seqs) - uniq, "out_of_order": ooo,
        "lat_mean_ms": round(statistics.mean(lat), 3) if lat else "",
        "lat_p95_ms": round(sorted(lat)[int(0.95 * (len(lat) - 1))], 3) if lat else "",
        "lat_max_ms": round(max(lat), 3) if lat else "",
        "missing_seqs": " ".join(str(i) for i in range(n) if i not in set(seqs))[:200],
        "run_seconds": round(elapsed, 2),
    }
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--interval", type=float, default=0.01, help="seconds between sends")
    ap.add_argument("--condition", required=True, help="label, e.g. baseline, loss5, delay100")
    ap.add_argument("--csv", default="results/compare.csv")
    ap.add_argument("--port", type=int, default=6000, help="used for both UDP and TCP (different protocol namespaces)")
    ap.add_argument("--udp-settle", type=float, default=2.0, help="idle seconds before UDP receiver gives up")
    ap.add_argument("--tcp-settle", type=float, default=15.0, help="idle seconds before TCP receiver gives up")
    a = ap.parse_args()

    rows = []
    for proto, fn, settle in (("UDP", run_udp, a.udp_settle), ("TCP", run_tcp, a.tcp_settle)):
        got, elapsed = fn(a.n, a.interval, a.port, settle)
        rows.append(summarise(proto, a.condition, a.n, got, elapsed))
        time.sleep(0.3)

    os.makedirs(os.path.dirname(os.path.abspath(a.csv)), exist_ok=True)
    new = not os.path.exists(a.csv)
    with open(a.csv, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        if new:
            w.writeheader()
        w.writerows(rows)

    print(f"{'proto':<5} {'cond':<10} {'sent':>4} {'recv':>5} {'deliv%':>7} {'dup':>4} {'ooo':>4} "
          f"{'mean ms':>8} {'p95 ms':>8} {'max ms':>8}")
    for r in rows:
        print(f"{r['protocol']:<5} {r['condition']:<10} {r['sent']:>4} {r['received_unique']:>5} {r['delivery_pct']:>7} "
              f"{r['duplicates']:>4} {r['out_of_order']:>4} {r['lat_mean_ms']:>8} {r['lat_p95_ms']:>8} {r['lat_max_ms']:>8}")
    print(f"appended to {a.csv}")


if __name__ == "__main__":
    main()
