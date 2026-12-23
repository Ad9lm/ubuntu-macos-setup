#!/bin/bash
# Faster, snappier desktop without a password. Safe to run again; undo with --undo.
#   - Power mode Performance (the CPU reaches full speed sooner; fans may spin up more)
#   - GNOME animations 20% shorter (Just Perfection "Fast"), still smooth
#   - The file indexer skips developer folders (node_modules, .git, build output, caches),
#     which hold many files nobody searches for and keep the disk and CPU busy
#   - The animated dock updates at the screen's refresh rate (extensions/dash2dock-fix.py)
# Log out and back in for the dock change.
D="$(cd "$(dirname "$0")" && pwd)"
JP="$HOME/.local/share/gnome-shell/extensions/just-perfection-desktop@just-perfection/schemas"
DEV_DIRS="node_modules .git __pycache__ .venv venv .tox build dist target .cache .gradle .next .nuxt"
T=org.freedesktop.Tracker3.Miner.Files

if [ "$1" = "--undo" ]; then
  powerprofilesctl set balanced 2>/dev/null && echo "Power mode: Balanced"
  [ -d "$JP" ] && gsettings --schemadir "$JP" set org.gnome.shell.extensions.just-perfection animation 1 && echo "Animations: default speed"
  gsettings reset $T ignored-directories && echo "Indexer: default folders"
  exit 0
fi

if powerprofilesctl list 2>/dev/null | grep -q performance; then
  powerprofilesctl set performance && echo "Power mode: Performance"
fi

if [ -d "$JP" ]; then
  gsettings --schemadir "$JP" set org.gnome.shell.extensions.just-perfection animation 5 && echo "Animations: 20% shorter"
fi

cur=$(gsettings get $T ignored-directories)
new=$(python3 - "$cur" $DEV_DIRS <<'EOF'
import ast, sys
cur = ast.literal_eval(sys.argv[1].replace("@as ", ""))
for d in sys.argv[2:]:
    if d not in cur:
        cur.append(d)
print(str(cur))
EOF
)
gsettings set $T ignored-directories "$new" && echo "Indexer skips: $DEV_DIRS"

[ -f "$D/extensions/dash2dock-fix.py" ] && python3 "$D/extensions/dash2dock-fix.py" | sed 's/^/  dock: /'
echo "Done. Log out and back in for the smoother dock."
