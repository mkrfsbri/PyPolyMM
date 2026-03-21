FROM python:3.11-slim

# Non-root user for security
RUN groupadd -r botuser && useradd -r -g botuser botuser

WORKDIR /app

# Install system deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source
COPY bot/ ./bot/
COPY config.toml .
COPY dashboard/ ./dashboard/

# Ensure logs dir exists and is writable
RUN mkdir -p logs && chown botuser:botuser logs

USER botuser

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/api/metrics')" || exit 1

EXPOSE 8080

CMD ["python", "-m", "bot.main"]
