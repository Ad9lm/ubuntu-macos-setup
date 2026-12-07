#!/usr/bin/env bash
# Phase 2: updates, GRUB Windows detection, drivers/codecs, tools. Run with: bash phase2-system.sh
set -e
echo "== Enabling os-prober and visible GRUB menu (backup: /etc/default/grub.bak) =="
sudo cp -n /etc/default/grub /etc/default/grub.bak
sudo sed -i 's/^#\?GRUB_DISABLE_OS_PROBER=.*/GRUB_DISABLE_OS_PROBER=false/' /etc/default/grub
grep -q '^GRUB_DISABLE_OS_PROBER' /etc/default/grub || echo 'GRUB_DISABLE_OS_PROBER=false' | sudo tee -a /etc/default/grub
sudo sed -i 's/^GRUB_TIMEOUT_STYLE=.*/GRUB_TIMEOUT_STYLE=menu/; s/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=5/' /etc/default/grub

echo "== apt full-upgrade =="
sudo apt update
sudo apt full-upgrade -y
sudo apt autoremove -y

echo "== NVIDIA check =="
if ! nvidia-smi >/dev/null 2>&1; then sudo ubuntu-drivers install; else echo "nvidia-smi OK, driver already installed"; fi

echo "== Codecs + tools =="
echo "ttf-mscorefonts-installer msttcorefonts/accepted-mscorefonts-eula select true" | sudo debconf-set-selections
sudo DEBIAN_FRONTEND=noninteractive apt install -y ubuntu-restricted-extras
sudo apt install -y git curl wget sassc gtk2-engines-murrine gnome-tweaks gnome-shell-extension-manager \
  gnome-browser-connector python3-pip pipx dconf-cli flatpak libglib2.0-dev-bin fonts-inter fonts-jetbrains-mono || \
sudo apt install -y git curl wget sassc gtk2-engines-murrine gnome-tweaks gnome-shell-extension-manager \
  gnome-browser-connector python3-pip pipx dconf-cli flatpak libglib2.0-dev-bin

echo "== snap refresh =="
sudo snap refresh || true

echo "== update-grub =="
sudo update-grub 2>&1 | tee /tmp/update-grub.log
grep -qi windows /tmp/update-grub.log && echo ">> Windows Boot Manager DETECTED" || echo ">> WARNING: Windows not detected"
echo "PHASE2_DONE"
