# Architecture

## Application architecture
```mermaid
flowchart LR
  subgraph Clients
    A[Client alice<br/>ephemeral port e.g. 52430]
    B[Client bob<br/>ephemeral port e.g. 52432]
    C[Client carol<br/>ephemeral port e.g. 52446]
  end
  subgraph Server process - listening on TCP 5555
    L[accept loop<br/>listening socket :5555]
    subgraph per connection
      R1[reader thread<br/>recv → FrameDecoder → dispatch]
      W1[writer thread<br/>outbound queue → sendall]
    end
    REG[(user registry<br/>name → connection<br/>protected by lock)]
    LOG[(logs/server.log)]
  end
  A -- "TCP stream (NDJSON frames)" --> L
  B -- "TCP stream" --> L
  C -- "TCP stream" --> L
  L -- "new connected socket per client" --> R1
  R1 --> REG
  REG --> W1
  R1 --> LOG
```

## Cloud deployment architecture (AWS example)
```mermaid
flowchart LR
  U1[User 1 laptop<br/>chat client] -- "TCP 5555 (TLS)" --> IGW
  U2[User 2 laptop<br/>chat client] -- "TCP 5555 (TLS)" --> IGW
  ADM[Admin laptop] -- "SSH TCP 22<br/>only from my /32" --> IGW
  subgraph AWS Region
    IGW[Internet Gateway] --> SG
    subgraph VPC - public subnet
      SG{{Security group<br/>in: 5555 from 0.0.0.0/0<br/>in: 22 from admin IP/32<br/>out: all}}
      SG --> EC2[EC2 instance<br/>Ubuntu + Docker or systemd<br/>python -m chat.server<br/>listens 0.0.0.0:5555]
    end
  end
```
Export both diagrams as PNG/SVG (e.g. https://mermaid.live) and label them with your real IPs/ports for the submission.

## Concurrency model
* **Accept loop** – one thread blocks in `accept()`; each new TCP connection gets its own socket and a thread.
* **Reader thread (per client)** – `recv()` → `FrameDecoder` (bytes) → `parse_line` → dispatch.
* **Writer thread (per client)** – drains a bounded queue with `sendall()`. A client whose TCP window is closed
  blocks only its own writer; when its queue (256 frames) fills, the server drops it as a *slow consumer*.
* **Shared state** – `users` / `conns` guarded by one lock; frames are sent *outside* the lock.
* **Cleanup** – `_remove()` is idempotent, so `left` is announced exactly once however the connection ends
  (leave frame, FIN, RST, timeout, protocol abuse, slow consumer, shutdown).

## Where the transport-layer concepts appear in the code
| Concept | Code |
|---|---|
| Listening socket, port 5555, backlog | `ChatServer.bind()` (`bind`, `listen`) |
| Connection = 4-tuple (client IP, client port, server IP, server port) | `Conn.peer`, log line `connect 127.0.0.1:52430` |
| One accepted socket per client (same server port, different client ports) | `accept()` in `serve_forever` |
| Byte stream, no message boundaries → framing | `protocol.FrameDecoder` |
| Orderly close (FIN) vs reset (RST) | `recv()` returns `b""` vs `ConnectionResetError` in `_handle` |
| Flow control / receive window | bounded `outq`, `experiments/slow_reader.py` |
| Nagle's algorithm | `TCP_NODELAY` on both ends |
| TLS over TCP | `ssl.SSLContext` in `ChatServer.__init__`, `ChatClient.connect` |
