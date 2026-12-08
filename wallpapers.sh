#!/usr/bin/env bash
# Adds every macOS-style wallpaper from vinceliuice's projects (WhiteSur, MacTahoe,
# MacSequoia) to Settings > Appearance > Background, so you can switch between them there.
# - Light/dark pairs follow the system light/dark mode.
# - "Dynamic" versions change through the day (morning, day, evening, night) like macOS.
# - Any picture you put in ~/Pictures/Wallpapers/macOS is added too; name files
#   "<name>-light.jpg" + "<name>-dark.jpg" (or -day/-night) to make a light/dark pair.
# No sudo needed. Run again any time:  bash wallpapers.sh
set -u
W="$HOME/.cache/macos-theme-src"
DEST="$HOME/.local/share/backgrounds/macos"
DYN="$DEST/dynamic"
MINE="$HOME/Pictures/Wallpapers/macOS"
XML_DIR="$HOME/.local/share/gnome-background-properties"
mkdir -p "$W" "$DEST" "$DYN" "$MINE" "$XML_DIR"

clone() {  # clone <url> <dir> [only this path]
  if [ -d "$2/.git" ]; then
    git -C "$2" pull -q --ff-only || echo "  [!] could not update $2, using the copy already here"
  elif [ -n "${3:-}" ]; then
    git clone -q --depth=1 --filter=blob:none --sparse "$1" "$2" && git -C "$2" sparse-checkout set "$3"
  else
    git clone -q --depth=1 "$1" "$2"
  fi
}
echo "== Downloading wallpapers (only the first run downloads; later runs update) =="
clone https://github.com/vinceliuice/WhiteSur-wallpapers.git "$W/wallpapers"
clone https://github.com/vinceliuice/MacTahoe-gtk-theme.git "$W/MacTahoe-gtk-theme"
clone https://github.com/vinceliuice/MacSequoia-kde.git "$W/MacSequoia-kde" wallpapers/MacSequoia

cp "$W"/wallpapers/4k/*.jpg "$DEST/" 2>/dev/null
cp "$W"/wallpapers/Wallpaper-nord/*.png "$DEST/" 2>/dev/null
cp "$W"/MacTahoe-gtk-theme/wallpaper/*.jpeg "$DEST/" 2>/dev/null
SEQ="$W/MacSequoia-kde/wallpapers/MacSequoia/contents"
cp "$SEQ/images/3840x2160.jpg" "$DEST/Sequoia-light.jpg" 2>/dev/null
cp "$SEQ/images_dark/3840x2160.jpg" "$DEST/Sequoia-dark.jpg" 2>/dev/null

esc() { sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' <<<"$1"; }

XML="$XML_DIR/macos-wallpapers.xml"
{
  echo '<?xml version="1.0"?>'
  echo '<!DOCTYPE wallpapers SYSTEM "gnome-wp-list.dtd">'
  echo '<wallpapers>'
} > "$XML"
COUNT=0
entry() {  # entry <name> <file> [dark file]   (absolute paths)
  [ -f "$2" ] || return
  {
    echo '  <wallpaper deleted="false">'
    echo "    <name>$(esc "$1")</name>"
    echo "    <filename>$(esc "$2")</filename>"
    [ -n "${3:-}" ] && [ -f "$3" ] && echo "    <filename-dark>$(esc "$3")</filename-dark>"
    echo '    <options>zoom</options>'
    echo '    <shade_type>solid</shade_type>'
    echo '    <pcolor>#000000</pcolor>'
    echo '    <scolor>#000000</scolor>'
    echo '  </wallpaper>'
  } >> "$XML"
  COUNT=$((COUNT + 1))
  echo "  [OK] $1"
}
add() { entry "$1" "$DEST/$2" "${3:+$DEST/$3}"; }

# dynamic <name> <morning> <day> <night>: a GNOME slideshow that follows the time of day
# 07:00 morning, 08:00-10:00 fades to day, 17:00-20:00 fades to night, 05:00-07:00 back to morning
dynamic() {
  local m="$DEST/$2" d="$DEST/$3" n="$DEST/$4" out="$DYN/$(tr ' ' '-' <<<"$1").xml"
  [ -f "$m" ] && [ -f "$d" ] && [ -f "$n" ] || return
  st() { echo "  <static><duration>$1</duration><file>$(esc "$2")</file></static>"; }
  tr_() { echo "  <transition type=\"overlay\"><duration>$1</duration><from>$(esc "$2")</from><to>$(esc "$3")</to></transition>"; }
  {
    echo '<background>'
    echo '  <starttime><year>2020</year><month>1</month><day>1</day><hour>7</hour><minute>0</minute><second>0</second></starttime>'
    st 3600.0 "$m"; tr_ 7200.0 "$m" "$d"; st 25200.0 "$d"
    tr_ 10800.0 "$d" "$n"; st 32400.0 "$n"; tr_ 7200.0 "$n" "$m"
    echo '</background>'
  } > "$out"
  entry "$1" "$out"
}

echo "== Wallpapers (newest first) =="
add "macOS Tahoe"            MacTahoe-day.jpeg      MacTahoe-night.jpeg
add "macOS Sequoia"          Sequoia-light.jpg      Sequoia-dark.jpg
add "macOS Sonoma"           Sonoma-light.jpg       Sonoma-dark.jpg
add "macOS Ventura"          Ventura-light.jpg      Ventura-dark.jpg
add "macOS Monterey"         Monterey-light.jpg     Monterey-dark.jpg
add "macOS Monterey (color)" Monterey.jpg
add "macOS Monterey morning" Monterey-morning.jpg
add "macOS Big Sur"          WhiteSur-light.jpg     WhiteSur-dark.jpg
add "macOS Big Sur (color)"  WhiteSur.jpg
add "macOS Big Sur morning"  WhiteSur-morning.jpg
add "Big Sur Nord"           WhiteSur-nord-light.png WhiteSur-nord-dark.png
add "Mojave Nord"            Mojave-nord-light.png  Mojave-nord-dark.png
add "Monterey Nord"          Monterey-nord.png

echo "== Dynamic wallpapers (change with the time of day) =="
dynamic "macOS Tahoe Dynamic"    MacTahoe-day.jpeg    MacTahoe-day.jpeg  MacTahoe-night.jpeg
dynamic "macOS Sequoia Dynamic"  Sequoia-light.jpg    Sequoia-light.jpg  Sequoia-dark.jpg
dynamic "macOS Sonoma Dynamic"   Sonoma-light.jpg     Sonoma-light.jpg   Sonoma-dark.jpg
dynamic "macOS Ventura Dynamic"  Ventura-light.jpg    Ventura-light.jpg  Ventura-dark.jpg
dynamic "macOS Monterey Dynamic" Monterey-morning.jpg Monterey-light.jpg Monterey-dark.jpg
dynamic "macOS Big Sur Dynamic"  WhiteSur-morning.jpg WhiteSur-light.jpg WhiteSur-dark.jpg

echo "== Your own pictures from $MINE =="
shopt -s nullglob nocaseglob
for f in "$MINE"/*.{jpg,jpeg,png,webp}; do
  base="$(basename "${f%.*}")"
  # the dark half of a pair is added together with its light half
  if [[ "$base" =~ -(dark|night)$ ]]; then
    stem="${base%-*}"; pair=("$MINE/$stem"-light.* "$MINE/$stem"-day.*)
    [ ${#pair[@]} -gt 0 ] && continue
  fi
  dark=""
  if [[ "$base" =~ -(light|day)$ ]]; then
    stem="${base%-*}"
    for d in "$MINE/$stem"-dark.* "$MINE/$stem"-night.*; do dark="$d"; break; done
    base="$stem"
  fi
  entry "$(tr '_-' '  ' <<<"$base")" "$f" "$dark"
done
shopt -u nullglob nocaseglob

echo '</wallpapers>' >> "$XML"
echo "Done: $COUNT wallpapers. Open Settings > Appearance to pick one."
