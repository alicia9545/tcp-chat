# Assignment → Evidence Map

You must be able to explain and defend every line (the assignment says a live change, a capture walk-through or a framing demo may be requested).
Use this file as your to-do list. ✅ = already in the repo, 🔲 = you must produce it.

## Required submission (Section 7)
| # | Item | Status | Where / how |
|---|---|---|---|
| 1 | Source in Git + README with setup/run | ✅ code, 🔲 push | `git init && git add . && git commit` → push; README is written. Check `git status` shows no `.pem`/`.env`/keys |
| 2 | Technical report | 🔲 | Structure below; write it in your own words |
| 3 | Application + cloud architecture diagrams | ✅ draft | `docs/ARCHITECTURE.md` (Mermaid) → export PNG, label with real IP/ports |
| 4 | Screenshots/recording: two concurrent users on the **deployed** system | 🔲 | `docs/DEPLOYMENT.md` §5 → `screenshots/` |
| 5 | Live demo: connect, message, disconnect, reconnect | 🔲 practise | two clients + `kill`/`Ctrl+C` one and rejoin |
| 6 | `.pcap/.pcapng` + annotated screenshots for the 4 investigations | 🔲 | `docs/EXPERIMENTS.md` → `captures/` |
| 7 | TCP/UDP comparison table: raw results, conditions, commands | 🔲 | `experiments/udp_tcp_compare.py` → `results/compare.csv` |
| 8 | Test log: simultaneous users, reconnects, malformed input, split/combined, cloud access | ✅ tests, 🔲 log | `python3 -m unittest discover -s tests -v 2>&1 \| tee results/test_log.txt`, plus a manual row for cloud access |

## Section 3 requirement → implementation
| Requirement | Where |
|---|---|
| Multiple concurrent clients | `server.py` thread per connection; `test_three_clients_group_chat` |
| TCP client | `client.py` |
| Username identification | `protocol.validate_username`, `_join` |
| Real-time messaging, ≥ 2 users | `_broadcast`; tests |
| Group chat **and** 1-to-1 | `msg`, `dm` |
| Connect / disconnect / unexpected termination | `_handle`, `_remove`; `test_graceful_leave…`, `test_abrupt_disconnect_rst…` |
| Documented message format | `docs/PROTOCOL.md` |
| Explicit framing; split & combined reads demonstrated | `FrameDecoder`; `test_framing.py`, `test_combined_frames_over_socket`, `test_split_frame_over_socket`, `test_multibyte_char_split_over_socket` |
| Validate input, survive malformed input, server logs | `parse_line`, `validate_*`, `test_malformed_input_does_not_crash_server`, `logs/server.log` |
| ≥ 3 simultaneous clients incl. join/reconnect | `test_reconnect_while_others_stay_connected` (+ do it by hand on the deployed server) |
| Environment variables / no secrets | `Config.from_env`, `.env.example`, `.gitignore` |

## Suggested report structure (Section 8)
Title page · Introduction and Objectives · System Requirements · System Architecture · Implementation and Message Protocol ·
TCP versus UDP Analysis · Testing and Results · Cloud Deployment · Challenges and Limitations · Conclusion · References · Appendix.
Include subsections for Experiments 1-4, the TCP/UDP measurements, cloud security/cost, and limitations.

## The seven questions (+ three extras) – pointers, not answers
1. *Why TCP for chat?* Think: lost/reordered messages would corrupt a conversation; what does the app need that TCP already gives?
2. *TCP guarantees?* Reliable, ordered, error-checked byte stream; flow and congestion control; connection state. Show evidence: Exp 2 capture.
3. *TCP vs UDP?* Use your comparison table (`results/compare.csv`) as the example, not a generic table.
4. *What could use UDP?* Presence updates, typing indicators (assignment §6 allows these as optional features). Why is loss acceptable there?
5. *UDP loss / reordering?* Your UDP receiver's missing-sequence list under `loss5`/`loss10`; nobody retransmits.
6. *Sockets and ports?* The 4-tuple; `bind/listen/accept` in `ChatServer.bind`/`serve_forever`; Exp 1 capture shows ports; why many clients can share server port 5555.
7. *Client disconnects?* FIN vs RST (Exp 3), `recv()` returning `b""` vs `ConnectionResetError`, `_remove`, `left` broadcast once.
8. *Why application-level framing?* `recv(n)` returns *some* bytes, not a message; show the split/combined tests and the UTF-8 split case.
9. *What can TCP not guarantee after a connection failure?* Whether the peer *application* processed the last bytes you sent; data in kernel buffers/in flight is lost; no automatic reconnect or resume; half-open connections are only noticed on the next send or via timeouts (`CHAT_IDLE_TIMEOUT`).
10. *How do your captures support your conclusions?* For each claim, cite a packet number/screenshot.

## Honest limitations to state (these are true of this implementation)
* Thread-per-connection: fine for tens/hundreds of clients, not thousands (`asyncio`/`selectors` would scale further).
* No authentication or persistence; usernames are claimed, not proven; no rate limiting (only per-connection strike count and frame size cap).
* No end-to-end encryption; TLS (if enabled) protects the client↔server hop only; self-signed certificate needs out-of-band distribution.
* Idle detection is timeout-based (no heartbeat unless the client sends `ping`).
* Experiments run on loopback with `netem`, which models random loss only.
