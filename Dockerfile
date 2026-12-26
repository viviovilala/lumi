# Hau AI Video Studio — production image
# Pinned to a specific Python minor for reproducibility. FFmpeg, eSpeak NG and
# DejaVu fonts are installed from Debian bookworm; libx264 in Debian FFmpeg is a
# GPL component, so redistributing this image carries GPL obligations for FFmpeg.
FROM python:3.12.10-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    STUDIO_DATA=/data

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ffmpeg \
      espeak-ng \
      fonts-dejavu-core \
      ca-certificates \
      tini \
      sqlite3 \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd -g 10001 studio \
 && useradd -m -u 10001 -g studio studio \
 && mkdir -p /data /app \
 && chown studio:studio /data

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY studio ./studio
COPY automation ./automation

USER studio
EXPOSE 8000

# tini reaps zombies and forwards signals so SIGTERM stops the worker cleanly.
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["uvicorn", "studio.api:app", "--host", "0.0.0.0", "--port", "8000"]
