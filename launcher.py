#!/usr/bin/env python3
"""Launch both TCP server and web bridge in the same process."""
import asyncio
import logging
import multiprocessing
import os
import sys
import time

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
log = logging.getLogger(__name__)


def run_tcp_server():
    """Run the TCP chat server in a subprocess."""
    log.info("=" * 60)
    log.info("Starting TCP Chat Server")
    log.info("CHAT_HOST=%s", os.getenv("CHAT_HOST", "0.0.0.0"))
    log.info("CHAT_PORT=%s", os.getenv("CHAT_PORT", "5555"))
    log.info("=" * 60)
    
    # Import and run server
    from chat.server import main as server_main
    try:
        server_main()
    except Exception as e:
        log.error("TCP server crashed: %s", e)
        raise


def run_web_bridge():
    """Run the aiohttp web bridge."""
    # Give TCP server time to start
    time.sleep(2)
    
    port = int(os.getenv("PORT", os.getenv("WEB_PORT", "8080")))
    log.info("=" * 60)
    log.info("Starting Web Bridge")
    log.info("WEB_HOST=%s", os.getenv("WEB_HOST", "0.0.0.0"))
    log.info("WEB_PORT=%s", port)
    log.info("TCP_HOST=%s", os.getenv("CHAT_TCP_HOST", "127.0.0.1"))
    log.info("TCP_PORT=%s", os.getenv("CHAT_TCP_PORT", "5555"))
    log.info("=" * 60)
    
    # Import and run web bridge
    from aiohttp import web
    from web_bridge import create_app
    
    try:
        web.run_app(
            create_app(),
            host=os.getenv("WEB_HOST", "0.0.0.0"),
            port=port,
            print=lambda x: log.info(x)  # Redirect aiohttp prints to logging
        )
    except Exception as e:
        log.error("Web bridge crashed: %s", e)
        raise


if __name__ == "__main__":
    log.info("=" * 60)
    log.info("TCP Chat Application Launcher")
    log.info("Python version: %s", sys.version)
    log.info("=" * 60)
    
    # Start TCP server in a separate process
    tcp_process = multiprocessing.Process(target=run_tcp_server, name="TCPServer")
    tcp_process.start()
    log.info("TCP server process started (PID: %d)", tcp_process.pid)
    
    # Run web bridge in main process (required for proper Railway health checks)
    try:
        run_web_bridge()
    except KeyboardInterrupt:
        log.info("Shutting down...")
    finally:
        if tcp_process.is_alive():
            log.info("Terminating TCP server...")
            tcp_process.terminate()
            tcp_process.join(timeout=5)
            if tcp_process.is_alive():
                log.warning("Force killing TCP server...")
                tcp_process.kill()
