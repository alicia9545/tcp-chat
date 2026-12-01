FROM python:3.12-slim
RUN useradd --system --uid 10001 --no-create-home chat
WORKDIR /app
COPY chat/ chat/
RUN mkdir -p /app/logs && chown chat /app/logs
USER chat
ENV CHAT_HOST=0.0.0.0 CHAT_PORT=5555 CHAT_LOG_FILE=/app/logs/server.log PYTHONUNBUFFERED=1
EXPOSE 5555
CMD ["python", "-m", "chat.server"]
