#!/bin/bash
# Memory guard: stops the whole computer from freezing when memory runs out.
#
# What happened before: with many projects open (video exports with ffmpeg, Claude, Python,
# Firefox) the 14 GB of RAM and the 4 GB swap file filled up. The system crawled for minutes
# until the kernel killed Claude (journal, 10 Dec 00:21). Note that /tmp lives in RAM on
# Ubuntu 26.04, so big files written there also use memory.
#
# This script (needs sudo, safe to run again):
#  1. zram: compressed swap in RAM (about 2-3x more room before the disk swap is touched).
#  2. Kernel settings that suit zram (swap early in small pieces instead of freezing).
#  3. systemd-oomd reacts after 10 s of heavy memory pressure instead of 20 s, so one runaway
#     app is closed instead of the whole desktop locking up.
# Undo: sudo bash memory-guard.sh --undo
set -e
ok()   { echo "  ✓ $*"; }
warn() { echo "  ! $*"; }

ZRAM_CONF=/etc/systemd/zram-generator.conf
SYSCTL_CONF=/etc/sysctl.d/99-memory-guard.conf
OOMD_CONF=/etc/systemd/oomd.conf.d/50-memory-guard.conf

if [ "$1" = "--undo" ]; then
  sudo rm -f "$ZRAM_CONF" "$SYSCTL_CONF" "$OOMD_CONF"
  sudo swapoff /dev/zram0 2>/dev/null || true
  sudo systemctl daemon-reload
  sudo sysctl --system >/dev/null
  sudo systemctl restart systemd-oomd
  ok "Memory guard removed"
  exit 0
fi

echo "== zram (compressed memory) =="
sudo apt install -y systemd-zram-generator >/dev/null && ok "systemd-zram-generator installed"
sudo tee "$ZRAM_CONF" >/dev/null <<'EOF'
# Memory guard (ubuntu-macos-setup): compressed swap in RAM, used before the swap file
[zram0]
zram-size = min(ram / 2, 8192)
compression-algorithm = zstd
swap-priority = 100
EOF
sudo systemctl daemon-reload
sudo systemctl restart systemd-zram-setup@zram0.service && ok "zram swap on: $(zramctl --noheadings -o DISKSIZE /dev/zram0 | tr -d ' ')"

echo "== Kernel memory settings =="
sudo tee "$SYSCTL_CONF" >/dev/null <<'EOF'
# Memory guard (ubuntu-macos-setup): settings recommended for zram
vm.swappiness = 180
vm.page-cluster = 0
vm.watermark_boost_factor = 0
vm.watermark_scale_factor = 125
EOF
sudo sysctl -p "$SYSCTL_CONF" >/dev/null && ok "Applied"

echo "== Faster out-of-memory handling =="
sudo mkdir -p /etc/systemd/oomd.conf.d
sudo tee "$OOMD_CONF" >/dev/null <<'EOF'
# Memory guard (ubuntu-macos-setup): act after 10 s of heavy memory pressure, not 20 s
[OOM]
DefaultMemoryPressureDurationSec=10s
EOF
sudo systemctl restart systemd-oomd && ok "systemd-oomd updated"

echo
swapon --show
echo "Done. Nothing else to do: it stays on after restarts."
