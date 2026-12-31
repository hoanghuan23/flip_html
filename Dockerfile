FROM node:22-bookworm-slim AS node-runtime

FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUTF8=1 \
    CHROME_PATH=/usr/bin/chromium \
    PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium \
    HYPERFRAMES_BROWSER_PATH=/usr/bin/chromium \
    HYPERFRAMES_COMMAND="env CI=1 /opt/hyperframes/node_modules/.bin/hyperframes" \
    HYPERFRAMES_CACHE_DIR=/app/storage/tools/hyperframes-cache \
    HF_HOME=/app/storage/tools/hf-cache \
    VIDEO_STYLE_PACK_ROOT=/opt/flip-bundled \
    VIDEO_SOFTWARE_WEBGL=1 \
    VIDEO_STORAGE_DIR=/app/storage

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates chromium ffmpeg fonts-dejavu-core libsndfile1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --user-group app

COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
COPY --from=node-runtime /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY frontend/package.json frontend/package-lock.json ./frontend/
COPY skills/render-engine/motion-canvas/toolchain/package.json skills/render-engine/motion-canvas/toolchain/package-lock.json ./skills/render-engine/motion-canvas/toolchain/
RUN npm ci --prefix frontend \
    && npm ci --prefix skills/render-engine/motion-canvas/toolchain \
    && npm install --prefix /opt/hyperframes --no-audit --no-fund hyperframes@0.9.33 \
    && CI=1 /opt/hyperframes/node_modules/.bin/hyperframes --version \
    && npm cache clean --force

COPY *.py ./
COPY assets/music/ ./assets/music/
COPY backend/ ./backend/
COPY frontend/public/ ./frontend/public/
COPY frontend/scripts/ ./frontend/scripts/
COPY scripts/bake_basemap.mjs scripts/render_frames.mjs ./scripts/
COPY skills/styles/ ./skills/styles/
COPY skills/styles/ /opt/flip-bundled/styles/
COPY config/style_config.json /opt/flip-bundled/style_config.json
COPY skills/render-engine/ ./skills/render-engine/
COPY config/ ./config/

# The database records migration checksums. Use the same bytes on Windows and Linux builds.
RUN sed -i 's/\r$//' backend/migrations/video/*.sql \
    && mkdir -p storage skills/templates skills/render-engine/motion-canvas/toolchain/.work \
    && chown -R app:app storage config skills/styles skills/templates skills/render-engine/motion-canvas/toolchain/.work

USER app
EXPOSE 8001

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import json, urllib.request; response = urllib.request.urlopen('http://127.0.0.1:8001/api/health', timeout=3); raise SystemExit(not json.load(response)['ready'])"]

CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1"]
