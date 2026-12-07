#!/usr/bin/env bash
# Undo the macOS look: restore the original GNOME settings and the Ubuntu Dock.
# Run with: bash revert-macos.sh   (no sudo needed). Log out and back in afterwards.
for e in dash-to-dock@micxgx.gmail.com blur-my-shell@aunetx user-theme@gnome-shell-extensions.gcampax.github.com \
         logomenu@aryan_k compiz-alike-magic-lamp-effect@hermes83.github.com just-perfection-desktop@just-perfection; do
  gnome-extensions disable "$e" 2>/dev/null
done
gnome-extensions enable ubuntu-dock@ubuntu.com 2>/dev/null
rm -f "$HOME/.config/gtk-4.0/gtk.css" "$HOME/.config/gtk-4.0/gtk-dark.css" "$HOME/.config/gtk-4.0/assets"
command -v flatpak >/dev/null && flatpak override --user --reset
# Reset everything Phase 3 changed to defaults, then re-apply the saved originals on top
for k in gtk-theme icon-theme cursor-theme font-name document-font-name monospace-font-name color-scheme; do
  gsettings reset org.gnome.desktop.interface $k
done
gsettings reset org.gnome.desktop.wm.preferences button-layout
gsettings reset org.gnome.desktop.wm.preferences titlebar-font
gsettings reset org.gnome.desktop.background picture-uri
gsettings reset org.gnome.desktop.background picture-uri-dark
gsettings reset org.gnome.desktop.background picture-options
B="$HOME/.config/pre-macos-dconf-backup.ini"
[ -f "$B" ] && dconf load / < "$B" && echo "Original GNOME settings restored from $B"
SRC="$HOME/.cache/macos-theme-src/gtk"
if [ -d "$SRC" ]; then
  ( cd "$SRC" && ./tweaks.sh -f -r ) && echo "Firefox theme removed"
  echo "Restoring the original login screen (asks for your sudo password)..."
  ( cd "$SRC" && sudo ./tweaks.sh -g -r ) && echo "Login screen theme restored"
fi
echo "Done. Log out and back in."
