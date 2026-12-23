#!/bin/bash
# macOS-style boot picker for GRUB: a dark graphical screen with two choices, Linux and Windows
# (the Windows on the disk with the EFI partition at /boot/efi), with disk icons like the Mac
# startup disk picker. The menu waits until you choose.
#   bash grub-theme/install.sh          install (asks for the sudo password)
#   bash grub-theme/install.sh --undo   back to the plain GRUB menu
#   bash grub-theme/install.sh --personal FILE.json
#        personal welcome screen (greeting, your name, a line under it, device name and your
#        photo as the avatar); see make-theme.py for the fields. Keep that file outside the repo.
set -e
D="$(cd "$(dirname "$0")" && pwd)"
THEME=/boot/grub/themes/macos-picker
F=/etc/default/grub

setkey() {  # setkey KEY VALUE: set or add KEY=VALUE in /etc/default/grub
  if grep -q "^$1=" "$F"; then sudo sed -i "s|^$1=.*|$1=$2|" "$F"
  else echo "$1=$2" | sudo tee -a "$F" >/dev/null; fi
}

PERSONAL=""
[ "$1" = "--personal" ] && PERSONAL="$2"
[ -z "$PERSONAL" ] || [ -f "$PERSONAL" ] || { echo "Not found: $PERSONAL"; exit 1; }

sudo cp -a "$F" "$F.bak.$(date +%Y%m%d-%H%M%S)"

if [ "$1" = "--undo" ]; then
  sudo rm -rf "$THEME" /etc/grub.d/06_macos_boot
  sudo sed -i -e '/^GRUB_THEME=/d' -e '/^GRUB_GFXMODE=/d' "$F"
  setkey GRUB_DISABLE_OS_PROBER false
  sudo update-grub
  echo "Plain GRUB menu is back"
  exit 0
fi

# screen size of the built-in panel (GRUB draws at this size)
MODE=$(cat /sys/class/drm/card*-eDP-*/modes 2>/dev/null | head -1)
[ -n "$MODE" ] || MODE=1920x1080
W=${MODE%x*}; H=${MODE#*x}
S=$(python3 -c "print($H/1600)")
px() { python3 -c "print(round($1*$S))"; }

T=$(mktemp -d)
python3 "$D/make-theme.py" "$T" "$W" "$H" $PERSONAL
FONTDIR=/usr/share/fonts/opentype/inter
REG=$FONTDIR/Inter-Regular.otf; MED=$FONTDIR/Inter-Medium.otf
[ -f "$REG" ] || REG=$(fc-match -f '%{file}' 'sans:regular'); [ -f "$MED" ] || MED=$REG
for sz in 26 28 40; do
  grub-mkfont -n MacBootText -s "$(px $sz)" -r 0x20-0x7E -o "$T/text-$sz.pf2" "$REG" 2>/dev/null
done
grub-mkfont -n MacBoot -s "$(px 52)" -r 0x20-0x7E -o "$T/item.pf2" "$MED" 2>/dev/null
grub-mkfont -n MacBoot -s "$(px 44)" -r 0x20-0x7E -o "$T/item-44.pf2" "$MED" 2>/dev/null   # personal screen

sudo rm -rf "$THEME"
sudo mkdir -p "$THEME"
sudo cp -r "$T"/* "$THEME/"
rm -rf "$T"
sudo install -m 755 "$D/06_macos_boot" /etc/grub.d/06_macos_boot

setkey GRUB_THEME "\"$THEME/theme.txt\""
setkey GRUB_GFXMODE "\"${W}x${H},auto\""
setkey GRUB_TIMEOUT_STYLE menu
setkey GRUB_DISABLE_OS_PROBER true   # no second, old Windows entry from other disks
setkey GRUB_DEFAULT 0                # Linux is highlighted first
sudo update-grub
echo "Boot picker installed: Linux and Windows. Undo: bash grub-theme/install.sh --undo"
