#!/usr/bin/env bash
# Runs phase 3 and phase 4 unattended. Asks for the sudo password ONCE at the start,
# keeps sudo alive while it waits for phase 2 to finish, then runs everything.
#   bash run-all.sh [path-to-phase2-log]
D="$(cd "$(dirname "$0")" && pwd)"
LOG="${1:-}"
echo ">>> Enter your password ONE time. Everything after this runs on its own."
sudo -v || exit 1
( while true; do sudo -n -v 2>/dev/null; sleep 50; done ) & KA=$!
trap 'kill $KA 2>/dev/null' EXIT

while pgrep -f '^bash .*phase2-system\.sh$' >/dev/null; do
  echo "$(date +%H:%M) waiting for phase 2 (updates) to finish..."; sleep 30
done
if [ -n "$LOG" ] && ! grep -q PHASE2_DONE "$LOG"; then
  echo "!! Phase 2 did not finish cleanly, stopping here so nothing breaks. Check $LOG"; exit 1
fi

echo; echo "################ PHASE 3: macOS look ################"
bash "$D/phase3-macos.sh"
echo; echo "################ PHASE 4: extras ################"
bash "$D/phase4-extras.sh"
echo; echo "ALL_DONE. Log out and back in to see the new look."
