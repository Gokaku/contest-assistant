#!/bin/sh
# Start the add-on as an unprivileged user. /data (database, options) is handed to that user first.
# Falls back to the old behaviour if the user or su-exec are missing, so the add-on always starts.
set -e
if id app >/dev/null 2>&1 && command -v su-exec >/dev/null 2>&1; then
  # -h: a symlink in /data changes the link itself, never the file it points to
  chown -R -h app:app /data
  exec su-exec app:app python3 -u /app/main.py
fi
echo "Warning: running as root (su-exec or user 'app' missing)" >&2
exec python3 -u /app/main.py
