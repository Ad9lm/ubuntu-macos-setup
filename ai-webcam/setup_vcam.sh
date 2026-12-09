#!/usr/bin/env bash
# Load v4l2loopback as the "AI_Webcam_Pro" virtual camera (/dev/video10).
# exclusive_caps=1 makes Chrome/Zoom/Discord see it as a normal camera.
# Needs sudo. Add --persist to load it automatically at every boot.
set -e
NR=${VCAM_NR:-10}
OPTS="devices=1 video_nr=$NR card_label=AI_Webcam_Pro exclusive_caps=1 max_buffers=2"

if ! modinfo v4l2loopback >/dev/null 2>&1; then
  echo "Installing v4l2loopback..."
  sudo apt install -y v4l2loopback-dkms
fi
if lsmod | grep -q '^v4l2loopback'; then
  echo "Reloading v4l2loopback (close apps that use a virtual camera first)"
  sudo modprobe -r v4l2loopback
fi
sudo modprobe v4l2loopback $OPTS
echo "Virtual camera ready: /dev/video$NR ($(cat /sys/class/video4linux/video$NR/name))"

if [ "$1" = "--persist" ]; then
  echo v4l2loopback | sudo tee /etc/modules-load.d/ai-webcam.conf >/dev/null
  echo "options v4l2loopback $OPTS" | sudo tee /etc/modprobe.d/ai-webcam.conf >/dev/null
  echo "It will be loaded automatically at boot."
fi
