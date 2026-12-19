#!/usr/bin/env sh
# Start the desktop app. Sets up .venv on first run, and updates it when
# requirements-gui.txt changes.
#   scripts/gui.sh
# Point it at another server with: SIMFORGE_API=http://host:8000 scripts/gui.sh
set -eu
cd "$(dirname "$0")/.."
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up .venv (one time, about a minute)..."
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
fi
if [ ! -f .venv/.installed ] || [ requirements-gui.txt -nt .venv/.installed ]; then
  echo "Installing GUI packages..."
  .venv/bin/pip install -q -r requirements-gui.txt
  touch .venv/.installed
fi
exec .venv/bin/python -m gui "$@"
