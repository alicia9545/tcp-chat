"""WebSocket-to-TCP bridge for the multi-user TCP chat server.

Serves web/index.html over HTTP and bridges each browser WebSocket (/ws)
to a dedicated raw TCP socket connection on chat/server.py using NDJSON framing.
"""
import asyncio
import json
import os
from pathlib import Path
from aiohttp import web, WSMsgType

from chat.protocol import FrameDecoder, FrameTooLong

TCP_HOST = os.getenv("CHAT_TCP_HOST", "127.0.0.1")
TCP_PORT = int(os.getenv("CHAT_TCP_PORT", "5555"))
WEB_HOST = os.getenv("WEB_HOST", "0.0.0.0")
# Railway sets PORT, fallback to WEB_PORT or 8080
WEB_PORT = int(os.getenv("PORT", os.getenv("WEB_PORT", "8080")))

BASE_DIR = Path(__file__).resolve().parent
INDEX_HTML = BASE_DIR / "web" / "index.html"


async def index_handler(request):
    if not INDEX_HTML.exists():
        return web.Response(text="web/index.html not found", status=404)
    return web.FileResponse(INDEX_HTML)


async def health_handler(request):
    """Health check endpoint for Railway."""
    return web.json_response({"status": "ok", "service": "tcp-chat-web-bridge"})


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)

    try:
        reader, writer = await asyncio.open_connection(TCP_HOST, TCP_PORT)
    except OSError as exc:
        await ws.send_str(json.dumps({
            "type": "error",
            "message": f"Cannot reach TCP server at {TCP_HOST}:{TCP_PORT} ({exc})"
        }))
        await ws.close()
        return ws

    decoder = FrameDecoder()

    async def tcp_to_ws():
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                for line in decoder.feed(chunk):
                    await ws.send_str(line.decode("utf-8", errors="replace"))
        except FrameTooLong:
            await ws.send_str(json.dumps({"type": "error", "message": "Server frame too long"}))
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            if not ws.closed:
                await ws.close()

    async def ws_to_tcp():
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    # Strip stray newlines so NDJSON framing stays intact
                    payload = msg.data.replace("\r", "").replace("\n", "").encode("utf-8") + b"\n"
                    writer.write(payload)
                    await writer.drain()
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                    break
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
            pass

    t1 = asyncio.create_task(tcp_to_ws())
    t2 = asyncio.create_task(ws_to_tcp())
    done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()

    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass

    return ws


def create_app():
    app = web.Application()
    app.router.add_get("/", index_handler)
    app.router.add_get("/health", health_handler)
    app.router.add_get("/ws", ws_handler)
    return app


if __name__ == "__main__":
    print(f"Web UI running at http://127.0.0.1:{WEB_PORT}  ->  TCP server {TCP_HOST}:{TCP_PORT}")
    web.run_app(create_app(), host=WEB_HOST, port=WEB_PORT)