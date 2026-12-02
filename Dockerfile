FROM python:3.11-slim

# Create non-root user
RUN useradd --system --uid 10001 --no-create-home chat

WORKDIR /app

# Copy application files
COPY chat/ chat/
COPY web/ web/
COPY web_bridge.py .
COPY requirements.txt .
COPY start.sh .

# Install dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Create logs directory and set permissions
RUN mkdir -p /app/logs && \
    chmod +x start.sh && \
    chown -R chat:chat /app

# Switch to non-root user
USER chat

# Environment variables
ENV PYTHONUNBUFFERED=1 \
    CHAT_HOST=0.0.0.0 \
    CHAT_PORT=5555 \
    WEB_HOST=0.0.0.0 \
    WEB_PORT=8080 \
    CHAT_LOG_FILE=/app/logs/server.log

# Expose web port (Railway will route to this)
EXPOSE 8080

# Start script that runs both TCP server and web bridge
CMD ["sh", "start.sh"]
