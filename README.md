# Multi-User TCP Chat (Transport Layer Practical)

A group-chat + direct-message server and client built directly on TCP sockets, with
newline-delimited JSON framing, optional TLS, tests, TCP/UDP experiment tooling and
deployment files. Python 3.10+, standard library only.

## Quick start

```bash
# terminal 1 - server (plain TCP on 5555)
python3 -m chat.server

# terminals 2 and 3 - clients
python3 -m chat.client 127.0.0.1 5555 alice
python3 -m chat.client 127.0.0.1 5555 bob
```
Client commands: plain text = message to everyone, `/dm USER TEXT`, `/users`, `/quit`.

### Server settings (environment variables, see `.env.example`)
`CHAT_HOST` `CHAT_PORT` `CHAT_MAX_CLIENTS` `CHAT_JOIN_TIMEOUT` `CHAT_IDLE_TIMEOUT` `CHAT_LOG_LEVEL`
`CHAT_LOG_FILE` (default `logs/server.log`, always on) `CHAT_TLS_CERT` `CHAT_TLS_KEY`

### TLS (optional)
```bash
mkdir -p certs && openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
  -keyout certs/server.key -out certs/server.pem -subj "/CN=localhost" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"
CHAT_TLS_CERT=certs/server.pem CHAT_TLS_KEY=certs/server.key python3 -m chat.server
python3 -m chat.client localhost 5555 alice --tls --cafile certs/server.pem
```

## Tests
```bash
python3 -m unittest discover -s tests -v 2>&1 | tee results/test_log.txt
```
35 tests: framing (split / combined / multi-byte split / oversize), malformed input, 3 simultaneous
clients, DMs, reconnect while others stay connected, graceful vs. abrupt (RST) disconnect, server
full, join timeout, log contents, TLS.

## Layout
| Path | Purpose |
|---|---|
| `chat/protocol.py` | framing + validation (read this first) |
| `chat/server.py`, `chat/client.py` | server, client library + CLI |
| `tests/` | unit + integration tests |
| `experiments/` | netem helper, UDP-vs-TCP comparison, RTT/throughput, disconnect demo, slow reader |
| `deploy/` | Dockerfile, compose file, systemd unit |
| `docs/` | PROTOCOL, ARCHITECTURE (diagrams), EXPERIMENTS, DEPLOYMENT, REPORT_CHECKLIST |
| `captures/`, `screenshots/`, `results/` | **you fill these** (pcaps, annotated screenshots, CSVs, test log) |

## What is done vs. what you still have to produce
Done in this repo: application, protocol, tests, experiment tooling, deployment files, documentation.
**Not done (cannot be produced by code alone):** the Wireshark captures, annotated screenshots, measured
results, the actual cloud deployment + evidence, and your written report. `docs/REPORT_CHECKLIST.md`
maps every item in the assignment to the file or command that produces its evidence.
