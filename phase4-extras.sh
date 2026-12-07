#!/usr/bin/env bash
# Phase 4: optional extras, done the safe way. Run AFTER phase3-macos.sh, as your normal user:
#   bash phase4-extras.sh
# - Switches a country apt mirror to archive.ubuntu.com (backed up), Flathub remote, GitHub CLI
# - WhiteSur Firefox theme (user-level, removable with tweaks.sh -f -r)
# - WhiteSur GDM login-screen theme (original is backed up by WhiteSur; undo with: sudo ./tweaks.sh -g -r)
set -u
SRC="$HOME/.cache/macos-theme-src/gtk"
ok()   { echo "  [OK] $*"; }
warn() { echo "  [!!] $*"; }

echo "== Faster apt mirror (country mirror -> archive.ubuntu.com, backup: /etc/apt/ubuntu.sources.bak) =="
S=/etc/apt/sources.list.d/ubuntu.sources
if [ -f "$S" ] && grep -Eq 'http://[a-z]{2}\.archive\.ubuntu\.com/ubuntu/' "$S"; then
  sudo cp -n "$S" /etc/apt/ubuntu.sources.bak
  if sudo sed -Ei 's#http://[a-z]{2}\.archive\.ubuntu\.com/ubuntu/#http://archive.ubuntu.com/ubuntu/#' "$S" && sudo apt update; then
    ok "apt now uses archive.ubuntu.com"
  else
    warn "mirror switch failed, restoring the original"; sudo cp /etc/apt/ubuntu.sources.bak "$S"; sudo apt update
  fi
else
  ok "already on the main mirror, nothing to change"
fi

echo "== Flathub =="
sudo flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo && ok "Flathub added" || warn "Flathub failed"

echo "== GitHub CLI =="
sudo apt install -y gh && ok "gh installed" || warn "gh install failed"

echo "== Firefox theme (WhiteSur) =="
if [ -d "$SRC" ]; then
  if pgrep -x firefox >/dev/null || pgrep -f 'snap/firefox' >/dev/null; then
    warn "Firefox is open, skipped. Close Firefox, then run: cd $SRC && ./tweaks.sh -f"
  else
    ( cd "$SRC" && ./tweaks.sh -f ) && ok "Firefox theme installed" || warn "Firefox theme failed"
  fi
else
  warn "WhiteSur source not found at $SRC, run phase3-macos.sh first"
fi

echo "== GDM login screen theme (WhiteSur) =="
if [ -d "$SRC" ]; then
  ( cd "$SRC" && sudo ./tweaks.sh -g ) && ok "GDM theme installed (undo: cd $SRC && sudo ./tweaks.sh -g -r)" || warn "GDM theme failed or not supported on this GNOME version; login screen unchanged"
fi

echo "PHASE4_DONE"
