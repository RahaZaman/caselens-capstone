# Build context is the repo root (see docker-compose.yml) so fixtures/ can be copied in.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY api/requirements.txt api/requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

COPY api/pyproject.toml ./
COPY api/app ./app
COPY api/evals ./evals
COPY api/tests ./tests
COPY fixtures ./fixtures
# the ticket-sink app is copied only so the api test-suite can exercise it in-process
COPY ticket_sink/app.py ./ticket_sink/app.py

RUN useradd --create-home --uid 10001 caselens \
    && mkdir -p /data /app/artifacts \
    && chown -R caselens:caselens /data /app/artifacts
USER caselens

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
