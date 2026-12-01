# Message Protocol

Transport: TCP (optionally wrapped in TLS). Encoding: UTF-8. Framing: **one JSON object per line,
terminated by `\n`** (newline-delimited JSON). `json.dumps` escapes newlines inside strings, so a raw
`\n` byte is always a frame delimiter. Limits: frame ≤ 4096 bytes, chat text ≤ 1000 characters,
username `^[A-Za-z0-9_-]{1,20}$` (case-insensitively unique; `server`, `admin`, `system` reserved).

## Client → server
| type | fields | effect |
|---|---|---|
| `join` | `username` | register; must be the first valid message |
| `msg` | `text` | broadcast to everyone (sender gets an echo) |
| `dm` | `to`, `text` | private message to one user (sender gets an echo) |
| `users` | – | ask for the roster |
| `ping` | `ts` (optional) | liveness check |
| `leave` | – | orderly goodbye |

## Server → client
| type | fields |
|---|---|
| `welcome` | `username`, `users` |
| `joined` / `left` | `username` |
| `msg` | `from`, `text`, `ts` |
| `dm` | `from`, `to`, `text`, `ts` |
| `users` | `users` |
| `pong` | `ts` |
| `error` | `message` |

Example (what actually crosses the wire):
```
{"type":"join","username":"alice"}\n
{"type":"msg","text":"hello"}\n
{"type":"msg","from":"alice","text":"hello","ts":1764450000.123}\n
```

## Error handling
* Invalid JSON, non-object JSON, bad UTF-8, unknown type, bad field values → `error` frame, connection stays open;
  after 10 errors (`CHAT_MAX_STRIKES`) the server disconnects the client.
* A frame longer than 4096 bytes (with or without newline) → `error`, then the connection is closed.
* Anonymous connections are closed after `CHAT_JOIN_TIMEOUT` (30 s); joined clients after `CHAT_IDLE_TIMEOUT` (300 s) of silence.
* The server never trusts the sender name in a message: `from` is always taken from the connection.
