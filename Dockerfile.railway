FROM python:3.11-slim

WORKDIR /app

# Copy all application files
COPY chat/ chat/
COPY web/ web/
COPY requirements.txt .
COPY railway_app.py .

# Install dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Create logs directory
RUN mkdir -p /app/logs

# Environment variables
ENV PYTHONUNBUFFERED=1

# Expose the port Railway will assign
EXPOSE 8080

# Run the single-file app
CMD ["python", "railway_app.py"]
