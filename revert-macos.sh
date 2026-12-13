#!/usr/bin/env bash
# Undo the macOS look: restore the original GNOME settings and the Ubuntu Dock.
# Run with: bash revert-macos.sh   (only the login-screen part asks for sudo). Log out and back in afterwards.
for e in dash-to-dock@micxgx.gmail.com blur-my-shell@aunetx user-theme@gnome-shell-extensions.gcampax.github.com \
         logomenu@aryan_k compiz-alike-magic-lamp-effect@hermes83.github.com just-perfection-desktop@just-perfection \
         rounded-window-corners@fxgn dynamic-music-pill@andbal dash2dock-lite@icedman.github.com \
         dynamic-island@ubuntu-macos-setup; do
  gnome-extensions disable "$e" 2>/dev/null
done
gnome-extensions enable ubuntu-dock@ubuntu.com 2>/dev/null
rm -f "$HOME/.config/gtk-4.0/gtk.css" "$HOME/.config/gtk-4.0/gtk-dark.css" "$HOME/.config/gtk-4.0/gtk-Light.css" "$HOME/.config/gtk-4.0/gtk-Dark.css"
rm -rf "$HOME/.config/gtk-4.0/assets" "$HOME/.config/gtk-4.0/windows-assets"
command -v flatpak >/dev/null && flatpak override --user --reset
command -v flatpak >/dev/null && for a in org.gnome.Showtime; do flatpak override --user --reset $a 2>/dev/null; done

# Apple-style app names/icons and the old Liquid Glass app (now a tile in the top-right menu)
BK="$HOME/.local/share/macos-setup-backup"
if [ -f "$BK/desktop-overrides.txt" ]; then
  sort -u "$BK/desktop-overrides.txt" | while read -r f; do rm -f "$HOME/.local/share/applications/$f"; done
  rm -f "$BK/desktop-overrides.txt"
fi
rm -f "$HOME/.local/share/applications/io.github.ubuntu_macos_setup.LiquidGlass.desktop"
rm -rf "$HOME/.local/share/liquid-glass"
rm -f "$HOME/.local/share/applications/io.github.ubuntu_macos_setup.Photos.desktop"
rm -rf "$HOME/.local/share/macos-photos-app"   # albums and favorites stay in ~/.local/share/macos-photos
rm -f "$HOME/.local/share/gnome-background-properties/macos-wallpapers.xml"

# Reset everything the scripts changed to defaults, then re-apply the saved originals on top
for k in gtk-theme icon-theme cursor-theme font-name document-font-name monospace-font-name color-scheme; do
  gsettings reset org.gnome.desktop.interface $k
done
gsettings reset org.gnome.desktop.wm.preferences button-layout
gsettings reset org.gnome.desktop.wm.preferences titlebar-font
gsettings reset org.gnome.desktop.background picture-uri
gsettings reset org.gnome.desktop.background picture-uri-dark
gsettings reset org.gnome.mutter workspaces-only-on-primary
for k in screen-brightness-up screen-brightness-down screen-brightness-cycle \
         screen-brightness-up-monitor screen-brightness-down-monitor screen-brightness-cycle-monitor; do
  gsettings reset org.gnome.shell.keybindings $k
done
gnome-extensions enable ubuntu-dock@ubuntu.com 2>/dev/null || true
gsettings reset org.gnome.desktop.background picture-options
dconf reset -f /org/gnome/shell/extensions/blur-my-shell/
B="$HOME/.config/pre-macos-dconf-backup.ini"
[ -f "$B" ] && dconf load / < "$B" && echo "Original GNOME settings restored from $B"

W="$HOME/.cache/macos-theme-src"
for SRC in "$W/MacTahoe-gtk-theme" "$W/gtk"; do
  [ -d "$SRC" ] && ( cd "$SRC" && ./tweaks.sh -f -r ) >/dev/null 2>&1 && echo "Firefox theme removed ($(basename "$SRC"))"
done
if [ -d "$W/gtk" ]; then
  echo "Restoring the original login screen (asks for your sudo password)..."
  ( cd "$W/gtk" && sudo ./tweaks.sh -g -r ) && echo "Login screen theme restored"
fi
echo "Done. Log out and back in."
