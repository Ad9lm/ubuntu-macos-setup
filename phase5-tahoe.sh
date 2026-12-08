#!/usr/bin/env bash
# Phase 5: macOS Tahoe look (the Liquid Glass generation), with controls. No sudo needed.
#   bash phase5-tahoe.sh
# - MacTahoe GTK/libadwaita theme, shell theme, icons, cursors and wallpaper
# - "Liquid Glass" control app (presets: Normal / Frosted / Liquid Glass / Maximum)
# - Extensions: Rounded Window Corners Reborn, Dynamic Music Pill (Dynamic Island style),
#   Dash2Dock Animated (installed but OFF; switch it on from the Liquid Glass app)
# - Video player (GNOME Showtime from Flathub, user install) and default apps for photos/videos
# - Apple-style names and icons for App Center (App Store) and Firefox (Safari)
# Everything is user-level and undone by revert-macos.sh.
set -u
D="$(cd "$(dirname "$0")" && pwd)"
W="$HOME/.cache/macos-theme-src"; mkdir -p "$W"; cd "$W" || exit 1
APPS="$HOME/.local/share/applications"; mkdir -p "$APPS"
BK="$HOME/.local/share/macos-setup-backup"; mkdir -p "$BK"
export PATH="$HOME/.local/bin:$PATH"
ok()   { echo "  [OK] $*"; }
warn() { echo "  [!!] $*"; }
clone() { if [ -d "$2/.git" ]; then git -C "$2" pull -q --ff-only; else git clone -q --depth=1 "$1" "$2"; fi; }

# Save settings once more before changing anything (keeps the phase 3 backup too)
[ -f "$HOME/.config/pre-tahoe-dconf-backup.ini" ] || dconf dump / > "$HOME/.config/pre-tahoe-dconf-backup.ini"

echo "== MacTahoe theme (GTK3, GTK4/libadwaita, GNOME Shell) =="
clone https://github.com/vinceliuice/MacTahoe-gtk-theme.git MacTahoe-gtk-theme
( cd MacTahoe-gtk-theme && ./install.sh -l ) && ok "theme installed" || warn "theme install failed"

echo "== MacTahoe icons and cursors =="
clone https://github.com/vinceliuice/MacTahoe-icon-theme.git MacTahoe-icon-theme
( cd MacTahoe-icon-theme && ./install.sh ) && ok "icons installed" || warn "icons failed"
mkdir -p "$HOME/.local/share/icons"
rm -rf "$HOME/.local/share/icons/MacTahoe-cursors"
cp -r MacTahoe-icon-theme/cursors/dist "$HOME/.local/share/icons/MacTahoe-cursors" && ok "cursors installed" || warn "cursors failed"

echo "== Wallpaper =="
WP="$HOME/Pictures/Wallpapers"; mkdir -p "$WP"
cp MacTahoe-gtk-theme/wallpaper/MacTahoe-*.jpeg "$WP/" 2>/dev/null && ok "wallpapers copied" || warn "wallpaper not found"

echo "== Extensions =="
command -v gext >/dev/null || pipx install gnome-extensions-cli --system-site-packages
for e in rounded-window-corners@fxgn dynamic-music-pill@andbal dash2dock-lite@icedman.github.com; do
  gext -F install "$e" >/dev/null 2>&1 && ok "$e" || warn "$e: no build for this GNOME version"
done
gext -F enable rounded-window-corners@fxgn >/dev/null 2>&1
gext -F enable dynamic-music-pill@andbal >/dev/null 2>&1
gext -F disable dash2dock-lite@icedman.github.com >/dev/null 2>&1   # off by default; it replaces Dash to Dock
for d in "$HOME"/.local/share/gnome-shell/extensions/*/schemas; do [ -d "$d" ] && glib-compile-schemas "$d" 2>/dev/null; done

echo "== Dynamic Island style (black pill, top center, always shown; clock moves right like macOS) =="
EXT="$HOME/.local/share/gnome-shell/extensions"
pill() { GSETTINGS_SCHEMA_DIR="$EXT/dynamic-music-pill@andbal/schemas" gsettings set org.gnome.shell.extensions.dynamic-music-pill "$@"; }
if [ -d "$EXT/dynamic-music-pill@andbal" ]; then
  pill target-container 2; pill position-mode 2; pill always-show-pill true
  pill use-custom-colors true; pill custom-bg-color '0,0,0'; pill custom-text-color '255,255,255'
  pill show-pill-border false; pill enable-blur-pill false
  pill panel-pill-height 30; pill panel-pill-width 260; pill border-radius 16; pill enable-shadow true
  GSETTINGS_SCHEMA_DIR="$EXT/just-perfection-desktop@just-perfection/schemas" \
    gsettings set org.gnome.shell.extensions.just-perfection clock-menu-position 1
  ok "Dynamic Island configured"
fi

echo "== Liquid Glass control app =="
mkdir -p "$HOME/.local/share/liquid-glass"
cp "$D/liquid-glass/liquid-glass.py" "$HOME/.local/share/liquid-glass/liquid-glass.py"
cat > "$APPS/io.github.ubuntu_macos_setup.LiquidGlass.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Liquid Glass
Comment=Control transparency and glass effects
Exec=python3 $HOME/.local/share/liquid-glass/liquid-glass.py
Icon=preferences-desktop-theme
Categories=Settings;DesktopSettings;
Keywords=glass;blur;transparency;dock;theme;
EOF
ok "Liquid Glass app added to the app grid"

echo "== Video player (GNOME Showtime) =="
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
if flatpak install --user -y --noninteractive flathub org.gnome.Showtime; then ok "Showtime installed"; else warn "Showtime install failed"; fi

echo "== Default apps for photos and videos =="
xdg-mime default org.gnome.Loupe.desktop image/jpeg image/png image/gif image/webp image/bmp image/tiff image/heic image/avif image/svg+xml
xdg-mime default org.gnome.Showtime.desktop video/mp4 video/x-matroska video/webm video/quicktime video/x-msvideo video/mpeg video/ogg video/3gpp
ok "photos open in Image Viewer, videos in Showtime"

echo "== Apple-style names and icons =="
override() {  # override <desktop file name> <Name or -> <Icon>
  local src=""
  for dir in /var/lib/snapd/desktop/applications /usr/share/applications "$HOME/.local/share/flatpak/exports/share/applications"; do
    [ -f "$dir/$1" ] && src="$dir/$1" && break
  done
  [ -n "$src" ] || { warn "$1 not found"; return; }
  cp "$src" "$APPS/$1"
  [ "$2" != "-" ] && sed -i "0,/^Name=.*/s//Name=$2/" "$APPS/$1"
  sed -i "s|^Icon=.*|Icon=$3|" "$APPS/$1"
  echo "$1" >> "$BK/desktop-overrides.txt"
  ok "$1 -> ${2/-/same name}, icon $3"
}
override snap-store_snap-store.desktop "App Store" appstore
override firefox_firefox.desktop "Safari" safari
override org.gnome.Showtime.desktop - totem

echo "== Apply the look =="
s() { gsettings set "$@" || warn "failed: $*"; }
s org.gnome.desktop.interface gtk-theme 'MacTahoe-Dark'
s org.gnome.desktop.interface icon-theme 'MacTahoe-dark'
s org.gnome.desktop.interface cursor-theme 'MacTahoe-cursors'
DAY="$WP/MacTahoe-day.jpeg"; NIGHT="$WP/MacTahoe-night.jpeg"
[ -f "$DAY" ] && s org.gnome.desktop.background picture-uri "file://$DAY"
[ -f "$NIGHT" ] && s org.gnome.desktop.background picture-uri-dark "file://$NIGHT"
GSETTINGS_SCHEMA_DIR="$HOME/.local/share/gnome-shell/extensions/user-theme@gnome-shell-extensions.gcampax.github.com/schemas" \
  gsettings set org.gnome.shell.extensions.user-theme name 'MacTahoe-Dark' || warn "shell theme not set"
command -v flatpak >/dev/null && flatpak override --user --env=GTK_THEME=MacTahoe-Dark

echo "== Firefox theme (MacTahoe) =="
if pidof firefox >/dev/null; then
  warn "Firefox is open, skipped. Quit Firefox, then run: cd $W/MacTahoe-gtk-theme && ./tweaks.sh -f"
else
  ( cd MacTahoe-gtk-theme && ./tweaks.sh -f ) && ok "Firefox theme installed" || warn "Firefox theme failed"
fi

echo
echo "PHASE5_DONE. Log out and back in once so the new extensions load."
