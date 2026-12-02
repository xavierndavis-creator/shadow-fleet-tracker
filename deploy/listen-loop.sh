#!/usr/bin/env bash
# Runs the listener continuously on the cloud machine and publishes what it hears.
# Each pass listens for LISTEN_SECONDS (default 3 hours), then commits the
# positions and pushes them to GitHub, which rebuilds the site. The working state
# in .state/ stays on this machine's disk between passes.
set -u
# The whole script sits inside { ... exit; } so bash reads all of it before running:
# the loop pulls updates to this very file, and bash would otherwise read the
# changed file mid-run.
{
cd "$(dirname "$0")/.."
export LISTEN_SECONDS="${LISTEN_SECONDS:-10800}"
FILES="data/positions.json data/encounters.json"

# Commit and push this machine's positions. If GitHub has a conflicting copy (for
# example from a manual run there), this machine's files win, because its working
# state in .state/ already holds everything it has heard; every other file is
# taken from GitHub as it is.
publish() {
  local tmp attempt
  tmp=$(mktemp -d)
  for attempt in 1 2 3; do
    git add $FILES
    git diff --cached --quiet && { rm -rf "$tmp"; return 0; }
    git commit -q -m "Update vessel positions"
    if git pull --rebase -q origin main && git push -q origin main; then rm -rf "$tmp"; return 0; fi
    git rebase --abort 2>/dev/null || true
    for f in $FILES; do cp "$f" "$tmp/"; done
    git fetch -q origin main && git reset -q --hard origin/main
    for f in $FILES; do cp "$tmp/$(basename "$f")" "$f"; done
    sleep $((attempt * 20))
  done
  rm -rf "$tmp"
  echo "publish failed after 3 attempts; will try again after the next pass"
}
while true; do
  # Pick up code and watchlist changes made on GitHub (a clean tree, so this is safe).
  git pull --rebase -q origin main || echo "pull failed; listening with the current code"
  .venv/bin/python scripts/listen.py || { echo "listener exited with an error; retrying in 60 s"; sleep 60; }
  publish
done
exit
}
