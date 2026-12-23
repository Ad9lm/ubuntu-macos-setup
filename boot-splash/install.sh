#!/usr/bin/env bash
# Linux loading screen where "hello" writes itself (Plymouth). Asks for sudo.
#   bash boot-splash/install.sh [--personal FILE.json]   (uses the file's "greeting")
#   bash boot-splash/install.sh --undo                   (back to Ubuntu's own splash)
set -e
D="$(cd "$(dirname "$0")" && pwd)"
T=/usr/share/plymouth/themes/macos-hello
DEF=/usr/share/plymouth/themes/default.plymouth

if [ "$1" = "--undo" ]; then
  sudo update-alternatives --remove default.plymouth "$T/macos-hello.plymouth" 2>/dev/null || true
  sudo rm -rf "$T"
  sudo update-initramfs -u -k all
  echo "Ubuntu's own loading screen is back"
  exit 0
fi
PERSONAL=""
[ "$1" = "--personal" ] && PERSONAL="$2"

MODE=$(cat /sys/class/drm/card*-eDP-*/modes 2>/dev/null | head -1)
[ -n "$MODE" ] || MODE=1920x1080
OUT=$(mktemp -d)
python3 "$D/make-splash.py" "$OUT" "${MODE%x*}" "${MODE#*x}" $PERSONAL
sudo rm -rf "$T" && sudo mkdir -p "$T" && sudo cp "$OUT"/* "$T/"
rm -rf "$OUT"
sudo update-alternatives --install "$DEF" default.plymouth "$T/macos-hello.plymouth" 150
sudo update-alternatives --set default.plymouth "$T/macos-hello.plymouth"
sudo update-initramfs -u -k all
echo "Loading screen installed: hello writes itself at the next start. Undo: bash boot-splash/install.sh --undo"
