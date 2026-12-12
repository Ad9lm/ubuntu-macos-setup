#!/bin/bash
# Makes sleep work on laptops where it is cancelled after a few seconds.
#
# Seen on the MSI Crosshair 16 HX AI: with a USB mouse or keyboard plugged in, the Intel USB
# controller refuses to suspend ("xhci_hcd ... failed to suspend async: error -16"), so sleep
# aborts, the laptop keeps running with the keyboard lit and the screen black, and only the
# power button brings it back. The controller only refuses because it is allowed to wake the
# laptop and sees pending USB activity. Turning off wake-from-USB fixes it; the laptop still
# wakes with the lid, the power button and the built-in keyboard.
#
# Undo: bash fix-sleep.sh --undo
set -e
RULE=/etc/udev/rules.d/90-no-usb-wake.rules

if [ "$1" = "--undo" ]; then
  sudo rm -f "$RULE"
  for d in /sys/bus/pci/devices/*; do
    [ "$(cat "$d/class")" = "0x0c0330" ] && echo enabled | sudo tee "$d/power/wakeup" >/dev/null
  done
  echo "USB wake turned back on"; exit 0
fi

# PCI class 0x0c0330 = USB 3 (xHCI) controller
sudo tee "$RULE" >/dev/null <<'RULES'
# Do not let USB controllers wake the laptop: with a USB mouse or keyboard attached they
# otherwise cancel sleep (xhci "failed to suspend: error -16"). Lid, power button and the
# built-in keyboard still wake it. Added by ubuntu-macos-setup fix-sleep.sh.
ACTION=="add|change", SUBSYSTEM=="pci", ATTR{class}=="0x0c0330", ATTR{power/wakeup}="disabled"
RULES
sudo udevadm control --reload-rules
for d in /sys/bus/pci/devices/*; do
  if [ "$(cat "$d/class")" = "0x0c0330" ]; then
    echo disabled | sudo tee "$d/power/wakeup" >/dev/null
    echo "  ✓ wake from USB off: $(basename "$d")"
  fi
done
echo "  ✓ Sleep fixed. Test: close the lid for 30 s, the keyboard light should go off."
