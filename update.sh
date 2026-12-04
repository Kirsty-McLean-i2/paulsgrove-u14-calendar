#!/bin/bash
# Refresh the fixtures calendar and push it to GitHub.
# Run by the LaunchAgent com.kirsty.paulsgrove-calendar (see README).
set -uo pipefail

REPO="$HOME/paulsgrove-u14-calendar"
LOG="$HOME/Library/Logs/paulsgrove-calendar.log"
export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"; }
run() { "$@" >> "$LOG" 2>&1; }

log "=== update started"
cd "$REPO" || { log "ERROR: cannot cd to $REPO"; exit 1; }

run git pull --rebase -q || { log "ERROR: git pull failed"; exit 1; }
run .venv/bin/python feed.py || log "WARNING: feed.py exited with an error (calendar left as it was)"

run git add docs fixtures.json state.json
if git diff --cached --quiet; then
  log "No changes to commit"
else
  run git commit -q -m "Update fixtures calendar" || { log "ERROR: git commit failed"; exit 1; }
  if run git push -q; then
    log "Pushed updated calendar"
  else
    log "ERROR: git push failed"; exit 1
  fi
fi
log "=== update finished"
