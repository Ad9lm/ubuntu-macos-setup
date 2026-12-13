#!/bin/bash
# iPhone Settings look for GNOME Settings and other GTK4 apps, in the desktop's Liquid Glass
# style: iOS-coloured squares with filled glyphs in the Settings sidebar, glass grouped cells,
# green switches. The glyphs replace the MacTahoe icon theme's Settings icons (originals are
# kept and put back by --undo).
# GTK4 reads only ~/.config/gtk-4.0/gtk.css; the MacTahoe theme makes that a link to its own
# file, so it becomes a small file that loads the theme first and this style after it.
# Undo: bash ios-settings/install.sh --undo
set -e
D="$(cd "$(dirname "$0")" && pwd)"
G="$HOME/.config/gtk-4.0"
mkdir -p "$G"
ICONS="$HOME/.local/share/icons/MacTahoe-dark/apps/symbolic"
BACKUP="$HOME/.local/share/ios-settings/original-icons"

if [ "${1:-}" = "--undo" ]; then
  if [ -f "$G/.gtk-css-before-ios" ]; then
    rm -f "$G/gtk.css"; ln -s "$(cat "$G/.gtk-css-before-ios")" "$G/gtk.css"
    rm -f "$G/.gtk-css-before-ios"
  fi
  rm -f "$G/ios-style.css"
  if [ -d "$BACKUP" ]; then
    cp -f "$BACKUP"/*.svg "$ICONS/" 2>/dev/null || true
    rm -rf "$BACKUP"
  fi
  echo "iPhone Settings look removed (reopen apps to see it)"; exit 0
fi

# keep a copy in a fixed place so the Liquid Glass tile (top-right menu) can turn this on and off
HOME_COPY="$HOME/.local/share/ios-settings"
if [ "$D" != "$HOME_COPY" ]; then
  mkdir -p "$HOME_COPY/icons"
  cp -f "$D/install.sh" "$D/ios-style.css" "$HOME_COPY/"
  cp -f "$D"/icons/*.svg "$HOME_COPY/icons/"
fi
cp "$D/ios-style.css" "$G/ios-style.css"

# iPhone-style glyphs for the Settings sidebar
if [ -d "$ICONS" ]; then
  mkdir -p "$BACKUP"
  for f in "$D"/icons/*.svg; do
    n="$(basename "$f")"
    [ -f "$ICONS/$n" ] && [ ! -f "$BACKUP/$n" ] && cp "$ICONS/$n" "$BACKUP/$n"
    cp -f "$f" "$ICONS/$n"
  done
  gtk-update-icon-cache -q -f "$HOME/.local/share/icons/MacTahoe-dark" 2>/dev/null || true
fi
if [ -L "$G/gtk.css" ]; then
  theme="$(readlink -f "$G/gtk.css")"           # e.g. ~/.config/gtk-4.0/gtk-Dark.css
  echo "$theme" > "$G/.gtk-css-before-ios"
elif [ -f "$G/.gtk-css-before-ios" ]; then
  theme="$(cat "$G/.gtk-css-before-ios")"
else
  theme=""
fi
{
  echo "/* written by ubuntu-macos-setup ios-settings/install.sh */"
  [ -n "$theme" ] && echo "@import url(\"file://$theme\");"
  echo "@import url(\"file://$G/ios-style.css\");"
} > "$G/gtk.css.new"
mv -f "$G/gtk.css.new" "$G/gtk.css"
echo "  ✓ iPhone Settings look on (reopen Settings to see it)"
