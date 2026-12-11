#!/bin/sh
# Container entrypoint for Cloud Run (api and ticket-sink images).
#
# With REPLICA_BASE set (Cloud Run):
#   1. restore every database in /etc/litestream.yml from Cloud Storage if a replica exists
#      (first boot: nothing to restore, the app creates fresh databases)
#   2. run the app under `litestream replicate -exec`, which streams WAL changes to Cloud
#      Storage every second and, on SIGTERM from Cloud Run, stops the app and flushes.
# Without REPLICA_BASE (local `docker run`): just run the app.
set -eu
mkdir -p "${DATA_DIR:-/data}"

if [ -z "${REPLICA_BASE:-}" ]; then
  echo '{"severity":"WARNING","message":"REPLICA_BASE not set: state is NOT durable (local run only)"}'
  exec sh -c "$APP_CMD"
fi

for db in $(grep -E '^\s*- path:' /etc/litestream.yml | sed -E 's/.*path:\s*//'); do
  db=$(eval echo "$db")
  echo "{\"severity\":\"INFO\",\"message\":\"litestream restore $db (if replica exists)\"}"
  litestream restore -config /etc/litestream.yml -if-db-not-exists -if-replica-exists "$db"
done

exec litestream replicate -config /etc/litestream.yml -exec "$APP_CMD"
