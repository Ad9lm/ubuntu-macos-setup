#!/bin/bash
# Brightness keys: let GNOME alone handle them, so they change only the screen under the mouse.
#
# On this MSI laptop the kernel's ACPI video driver also reacts to the brightness keys and
# asks the firmware to change the built-in screen, whatever screen the mouse is on. GNOME
# then changes the screen under the mouse too, so both screens moved (and the laptop screen
# jumped around while the two fought). Turning off the kernel's own handling fixes it.
# Undo: sudo rm /etc/modprobe.d/brightness-keys.conf, then restart.
set -e
echo N | sudo tee /sys/module/video/parameters/brightness_switch_enabled >/dev/null
echo "options video brightness_switch_enabled=0" | sudo tee /etc/modprobe.d/brightness-keys.conf >/dev/null
echo "  ✓ Brightness keys now go only to GNOME (stays after restarts)"
