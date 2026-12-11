#!/bin/sh
# Start the logbook on port 8473, reachable from the LAN (HOST=127.0.0.1 ./run.sh for this machine only)
cd "$(dirname "$0")"
exec .venv/bin/uvicorn app.main:app --host "${HOST:-0.0.0.0}" --port "${PORT:-8473}"
