# Image render video Remotion (Linux, không bị giới hạn đường dẫn của Windows)
FROM node:22-bookworm-slim

# Thư viện hệ thống cần cho Chrome headless của Remotion
# https://www.remotion.dev/docs/docker
RUN apt-get update && apt-get install -y --no-install-recommends \
      libnss3 libdbus-1-3 libatk1.0-0 libgbm-dev libasound2 \
      libxrandr2 libxkbcommon-dev libxfixes3 libxcomposite1 \
      libxdamage1 libatk-bridge2.0-0 libpango-1.0-0 libcairo2 libcups2 \
      fonts-noto-core fonts-noto-color-emoji ca-certificates \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN chown node:node /app
USER node

# Cài dependency trước để tận dụng cache layer
COPY --chown=node:node package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

# Tải sẵn Chrome headless vào image (không tải lại mỗi lần render)
RUN npx remotion browser ensure

COPY --chown=node:node . .
RUN mkdir -p out

# Mặc định: `docker compose run --rm render <lệnh remotion>`
ENTRYPOINT ["npx", "remotion"]
CMD ["render", "SceneVideo", "out/scene-video.mp4"]
