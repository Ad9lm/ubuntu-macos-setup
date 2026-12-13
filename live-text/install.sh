#!/bin/bash
# Live Text: a Text button in the screenshot tool (Print Screen), or Shift+Super+T:
# select an area and its text (English + Arabic) is copied.
# Installs Tesseract OCR with English and Arabic, wl-clipboard, and the keyboard shortcut.
# Undo: bash live-text/install.sh --undo
set -e
D=$(cd "$(dirname "$0")" && pwd)
DEST=~/.local/share/live-text/live-text.py
KB=/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/live-text/
LIST=org.gnome.settings-daemon.plugins.media-keys

remove_binding() {
  cur=$(gsettings get $LIST custom-keybindings)
  new=$(python3 -c "import ast,sys; l=[x for x in ast.literal_eval(sys.argv[1].replace('@as ','')) if x!=sys.argv[2]]; print(l)" "$cur" "$KB")
  gsettings set $LIST custom-keybindings "$new"
}

if [ "$1" = "--undo" ]; then
  remove_binding; gnome-extensions disable live-text@ubuntu-macos-setup 2>/dev/null
  rm -rf ~/.local/share/live-text ~/.local/share/gnome-shell/extensions/live-text@ubuntu-macos-setup
  echo "Live Text removed"; exit 0
fi

sudo apt install -y tesseract-ocr tesseract-ocr-eng tesseract-ocr-ara wl-clipboard python3-numpy python3-pil \
  gstreamer1.0-plugins-good gstreamer1.0-plugins-bad >/dev/null  # OCR, word positions, mic in videos
install -Dm755 "$D/live-text.py" "$DEST"

# Text button inside the screenshot tool (Print Screen), next to photo and video
EXT=~/.local/share/gnome-shell/extensions/live-text@ubuntu-macos-setup
mkdir -p "$EXT"
cp "$D/../extensions/live-text@ubuntu-macos-setup/"{metadata.json,extension.js} "$EXT/"
gnome-extensions enable live-text@ubuntu-macos-setup 2>/dev/null || \
  gsettings set org.gnome.shell enabled-extensions "$(python3 -c "import ast,sys; l=ast.literal_eval(sys.argv[1].replace('@as ','')); l.append('live-text@ubuntu-macos-setup') if 'live-text@ubuntu-macos-setup' not in l else None; print(l)" "$(gsettings get org.gnome.shell enabled-extensions)")"
echo "  ✓ Text button and video sound added to the screenshot tool, mic chooser kept in the top-right menu (after logging out and in once)"

remove_binding
cur=$(gsettings get $LIST custom-keybindings)
new=$(python3 -c "import ast,sys; l=ast.literal_eval(sys.argv[1].replace('@as ','')); l.append(sys.argv[2]); print(l)" "$cur" "$KB")
gsettings set $LIST custom-keybindings "$new"
S="org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KB"
gsettings set "$S" name "Live Text (copy text from screen)"
gsettings set "$S" command "python3 $DEST"
gsettings set "$S" binding "<Shift><Super>t"
echo "  ✓ Live Text: press Shift+Super+T, select the text, it is copied"
