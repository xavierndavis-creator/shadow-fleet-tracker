#!/usr/bin/env bash
# Runs the listener continuously on the cloud machine and publishes what it hears.
# Each pass listens for LISTEN_SECONDS (default 3 hours), then commits the
# positions and pushes them to GitHub, which rebuilds the site. The working state
# in .state/ stays on this machine's disk between passes.
set -u
cd "$(dirname "$0")/.."
export LISTEN_SECONDS="${LISTEN_SECONDS:-10800}"
while true; do
  # Pick up code and watchlist changes made on GitHub (a clean tree, so this is safe).
  git pull --rebase -q origin main || echo "pull failed; listening with the current code"
  .venv/bin/python scripts/listen.py || { echo "listener exited with an error; retrying in 60 s"; sleep 60; }
  git add data/positions.json data/encounters.json
  if ! git diff --cached --quiet; then
    git commit -q -m "Update vessel positions"
    for attempt in 1 2 3; do
      git pull --rebase -q origin main && git push -q origin main && break
      sleep $((attempt * 20))
    done
  fi
done
