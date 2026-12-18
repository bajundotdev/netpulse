# NetPulse in one container: the web client is built, then served by the backend.

FROM node:24-alpine AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
# ping for the Ping check type (unprivileged ICMP is allowed by Docker's default sysctl).
RUN apt-get update \
    && apt-get install -y --no-install-recommends iputils-ping \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=web /src/web/dist /app/web/dist
RUN useradd --system --uid 10001 netpulse \
    && mkdir -p /app/data && chown netpulse /app/data
USER netpulse
ENV NETPULSE_HOST=0.0.0.0 \
    NETPULSE_PORT=8770 \
    NETPULSE_DATA_DIR=/app/data \
    PYTHONUNBUFFERED=1
VOLUME /app/data
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"NETPULSE_PORT\"]}/api/health', timeout=4)"
CMD ["python", "-m", "app"]
