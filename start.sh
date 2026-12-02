#!/bin/sh
set -e

echo "=== TCP Chat Application Starting ==="
echo "CHAT_HOST=${CHAT_HOST}"
echo "CHAT_PORT=${CHAT_PORT}"
echo "WEB_HOST=${WEB_HOST}"
echo "WEB_PORT=${WEB_PORT}"
echo "PORT=${PORT}"
echo "======================================="

# Use Railway's PORT if set, otherwise default to 8080
export WEB_PORT=${PORT:-8080}

echo "Starting TCP chat server on ${CHAT_HOST}:${CHAT_PORT}..."
python -m chat.server &
SERVER_PID=$!
echo "TCP server started with PID: $SERVER_PID"

# Give the TCP server a moment to start
sleep 2

echo "Starting web bridge on ${WEB_HOST}:${WEB_PORT}..."
python web_bridge.py &
BRIDGE_PID=$!
echo "Web bridge started with PID: $BRIDGE_PID"

echo "=== Both services running ==="
echo "Access the app at http://0.0.0.0:${WEB_PORT}"
echo "=============================="

# Wait for any process to exit
wait -n

# Exit with status of process that exited first
exit $?
