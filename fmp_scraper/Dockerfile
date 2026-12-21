FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends chromium xvfb xauth python3 python3-selenium chromium-driver ca-certificates fonts-liberation python3-google-auth python3-requests python3-paho-mqtt && rm -rf /var/lib/apt/lists/*
COPY run.py probe.py calendar_sync.py monitoring.py panel.html icon.png /app/
RUN useradd -m scraper
CMD ["python3", "-u", "/app/run.py"]
