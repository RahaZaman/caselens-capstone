# CaseLens on Google Cloud Run — single service: FastAPI API + agent worker + outbox + the
# built React UI. Build context = repo root:
#   gcloud builds submit --config deploy/cloudrun/cloudbuild.yaml
#
# Persistence (Cloud Run's filesystem is in-memory and lost on every instance replacement):
#   - /data/cases.db and /data/checkpoints.db (LangGraph SqliteSaver) are restored from and
#     continuously replicated to Cloud Storage by Litestream (deploy/cloudrun/litestream.yml).
#   - uploaded originals are written to a Cloud Storage FUSE volume (ORIGINALS_PATH).

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM litestream/litestream:0.5.20 AS litestream

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DATA_DIR=/data STATIC_DIR=/app/static LOG_FORMAT=json COOKIE_SECURE=true
WORKDIR /app
COPY --from=litestream /usr/local/bin/litestream /usr/local/bin/litestream
COPY api/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY api/app ./app
COPY fixtures/reference ./fixtures/reference
COPY --from=web /web/dist ./static
COPY deploy/cloudrun/litestream.yml /etc/litestream.yml
COPY deploy/cloudrun/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && useradd --create-home --uid 10001 caselens \
    && mkdir -p /data && chown -R caselens:caselens /data
USER caselens
ENV APP_CMD="uvicorn app.main:app --host 0.0.0.0 --port 8080 --proxy-headers --forwarded-allow-ips=*"
EXPOSE 8080
ENTRYPOINT ["/entrypoint.sh"]
