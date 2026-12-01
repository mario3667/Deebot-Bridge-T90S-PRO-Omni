FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# deebot-client von PyPI (feste Version). Gibt es für diese Python-Version kein
# fertiges Wheel, wird mit dem Rust-Compiler aus den signierten Debian-Paketen gebaut.
ARG DEEBOT_CLIENT_VERSION=18.8.0
RUN pip install --no-cache-dir "deebot-client==${DEEBOT_CLIENT_VERSION}" \
 || ( apt-get update \
      && apt-get install -y --no-install-recommends build-essential pkg-config rustc cargo \
      && pip install --no-cache-dir "deebot-client==${DEEBOT_CLIENT_VERSION}" \
      && apt-get purge -y build-essential pkg-config rustc cargo && apt-get autoremove -y \
      && rm -rf /var/lib/apt/lists/* /root/.cargo )

# login2-Fix aus DeebotUniverse/client.py PR #1920 (Commit gepinnt, Prüfsummen geprüft).
# Der Build bricht ab, wenn das Overlay nicht zur installierten Version passt.
COPY apply_login2.py /tmp/apply_login2.py
RUN python3 /tmp/apply_login2.py && rm /tmp/apply_login2.py

# zstd für neue Kartenformate (Python 3.14 hat es eingebaut, zstandard als Rückfall)
RUN python3 -c "from compression import zstd" 2>/dev/null || pip install --no-cache-dir "zstandard==0.25.0"

# Live-Video (WebRTC über AWS Kinesis). Schlägt die Installation fehl,
# läuft die Bridge ohne Live-Video weiter und meldet das im Log.
RUN pip install --no-cache-dir "aiortc==1.15.0" "websockets==15.0.1" "pillow==12.0.0" \
 || echo "WARNUNG: Live-Video-Pakete konnten nicht installiert werden"
COPY fetch_live_view.py /tmp/fetch_live_view.py
RUN python3 /tmp/fetch_live_view.py || echo "WARNUNG: Live-View-Modul konnte nicht geladen werden"

COPY bridge.py app_map.py /app/
WORKDIR /app
CMD ["python3", "-u", "/app/bridge.py"]
