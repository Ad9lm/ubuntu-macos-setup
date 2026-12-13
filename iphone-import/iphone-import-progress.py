#!/usr/bin/env python3
"""Progress window for iPhone Import: percent, speed, time left, files and the file being copied.

iphone-import.py opens it and writes ~/.local/share/iphone-import/progress.json once a second;
this window only reads that file, so closing it does not stop the copy.
"""
import json
import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

PROGRESS = os.path.expanduser("~/.local/share/iphone-import/progress.json")

CSS = """
window.iphone-import { background: rgba(28, 28, 30, 0.92); border-radius: 22px; }
.ii-title { font-size: 15px; font-weight: 600; color: rgba(255,255,255,0.75); }
.ii-percent { font-size: 52px; font-weight: 700; color: white; }
.ii-big { font-size: 20px; font-weight: 600; color: white; }
.ii-small { font-size: 12px; color: rgba(235,235,245,0.6); }
.ii-file { font-size: 12px; color: rgba(235,235,245,0.45); }
.ii-card { background: rgba(255,255,255,0.07); border-radius: 14px; padding: 10px 14px;
           border: 1px solid rgba(255,255,255,0.08); }
.ii-warn { font-size: 12px; color: #ff9f0a; }
progressbar > trough { min-height: 12px; border-radius: 6px; background: rgba(255,255,255,0.12); }
progressbar > trough > progress { min-height: 12px; border-radius: 6px; background: #0a84ff; }
progressbar.done > trough > progress { background: #30d158; }
"""


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1000
    return str(n)


def duration(sec):
    sec = int(sec)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    if h:
        return f"{h} h {m} min"
    if m:
        return f"{m} min {s:02d} s"
    return f"{s} s"


def card(title):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
    box.add_css_class("ii-card")
    value = Gtk.Label(label="–", xalign=0)
    value.add_css_class("ii-big")
    label = Gtk.Label(label=title, xalign=0)
    label.add_css_class("ii-small")
    box.append(value)
    box.append(label)
    return box, value


class Win(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="iPhone Import", default_width=460, resizable=False)
        self.add_css_class("iphone-import")
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                       margin_top=22, margin_bottom=22, margin_start=22, margin_end=22)

        self.title = Gtk.Label(label="Copying from iPhone", xalign=0)
        self.title.add_css_class("ii-title")
        self.percent = Gtk.Label(label="0%", xalign=0)
        self.percent.add_css_class("ii-percent")
        self.bar = Gtk.ProgressBar()
        self.amount = Gtk.Label(label="", xalign=0)
        self.amount.add_css_class("ii-small")

        grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        c1, self.speed = card("speed")
        c2, self.left = card("time left")
        c3, self.files = card("files")
        c4, self.elapsed = card("time so far")
        grid.attach(c1, 0, 0, 1, 1)
        grid.attach(c2, 1, 0, 1, 1)
        grid.attach(c3, 0, 1, 1, 1)
        grid.attach(c4, 1, 1, 1, 1)

        self.current = Gtk.Label(label="", xalign=0, ellipsize=3)
        self.current.add_css_class("ii-file")
        self.link = Gtk.Label(label="", xalign=0, wrap=True)
        self.link.add_css_class("ii-warn")
        self.close_btn = Gtk.Button(label="Open folder", visible=False, halign=Gtk.Align.END)
        self.close_btn.add_css_class("suggested-action")
        self.close_btn.add_css_class("pill")
        self.close_btn.connect("clicked", self.open_folder)

        for w in (self.title, self.percent, self.bar, self.amount, grid, self.current, self.link,
                  self.close_btn):
            root.append(w)
        handle = Gtk.WindowHandle(child=root)
        self.set_content(handle)
        self.folder = os.path.expanduser("~/Videos/iPhone")
        GLib.timeout_add(1000, self.refresh)
        self.refresh()

    def open_folder(self, *_):
        Gtk.FileLauncher.new(Gio.File.new_for_path(self.folder)).launch(self, None, None)

    def refresh(self):
        try:
            p = json.load(open(PROGRESS))
        except (OSError, ValueError):
            return True
        total, done = p.get("total", 0), p.get("bytes", 0)
        frac = min(1.0, done / total) if total else 0
        self.percent.set_label(f"{int(frac * 100)}%")
        self.bar.set_fraction(frac)
        self.amount.set_label(f"{human(done)} of {human(total)}")
        self.speed.set_label(f"{human(p.get('rate', 0))}/s")
        self.files.set_label(f"{p.get('files', 0):,} / {p.get('count', 0):,}")
        self.elapsed.set_label(duration(p.get("elapsed", 0)))
        self.folder = p.get("folder", self.folder)
        state = p.get("state", "copying")
        if state == "copying":
            rate = p.get("rate", 0)
            self.left.set_label(duration((total - done) / rate) if rate > 0 else "–")
            self.current.set_label(p.get("current", ""))
        else:
            self.left.set_label("0 s")
            self.title.set_label(p.get("message", "Done"))
            self.current.set_label(p.get("where", ""))
            self.bar.add_css_class("done")
            self.close_btn.set_visible(True)
        speed = p.get("link")
        if speed and speed <= 480:
            self.link.set_label("Cable at USB 2 speed. A 10 Gbps USB-C cable in the Thunderbolt "
                                "port copies several times faster.")
        else:
            self.link.set_label("")
        return True


def main():
    app = Adw.Application(application_id="io.github.ubuntu_macos_setup.iPhoneImport")
    app.connect("activate", lambda a: Win(a).present())
    return app.run(sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())
