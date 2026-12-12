#!/usr/bin/env python3
"""Live Text: select part of the screen and copy the text in it (English and Arabic).

Two ways in: the Text button in the screenshot tool (extension live-text@ubuntu-macos-setup,
which passes --file), or the Shift+Super+T shortcut (asks the screenshot portal).

Press the shortcut (Shift+Super+T), drag over the text in GNOME's screenshot tool and press
Enter or click the capture button. The text is copied to the clipboard and a notification shows
it. Uses the desktop screenshot portal (works on Wayland), Tesseract OCR and wl-copy. Nothing
stays running afterwards.
"""
import os
import random
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlparse

from gi.repository import Gio, GLib  # noqa: E402

LANGS = os.environ.get("LIVE_TEXT_LANGS", "ara+eng")  # Arabic first reads both correctly


def notify(title, body=""):
    subprocess.run(["notify-send", "--app-name=Live Text", "--icon=edit-paste-symbolic",
                    title, body],
                   check=False)


def take_screenshot():
    """Ask the portal for an interactive screenshot; return the file path or None."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    token = f"livetext{random.randint(0, 1 << 30)}"
    sender = bus.get_unique_name()[1:].replace(".", "_")
    handle = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
    loop = GLib.MainLoop()
    result = {}

    def on_response(_conn, _sender, _path, _iface, _signal, params):
        code, res = params.unpack()
        result["uri"] = res.get("uri") if code == 0 else None
        loop.quit()

    sub = bus.signal_subscribe("org.freedesktop.portal.Desktop", "org.freedesktop.portal.Request",
                               "Response", handle, None, Gio.DBusSignalFlags.NO_MATCH_RULE, on_response)
    bus.call_sync("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                  "org.freedesktop.portal.Screenshot", "Screenshot",
                  GLib.Variant("(sa{sv})", ("", {"handle_token": GLib.Variant("s", token),
                                                 "interactive": GLib.Variant("b", True)})),
                  None, Gio.DBusCallFlags.NONE, -1, None)
    GLib.timeout_add_seconds(300, loop.quit)
    loop.run()
    bus.signal_unsubscribe(sub)
    uri = result.get("uri")
    return unquote(urlparse(uri).path) if uri else None


def main():
    for tool in ("tesseract", "wl-copy"):
        if not shutil.which(tool):
            notify("Live Text needs setup", "Run live-text/install.sh")
            return 1
    from_file = len(sys.argv) == 3 and sys.argv[1] == "--file"
    shot = sys.argv[2] if from_file else take_screenshot()
    if not shot:
        return 0  # cancelled
    try:
        with tempfile.TemporaryDirectory() as tmp:
            # 2x upscale helps small UI text a lot; --psm 6 = a block of text
            big = os.path.join(tmp, "big.png")
            subprocess.run(["python3", "-c", PIL_SCALE, shot, big], check=False)
            src = big if os.path.exists(big) else shot
            out = subprocess.run(["tesseract", src, "-", "-l", LANGS, "--psm", "6"],
                                 capture_output=True, text=True, timeout=60).stdout
    finally:
        # this capture was only for reading text: drop the extension's temp file, and the copy
        # the portal saves into Pictures/Screenshots
        if (from_file and os.path.basename(shot).startswith("live-text-")) or \
                os.path.dirname(shot).endswith("Screenshots"):
            try:
                os.remove(shot)
            except OSError:
                pass
    text = "\n".join(line.rstrip() for line in out.splitlines()).strip()
    if not text:
        notify("No text found", "Try selecting a smaller area around the text")
        return 0
    subprocess.run(["wl-copy"], input=text, text=True, check=False)
    preview = text if len(text) < 160 else text[:157] + "…"
    notify("Text copied", preview)
    return 0


PIL_SCALE = """
import sys
try:
    from PIL import Image
    im = Image.open(sys.argv[1]).convert('L')
    im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
    im.save(sys.argv[2])
except Exception:
    pass
"""

if __name__ == "__main__":
    sys.exit(main())
