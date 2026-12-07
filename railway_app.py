#!/usr/bin/env python3
"""
Single-file Railway deployment - runs web bridge only.
TCP server runs in a background thread in the same process.
"""
import asyncio
import json
import logging
import os
import sys
import threading
from pathlib import Path

from aiohttp import web, WSMsgType

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(name)s] %(levelname)s: %(message)s',
    stream=sys.stdout
)
log = logging.getLogger('railway_app')

# Configuration
TCP_HOST = "127.0.0.1"
TCP_PORT = 5555
WEB_HOST = "0.0.0.0"
WEB_PORT = int(os.getenv("PORT", "8080"))

BASE_DIR = Path(__file__).resolve().parent
INDEX_HTML = BASE_DIR / "web" / "index.html"


def start_tcp_server_thread():
    """Start the TCP chat server in a background thread."""
    def run_server():
        log.info("Starting TCP chat server on %s:%d", TCP_HOST, TCP_PORT)
        
        # Create new event loop for this thread
        import asyncio
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        from chat.server import ChatServer, Config, setup_logging
        
        cfg = Config(
            host=TCP_HOST,
            port=TCP_PORT,
            max_clients=50,
            log_level="INFO",
            log_file="",  # No file logging
        )
        setup_logging(cfg, console=False)  # Already have logging configured
        
        server = ChatServer(cfg)
        server.bind()
        log.info("TCP server listening on %s:%d", TCP_HOST, server.port)
        
        try:
            server.serve_forever()
        except Exception as e:
            log.error("TCP server error: %s", e)
            raise
    
    thread = threading.Thread(target=run_server, daemon=True, name="TCPServer")
    thread.start()
    log.info("TCP server thread started")
    return thread


# Web Bridge Routes
async def health_handler(request):
    """Health check endpoint for Railway."""
    return web.json_response({
        "status": "ok",
        "service": "tcp-chat",
        "tcp_server": f"{TCP_HOST}:{TCP_PORT}",
        "web_port": WEB_PORT
    })


async def index_handler(request):
    """Serve the HTML chat interface."""
    if not INDEX_HTML.exists():
        log.error("web/index.html not found at %s", INDEX_HTML)
        return web.Response(text="web/index.html not found", status=404)
    return web.FileResponse(INDEX_HTML)


async def ws_handler(request):
    """WebSocket to TCP bridge."""
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    
    log.info("WebSocket client connected from %s", request.remote)
    
    # Import protocol here to avoid early import issues
    from chat.protocol import FrameDecoder, FrameTooLong
    
    try:
        reader, writer = await asyncio.open_connection(TCP_HOST, TCP_PORT)
        log.info("Connected to TCP server at %s:%d", TCP_HOST, TCP_PORT)
    except OSError as exc:
        error_msg = f"Cannot reach TCP server at {TCP_HOST}:{TCP_PORT} ({exc})"
        log.error(error_msg)
        await ws.send_str(json.dumps({"type": "error", "message": error_msg}))
        await ws.close()
        return ws
    
    decoder = FrameDecoder()
    
    async def tcp_to_ws():
        """Forward messages from TCP server to WebSocket."""
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    log.info("TCP connection closed")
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
        """Forward messages from WebSocket to TCP server."""
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    # Strip newlines to maintain NDJSON framing
                    payload = msg.data.replace("\r", "").replace("\n", "").encode("utf-8") + b"\n"
                    writer.write(payload)
                    await writer.drain()
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.ERROR):
                    break
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
            pass
    
    # Run both tasks concurrently
    t1 = asyncio.create_task(tcp_to_ws())
    t2 = asyncio.create_task(ws_to_tcp())
    done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
    
    # Cancel remaining tasks
    for task in pending:
        task.cancel()
    
    # Close TCP connection
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    
    log.info("WebSocket client disconnected")
    return ws


def create_app():
    """Create the aiohttp web application."""
    app = web.Application()
    app.router.add_get("/", index_handler)
    app.router.add_get("/health", health_handler)
    app.router.add_get("/ws", ws_handler)
    return app


if __name__ == "__main__":
    log.info("=" * 70)
    log.info("TCP Chat - Railway Deployment")
    log.info("=" * 70)
    log.info("Python: %s", sys.version)
    log.info("Web Host: %s", WEB_HOST)
    log.info("Web Port: %d", WEB_PORT)
    log.info("TCP Server: %s:%d (internal)", TCP_HOST, TCP_PORT)
    log.info("=" * 70)
    
    # Start TCP server in background thread
    tcp_thread = start_tcp_server_thread()
    
    # Give TCP server a moment to start
    import time
    time.sleep(1)
    
    # Start web server (blocks here)
    log.info("Starting web server on %s:%d", WEB_HOST, WEB_PORT)
    web.run_app(
        create_app(),
        host=WEB_HOST,
        port=WEB_PORT,
        print=lambda x: log.info(x)
    )
