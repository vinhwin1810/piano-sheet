#!/bin/sh
# Starts the website on this computer, and the worker that listens to new songs. The first time, it installs what is missing.
#   ./run.sh           both of them, Ctrl+C stops them
#   ./run.sh worker    only the worker, which is all this computer has to do when the website is online
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/uvicorn ]; then
  python3 -m venv .venv && .venv/bin/pip install -r requirements-worker.txt || exit 1
fi
[ "$1" = worker ] && exec .venv/bin/python -m app.worker
.venv/bin/python -m app.worker &
trap 'kill $! 2>/dev/null' EXIT
.venv/bin/python -m uvicorn app.server:app --port "${PORT:-5198}"
