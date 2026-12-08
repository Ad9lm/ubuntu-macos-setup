#!/usr/bin/env bash
# Adds every macOS-style wallpaper from the WhiteSur and MacTahoe projects to
# Settings > Appearance > Background, so you can switch between them there.
# Light/dark pairs follow the system light/dark mode. No sudo needed.
#   bash wallpapers.sh
set -u
W="$HOME/.cache/macos-theme-src"
DEST="$HOME/.local/share/backgrounds/macos"
XML_DIR="$HOME/.local/share/gnome-background-properties"
mkdir -p "$W" "$DEST" "$XML_DIR"
clone() { if [ -d "$2/.git" ]; then git -C "$2" pull -q --ff-only; else git clone -q --depth=1 "$1" "$2"; fi; }
clone https://github.com/vinceliuice/WhiteSur-wallpapers.git "$W/wallpapers"
clone https://github.com/vinceliuice/MacTahoe-gtk-theme.git "$W/MacTahoe-gtk-theme"

cp "$W"/wallpapers/4k/*.jpg "$DEST/" 2>/dev/null
cp "$W"/wallpapers/Wallpaper-nord/*.png "$DEST/" 2>/dev/null
cp "$W"/MacTahoe-gtk-theme/wallpaper/*.jpeg "$DEST/" 2>/dev/null

XML="$XML_DIR/macos-wallpapers.xml"
{
  echo '<?xml version="1.0"?>'
  echo '<!DOCTYPE wallpapers SYSTEM "gnome-wp-list.dtd">'
  echo '<wallpapers>'
} > "$XML"
add() {  # add <name> <light file> [dark file]
  [ -f "$DEST/$2" ] || return
  {
    echo '  <wallpaper deleted="false">'
    echo "    <name>$1</name>"
    echo "    <filename>$DEST/$2</filename>"
    [ -n "${3:-}" ] && [ -f "$DEST/$3" ] && echo "    <filename-dark>$DEST/$3</filename-dark>"
    echo '    <options>zoom</options>'
    echo '    <shade_type>solid</shade_type>'
    echo '    <pcolor>#000000</pcolor>'
    echo '    <scolor>#000000</scolor>'
    echo '  </wallpaper>'
  } >> "$XML"
  echo "  [OK] $1"
}
add "macOS Tahoe"            MacTahoe-day.jpeg     MacTahoe-night.jpeg
add "macOS Sonoma"           Sonoma-light.jpg      Sonoma-dark.jpg
add "macOS Ventura"          Ventura-light.jpg     Ventura-dark.jpg
add "macOS Monterey"         Monterey-light.jpg    Monterey-dark.jpg
add "macOS Monterey (color)" Monterey.jpg
add "macOS Monterey morning" Monterey-morning.jpg
add "macOS Big Sur"          WhiteSur-light.jpg    WhiteSur-dark.jpg
add "macOS Big Sur (color)"  WhiteSur.jpg
add "macOS Big Sur morning"  WhiteSur-morning.jpg
add "Big Sur Nord"           WhiteSur-nord-light.png WhiteSur-nord-dark.png
add "Mojave Nord"            Mojave-nord-light.png Mojave-nord-dark.png
add "Monterey Nord"          Monterey-nord.png
echo '</wallpapers>' >> "$XML"
echo "Done. Open Settings > Appearance to pick a wallpaper."
