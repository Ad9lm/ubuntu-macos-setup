#!/bin/bash
# Chrome-style tabs for the MacTahoe Firefox theme: tabs on top, shrinking widths,
# window buttons in the tab row. Restart Firefox afterwards.
D="$(cd "$(dirname "$0")" && pwd)"
done_any=0
for T in "$HOME/snap/firefox/common/.mozilla/firefox/firefox-themes" "$HOME/.mozilla/firefox/firefox-themes"; do
  [ -f "$T/customChrome.css" ] || continue
  cp "$D/chrome-tabs.css" "$T/chrome-tabs.css"
  # Traffic-light colours: the theme only styles buttons in the address bar row, so copy its
  # rules for the tab row (paths made relative to this folder)
  if [ -d "$T/MacTahoe/parts" ]; then
    cat "$T"/MacTahoe/parts/titlebutton-light.css "$T"/MacTahoe/parts/titlebutton-dark.css 2>/dev/null |
      sed -e 's/#nav-bar/#TabsToolbar/g' -e 's#\.\./titlebuttons/#MacTahoe/titlebuttons/#g' \
      > "$T/chrome-tabs-buttons.css"
  fi
  for f in chrome-tabs-buttons.css chrome-tabs.css; do
    grep -q "\"$f\"" "$T/customChrome.css" || \
      sed -i "1i @import \"$f\"; /* Chrome-style tabs (ubuntu-macos-setup) */" "$T/customChrome.css"
  done
  done_any=1
  echo "Chrome-style tabs set up in $T"
done
[ $done_any = 1 ] || echo "Firefox theme folder not found; install the MacTahoe Firefox theme first"

# New tab page: no big search box (search from the address bar instead)
for ini in "$HOME/snap/firefox/common/.mozilla/firefox/profiles.ini" "$HOME/.mozilla/firefox/profiles.ini"; do
  [ -f "$ini" ] || continue
  base="$(dirname "$ini")"
  grep '^Path=' "$ini" | cut -d= -f2- | while read -r p; do
    case "$p" in /*) prof="$p" ;; *) prof="$base/$p" ;; esac
    [ -d "$prof" ] || continue
    touch "$prof/user.js"
    grep -q 'activity-stream.showSearch' "$prof/user.js" || \
      echo 'user_pref("browser.newtabpage.activity-stream.showSearch", false);' >> "$prof/user.js"
    echo "New tab search box hidden in $prof"
  done
done
