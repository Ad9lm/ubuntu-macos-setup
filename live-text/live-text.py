#!/usr/bin/env python3
"""Live Text: select part of the screen and copy the text in it (English and Arabic).

Ways in:
  --boxes PNG  used by the Text button in the screenshot tool (extension
               live-text@ubuntu-macos-setup): prints the words and their positions as JSON so
               the extension can highlight them while you drag, then deletes the picture.
  --file PNG   read all text in a picture and copy it.
  (nothing)    Shift+Super+T shortcut: asks the screenshot portal, then copies the text.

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


def find_boxes(path, strips=8):
    """Words with positions, fast: the picture is cut into strips at empty rows (never through a
    line of text) and the strips are read in parallel, one Tesseract thread each.
    Returns [[x, y, w, h, word, line_id], ...] in picture pixels, in reading order."""
    import json
    import numpy as np
    from PIL import Image

    im = Image.open(path).convert("L")
    a = np.asarray(im, dtype=np.int16)
    height = a.shape[0]
    strips = max(1, min(strips, height // 120))  # a small crop is read in one go
    blank = np.abs(a - np.median(a, axis=1, keepdims=True)).max(axis=1) < 24
    cuts = [0]
    for k in range(1, strips):
        target, cut = height * k // strips, None
        for d in range(height // (2 * strips)):
            for y in (target - d, target + d):
                if 0 < y < height and blank[y]:
                    cut = y
                    break
            if cut:
                break
        if cut and cut > cuts[-1] + 20:
            cuts.append(cut)
    cuts.append(height)

    tmp = tempfile.mkdtemp(prefix="live-text-")
    env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
    jobs = []
    for i, (y0, y1) in enumerate(zip(cuts, cuts[1:])):
        part = os.path.join(tmp, f"{i}.png")
        # 2x makes small screen fonts readable
        im.crop((0, y0, im.width, y1)).resize((im.width * 2, (y1 - y0) * 2)).save(part)
        jobs.append((i, y0, subprocess.Popen(["tesseract", part, "-", "-l", LANGS, "tsv"],
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                             env=env)))
    words = []
    for i, y0, proc in jobs:
        out = proc.communicate()[0].decode("utf-8", "replace")
        for row in out.splitlines()[1:]:
            f = row.split("\t")
            if len(f) < 12 or f[0] != "5" or not f[11].strip():
                continue
            if float(f[10]) < 30:  # low confidence: usually icons or noise
                continue
            left, top, w, h = (int(v) // 2 for v in f[6:10])
            words.append([left, top + y0, max(w, 1), max(h, 1), f[11].strip(),
                          f"{i}.{f[2]}.{f[3]}.{f[4]}"])
    shutil.rmtree(tmp, ignore_errors=True)
    return json.dumps(words, ensure_ascii=False)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--boxes":
        path = sys.argv[2]
        try:
            print(find_boxes(path))
        finally:
            if os.path.basename(path).startswith("live-text-"):
                os.unlink(path)
        return 0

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
