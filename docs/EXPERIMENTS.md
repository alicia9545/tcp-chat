# TCP Investigations and TCP-vs-UDP Comparison

Run disruptive experiments (netem) **only on a machine you own**, always `netem.sh clear` afterwards, and
use throw-away usernames/messages: captures must not contain real credentials or private chat content.
All experiments below use **plain TCP** so Wireshark can show payloads; TLS hides them (that is the point of TLS).
Capture on `lo` when everything runs on one machine; capture on the real interface for two machines.
(`tcpdump -i lo -w captures/expN.pcap 'tcp port 5555'` works if you prefer the command line.)

Setup for every experiment: `python3 -m chat.server` in one terminal; start the capture *before* the action.

## Experiment 1 – Connection establishment
1. Capture, display filter `tcp.port == 5555`.
2. `python3 -m chat.client 127.0.0.1 5555 alice`, send one message, `/quit`.
3. In Wireshark identify the **SYN → SYN-ACK → ACK**. Record in your report: client IP + ephemeral port, server IP + port 5555,
   the client's and server's initial sequence numbers, the acknowledgment numbers (ISN + 1), and the options (MSS, window scale, SACK).
   Turn off *Edit → Preferences → Protocols → TCP → Relative sequence numbers* once to show raw values.
4. Save `captures/exp1_handshake.pcapng`; screenshot with the three packets annotated.
5. Cross-check with the server log line `connect <ip>:<port>`.

## Experiment 2 – Packet loss and retransmission
```bash
sudo experiments/netem.sh loss 10
python3 -m chat.server &                       # then two clients, or:
python3 experiments/rtt_throughput.py --port 5555 --condition loss10 --rtt-count 100 --bulk-count 300
sudo experiments/netem.sh clear
```
Filter: `tcp.analysis.retransmission || tcp.analysis.fast_retransmission || tcp.analysis.duplicate_ack`.
Explain: which segment was lost, how long until it was resent (RTO vs. fast retransmit after 3 duplicate ACKs),
what the application saw (a latency spike, but all frames arrived complete and in order). Save `captures/exp2_loss.pcapng`.

## Experiment 3 – Connection termination
Capture three runs (separate files or clearly separated by timestamps) and compare:
```bash
python3 experiments/disconnect_demo.py --mode normal   # leave frame + close()                 -> FIN/ACK in both directions
python3 experiments/disconnect_demo.py --mode abort    # SO_LINGER(1,0)+close()                -> RST
python3 experiments/disconnect_demo.py --mode hold     # then Ctrl+C / kill -9: kernel closes  -> normally FIN
```
Filter: `tcp.flags.fin == 1 || tcp.flags.reset == 1`. For each run, quote the server log line
(`client sent leave` / `peer closed (FIN, orderly)` / `connection reset by peer (RST)`) and explain server-side
cleanup (`_remove`: registry entry deleted, socket closed, `left` broadcast once). Also try `ss -tan | grep 5555`
right after the close to observe `TIME_WAIT` on the side that closed first. Save `captures/exp3_termination.pcapng`.

## Experiment 4 – Flow control and performance
Latency / throughput under two conditions:
```bash
python3 experiments/rtt_throughput.py --port 5555 --condition baseline
sudo experiments/netem.sh delay 100
python3 experiments/rtt_throughput.py --port 5555 --condition delay100
sudo experiments/netem.sh clear
```
Results are appended to `results/rtt_throughput.csv` (RTT mean/median/p95/max, msgs/s, kB/s). Expected shape: RTT grows by about
the added delay; sequential RTT is unchanged by bandwidth but *pipelined* throughput depends on the window and RTT (window / RTT).
Receive-window observation:
```bash
python3 experiments/slow_reader.py --port 5555
```
In Wireshark filter on the slow client's port and look at `tcp.window_size_value` shrinking to 0 (`tcp.analysis.zero_window`),
window updates, and the server log line `slow consumer`. Statistics → TCP Stream Graphs → Window Scaling gives the plot.
Save `captures/exp4_flowcontrol.pcapng`.

## TCP vs UDP comparison (100 numbered messages each)
```bash
python3 experiments/udp_tcp_compare.py --condition baseline
sudo experiments/netem.sh loss 5  && python3 experiments/udp_tcp_compare.py --condition loss5
sudo experiments/netem.sh loss 10 && python3 experiments/udp_tcp_compare.py --condition loss10
sudo experiments/netem.sh clear
```
Each run appends a UDP row and a TCP row to `results/compare.csv` (sent, unique received, delivery %, duplicates,
out-of-order count, latency mean/p95/max, the missing sequence numbers). Repeat each condition 3-5 times and report the spread.
This is a *separate* UDP sender/receiver; the chat application itself stays TCP.

**What the results do and do not prove** (discuss in the report): they show that TCP hides random loss from the application at the
cost of latency spikes, while UDP exposes the loss. They do *not* prove UDP is "worse" (it is the right tool when stale data is
useless), do not generalise beyond loopback + netem random loss, a 100-message sample, and one pacing interval (10 ms), and they say nothing
about congestion behaviour on a real shared path. Reordering on loopback is rare, so a 0 out-of-order count does not prove UDP preserves order.
