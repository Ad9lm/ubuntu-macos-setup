#!/usr/bin/env bash
# Phase 3: macOS-style transformation (user-level, no sudo). Run with: bash phase3-macos.sh
set -e
# Backup current GNOME settings once, so revert-macos.sh can restore them
[ -f "$HOME/.config/pre-macos-dconf-backup.ini" ] || dconf dump / > "$HOME/.config/pre-macos-dconf-backup.ini"
W="$HOME/.cache/macos-theme-src"; mkdir -p "$W"; cd "$W"
clone() { [ -d "$2" ] && git -C "$2" pull --ff-only || git clone --depth=1 "$1" "$2"; }

echo "== WhiteSur GTK (with libadwaita/GTK4 -l) =="
clone https://github.com/vinceliuice/WhiteSur-gtk-theme.git gtk
( cd gtk && ./install.sh -l -c dark -c light ) || echo "!! WhiteSur GTK install failed, continuing"
# Flatpak overrides (user scope, no sudo)
if command -v flatpak >/dev/null; then
  flatpak override --user --filesystem=xdg-config/gtk-3.0 --filesystem=xdg-config/gtk-4.0 --filesystem="$HOME/.themes" --filesystem="$HOME/.local/share/icons" --filesystem="$HOME/.icons"
  flatpak override --user --env=GTK_THEME=WhiteSur-Dark
fi

echo "== WhiteSur icons + cursors =="
clone https://github.com/vinceliuice/WhiteSur-icon-theme.git icons
( cd icons && ./install.sh -b ) || echo "!! WhiteSur icons install failed, continuing"
clone https://github.com/vinceliuice/WhiteSur-cursors.git cursors
( cd cursors && mkdir -p "$HOME/.local/share/icons" && rm -rf "$HOME/.local/share/icons/WhiteSur-cursors" && cp -r dist "$HOME/.local/share/icons/WhiteSur-cursors" ) || echo "!! cursors failed, continuing"

echo "== Fonts (Inter + JetBrains Mono) =="
F="$HOME/.local/share/fonts"; mkdir -p "$F"
if ! fc-list | grep -qi "Inter"; then
  curl -fsSL -o inter.zip https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip
  mkdir -p "$F/Inter" && unzip -oq inter.zip 'extras/ttf/*' -d inter_x && cp inter_x/extras/ttf/*.ttf "$F/Inter/"
fi
if ! fc-list | grep -qi "JetBrains Mono"; then
  curl -fsSL -o jbm.zip https://github.com/JetBrains/JetBrainsMono/releases/download/v2.304/JetBrainsMono-2.304.zip
  mkdir -p "$F/JetBrainsMono" && unzip -oq jbm.zip 'fonts/ttf/*' -d jbm_x && cp jbm_x/fonts/ttf/*.ttf "$F/JetBrainsMono/"
fi
fc-cache -f >/dev/null

echo "== Wallpaper =="
clone https://github.com/vinceliuice/WhiteSur-wallpapers.git wallpapers
WP="$HOME/Pictures/Wallpapers"; mkdir -p "$WP"
find wallpapers -type f \( -iname 'WhiteSur*.jpg' -o -iname 'WhiteSur*.png' \) -path '*4k*' -exec cp {} "$WP/" \; || true
[ -n "$(ls -A "$WP" 2>/dev/null)" ] || find wallpapers -type f \( -iname '*.jpg' -o -iname '*.png' \) -exec cp {} "$WP/" \; || true
LIGHT=$(ls "$WP"/WhiteSur-light* 2>/dev/null | head -1); DARK=$(ls "$WP"/WhiteSur-dark* 2>/dev/null | head -1)
LIGHT=${LIGHT:-$(ls "$WP"/* 2>/dev/null | head -1)}; DARK=${DARK:-$LIGHT}

echo "== GNOME extensions via gext =="
export PATH="$HOME/.local/bin:$PATH"
command -v gext >/dev/null || pipx install gnome-extensions-cli --system-site-packages
for e in dash-to-dock@micxgx.gmail.com blur-my-shell@aunetx user-theme@gnome-shell-extensions.gcampax.github.com \
         logomenu@aryan_k compiz-alike-magic-lamp-effect@hermes83.github.com just-perfection-desktop@just-perfection; do
  gext -F install "$e" || echo "!! $e: no build for this GNOME version"
done
gnome-extensions disable ubuntu-dock@ubuntu.com || true
for e in dash-to-dock@micxgx.gmail.com blur-my-shell@aunetx user-theme@gnome-shell-extensions.gcampax.github.com \
         logomenu@aryan_k compiz-alike-magic-lamp-effect@hermes83.github.com just-perfection-desktop@just-perfection; do
  gext -F enable "$e" || true
done
# make sure every extension has compiled settings schemas
for d in "$HOME"/.local/share/gnome-shell/extensions/*/schemas; do [ -d "$d" ] && glib-compile-schemas "$d" 2>/dev/null; done

echo "== GNOME settings =="
SD="$HOME/.local/share/gnome-shell/extensions"
s() { gsettings set "$@" || echo "!! failed: $*"; }
sx() { local ext=$1; shift; GSETTINGS_SCHEMA_DIR="$SD/$ext/schemas" gsettings set "$@" || echo "!! failed: $*"; }
s org.gnome.desktop.interface gtk-theme 'WhiteSur-Dark'
s org.gnome.desktop.interface icon-theme 'WhiteSur-dark'
s org.gnome.desktop.interface cursor-theme 'WhiteSur-cursors'
s org.gnome.desktop.interface color-scheme 'prefer-dark'
s org.gnome.desktop.interface font-name 'Inter 11'
s org.gnome.desktop.interface document-font-name 'Inter 11'
s org.gnome.desktop.interface monospace-font-name 'JetBrains Mono 11'
s org.gnome.desktop.wm.preferences titlebar-font 'Inter Bold 11'
s org.gnome.desktop.wm.preferences button-layout 'close,minimize,maximize:'
s org.gnome.desktop.peripherals.touchpad natural-scroll true
s org.gnome.desktop.peripherals.touchpad tap-to-click true
s org.gnome.desktop.background picture-uri "file://$LIGHT"
s org.gnome.desktop.background picture-uri-dark "file://$DARK"
s org.gnome.desktop.background picture-options 'zoom'
sx user-theme@gnome-shell-extensions.gcampax.github.com org.gnome.shell.extensions.user-theme name 'WhiteSur-Dark'
D=dash-to-dock@micxgx.gmail.com; P=org.gnome.shell.extensions.dash-to-dock
sx $D $P dock-position 'BOTTOM'
sx $D $P extend-height false
sx $D $P dock-fixed false
sx $D $P autohide true
sx $D $P intellihide true
sx $D $P transparency-mode 'FIXED'
sx $D $P background-opacity 0.35
sx $D $P dash-max-icon-size 48
sx $D $P show-trash false
sx $D $P show-mounts false
sx $D $P click-action 'minimize-or-previews'
sx $D $P custom-theme-shrink true
B=blur-my-shell@aunetx
sx $B org.gnome.shell.extensions.blur-my-shell.dash-to-dock blur true
sx $B org.gnome.shell.extensions.blur-my-shell.panel blur true
sx logomenu@aryan_k org.gnome.shell.extensions.logo-menu menu-button-icon-image 0
sx logomenu@aryan_k org.gnome.shell.extensions.logo-menu symbolic-icon true
sx just-perfection-desktop@just-perfection org.gnome.shell.extensions.just-perfection activities-button false
echo; gnome-extensions list --enabled
echo "PHASE3_DONE"
