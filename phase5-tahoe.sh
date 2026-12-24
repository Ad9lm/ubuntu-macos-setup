#!/usr/bin/env bash
# Phase 5: macOS Tahoe look (the Liquid Glass generation), with controls. No sudo needed.
#   bash phase5-tahoe.sh
# - MacTahoe GTK/libadwaita theme, shell theme, icons, cursors and wallpaper
# - "Liquid Glass" control app (presets: Normal / Frosted / Liquid Glass / Maximum)
# - Extensions: Rounded Window Corners Reborn, our own Dynamic Island (extensions/ folder),
#   Dash2Dock Animated (installed but OFF; switch it on from the Liquid Glass tile in the top-right menu)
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
# The dock's "show apps" button is drawn by the shell theme (assets/view-app-grid.svg);
# use the colorful macOS Tahoe "Apps" icon there (the original is kept as .orig).
APPS_ICON="$HOME/.local/share/icons/MacTahoe/apps/scalable/view-app-grid.svg"
if [ -f "$APPS_ICON" ]; then
  for f in "$HOME"/.themes/MacTahoe-*/gnome-shell/assets/view-app-grid.svg; do
    [ -f "$f" ] || continue
    [ -f "$f.orig" ] || cp "$f" "$f.orig"
    cp "$(readlink -f "$APPS_ICON")" "$f"
  done
  ok "Apps icon set for the dock"
fi
# The shell theme paints that picture as the button's background, but the dock also draws
# the icon "view-app-grid-ubuntu-symbolic" (black dots) on top. An empty one leaves just the picture.
for t in MacTahoe MacTahoe-dark MacTahoe-light; do
  for d in actions/symbolic actions@2x/symbolic; do
    [ -d "$HOME/.local/share/icons/$t/$d" ] || continue
    rm -f "$HOME/.local/share/icons/$t/$d/view-app-grid-ubuntu-symbolic.svg"
    echo '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"/>' \
      > "$HOME/.local/share/icons/$t/$d/view-app-grid-ubuntu-symbolic.svg"
  done
  [ -d "$HOME/.local/share/icons/$t" ] && gtk-update-icon-cache -f -q "$HOME/.local/share/icons/$t" 2>/dev/null
done

echo "== Wallpaper =="
WP="$HOME/Pictures/Wallpapers"; mkdir -p "$WP"
cp MacTahoe-gtk-theme/wallpaper/MacTahoe-*.jpeg "$WP/" 2>/dev/null && ok "wallpapers copied" || warn "wallpaper not found"

echo "== Extensions =="
command -v gext >/dev/null || pipx install gnome-extensions-cli --system-site-packages
for e in rounded-window-corners@fxgn dash2dock-lite@icedman.github.com; do
  gext -F install "$e" >/dev/null 2>&1 && ok "$e" || warn "$e: no build for this GNOME version"
done
gext -F enable rounded-window-corners@fxgn >/dev/null 2>&1
for d in "$HOME"/.local/share/gnome-shell/extensions/*/schemas; do [ -d "$d" ] && glib-compile-schemas "$d" 2>/dev/null; done
# macOS dock: icons grow in a wave under the pointer and bounce when an app opens.
# Dash2Dock Animated replaces Dash to Dock; extensions/dash2dock-fix.py fixes the dock vanishing
# after a monitor change on GNOME 50 and gives it the Launchpad button. Tune it, or switch back
# to the classic dock, in the Liquid Glass tile of the top-right menu.
D2D="$HOME/.local/share/gnome-shell/extensions/dash2dock-lite@icedman.github.com"
LP="$HOME/.themes/MacTahoe-Dark/gnome-shell/assets/view-app-grid.svg"
[ -f "$LP" ] && install -Dm644 "$LP" "$HOME/.local/share/macos-logo/launchpad.svg"
if [ -d "$D2D/schemas" ]; then
  python3 "$D/extensions/dash2dock-fix.py" | sed 's/^/  /'
  d2d() { gsettings --schemadir "$D2D/schemas" set org.gnome.shell.extensions.dash2dock-lite "$@"; }
  d2d animate-icons true; d2d animation-magnify 0.55; d2d animation-spread 0.6; d2d animation-rise 0.2
  d2d open-app-animation true; d2d animation-bounce-height 0.75; d2d blur-background true
  d2d lamp-app-animation true   # Magic Lamp minimize goes into the app's own dock icon, like macOS
  # a dot under running apps; the dock steps aside when a window reaches it and comes back
  # when the pointer pushes against the bottom edge, so clicks near a window bottom never hit it
  d2d running-indicator-style 2; d2d running-indicator-size 2
  d2d autohide-dash false; d2d autohide-dodge true; d2d pressure-sense true   # "Keep dock always visible" in the Liquid Glass tile
  gext -F disable dash-to-dock@micxgx.gmail.com >/dev/null 2>&1
  gext -F enable dash2dock-lite@icedman.github.com >/dev/null 2>&1 && ok "animated macOS dock (wave + bounce)"
fi

echo "== Dynamic Island (media, volume/brightness, charging, Bluetooth, notifications, timer) =="
EXT="$HOME/.local/share/gnome-shell/extensions"
DI=dynamic-island@ubuntu-macos-setup
rm -rf "$EXT/$DI" && mkdir -p "$EXT/$DI" && cp -r "$D/extensions/$DI/"{extension.js,metadata.json,stylesheet.css,schemas} "$EXT/$DI/"
glib-compile-schemas "$EXT/$DI/schemas"
gnome-extensions disable dynamic-music-pill@andbal 2>/dev/null   # older versions of this script used it
gext -F enable "$DI" >/dev/null 2>&1 && ok "Dynamic Island installed" || warn "Dynamic Island: enable it after logging in"

echo "== iPhone Control Center look for the top-right menu =="
CC=control-center@ubuntu-macos-setup
rm -rf "$EXT/$CC" && mkdir -p "$EXT/$CC" && cp "$D/extensions/$CC/"{extension.js,liquidGlass.js,topbar.js,backdrop.js,metadata.json,stylesheet.css} "$EXT/$CC/"
gext -F enable "$CC" >/dev/null 2>&1 && ok "Control Center style installed" || warn "Control Center: enable it after logging in"

echo "== macOS window buttons for apps that draw their own title bar (Claude) =="
TL=traffic-lights@ubuntu-macos-setup
rm -rf "$EXT/$TL" && mkdir -p "$EXT/$TL" && cp "$D/extensions/$TL/"{extension.js,metadata.json,stylesheet.css} "$EXT/$TL/"
gext -F enable "$TL" >/dev/null 2>&1 && ok "window buttons installed" || warn "window buttons: enable them after logging in"

echo "== iPhone-style Settings (coloured icons, glass groups, green switches) =="
bash "$D/ios-settings/install.sh" && ok "iPhone-style Settings on (switch in Liquid Glass)"
# Free the middle of the top bar for the island: the clock moves right, like macOS
GSETTINGS_SCHEMA_DIR="$EXT/just-perfection-desktop@just-perfection/schemas" \
  gsettings set org.gnome.shell.extensions.just-perfection clock-menu-position 1 2>/dev/null

echo "== Fixes for GNOME 50 =="
# Logo Menu calls a parent event handler that GNOME 50 removed, which fills the log with errors
LM="$EXT/logomenu@aryan_k/extension.js"
if [ -f "$LM" ] && grep -q 'return super.vfunc_event(event);' "$LM"; then
  sed -i 's/return super\.vfunc_event(event);/return Clutter.EVENT_PROPAGATE; \/\/ GNOME 50: St.Widget has no event vfunc (patched by ubuntu-macos-setup)/' "$LM"
  ok "Logo Menu patched"
fi
# The theme's scalable start-here-symbolic is a © sign; the Apple logo is only the fixed 16 px one,
# so at display scales other than 100% the top bar showed ©. Use the Apple SVG file directly.
APPLE_SRC="$HOME/.local/share/icons/MacTahoe-dark/places/16/start-here-symbolic.svg"
if [ -f "$APPLE_SRC" ]; then
  mkdir -p "$HOME/.local/share/macos-logo"
  cp "$APPLE_SRC" "$HOME/.local/share/macos-logo/apple-logo-symbolic.svg"
  GSETTINGS_SCHEMA_DIR="$EXT/logomenu@aryan_k/schemas" \
    gsettings set org.gnome.shell.extensions.logo-menu custom-icon-path "$HOME/.local/share/macos-logo/apple-logo-symbolic.svg" 2>/dev/null
  GSETTINGS_SCHEMA_DIR="$EXT/logomenu@aryan_k/schemas" \
    gsettings set org.gnome.shell.extensions.logo-menu use-custom-icon true 2>/dev/null
  ok "Apple logo fixed for every display scale"
fi
# Only one dock: Ubuntu Dock comes back after some updates and then fights Dash to Dock
# (errors in the log and extra work for the shell)
gnome-extensions disable ubuntu-dock@ubuntu.com 2>/dev/null || true
# Brightness keys change only the screen under the mouse; Shift + key changes all screens
KB=org.gnome.shell.keybindings
gsettings set $KB screen-brightness-up-monitor "['XF86MonBrightnessUp']"
gsettings set $KB screen-brightness-down-monitor "['XF86MonBrightnessDown']"
gsettings set $KB screen-brightness-cycle-monitor "['XF86MonBrightnessCycle']"
gsettings set $KB screen-brightness-up "['<Shift>XF86MonBrightnessUp']"
gsettings set $KB screen-brightness-down "['<Shift>XF86MonBrightnessDown']"
gsettings set $KB screen-brightness-cycle "['<Shift>XF86MonBrightnessCycle']"
# Quarter-screen tiling without a number pad: Ctrl+Alt+U / I / J / K
TA=org.gnome.shell.extensions.tiling-assistant
if gsettings list-schemas | grep -qx $TA; then
  gsettings set $TA tile-topleft-quarter "['<Super>KP_7', '<Control><Alt>u']"
  gsettings set $TA tile-topright-quarter "['<Super>KP_9', '<Control><Alt>i']"
  gsettings set $TA tile-bottomleft-quarter "['<Super>KP_1', '<Control><Alt>j']"
  gsettings set $TA tile-bottomright-quarter "['<Super>KP_3', '<Control><Alt>k']"
fi
# Every screen gets its own workspaces (like macOS "Displays have separate Spaces")
gsettings set org.gnome.mutter workspaces-only-on-primary false
# Ubuntu already ships the tray icon extension; a second copy from extensions.gnome.org clashes with it
if gnome-extensions info ubuntu-appindicators@ubuntu.com >/dev/null 2>&1; then
  gnome-extensions disable appindicatorsupport@rgcjonas.gmail.com 2>/dev/null
fi

echo "== Liquid Glass controls live in the top-right menu now =="
# The separate Liquid Glass app was replaced by the Liquid Glass tile (control-center extension)
rm -f "$APPS/io.github.ubuntu_macos_setup.LiquidGlass.desktop"
rm -rf "$HOME/.local/share/liquid-glass"
ok "Liquid Glass: open the top-right menu, Liquid Glass tile"

echo "== Firefox: Chrome-style tabs =="
# The MacTahoe Firefox theme draws one wide Safari-style tab row under the address bar.
# Tabs go back on top (Chrome widths, window buttons in the tab row); no search box on new tabs.
bash "$D/firefox/install.sh" && ok "Firefox tabs set up (restart Firefox to see them)"

echo "== Video player (GNOME Showtime) =="
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
if flatpak install --user -y --noninteractive flathub org.gnome.Showtime; then ok "Showtime installed"; else warn "Showtime install failed"; fi

echo "== Photos app (this project) and camera (Snapshot) =="
# Our own macOS-style Photos app. For HEIC photos, in-app video and photo details it needs:
#   sudo apt install libheif-plugin-libde265 gstreamer1.0-gtk4 gstreamer1.0-plugins-bad gir1.2-gexiv2-0.10 intel-media-va-driver-non-free
# (the last one plays videos on the Intel GPU; on other GPUs it is simply not needed)
rm -rf "$HOME/.local/share/macos-photos-app" && mkdir -p "$HOME/.local/share/macos-photos-app"
cp "$D/photos/photos.py" "$D/photos/library.py" "$HOME/.local/share/macos-photos-app/"
cat > "$APPS/io.github.ubuntu_macos_setup.Photos.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Photos
Comment=Your photos and videos, sorted by date
Exec=python3 $HOME/.local/share/macos-photos-app/photos.py
Icon=org.gnome.Photos
Categories=Graphics;Photography;GTK;
Keywords=pictures;images;videos;library;album;gallery;
StartupNotify=true
EOF
ok "Photos app added to the app grid"
for pkg in libheif-plugin-libde265 gstreamer1.0-gtk4 gstreamer1.0-plugins-bad gir1.2-gexiv2-0.10 \
    $(lspci 2>/dev/null | grep -qi "VGA.*Intel" && echo intel-media-va-driver-non-free); do
  dpkg -s "$pkg" >/dev/null 2>&1 || warn "Photos works better with: sudo apt install $pkg"
done
if flatpak install --user -y --noninteractive flathub org.gnome.Snapshot; then ok "camera installed"; else warn "camera install failed"; fi

# On hybrid laptops GStreamer picks the NVIDIA decoder, then copies every frame to the
# Intel GPU that drives the screen: 4K/HDR iPhone videos stutter. Use the Intel decoder.
NV='nvh264dec:NONE,nvh265dec:NONE,nvav1dec:NONE,nvvp8dec:NONE,nvvp9dec:NONE,nvmpegvideodec:NONE,nvjpegdec:NONE'
if lspci | grep -qi 'VGA.*Intel'; then
  for app in org.gnome.Showtime; do flatpak override --user --env=GST_PLUGIN_FEATURE_RANK=$NV $app; done
  ok "videos decoded on the Intel GPU"
fi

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
# GNOME Software looks much closer to the Mac App Store than the App Center snap
# (it follows the MacTahoe theme). It needs sudo, so it is only used when present:
#   sudo apt install gnome-software gnome-software-plugin-snap gnome-software-plugin-flatpak
if [ -f /usr/share/applications/org.gnome.Software.desktop ]; then
  override org.gnome.Software.desktop "App Store" org.gnome.Software
  SS=/var/lib/snapd/desktop/applications/snap-store_snap-store.desktop
  if [ -f "$SS" ]; then
    sed '0,/^\[Desktop Entry\]/s//[Desktop Entry]\nNoDisplay=true/' "$SS" > "$APPS/snap-store_snap-store.desktop"
    echo snap-store_snap-store.desktop >> "$BK/desktop-overrides.txt"
    ok "App Center hidden from the app grid"
  fi
  gsettings set org.gnome.shell favorite-apps "$(gsettings get org.gnome.shell favorite-apps | sed 's/snap-store_snap-store.desktop/org.gnome.Software.desktop/')"
else
  override snap-store_snap-store.desktop "App Store" org.gnome.Software
  warn "for a Mac-like App Store run: sudo apt install gnome-software gnome-software-plugin-snap gnome-software-plugin-flatpak, then run this script again"
fi
override firefox_firefox.desktop "Safari" safari
override org.gnome.Showtime.desktop - totem
override org.gnome.Snapshot.desktop "Photo Booth" org.gnome.Snapshot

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
