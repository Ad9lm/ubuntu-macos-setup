#!/usr/bin/env python3
"""Photos: a macOS-style photo and video library for GNOME.

It finds pictures and videos by itself (Pictures, Videos, Desktop, Downloads and
any plugged-in drive), sorts them by the date they were taken, and shows them as
Years, Months and All Photos, with Favorites, Videos, Selfies, Live Photos,
Panoramas, Screenshots, RAW, Hidden, Recently Deleted and your own albums.
Videos play inside the app, on the Intel GPU.
"""
import collections
import math
import os
import sys
import threading
import time
from datetime import datetime

# Hybrid laptops: decode video on the GPU that drives the screen (see phase5-tahoe.sh)
os.environ.setdefault("GST_PLUGIN_FEATURE_RANK",
                      "nvh264dec:NONE,nvh265dec:NONE,nvav1dec:NONE,nvvp8dec:NONE,nvvp9dec:NONE,nvmpegvideodec:NONE,"
                      "nvjpegdec:NONE")

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, GObject, Graphene, Gsk, Gtk  # noqa: E402

try:
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst  # noqa: E402
    Gst.init(None)
    HAVE_VIDEO = Gst.ElementFactory.find("gtk4paintablesink") is not None
except (ValueError, ImportError):
    Gst, HAVE_VIDEO = None, False

def offline_drives(db):
    """Drive folders (/run/media/USER/NAME/) that hold library items but are not connected now."""
    out = []
    for base in ("/run/media/", "/media/"):
        rows = db.execute("SELECT DISTINCT substr(path, 1, instr(substr(path, ?), '/') + ?) AS d "
                          "FROM items WHERE path LIKE ?", (len(base) + 1, len(base), base + "%")).fetchall()
        for (user_dir,) in rows:                        # /run/media/USER/
            sub = db.execute("SELECT DISTINCT substr(path, 1, instr(substr(path, ?), '/') + ?) "
                             "FROM items WHERE path LIKE ?",
                             (len(user_dir) + 1, len(user_dir), user_dir + "%")).fetchall()
            out += [d for (d,) in sub if d.endswith("/") and not os.path.isdir(d)]
    return out


def missing_text(path):
    """Why a file cannot be opened: on a drive that is not connected, or moved/deleted."""
    for base in ("/run/media/", "/media/"):
        if path.startswith(base):
            parts = path[len(base):].split("/")
            if len(parts) > 2:
                drive = os.path.join(base, parts[0], parts[1])
                if not os.path.isdir(drive):
                    return f"This file is on the drive \u201c{parts[1]}\u201d, which is not connected."
    return "This file was moved or deleted."


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import library as lib  # noqa: E402

# Thumbnail threads share Python's one lock with the UI: hand it back every 1 ms, not 5 ms,
# so a frame is never kept waiting behind them (smooth scrolling at 120-165 Hz)
sys.setswitchinterval(0.001)

APP_ID = "io.github.ubuntu_macos_setup.Photos"
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]

CSS = """
.ph-cell { background: alpha(currentColor, 0.06); }
.ph-cell picture { min-width: 1px; }
.ph-badge { color: white; font-size: 11px; font-weight: 600; text-shadow: 0 1px 2px rgba(0,0,0,.7);
            margin: 4px 6px; }
.ph-badge image { -gtk-icon-shadow: 0 1px 2px rgba(0,0,0,.7); }
gridview.ph-grid { background: transparent; padding: 0; border-spacing: 2px; }
gridview.ph-grid > child { padding: 0; margin: 0; border-radius: 0; min-width: 0; min-height: 0; }
gridview.ph-grid > child:selected { background: transparent; }
gridview.ph-grid > child:selected .ph-cell { outline: 3px solid @accent_bg_color; outline-offset: -3px; }
.ph-card { border-radius: 14px; background: #2c2c2e; }
.ph-card-title { color: white; font-size: 28px; font-weight: 800; text-shadow: 0 1px 6px rgba(0,0,0,.6);
                 margin: 16px 18px; }
.ph-card-sub { color: white; font-size: 13px; font-weight: 600; text-shadow: 0 1px 4px rgba(0,0,0,.6);
               margin: 0 18px 16px 18px; }
.ph-month .ph-card-title { font-size: 20px; }
flowbox.ph-cards > flowboxchild { padding: 6px; border-radius: 16px; }
.ph-viewer { background: @window_bg_color; }
.ph-osd { border-radius: 14px; padding: 6px 10px; }
.ph-footer { opacity: .65; font-weight: 600; margin: 18px; }
.ph-info row { min-height: 0; }
.ph-live { background: rgba(0,0,0,.35); color: white; border-radius: 6px; padding: 2px 8px;
           font-size: 11px; font-weight: 700; }
.ph-heading { font-size: 22px; font-weight: 800; }
.ph-speed { font-weight: 700; min-width: 44px; }
.ph-edit { border-radius: 18px; padding: 10px 14px; }
.ph-edit .ph-trim-time { font-weight: 600; }
"""


def to_texture(px):
    """Raw pixels from library.decode() -> Gdk.Texture (no image loader involved)."""
    if not px:
        return None
    w, h, stride, data, alpha = px
    fmt = Gdk.MemoryFormat.R8G8B8A8 if alpha else Gdk.MemoryFormat.R8G8B8
    return Gdk.MemoryTexture.new(w, h, fmt, GLib.Bytes.new(data), stride)


def fmt_duration(sec):
    sec = int(round(sec or 0))
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def fmt_size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024


def fmt_date(ts, with_time=True):
    d = datetime.fromtimestamp(ts or 0)
    s = f"{d.day} {MONTHS[d.month - 1]} {d.year}"
    return f"{s}  {d.strftime('%H:%M')}" if with_time else s


class Item(GObject.Object):
    __gtype_name__ = "PhItem"

    def __init__(self, row):
        super().__init__()
        self.row = dict(row)
        self.id = row["id"]

    def __getattr__(self, name):
        try:
            return self.__dict__["row"][name]
        except KeyError as e:
            raise AttributeError(name) from e


# Sidebar entries: (key, title, icon, SQL condition)
LIBRARY_WHERE = "deleted_at IS NULL AND hidden=0 AND live_part=0"
COLLECTIONS = [
    ("library", "Library", "image-x-generic-symbolic", LIBRARY_WHERE),
    ("favorites", "Favorites", "emblem-favorite-symbolic", LIBRARY_WHERE + " AND favorite=1"),
    ("recent", "Recently Saved", "document-open-recent-symbolic", LIBRARY_WHERE + " AND added > {recent}"),
]
MEDIA_TYPES = [
    ("videos", "Videos", "camera-video-symbolic", LIBRARY_WHERE + " AND kind='video'"),
    ("selfies", "Selfies", "avatar-default-symbolic", LIBRARY_WHERE + " AND front=1"),
    ("live", "Live Photos", "media-record-symbolic", LIBRARY_WHERE + " AND live_video IS NOT NULL"),
    ("panoramas", "Panoramas", "zoom-fit-best-symbolic",
     LIBRARY_WHERE + " AND kind='photo' AND width > 2.4 * height AND height > 0"),
    ("screenshots", "Screenshots", "camera-photo-symbolic", LIBRARY_WHERE + " AND screenshot=1"),
    ("raw", "RAW", "applications-graphics-symbolic",
     LIBRARY_WHERE + " AND ext IN ('dng','cr2','cr3','nef','arw','raf','orf','rw2')"),
    ("animated", "Animated", "media-playlist-repeat-symbolic", LIBRARY_WHERE + " AND ext='gif'"),
]
UTILITIES = [
    ("hidden", "Hidden", "view-conceal-symbolic", "deleted_at IS NULL AND hidden=1"),
    ("deleted", "Recently Deleted", "user-trash-symbolic", "deleted_at IS NOT NULL"),
]


class Photos(Adw.Application):
    def __init__(self):
        flags = Gio.ApplicationFlags.DEFAULT_FLAGS
        if os.environ.get("PHOTOS_SNAPSHOT"):  # test run next to the real window
            flags |= Gio.ApplicationFlags.NON_UNIQUE
        super().__init__(application_id=APP_ID, flags=flags)
        self.connect("activate", self.on_activate)

    def on_activate(self, app):
        win = self.get_active_window() or Window(self)
        win.present()


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Photos", default_width=1280, default_height=820)
        self.db = lib.connect()
        self.thumbs = lib.Thumbnailer()
        self.textures = {}            # item id -> Gdk.Texture (small LRU)
        self.full_cache = collections.OrderedDict()   # item id -> full-size Gdk.Texture (viewer)
        self.preloading = set()
        self.waiting = {}             # item id -> [Gtk.Picture] waiting for a thumbnail
        self.cell_size = 180
        self.mode = "all"             # years | months | all
        self.section = ("library", None)
        self.year_filter = None
        self.items = Gio.ListStore(item_type=Item)
        self.viewer_open = False
        self.album_rows = []

        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)  # above the MacTahoe user CSS

        self.toasts = Adw.ToastOverlay()
        self.nav = Adw.NavigationView()
        self.toasts.set_child(self.nav)
        self.set_content(self.toasts)

        self.split = Adw.NavigationSplitView(min_sidebar_width=210, max_sidebar_width=260)
        self.split.set_sidebar(self._build_sidebar())
        self.split.set_content(self._build_content())
        self.nav.add(Adw.NavigationPage(title="Photos", tag="main", child=self.split))

        self._actions()
        self.scanner = lib.Scanner(self.on_scan_progress, self.on_scan_done)
        self.sidebar.select_row(self._sidebar_rows[("smart", "library")])
        GLib.idle_add(self.scanner.start)
        GLib.timeout_add_seconds(3, lambda: self.prefill_thumbs() and False)

    # ================================================================ layout
    def _build_sidebar(self):
        self.sidebar = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["navigation-sidebar"])
        self.sidebar.set_header_func(self._sidebar_header)
        self.sidebar.connect("row-selected", self.on_sidebar_selected)
        self._sidebar_rows = {}
        for group, entries in (("Photos", COLLECTIONS), ("Media Types", MEDIA_TYPES), ("Utilities", UTILITIES)):
            for key, title, icon, _where in entries:
                self._add_sidebar_row(("smart", key), title, icon, group)
        self._albums_start = None
        self.refresh_albums()

        scroll = Gtk.ScrolledWindow(child=self.sidebar, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar(show_title=False)
        new_album = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New Album")
        new_album.connect("clicked", lambda *_: self.new_album())
        hb.pack_end(new_album)
        tv.add_top_bar(hb)
        tv.set_content(scroll)
        self.status = Gtk.Label(css_classes=["dim-label", "caption"], margin_top=6, margin_bottom=8,
                                wrap=True, justify=Gtk.Justification.CENTER)
        tv.add_bottom_bar(self.status)
        return Adw.NavigationPage(title="Photos", child=tv)

    def _add_sidebar_row(self, key, title, icon, group):
        box = Gtk.Box(spacing=10)
        box.append(Gtk.Image(icon_name=icon))
        box.append(Gtk.Label(label=title, xalign=0, hexpand=True, ellipsize=3))
        row = Gtk.ListBoxRow(child=box)
        row.key, row.group = key, group
        self.sidebar.append(row)
        self._sidebar_rows[key] = row
        return row

    @staticmethod
    def _sidebar_header(row, before):
        if before is None or before.group != row.group:
            row.set_header(Gtk.Label(label=row.group, xalign=0, css_classes=["dim-label", "caption-heading"],
                                     margin_start=12, margin_top=14 if before else 4, margin_bottom=4))
        else:
            row.set_header(None)

    def refresh_albums(self):
        for row in self.album_rows:
            self._sidebar_rows.pop(row.key, None)
            self.sidebar.remove(row)
        self.album_rows = []
        for a in self.db.execute("SELECT id, name FROM albums ORDER BY name COLLATE NOCASE"):
            row = self._add_sidebar_row(("album", a["id"]), a["name"], "folder-pictures-symbolic", "My Albums")
            gesture = Gtk.GestureClick(button=3)
            gesture.connect("pressed", lambda g, n, x, y, aid=a["id"], name=a["name"]: self.album_menu(g.get_widget(), aid, name))
            row.add_controller(gesture)
            self.album_rows.append(row)

    def _build_content(self):
        self.header = Adw.HeaderBar()
        self.title = Adw.WindowTitle(title="Library")
        self.header.set_title_widget(self.title)

        self.modes = Adw.ToggleGroup(css_classes=["round"])
        for name, label in (("years", "Years"), ("months", "Months"), ("all", "All Photos")):
            self.modes.add(Adw.Toggle(name=name, label=label))
        self.modes.set_active_name("all")
        self.modes.connect("notify::active-name", self.on_mode_changed)
        self.header.pack_start(self.modes)

        self.zoom = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 90, 360, 10)
        self.zoom.set_value(self.cell_size)
        self.zoom.set_size_request(110, -1)
        self.zoom.set_draw_value(False)
        self.zoom.set_tooltip_text("Thumbnail size")
        self.zoom.connect("value-changed", self.on_zoom)
        self.header.pack_end(self._menu_button())
        self.search = Gtk.SearchEntry(placeholder_text="Search", width_chars=16)
        self.search.connect("search-changed", lambda *_: self.filter.changed(Gtk.FilterChange.DIFFERENT))
        self.header.pack_end(self.search)
        self.header.pack_end(self.zoom)

        # All Photos grid
        self.filter = Gtk.CustomFilter.new(self._search_match)
        self.filtered = Gtk.FilterListModel(model=self.items, filter=self.filter)
        self.selection = Gtk.MultiSelection(model=self.filtered)
        self.grid = Gtk.GridView(model=self.selection, max_columns=8, min_columns=2, enable_rubberband=True,
                                 css_classes=["ph-grid"])
        self.grid.set_factory(self._cell_factory())
        self.grid.connect("activate", self.on_grid_activate)
        rc = Gtk.GestureClick(button=3)
        rc.connect("pressed", self.on_grid_right_click)
        self.grid.add_controller(rc)
        one = Gtk.GestureClick(button=1)        # one click opens, like Photos on iPhone/iPad
        one.connect("released", self.on_grid_click)
        self.grid.add_controller(one)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_grid_key)
        self.grid.add_controller(keys)
        self.grid_scroll = Gtk.ScrolledWindow(child=self.grid, vexpand=True)
        self.grid_scroll.get_vadjustment().connect("value-changed", self.on_grid_scrolled)
        self.grid_scroll.get_hadjustment().connect("changed", lambda *_: self._fit_columns())

        self.footer = Gtk.Label(css_classes=["ph-footer"])
        grid_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        grid_box.append(self.grid_scroll)
        grid_box.append(self.footer)

        # Years / Months cards
        self.cards = Gtk.FlowBox(homogeneous=True, selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1,
                                 max_children_per_line=6, column_spacing=4, row_spacing=4, css_classes=["ph-cards"],
                                 margin_start=14, margin_end=14, margin_top=10, margin_bottom=14,
                                 valign=Gtk.Align.START)
        self.cards.connect("child-activated", self.on_card_activated)
        cards_scroll = Gtk.ScrolledWindow(child=self.cards, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)

        self.empty = Adw.StatusPage(icon_name="image-x-generic-symbolic", title="No Photos",
                                    description="Pictures and videos from your Pictures, Videos, Desktop and Downloads "
                                                "folders and from plugged-in drives show up here by themselves.")
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(grid_box, "all")
        self.stack.add_named(cards_scroll, "cards")
        self.stack.add_named(self.empty, "empty")

        tv = Adw.ToolbarView()
        tv.add_top_bar(self.header)
        tv.set_content(self.stack)
        return Adw.NavigationPage(title="Library", child=tv)

    def _menu_button(self):
        menu = Gio.Menu()
        menu.append("Library Folders…", "win.folders")
        menu.append("Look for New Photos", "win.rescan")
        sec = Gio.Menu()
        sec.append("Keyboard Shortcuts", "win.shortcuts")
        sec.append("About Photos", "win.about")
        menu.append_section(None, sec)
        return Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu")

    # ================================================================ grid cells
    def _cell_factory(self):
        size = self.cell_size
        f = Gtk.SignalListItemFactory()

        def setup(_f, li):
            pic = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
            pic.set_size_request(size - 6, size - 6)
            ov = Gtk.Overlay(css_classes=["ph-cell"], child=pic)
            heart = Gtk.Image(icon_name="heart-filled-symbolic", pixel_size=14, css_classes=["ph-badge"],
                              halign=Gtk.Align.START, valign=Gtk.Align.END)
            right = Gtk.Label(css_classes=["ph-badge"], halign=Gtk.Align.END, valign=Gtk.Align.END)
            live = Gtk.Image(icon_name="media-record-symbolic", pixel_size=14, css_classes=["ph-badge"],
                             halign=Gtk.Align.START, valign=Gtk.Align.START)
            for w in (heart, right, live):
                ov.add_overlay(w)
            li.set_child(ov)
            li.widgets = (pic, heart, right, live)

        def bind(_f, li):
            it = li.get_item()
            pic, heart, right, live = li.widgets
            heart.set_visible(bool(it.favorite))
            live.set_visible(bool(it.live_video))
            if it.kind == "video":
                right.set_label(fmt_duration(it.duration))
            elif it.deleted_at:
                days = max(0, lib.TRASH_DAYS - int((time.time() - it.deleted_at) / 86400))
                right.set_label(f"{days} days")
            else:
                right.set_label("")
            right.set_visible(bool(right.get_label()))
            pic.item_id = it.id
            pic.position = li.get_position()
            self.set_thumb(pic, it)

        def unbind(_f, li):
            pic = li.widgets[0]
            pic.set_paintable(None)
            waiting = self.waiting.get(pic.item_id)
            if waiting and pic in waiting:
                waiting.remove(pic)
                if not waiting:
                    del self.waiting[pic.item_id]
            pic.item_id = None

        f.connect("setup", setup)
        f.connect("bind", bind)
        f.connect("unbind", unbind)
        return f

    def set_thumb(self, pic, it):
        tex = self.textures.get(it.id)
        if tex is not None:
            pic.set_paintable(tex)
            return
        pic.set_paintable(None)
        self.waiting.setdefault(it.id, []).append(pic)
        self.thumbs.request(it.id, it.path, it.kind, it.mtime, self._thumb_ready, self._thumb_wanted)

    def _thumb_wanted(self, item_id):
        # skip cells that scrolled away, and let an open photo load first
        return not self.viewer_open and any(getattr(p, "item_id", None) == item_id for p in self.waiting.get(item_id, ()))

    def _remember(self, item_id, tex):
        self.textures[item_id] = tex
        if len(self.textures) > 800:          # ~0.5 MB each: ~400 MB at most
            for k in list(self.textures)[:150]:
                del self.textures[k]

    def remember_full(self, item_id, tex):
        self.full_cache[item_id] = tex
        self.full_cache.move_to_end(item_id)
        while len(self.full_cache) > 8:         # up to ~8 screen-sized photos (~20 MB each)
            self.full_cache.popitem(last=False)

    def _thumb_ready(self, item_id, px):
        pics = self.waiting.pop(item_id, [])
        tex = to_texture(px)
        if tex is not None:
            self._remember(item_id, tex)
            for pic in pics:
                if getattr(pic, "item_id", None) == item_id and tex:
                    pic.set_paintable(tex)
        return False

    # ================================================================ data
    def _where(self):
        kind, key = self.section
        if kind == "album":
            return ("deleted_at IS NULL AND id IN (SELECT item_id FROM album_items WHERE album_id=?)", [key])
        for entries in (COLLECTIONS, MEDIA_TYPES, UTILITIES):
            for k, _t, _i, where in entries:
                if k == key:
                    return where.format(recent=time.time() - 30 * 86400), []
        return LIBRARY_WHERE, []

    def reload(self, keep_scroll=False):
        where, args = self._where()
        if self.year_filter is not None and self.mode == "all":
            start = time.mktime(datetime(self.year_filter, 1, 1).timetuple())
            end = time.mktime(datetime(self.year_filter + 1, 1, 1).timetuple())
            where += " AND taken >= ? AND taken < ?"
            args = args + [start, end]
        order = "deleted_at DESC" if self.section == ("smart", "deleted") else "taken ASC, id ASC"
        # photos on a drive that is not connected are hidden (they come back when it is plugged in;
        # their favorites and albums are kept)
        for drive in offline_drives(self.db):
            where = f"({where}) AND substr(path, 1, ?) != ?"
            args = args + [len(drive), drive]
        rows = self.db.execute(f"SELECT * FROM items WHERE {where} ORDER BY {order}", args).fetchall()
        key = (self.section, self.year_filter, [tuple(r) for r in rows])
        if keep_scroll and key == getattr(self, "_shown", None):
            return          # nothing changed (e.g. a rescan found nothing new): keep every cell as it is
        self._shown = key
        vadj = self.grid_scroll.get_vadjustment()
        pos = vadj.get_value()
        at_end = self.items.get_n_items() == 0 or self._near_end()
        self.items.splice(0, self.items.get_n_items(), [Item(r) for r in rows])
        photos = sum(1 for r in rows if r["kind"] == "photo")
        videos = len(rows) - photos
        parts = []
        if photos:
            parts.append(f"{photos:,} Photo" + ("s" if photos != 1 else ""))
        if videos:
            parts.append(f"{videos:,} Video" + ("s" if videos != 1 else ""))
        self.footer.set_label(", ".join(parts))
        self.update_view()
        if keep_scroll and not at_end:
            GLib.idle_add(lambda: vadj.set_value(pos) and False)
        if (not keep_scroll or at_end) and self.section != ("smart", "deleted"):
            GLib.idle_add(self.scroll_to_end)

    def scroll_to_end(self):
        """Newest photos are at the bottom, like Photos on a Mac: start there. The grid may not
        know its height yet, so keep the view pinned to the end until it settles."""
        n = self.filtered.get_n_items()
        if not n:
            return False
        self.grid.scroll_to(n - 1, Gtk.ListScrollFlags.NONE, None)
        self._pin_end = 12            # follow the end for the next ~1 s of layout changes
        GLib.timeout_add(80, self._keep_at_end)
        return False

    def _keep_at_end(self):
        if getattr(self, "_pin_end", 0) <= 0:
            return False
        self._pin_end -= 1
        adj = self.grid_scroll.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return self._pin_end > 0

    def _near_end(self):
        adj = self.grid_scroll.get_vadjustment()
        return adj.get_value() >= adj.get_upper() - adj.get_page_size() - 2 * self.cell_size

    def update_view(self):
        n = self.items.get_n_items()
        is_library = self.section == ("smart", "library")
        self.modes.set_visible(is_library)
        if n == 0:
            names = {"deleted": ("Recently Deleted is empty", "Deleted items stay here for 30 days."),
                     "favorites": ("No Favorites", "Press the heart or the . key on a photo to add it here."),
                     "hidden": ("No Hidden Items", "Hidden photos are kept here, out of your Library.")}
            title, desc = names.get(self.section[1], ("No Photos", self.empty.get_description()))
            self.empty.set_title(title)
            if self.section[1] in names:
                self.empty.set_description(desc)
            self.stack.set_visible_child_name("empty")
            return
        if is_library and self.mode in ("years", "months"):
            self.build_cards()
            self.stack.set_visible_child_name("cards")
        else:
            self.stack.set_visible_child_name("all")
        self.on_grid_scrolled()

    def _search_match(self, it):
        text = self.search.get_text().strip().lower() if hasattr(self, "search") else ""
        if not text:
            return True
        d = datetime.fromtimestamp(it.taken or 0)
        hay = " ".join([os.path.basename(it.path).lower(), (it.camera or "").lower(), str(d.year),
                        MONTHS[d.month - 1].lower(), it.kind, "favorite" if it.favorite else ""])
        return all(w in hay for w in text.split())

    # ================================================================ years / months
    def build_cards(self):
        while (c := self.cards.get_first_child()) is not None:
            self.cards.remove(c)
        groups = {}
        for i in range(self.items.get_n_items()):
            it = self.items.get_item(i)
            d = datetime.fromtimestamp(it.taken or 0)
            key = d.year if self.mode == "years" else (d.year, d.month)
            g = groups.setdefault(key, {"count": 0, "items": []})
            g["count"] += 1
            if it.kind == "photo" and not it.screenshot:
                g["items"].append(it)
            elif not g["items"] and len(g.setdefault("fallback", [])) < 1:
                g["fallback"].append(it)
        years = self.mode == "years"
        self.cards.set_min_children_per_line(2 if years else 3)
        self.cards.set_max_children_per_line(2 if years else 4)
        for key, g in sorted(groups.items()):
            pool = g["items"] or g.get("fallback", [])
            cover = pool[len(pool) // 2] if pool else None
            pic = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
            pic.set_size_request(200, 300 if years else 190)
            if cover:
                pic.item_id = cover.id
                self.set_thumb(pic, cover)
            title = str(key) if years else f"{MONTHS[key[1] - 1]} {key[0]}"
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.END)
            box.append(Gtk.Label(label=title, xalign=0, css_classes=["ph-card-title"]))
            box.append(Gtk.Label(label=f"{g['count']:,} item" + ("s" if g["count"] != 1 else ""), xalign=0,
                                 css_classes=["ph-card-sub"]))
            ov = Gtk.Overlay(child=pic, overflow=Gtk.Overflow.HIDDEN,
                             css_classes=["ph-card"] + ([] if years else ["ph-month"]))
            ov.add_overlay(box)
            child = Gtk.FlowBoxChild(child=ov)
            child.key = key
            self.cards.append(child)

    def on_card_activated(self, _box, child):
        key = child.key
        if self.mode == "years":
            self.year_filter = None
            self.modes.set_active_name("months")
            GLib.idle_add(self._scroll_cards_to, key)
        else:
            self.modes.set_active_name("all")
            GLib.idle_add(self._scroll_grid_to_month, *key)

    def _scroll_cards_to(self, year):
        c = self.cards.get_first_child()
        while c is not None:
            if isinstance(c.key, tuple) and c.key[0] == year:
                ok, rect = c.compute_bounds(self.cards)
                if ok:
                    self.cards.get_parent().get_vadjustment().set_value(rect.get_y())
                break
            c = c.get_next_sibling()
        return False

    def _scroll_grid_to_month(self, year, month):
        start = time.mktime(datetime(year, month, 1).timetuple())
        for i in range(self.filtered.get_n_items()):
            if (self.filtered.get_item(i).taken or 0) >= start:
                self.grid.scroll_to(i, Gtk.ListScrollFlags.NONE, None)
                break
        return False

    # ================================================================ events
    def on_sidebar_selected(self, _lb, row):
        if row is None or (row.key == self.section and self.items.get_n_items()):
            return          # presenting the window selects the same row again: nothing to do
        self.section = row.key
        self.year_filter = None
        title = row.get_child().get_last_child().get_label()
        self.title.set_title(title)
        self.selection.unselect_all()
        if row.key != ("smart", "library"):
            self.mode = "all"
        else:
            self.mode = self.modes.get_active_name() or "all"
        self.split.set_show_content(True)
        if self.grid.get_width() == 0:
            # Before the grid has a size it would build ~1,300 cells and ask for all their
            # thumbnails; load on the first frame after it is laid out, so only what shows is made.
            if not getattr(self, "_load_waiting", False):
                self._load_waiting = True
                self.grid.add_tick_callback(self._first_load)
            return
        self.reload()

    def _first_load(self, grid, _clock):
        if grid.get_width() == 0:
            return True
        self._load_waiting = False
        self.reload()
        return False

    def on_mode_changed(self, *_):
        self.mode = self.modes.get_active_name() or "all"
        self.update_view()
        if self.mode == "all":
            GLib.idle_add(self.scroll_to_end)

    def on_zoom(self, scale):
        size = int(scale.get_value())
        if abs(size - self.cell_size) < 10:
            return
        self.cell_size = size
        self._fit_columns()
        self.grid.set_factory(self._cell_factory())

    def _fit_columns(self):
        """GridView keeps about max_columns × 30 cells alive (each one asks for its thumbnail),
        so max_columns is kept to what really fits: 5 columns → ~150 cells, not 1,281."""
        width = self.grid_scroll.get_hadjustment().get_page_size() or self.grid_scroll.get_width()
        if width <= 0:
            return
        cols = max(2, int(width) // max(1, self.cell_size - 4))
        if cols != self.grid.get_max_columns():
            self.grid.set_max_columns(cols)

    def on_grid_scrolled(self, *_):
        """Show the date range of what is on screen in the title, like macOS."""
        self.thumbs.hold_background()
        n = self.filtered.get_n_items()
        if n == 0 or self.stack.get_visible_child_name() != "all":
            self.title.set_subtitle("")
            return
        adj = self.grid_scroll.get_vadjustment()
        width = max(1, self.grid.get_width())
        cols = max(1, width // (self.cell_size + 2))
        row_h = max(1, adj.get_upper() / max(1, (n + cols - 1) // cols))
        first = min(n - 1, int(adj.get_value() / row_h) * cols)
        last = min(n - 1, int((adj.get_value() + adj.get_page_size()) / row_h) * cols + cols - 1)
        a = datetime.fromtimestamp(self.filtered.get_item(first).taken or 0)
        b = datetime.fromtimestamp(self.filtered.get_item(last).taken or 0)
        if (a.year, a.month) == (b.year, b.month):
            sub = f"{MONTHS[a.month - 1]} {a.year}"
        elif a.year == b.year:
            sub = f"{MONTHS[a.month - 1][:3]} – {MONTHS[b.month - 1][:3]} {a.year}"
        else:
            sub = f"{MONTHS[a.month - 1][:3]} {a.year} – {MONTHS[b.month - 1][:3]} {b.year}"
        self.title.set_subtitle(sub)

    def selected_items(self):
        bits = self.selection.get_selection()
        return [self.filtered.get_item(bits.get_nth(i)) for i in range(bits.get_size())]

    def on_grid_activate(self, _grid, pos):
        if not getattr(self, "_just_opened", False):
            self.open_viewer(pos)

    def on_grid_click(self, gesture, n_press, x, y):
        mods = gesture.get_current_event_state()
        if n_press != 1 or mods & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK):
            return          # Ctrl/Shift click = select several
        w = self.grid.pick(x, y, Gtk.PickFlags.DEFAULT)
        while w is not None and w is not self.grid:
            if isinstance(w, Gtk.Overlay) and hasattr(w.get_child(), "position"):
                w = w.get_child()
            if hasattr(w, "position"):
                break
            w = w.get_parent()
        if w is None or not hasattr(w, "position"):
            return
        pos = w.position
        if 0 <= pos < self.filtered.get_n_items() and self.filtered.get_item(pos).id == w.item_id:
            self._just_opened = True          # the double click that follows must not open it twice
            GLib.timeout_add(500, lambda: setattr(self, "_just_opened", False) or False)
            self.open_viewer(pos)

    def on_grid_key(self, _ctl, keyval, _code, state):
        items = self.selected_items()
        if not items:
            return False
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            self.delete_items(items)
            return True
        if keyval == Gdk.KEY_period:
            self.set_favorite(items, not all(i.favorite for i in items))
            return True
        if keyval == Gdk.KEY_space:
            self.open_viewer(self.selection.get_selection().get_nth(0))
            return True
        if keyval in (Gdk.KEY_c, Gdk.KEY_C) and state & Gdk.ModifierType.CONTROL_MASK:
            self.copy_to_clipboard(items)
            return True
        return False

    def on_grid_right_click(self, gesture, _n, x, y):
        target = self.grid.pick(x, y, Gtk.PickFlags.DEFAULT)
        while target is not None and target.get_parent() is not self.grid:
            target = target.get_parent()
        if target is not None:
            # select the item under the pointer if it is not part of the selection
            idx = self._index_of_cell(target)
            if idx is not None and not self.selection.is_selected(idx):
                self.selection.select_item(idx, True)
        items = self.selected_items()
        if not items:
            return
        self.popup_menu(self.grid, x, y, items)

    def _index_of_cell(self, cell):
        ov = cell.get_first_child()
        pic = ov.get_child() if isinstance(ov, Gtk.Overlay) else None
        item_id = getattr(pic, "item_id", None)
        for i in range(self.filtered.get_n_items()):
            if self.filtered.get_item(i).id == item_id:
                return i
        return None

    def popup_menu(self, widget, x, y, items):
        menu = Gio.Menu()
        if self.section == ("smart", "deleted"):
            menu.append("Recover", "win.recover")
            menu.append("Delete Permanently…", "win.delete-forever")
        else:
            fav = all(i.favorite for i in items)
            menu.append("Unfavorite" if fav else "Favorite", "win.favorite")
            albums = Gio.Menu()
            albums.append("New Album…", "win.album-new")
            for a in self.db.execute("SELECT id, name FROM albums ORDER BY name COLLATE NOCASE"):
                albums.append(a["name"], f"win.album-add({a['id']})")
            menu.append_submenu("Add to", albums)
            if self.section[0] == "album":
                menu.append("Remove from Album", "win.album-remove")
            hidden = all(i.hidden for i in items)
            menu.append("Unhide" if hidden else "Hide", "win.hide")
            sc = Gio.Menu()
            sc.append("Copy", "win.copy")
            sc.append("Copy to…", "win.copy-to")
            menu.append_section(None, sc)
            if len(items) == 1:
                s2 = Gio.Menu()
                s2.append("Open With…", "win.open-with")
                s2.append("Show in Files", "win.show-in-files")
                if items[0].kind == "photo":
                    s2.append("Set as Wallpaper", "win.wallpaper")
                menu.append_section(None, s2)
            s3 = Gio.Menu()
            n = len(items)
            s3.append(f"Delete {n} Items" if n > 1 else "Delete", "win.delete")
            menu.append_section(None, s3)
        self._menu_items = items
        pop = Gtk.PopoverMenu(menu_model=menu, has_arrow=False, halign=Gtk.Align.START)
        pop.set_parent(widget)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        pop.connect("closed", lambda p: (GLib.idle_add(p.unparent),
                                         GLib.timeout_add(300, self._forget_menu_items, items)))
        pop.popup()

    def _forget_menu_items(self, items):
        if getattr(self, "_menu_items", None) is items:     # the menu closed without an action
            self._menu_items = None
        return False

    def album_menu(self, widget, album_id, name):
        menu = Gio.Menu()
        menu.append("Rename Album…", f"win.album-rename({album_id})")
        menu.append("Delete Album", f"win.album-delete({album_id})")
        pop = Gtk.PopoverMenu(menu_model=menu, has_arrow=True)
        pop.set_parent(widget)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        pop.popup()

    # ================================================================ actions
    def _actions(self):
        def add(name, fn, param=None):
            a = Gio.SimpleAction.new(name, GLib.VariantType.new(param) if param else None)
            a.connect("activate", fn)
            self.add_action(a)
        items = lambda: getattr(self, "_menu_items", None) or self.selected_items()  # noqa: E731
        add("favorite", lambda *_: self.set_favorite(items(), not all(i.favorite for i in items())))
        add("hide", lambda *_: self.set_hidden(items(), not all(i.hidden for i in items())))
        add("delete", lambda *_: self.delete_items(items()))
        add("recover", lambda *_: self.recover(items()))
        add("delete-forever", lambda *_: self.delete_forever(items()))
        add("album-new", lambda *_: self.new_album(items()))
        add("album-add", lambda _a, v: self.add_to_album(v.get_int64(), items()), "x")
        add("album-remove", lambda *_: self.remove_from_album(items()))
        add("album-rename", lambda _a, v: self.rename_album(v.get_int64()), "x")
        add("album-delete", lambda _a, v: self.delete_album(v.get_int64()), "x")
        add("open-with", lambda *_: self.open_with(items()[0]))
        add("show-in-files", lambda *_: self.show_in_files(items()[0]))
        add("wallpaper", lambda *_: self.set_wallpaper(items()[0]))
        add("copy", lambda *_: self.copy_to_clipboard(items()))
        add("copy-to", lambda *_: self.copy_to(items()))
        add("rescan", lambda *_: self.scanner.start())
        add("folders", lambda *_: self.show_folders())
        add("about", lambda *_: Adw.AboutDialog(application_name="Photos", application_icon="photos",
                                                developer_name="ubuntu-macos-setup", version="1.0",
                                                comments="A macOS-style photo and video library.").present(self))
        add("shortcuts", lambda *_: self.show_shortcuts())
        app = self.get_application()
        app.set_accels_for_action("win.rescan", ["<Control>r"])
        app.set_accels_for_action("win.album-new", ["<Control><Shift>n"])
        app.set_accels_for_action("win.copy-to", ["<Control><Shift>e"])

    def _update(self, items, sql, args=()):
        ids = [i.id for i in items]
        if not ids:
            return
        self.db.execute(f"UPDATE items SET {sql} WHERE id IN ({','.join('?' * len(ids))})", list(args) + ids)
        self.db.commit()
        self._menu_items = None
        self.reload(keep_scroll=True)

    def set_favorite(self, items, on):
        self._update(items, "favorite=?", [int(on)])

    def set_hidden(self, items, on):
        self._update(items, "hidden=?", [int(on)])
        self.toast(f"{len(items)} item{'s' if len(items) != 1 else ''} {'hidden' if on else 'unhidden'}")

    def delete_items(self, items):
        self._update(items, "deleted_at=?", [time.time()])
        t = Adw.Toast(title=f"Moved {len(items)} item{'s' if len(items) != 1 else ''} to Recently Deleted",
                      button_label="Undo")
        t.connect("button-clicked", lambda *_: self._update(items, "deleted_at=NULL"))
        self.toasts.add_toast(t)

    def recover(self, items):
        self._update(items, "deleted_at=NULL")
        self.toast("Recovered")

    def delete_forever(self, items):
        d = Adw.AlertDialog(heading=f"Delete {len(items)} item{'s' if len(items) != 1 else ''}?",
                            body="The files are moved to the system Trash, where you can still restore them.")
        d.add_response("cancel", "Cancel")
        d.add_response("delete", "Delete")
        d.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def done(_d, resp):
            if resp != "delete":
                return
            failed = 0
            for it in items:
                try:
                    Gio.File.new_for_path(it.path).trash(None)
                except GLib.Error as e:
                    if not e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_FOUND):
                        failed += 1
                        continue
                self.db.execute("DELETE FROM album_items WHERE item_id=?", (it.id,))
                self.db.execute("DELETE FROM items WHERE id=?", (it.id,))
            self.db.commit()
            if failed:
                self.toast(f"{failed} item{'s' if failed != 1 else ''} could not be moved to the Trash "
                           "(read-only drive or no permission)")
            self.reload(keep_scroll=True)
        d.connect("response", done)
        d.present(self)

    def _ask_name(self, heading, initial, callback):
        d = Adw.AlertDialog(heading=heading)
        entry = Gtk.Entry(text=initial, activates_default=True)
        d.set_extra_child(entry)
        d.add_response("cancel", "Cancel")
        d.add_response("ok", "OK")
        d.set_default_response("ok")
        d.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        d.connect("response", lambda _d, r: r == "ok" and entry.get_text().strip() and callback(entry.get_text().strip()))
        d.present(self)
        entry.grab_focus()

    def new_album(self, items=None):
        def create(name):
            cur = self.db.execute("INSERT INTO albums (name, created) VALUES (?, ?)", (name, time.time()))
            self.db.commit()
            if items:
                self.add_to_album(cur.lastrowid, items, quiet=True)
            self.refresh_albums()
            self.toast(f"Album “{name}” created")
        self._ask_name("New Album", "Untitled Album", create)

    def add_to_album(self, album_id, items, quiet=False):
        now = time.time()
        self.db.executemany("INSERT OR IGNORE INTO album_items (album_id, item_id, added) VALUES (?,?,?)",
                            [(album_id, i.id, now) for i in items])
        self.db.commit()
        self._menu_items = None
        if not quiet:
            name = self.db.execute("SELECT name FROM albums WHERE id=?", (album_id,)).fetchone()["name"]
            self.toast(f"Added to “{name}”")

    def remove_from_album(self, items):
        aid = self.section[1]
        self.db.executemany("DELETE FROM album_items WHERE album_id=? AND item_id=?", [(aid, i.id) for i in items])
        self.db.commit()
        self._menu_items = None
        self.reload(keep_scroll=True)

    def rename_album(self, album_id):
        old = self.db.execute("SELECT name FROM albums WHERE id=?", (album_id,)).fetchone()["name"]

        def rename(name):
            self.db.execute("UPDATE albums SET name=? WHERE id=?", (name, album_id))
            self.db.commit()
            self.refresh_albums()
        self._ask_name("Rename Album", old, rename)

    def delete_album(self, album_id):
        self.db.execute("DELETE FROM album_items WHERE album_id=?", (album_id,))
        self.db.execute("DELETE FROM albums WHERE id=?", (album_id,))
        self.db.commit()
        if self.section == ("album", album_id):
            self.sidebar.select_row(self._sidebar_rows[("smart", "library")])
        self.refresh_albums()
        self.toast("Album deleted (the photos are still in your Library)")

    def open_with(self, it):
        launcher = Gtk.FileLauncher(file=Gio.File.new_for_path(it.path), always_ask=True)
        launcher.launch(self, None, None)

    def show_in_files(self, it):
        Gtk.FileLauncher(file=Gio.File.new_for_path(it.path)).open_containing_folder(self, None, None)

    def set_wallpaper(self, it):
        s = Gio.Settings.new("org.gnome.desktop.background")
        uri = Gio.File.new_for_path(it.path).get_uri()
        s.set_string("picture-uri", uri)
        s.set_string("picture-uri-dark", uri)
        self.toast("Wallpaper set")

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=2))

    # ================================================================ copy out
    @staticmethod
    def _files_of(items):
        """The files behind the items, with a Live Photo's video next to its photo."""
        paths = []
        for it in items:
            for p in (it.path, it.live_video):
                if p and p not in paths and os.path.exists(p):
                    paths.append(p)
        return paths

    def copy_to_clipboard(self, items):
        self._menu_items = None
        paths = self._files_of(items)
        if not paths:
            return
        files = [Gio.File.new_for_path(p) for p in paths]
        gnome = ("copy\n" + "\n".join(f.get_uri() for f in files)).encode()
        self.get_clipboard().set_content(Gdk.ContentProvider.new_union([
            Gdk.ContentProvider.new_for_value(Gdk.FileList.new_from_list(files)),
            Gdk.ContentProvider.new_for_bytes("x-special/gnome-copied-files", GLib.Bytes.new(gnome))]))
        n = len(items)
        self.toast(f"Copied {n} item{'s' if n != 1 else ''}: paste in Files")

    def copy_to(self, items):
        """Copy the original files into a folder the user picks; the library is not changed."""
        self._menu_items = None
        paths = self._files_of(items)
        if not paths:
            return
        n = len(items)
        fd = Gtk.FileDialog(title=f"Copy {n} Item{'s' if n != 1 else ''} to Folder", accept_label="Copy")
        last = getattr(self, "_copy_folder", None) or GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
        if last and os.path.isdir(last):
            fd.set_initial_folder(Gio.File.new_for_path(last))

        def chosen(dlg, res):
            try:
                folder = dlg.select_folder_finish(res).get_path()
            except GLib.Error:
                return
            if not folder:
                return
            self._copy_folder = folder

            def progress(i, total):
                GLib.idle_add(self.status.set_label, f"Copying {i + 1:,} of {total:,}…")

            def work():
                copied, failed = lib.copy_files(paths, folder, progress)
                GLib.idle_add(finished, copied, failed)

            def finished(copied, failed):
                self.status.set_label("")
                name = os.path.basename(folder.rstrip("/")) or folder
                text = f"Copied {len(copied)} file{'s' if len(copied) != 1 else ''} to “{name}”"
                if failed:
                    text += f" ({len(failed)} could not be copied)"
                t = Adw.Toast(title=text, button_label="Show", timeout=4)
                t.connect("button-clicked", lambda *_: Gtk.FileLauncher(
                    file=Gio.File.new_for_path(copied[0] if copied else folder)).open_containing_folder(self, None, None))
                self.toasts.add_toast(t)
                return False
            threading.Thread(target=work, daemon=True).start()
        fd.select_folder(self, None, chosen)

    def show_shortcuts(self):
        rows = [("Open photo", "Double-click / Space"), ("Next / previous", "→ / ←"), ("Favorite", "."),
                ("Info", "i"), ("Delete", "Delete"), ("Back to library", "Esc"), ("Play / pause video", "Space"),
                ("Zoom photo", "Ctrl + scroll / double-click"), ("Copy (paste in Files)", "Ctrl+C"),
                ("Copy to a folder", "Ctrl+Shift+E"), ("Trim video", "Edit"), ("Look for new photos", "Ctrl+R"),
                ("New album", "Ctrl+Shift+N")]
        d = Adw.PreferencesDialog(title="Keyboard Shortcuts")
        page = Adw.PreferencesPage()
        g = Adw.PreferencesGroup()
        for a, b in rows:
            r = Adw.ActionRow(title=a)
            r.add_suffix(Gtk.Label(label=b, css_classes=["dim-label"]))
            g.add(r)
        page.add(g)
        d.add(page)
        d.present(self)

    # ================================================================ folders
    def show_folders(self):
        cfg = lib.load_config()
        d = Adw.PreferencesDialog(title="Library Folders")
        page = Adw.PreferencesPage()
        d.add(page)
        g = Adw.PreferencesGroup(title="Folders", description="Photos and videos in these folders show up by themselves.")
        page.add(g)
        ext = Adw.SwitchRow(title="Plugged-in drives", subtitle="Also look on USB and external drives",
                            active=cfg.get("external_drives", True))
        g2 = Adw.PreferencesGroup(title="Skipped folders")
        page.add(g2)

        def save_and_rescan():
            lib.save_config(cfg)
            self.scanner.start()

        def rebuild():
            for grp, key in ((g, "folders"), (g2, "excluded")):
                for row in list(getattr(grp, "_rows", [])):
                    grp.remove(row)
                grp._rows = []
                for p in cfg.get(key, []):
                    row = Adw.ActionRow(title=os.path.basename(p) or p, subtitle=p)
                    rm = Gtk.Button(icon_name="list-remove-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"])
                    rm.connect("clicked", lambda _b, p=p, key=key: (cfg[key].remove(p), rebuild(), save_and_rescan()))
                    row.add_suffix(rm)
                    grp.add(row)
                    grp._rows.append(row)
                add = Adw.ButtonRow(title="Add Folder…" if key == "folders" else "Skip a Folder…",
                                    start_icon_name="list-add-symbolic")
                add.connect("activated", lambda _r, key=key: pick(key))
                grp.add(add)
                grp._rows.append(add)
            if ext.get_parent() is None:
                g.add(ext)

        def pick(key):
            fd = Gtk.FileDialog(title="Choose a Folder")

            def done(dlg, res):
                try:
                    f = dlg.select_folder_finish(res)
                except GLib.Error:
                    return
                path = f.get_path()
                if path and path not in cfg.setdefault(key, []):
                    cfg[key].append(path)
                    rebuild()
                    save_and_rescan()
            fd.select_folder(self, None, done)

        ext.connect("notify::active", lambda r, _p: (cfg.__setitem__("external_drives", r.get_active()), save_and_rescan()))
        rebuild()
        d.present(self)

    # ================================================================ scanning
    def on_scan_progress(self, count, meta):
        self.status.set_label(f"Reading details… {count:,}" if meta else f"Looking for photos… {count:,} found")
        if not meta and self.items.get_n_items() == 0 and count:
            self.reload()
        return False

    def on_scan_done(self):
        self.status.set_label("")
        self.textures.clear()
        self.reload(keep_scroll=self.items.get_n_items() > 0)
        self.prefill_thumbs()
        return False

    def prefill_thumbs(self):
        """Make every missing thumbnail in the background, newest first, at low priority."""
        rows = self.db.execute("SELECT id, path, kind, mtime FROM items WHERE deleted_at IS NULL "
                               "ORDER BY taken DESC, id DESC").fetchall()
        offline = tuple(offline_drives(self.db))
        jobs = [(r["id"], r["path"], r["kind"], r["mtime"]) for r in rows
                if not (offline and r["path"].startswith(offline))]
        threading.Thread(target=self.thumbs.prefill, args=(jobs,), daemon=True).start()

    # ================================================================ viewer
    def open_viewer(self, pos):
        items = [self.filtered.get_item(i) for i in range(self.filtered.get_n_items())]
        if not items:
            return
        viewer = Viewer(self, items, pos)
        self.viewer_open = True
        viewer.connect("hidden", lambda *_: self._viewer_closed())
        self.nav.push(viewer)

    def _viewer_closed(self):
        self.viewer_open = False
        # cells that were skipped while the photo was open: ask again
        wanted = set(self.waiting)
        if not wanted:
            return
        for i in range(self.filtered.get_n_items()):
            it = self.filtered.get_item(i)
            if it.id in wanted:
                self.thumbs.request(it.id, it.path, it.kind, it.mtime, self._thumb_ready, self._thumb_wanted)


SPEEDS = ("0.5", "1", "1.25", "1.5", "2")
MIN_CLIP = 0.5                    # shortest clip the trim handles allow, in seconds


def _rgba(r, g, b, a=1.0):
    c = Gdk.RGBA()
    c.red, c.green, c.blue, c.alpha = r, g, b, a
    return c


def _grect(x, y, w, h):
    r = Graphene.Rect()          # keep the object: init() returns a borrowed pointer
    r.init(x, y, w, h)
    return r


def _rounded(rect, radius):
    rr = Gsk.RoundedRect()
    rr.init_from_rect(rect, radius)
    return rr


class _TrimArea(Gtk.Widget):
    """Drawn with GtkSnapshot (no cairo bindings needed); the bar does the drawing."""
    __gtype_name__ = "PhTrimArea"

    def __init__(self, bar):
        super().__init__(hexpand=True, vexpand=True)
        self.bar = bar

    def do_snapshot(self, snap):
        self.bar.draw(snap, self.get_width(), self.get_height())


class TrimBar(Gtk.Overlay):
    """Filmstrip with a yellow frame whose ends are dragged to trim, like Photos on a Mac.
    Dragging inside the frame moves the white playhead."""
    HW = 16                       # width of a handle

    def __init__(self, on_handle, on_scrub, on_release):
        super().__init__(hexpand=True, height_request=58, overflow=Gtk.Overflow.HIDDEN)
        self.on_handle, self.on_scrub, self.on_release = on_handle, on_scrub, on_release
        self.strip = Gtk.Box(homogeneous=True, margin_start=self.HW, margin_end=self.HW, margin_top=4,
                             margin_bottom=4, overflow=Gtk.Overflow.HIDDEN)
        self.set_child(self.strip)
        self.area = _TrimArea(self)
        self.add_overlay(self.area)
        self.duration, self.start, self.end, self.pos = 1.0, 0.0, 1.0, 0.0
        self.grab = None
        self.frames = []
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._begin)
        drag.connect("drag-update", self._update)
        drag.connect("drag-end", self._end)
        self.area.add_controller(drag)
        hover = Gtk.EventControllerMotion()
        hover.connect("motion", lambda _c, x, _y: self.area.set_cursor_from_name(
            "ew-resize" if self._handle_at(x) else "pointer"))
        self.area.add_controller(hover)

    def set_frames(self, count):
        while (c := self.strip.get_first_child()) is not None:
            self.strip.remove(c)
        self.frames = [Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True, hexpand=True)
                       for _ in range(count)]
        for f in self.frames:
            self.strip.append(f)

    def x_of(self, t):
        w = max(1, self.get_width() - 2 * self.HW)
        return self.HW + w * min(1, max(0, t / max(0.001, self.duration)))

    def t_of(self, x):
        w = max(1, self.get_width() - 2 * self.HW)
        return min(self.duration, max(0, (x - self.HW) / w * self.duration))

    def _handle_at(self, x):
        xs, xe = self.x_of(self.start) - self.HW / 2, self.x_of(self.end) + self.HW / 2
        ds, de = abs(x - xs), abs(x - xe)
        if min(ds, de) > self.HW * 1.2:
            return None
        return "start" if ds < de or (ds == de and x < xs) else "end"

    def _begin(self, _gesture, x, _y):
        self.grab = self._handle_at(x) or "scrub"
        self._x0 = x
        if self.grab == "scrub":
            self.on_scrub(min(self.end, max(self.start, self.t_of(x))))

    def _update(self, _gesture, dx, _dy):
        x = self._x0 + dx
        if self.grab == "start":
            self.start = max(0, min(self.t_of(x + self.HW / 2), self.end - MIN_CLIP))
            self.on_handle(self.start)
        elif self.grab == "end":
            self.end = min(self.duration, max(self.t_of(x - self.HW / 2), self.start + MIN_CLIP))
            self.on_handle(self.end)
        elif self.grab == "scrub":
            self.on_scrub(min(self.end, max(self.start, self.t_of(x))))
        self.area.queue_draw()

    def _end(self, *_):
        grab, self.grab = self.grab, None
        self.on_release(grab)
        self.area.queue_draw()

    @staticmethod
    def _rect(snap, color, x, y, w, h):
        if w > 0 and h > 0:
            snap.append_color(color, _grect(x, y, w, h))

    @staticmethod
    def _stroke(snap, color, x1, y1, x2, y2, width):
        length = math.hypot(x2 - x1, y2 - y1)
        snap.save()
        pt = Graphene.Point()
        pt.init((x1 + x2) / 2, (y1 + y2) / 2)
        snap.translate(pt)
        snap.rotate(math.degrees(math.atan2(y2 - y1, x2 - x1)))
        box = _grect(-length / 2 - width / 2, -width / 2, length + width, width)
        snap.push_rounded_clip(_rounded(box, width / 2))
        snap.append_color(color, box)
        snap.pop()
        snap.restore()

    def draw(self, snap, w, h):
        hw = self.HW
        xs, xe = self.x_of(self.start), self.x_of(self.end)
        dim = _rgba(0, 0, 0, 0.6)                             # dim what is cut away
        self._rect(snap, dim, hw, 4, xs - hw, h - 8)
        self._rect(snap, dim, xe, 4, w - hw - xe, h - 8)
        left, right = xs - hw, xe + hw                        # the yellow frame, with rounded corners
        snap.push_rounded_clip(_rounded(_grect(left, 0, right - left, h), 7))
        yellow = _rgba(1.0, 0.8, 0.0)
        self._rect(snap, yellow, left, 0, hw, h)
        self._rect(snap, yellow, xe, 0, hw, h)
        self._rect(snap, yellow, xs, 0, xe - xs, 4)
        self._rect(snap, yellow, xs, h - 4, xe - xs, 4)
        snap.pop()
        ink = _rgba(0, 0, 0, 0.75)                            # chevrons on the handles
        for cx, d in ((xs - hw / 2, 1), (xe + hw / 2, -1)):
            self._stroke(snap, ink, cx + 2.5 * d, h / 2 - 7, cx - 2.5 * d, h / 2, 2.4)
            self._stroke(snap, ink, cx - 2.5 * d, h / 2, cx + 2.5 * d, h / 2 + 7, 2.4)
        if self.start - 0.01 <= self.pos <= self.end + 0.01:  # playhead
            x = min(xe - 2, max(xs + 2, self.x_of(self.pos)))
            self._rect(snap, _rgba(0, 0, 0, 0.35), x - 2.5, 1, 5, h - 2)
            self._rect(snap, _rgba(1, 1, 1), x - 1.5, 0, 3, h)


class Viewer(Adw.NavigationPage):
    def __init__(self, win, items, index):
        super().__init__(title="Photo", tag="viewer")
        self.win, self.items, self.index = win, items, index
        self.player = None
        self.zoomed = False
        self.load_serial = 0

        self.title = Adw.WindowTitle()
        hb = Adw.HeaderBar(title_widget=self.title)
        self.fav_btn = Gtk.Button(tooltip_text="Favorite (.)")
        self.fav_btn.connect("clicked", lambda *_: self.toggle_favorite())
        self.info_btn = Gtk.ToggleButton(icon_name="dialog-information-symbolic", tooltip_text="Info (i)")
        rotate = Gtk.Button(icon_name="object-rotate-right-symbolic", tooltip_text="Rotate view")
        rotate.connect("clicked", lambda *_: self.rotate())
        delete = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete")
        delete.connect("clicked", lambda *_: self.delete())
        share = Gtk.MenuButton(icon_name="send-to-symbolic", tooltip_text="Share")
        m = Gio.Menu()
        m.append("Open With…", "viewer.open-with")
        m.append("Show in Files", "viewer.show-in-files")
        m.append("Set as Wallpaper", "viewer.wallpaper")
        m.append("Copy", "viewer.copy")
        m.append("Copy to…", "viewer.copy-to")
        share.set_menu_model(m)
        self.edit_btn = Gtk.Button(label="Edit", tooltip_text="Trim this video")
        self.edit_btn.connect("clicked", lambda *_: self.start_edit())
        self.slideshow_btn = Gtk.ToggleButton(icon_name="media-playback-start-symbolic", tooltip_text="Slideshow")
        self.slideshow_btn.connect("toggled", self.on_slideshow)
        for w in (self.edit_btn, delete, self.info_btn, self.fav_btn, rotate, share, self.slideshow_btn):
            hb.pack_end(w)
        self.header_buttons = (delete, self.info_btn, self.fav_btn, rotate, share, self.slideshow_btn)

        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True, hexpand=True, vexpand=True)
        self.pic_scroll = Gtk.ScrolledWindow(child=self.picture, hexpand=True, vexpand=True)
        self.video_pic = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, hexpand=True, vexpand=True)
        self.video_box = Gtk.Overlay(child=self.video_pic)
        self.video_box.add_overlay(self._video_controls())
        self.video_box.add_overlay(self._edit_controls())
        self.live_btn = Gtk.Button(label="LIVE", css_classes=["ph-live"], halign=Gtk.Align.START,
                                   valign=Gtk.Align.START, margin_start=14, margin_top=14)
        self.live_btn.connect("clicked", lambda *_: self.play_live())
        self.no_video = Adw.StatusPage(icon_name="camera-video-symbolic", title="Video",
                                       description="Install gstreamer1.0-gtk4 to play videos here.")
        open_ext = Gtk.Button(label="Play in Video Player", css_classes=["pill", "suggested-action"],
                              halign=Gtk.Align.CENTER)
        open_ext.connect("clicked", lambda *_: Gtk.FileLauncher(
            file=Gio.File.new_for_path(self.item.path)).launch(self.win, None, None))
        self.no_video.set_child(open_ext)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        photo_ov = Gtk.Overlay(child=self.pic_scroll)
        photo_ov.add_overlay(self.live_btn)
        self.stack.add_named(photo_ov, "photo")
        self.stack.add_named(self.video_box, "video")
        self.stack.add_named(self.no_video, "novideo")

        prev_btn = Gtk.Button(icon_name="go-previous-symbolic", css_classes=["circular", "osd"],
                              halign=Gtk.Align.START, valign=Gtk.Align.CENTER, margin_start=12)
        next_btn = Gtk.Button(icon_name="go-next-symbolic", css_classes=["circular", "osd"],
                              halign=Gtk.Align.END, valign=Gtk.Align.CENTER, margin_end=12)
        prev_btn.connect("clicked", lambda *_: self.go(-1))
        next_btn.connect("clicked", lambda *_: self.go(1))
        main = Gtk.Overlay(child=self.stack, css_classes=["ph-viewer"])
        main.add_overlay(prev_btn)
        main.add_overlay(next_btn)

        self.info = Adw.PreferencesPage(css_classes=["ph-info"])
        self.info.set_size_request(320, -1)
        self.split = Adw.OverlaySplitView(content=main, sidebar=self.info, sidebar_position=Gtk.PackType.END,
                                          show_sidebar=False, max_sidebar_width=340)
        self.info_btn.bind_property("active", self.split, "show-sidebar",
                                    GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE)
        tv = Adw.ToolbarView()
        tv.add_top_bar(hb)
        tv.set_content(self.split)
        self.set_child(tv)
        self.toolbar_view = tv
        self.arrows = (prev_btn, next_btn)
        self.immersive = False

        group = Gio.SimpleActionGroup()
        for name, fn in (("open-with", lambda *_: win.open_with(self.item)),
                         ("show-in-files", lambda *_: win.show_in_files(self.item)),
                         ("wallpaper", lambda *_: win.set_wallpaper(self.item)),
                         ("copy", lambda *_: self.copy()),
                         ("copy-to", lambda *_: win.copy_to([self.item]))):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", fn)
            group.add_action(a)
        self.rate = 1.0
        speed = Gio.SimpleAction.new_stateful("speed", GLib.VariantType.new("s"), GLib.Variant("s", "1"))
        speed.connect("activate", lambda _a, v: self.set_speed(float(v.get_string())))
        group.add_action(speed)
        self.speed_action = speed
        self.insert_action_group("viewer", group)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        zoom = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        zoom.connect("scroll", self.on_scroll)
        self.pic_scroll.add_controller(zoom)
        self._pointer = (None, None)
        self._zoom_target = None
        self.pic_scroll.get_hadjustment().connect("changed", self._apply_zoom_target)
        self.pic_scroll.get_vadjustment().connect("changed", self._apply_zoom_target)
        where = Gtk.EventControllerMotion()
        where.connect("motion", lambda c, x, y: setattr(self, "_pointer", (x, y)))
        self.pic_scroll.add_controller(where)
        self._pinch = 1.0
        pinch = Gtk.GestureZoom()
        pinch.connect("begin", self.on_pinch_begin)
        pinch.connect("scale-changed", self.on_pinch)
        pinch.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.pic_scroll.add_controller(pinch)
        # Mouse: double-click zooms in where you click (double-click again to fit),
        # hold the left button and drag to move a zoomed photo
        dbl = Gtk.GestureClick(button=1)
        dbl.connect("pressed", self.on_double_click)
        self.pic_scroll.add_controller(dbl)
        drag = Gtk.GestureDrag(button=1)
        drag.connect("drag-begin", self.on_drag_begin)
        drag.connect("drag-update", self.on_drag_update)
        drag.connect("drag-end", lambda *_: self._set_cursor("grab" if self.zoomed else None))
        self.pic_scroll.add_controller(drag)
        swipe = Gtk.GestureSwipe(touch_only=True)    # finger swipes only, so a mouse drag pans
        swipe.connect("swipe", lambda g, vx, vy: not self.zoomed and abs(vx) > 600 and abs(vx) > abs(vy) and self.go(-1 if vx > 0 else 1))
        main.add_controller(swipe)
        self.connect("hidden", lambda *_: (self.set_immersive(False), self.end_edit(), self.stop_video()))
        self.connect("shown", lambda *_: self.grab_focus())
        self.set_focusable(True)
        self.show_item()

    @property
    def item(self):
        return self.items[self.index]

    # ---------------------------------------------------------------- display
    def _no_video_default(self):
        self.no_video.set_icon_name("camera-video-symbolic")
        self.no_video.set_title("Video")
        self.no_video.set_description("Install gstreamer1.0-gtk4 to play videos here.")
        self.no_video.get_child().set_visible(True)

    def show_item(self):
        it = self.item
        if it.kind != "video":
            self.set_immersive(False)
        self.end_edit()
        self.stop_video()
        self.zoomed = False
        self._set_cursor(None)
        self.rotation = 0
        self.title.set_title(fmt_date(it.taken, with_time=False))
        self.title.set_subtitle(datetime.fromtimestamp(it.taken or 0).strftime("%H:%M"))
        self.show_header_only()
        self.live_btn.set_visible(bool(it.live_video) and HAVE_VIDEO)
        self.edit_btn.set_visible(it.kind == "video" and HAVE_VIDEO and lib.FFMPEG is not None)
        if not os.path.exists(it.path):
            # the file is gone, or on a drive that is not connected: say so instead of failing
            self.edit_btn.set_visible(False)
            self.live_btn.set_visible(False)
            self.no_video.set_icon_name("drive-harddisk-symbolic")
            self.no_video.set_title("Not available")
            self.no_video.set_description(missing_text(it.path))
            self.no_video.get_child().set_visible(False)
            self.stack.set_visible_child_name("novideo")
        elif it.kind == "video":
            self._no_video_default()
            if HAVE_VIDEO:
                self.stack.set_visible_child_name("video")
                self.play(it.path)
            else:
                self.stack.set_visible_child_name("novideo")
        else:
            self.stack.set_visible_child_name("photo")
            self.picture.set_content_fit(Gtk.ContentFit.CONTAIN)
            self.picture.set_size_request(-1, -1)
            thumb = self.win.textures.get(it.id)
            self.picture.set_paintable(thumb)
            self.load_full(it)
        self.fill_info()
        # warm up neighbours' thumbnails
        for j in (self.index - 1, self.index + 1):
            if 0 <= j < len(self.items):
                n = self.items[j]
                self.win.thumbs.request(n.id, n.path, n.kind, n.mtime, self.win._thumb_ready)

    def load_full(self, it):
        """Screen-sized copy made in another process; the texture is loaded here on the main thread.
        Photos already preloaded (the ones next to this one) show at once."""
        self.load_serial += 1
        serial = self.load_serial
        cache = self.win.full_cache
        tex = cache.get(it.id)
        if tex is not None:
            cache.move_to_end(it.id)
            self.picture.set_paintable(tex)
            self.preload_neighbours()
            return

        def work():
            px = lib.decode(lib.view_image(it.path, it.ext, it.mtime))
            GLib.idle_add(done, px)

        def done(px):
            tex = to_texture(px)
            if tex is not None:
                self.win.remember_full(it.id, tex)
            if serial != self.load_serial:
                return False
            if tex is None:
                print("Photos: cannot open", it.path, file=sys.stderr)
                return False
            self.picture.set_paintable(tex)
            self.preload_neighbours()
            return False
        threading.Thread(target=work, daemon=True).start()

    def preload_neighbours(self):
        """Get the next and previous photos ready in the background, like Photos on a Mac,
        so the arrow keys and swipes show them at full quality straight away."""
        for j in (self.index + 1, self.index - 1, self.index + 2):
            if not 0 <= j < len(self.items):
                continue
            n = self.items[j]
            if n.kind != "photo" or n.id in self.win.full_cache or n.id in self.win.preloading:
                continue
            self.win.preloading.add(n.id)

            def work(n=n):
                px = lib.decode(lib.view_image(n.path, n.ext, n.mtime))
                GLib.idle_add(done, n, px)

            def done(n, px):
                self.win.preloading.discard(n.id)
                tex = to_texture(px)
                if tex is not None:
                    self.win.remember_full(n.id, tex)
                return False
            threading.Thread(target=work, daemon=True).start()

    def fill_info(self):
        it = self.item
        page = self.info
        for g in list(getattr(self, "_info_groups", [])):
            page.remove(g)
        self._info_groups = []

        def group(title=None):
            g = Adw.PreferencesGroup(title=title or "")
            page.add(g)
            self._info_groups.append(g)
            return g

        def row(g, title, value):
            if value in (None, "", 0):
                return
            r = Adw.ActionRow(title=title, subtitle=str(value), subtitle_selectable=True)
            r.add_css_class("property")
            g.add(r)

        g = group()
        row(g, "Name", os.path.basename(it.path))
        row(g, "Date", fmt_date(it.taken))
        row(g, "Kind", ("Live Photo" if it.live_video else "Video" if it.kind == "video" else "Photo")
            + f" · {it.ext.upper()}")
        if it.width:
            mp = it.width * it.height / 1e6
            row(g, "Size", f"{it.width} × {it.height}" + (f" · {mp:.0f} MP" if it.kind == "photo" else "")
                + f" · {fmt_size(it.size or 0)}")
        if it.kind == "video":
            row(g, "Length", fmt_duration(it.duration))
        g = group("Camera")
        row(g, "Camera", it.camera)
        row(g, "Lens", it.lens)
        bits = []
        if it.iso:
            bits.append(f"ISO {it.iso}")
        if it.focal:
            bits.append(f"{it.focal:g} mm")
        if it.fnumber:
            bits.append(f"ƒ/{it.fnumber:g}")
        if it.exposure:
            bits.append(it.exposure)
        row(g, "Exposure", "   ".join(bits))
        if not any((it.camera, it.lens, bits)):
            page.remove(g)
            self._info_groups.remove(g)
        if it.lat is not None and it.lon is not None:
            g = group("Location")
            r = Adw.ActionRow(title=f"{abs(it.lat):.4f}° {'N' if it.lat >= 0 else 'S'}, "
                                    f"{abs(it.lon):.4f}° {'E' if it.lon >= 0 else 'W'}",
                              subtitle="Open in Maps", activatable=True)
            r.add_suffix(Gtk.Image(icon_name="find-location-symbolic"))
            r.connect("activated", lambda *_: Gtk.UriLauncher(
                uri=f"https://www.openstreetmap.org/?mlat={it.lat}&mlon={it.lon}#map=15/{it.lat}/{it.lon}"
            ).launch(self.win, None, None))
            g.add(r)
        albums = self.win.db.execute("SELECT a.name FROM albums a JOIN album_items ai ON ai.album_id=a.id "
                                     "WHERE ai.item_id=? ORDER BY a.name", (it.id,)).fetchall()
        if albums:
            g = group("Albums")
            for a in albums:
                g.add(Adw.ActionRow(title=a["name"]))
        g = group("File")
        r = Adw.ActionRow(title=os.path.dirname(it.path), title_lines=3, activatable=True)
        r.add_suffix(Gtk.Image(icon_name="folder-open-symbolic"))
        r.connect("activated", lambda *_: self.win.show_in_files(it))
        g.add(r)

    # ---------------------------------------------------------------- video
    def _video_controls(self):
        self.play_btn = Gtk.Button(icon_name="media-playback-pause-symbolic", css_classes=["flat", "circular"])
        self.play_btn.connect("clicked", lambda *_: self.toggle_play())
        self.pos_label = Gtk.Label(label="0:00", css_classes=["numeric", "caption"])
        self.dur_label = Gtk.Label(label="0:00", css_classes=["numeric", "caption"])
        self.seek = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 0.1)
        self.seek.set_hexpand(True)
        self.seek.set_draw_value(False)
        self.seek_handler = self.seek.connect("change-value", self.on_seek)
        # know when the bar is held, so playback pauses while scrubbing and the bar is not
        # pulled back to the playing position under the pointer
        held = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        held.connect("event", self._on_seek_event)
        self.seek.add_controller(held)
        self.scrubbing = False
        self._seek_busy = False
        self._seek_pending = None
        speeds = Gio.Menu()
        for sp in SPEEDS:
            speeds.append(f"{sp}×", f"viewer.speed::{sp}")
        menu = Gio.Menu()
        menu.append_section("Playback Speed", speeds)
        self.speed_btn = Gtk.MenuButton(label="1×", menu_model=menu, css_classes=["flat", "ph-speed"],
                                        tooltip_text="Playback speed", direction=Gtk.ArrowType.UP)
        self.mute_btn = Gtk.ToggleButton(icon_name="audio-volume-high-symbolic", css_classes=["flat", "circular"])
        self.mute_btn.connect("toggled", self.on_mute)
        box = Gtk.Box(spacing=8, css_classes=["osd", "toolbar", "ph-osd"], halign=Gtk.Align.CENTER,
                      valign=Gtk.Align.END, margin_bottom=18, width_request=560)
        for w in (self.play_btn, self.pos_label, self.seek, self.dur_label, self.speed_btn, self.mute_btn):
            box.append(w)
        self.controls = box
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        self.video_box.add_controller(motion)
        click = Gtk.GestureClick()
        click.connect("released", lambda g, n, x, y: g.get_widget().pick(x, y, 0) is self.video_pic
                      and not self.editing and self.set_immersive(not self.immersive))
        self.video_box.add_controller(click)
        return box

    def set_immersive(self, on):
        """Click the video: full screen with nothing on top. Click again: back to normal."""
        if on == self.immersive:
            return
        self.immersive = on
        self.toolbar_view.set_reveal_top_bars(not on)
        for b in self.arrows:
            b.set_visible(not on)
        if on:
            self._info_was = self.info_btn.get_active()
            self.info_btn.set_active(False)
            self.win.fullscreen()
            self.controls.set_opacity(0)
        else:
            self.win.unfullscreen()
            self.info_btn.set_active(getattr(self, "_info_was", False))
            self.show_controls()

    def show_controls(self):
        if self.immersive:
            return
        self.controls.set_opacity(1)
        if getattr(self, "_hide_id", 0):
            GLib.source_remove(self._hide_id)
        self._hide_id = GLib.timeout_add(2500, self._hide_controls)

    def _on_motion(self, _ctl, x, y):
        # ignore the fake motion GTK sends when the window changes size
        if (x, y) != getattr(self, "_last_xy", None):
            self._last_xy = (x, y)
            self.show_controls()

    def _hide_controls(self):
        self._hide_id = 0
        if self.player and self.player.get_state(0)[1] == Gst.State.PLAYING:
            self.controls.set_opacity(0)
        return False

    def _edit_controls(self):
        """Trim bar shown by Edit: filmstrip, start/end handles, Cancel and Save as New Clip."""
        self.editing = False
        self.trim = TrimBar(self._on_trim_handle, self._on_trim_scrub, self._on_trim_release)
        self.edit_play = Gtk.Button(icon_name="media-playback-start-symbolic", css_classes=["flat", "circular"],
                                    valign=Gtk.Align.CENTER, tooltip_text="Play the clip (Space)")
        self.edit_play.connect("clicked", lambda *_: self.toggle_play())
        top = Gtk.Box(spacing=10)
        top.append(self.edit_play)
        top.append(self.trim)
        self.trim_label = Gtk.Label(xalign=0, hexpand=True, css_classes=["numeric", "caption", "ph-trim-time"])
        cancel = Gtk.Button(label="Cancel", css_classes=["pill"])
        cancel.connect("clicked", lambda *_: self.end_edit())
        self.save_clip_btn = Gtk.Button(label="Save as New Clip", css_classes=["pill", "suggested-action"])
        self.save_clip_btn.connect("clicked", lambda *_: self.save_clip())
        bottom = Gtk.Box(spacing=8)
        for w in (self.trim_label, cancel, self.save_clip_btn):
            bottom.append(w)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, css_classes=["osd", "ph-edit"],
                      valign=Gtk.Align.END, margin_bottom=18, margin_start=24, margin_end=24, visible=False)
        box.append(top)
        box.append(bottom)
        self.edit_bar = box
        return box

    def play(self, path, loop=False, rate=None):
        sink = Gst.ElementFactory.make("gtk4paintablesink")
        paintable = sink.get_property("paintable")
        video_sink = sink
        if paintable.get_property("gl-context") is not None:
            glsink = Gst.ElementFactory.make("glsinkbin")
            if glsink is not None:
                glsink.set_property("sink", sink)
                video_sink = glsink
        self.player = Gst.ElementFactory.make("playbin3") or Gst.ElementFactory.make("playbin")
        self.player.set_property("uri", Gio.File.new_for_path(path).get_uri())
        self.player.set_property("video-sink", video_sink)
        tempo = Gst.ElementFactory.make("scaletempo")      # keeps voices natural at 0.5× and 2×
        if tempo is not None:
            self.player.set_property("audio-filter", tempo)
        self.player.set_property("mute", self.mute_btn.get_active())
        self.loop = loop
        self.play_rate = self.rate if rate is None else rate
        self._rate_pending = self.play_rate != 1.0     # applied once the video is ready
        self._seek_busy, self._seek_pending, self.scrubbing = False, None, False
        self.video_pic.set_paintable(paintable)
        bus = self.player.get_bus()
        bus.add_signal_watch()
        self.bus_id = bus.connect("message", self.on_bus)
        self.player.set_state(Gst.State.PLAYING)
        self._set_play_icon(True)
        self.tick_id = GLib.timeout_add(100, self.tick)
        self.show_controls()

    def _set_play_icon(self, playing):
        icon = "media-playback-pause-symbolic" if playing else "media-playback-start-symbolic"
        self.play_btn.set_icon_name(icon)
        self.edit_play.set_icon_name(icon)

    def stop_video(self):
        if self.player is not None:
            self.player.set_state(Gst.State.NULL)
            bus = self.player.get_bus()
            bus.disconnect(self.bus_id)
            bus.remove_signal_watch()
            self.player = None
            GLib.source_remove(self.tick_id)
            self.video_pic.set_paintable(None)

    def _playing(self):
        if self.player is None:
            return False
        _ret, state, pending = self.player.get_state(0)
        return (pending if pending != Gst.State.VOID_PENDING else state) == Gst.State.PLAYING

    def seek_to(self, sec):
        """Exact seek (the very frame, not the keyframe before it). While one seek is still
        being worked on, only the newest wanted spot is kept, so dragging stays smooth."""
        if self.player is None:
            return
        if self._seek_busy:
            self._seek_pending = sec
            return
        ok = self.player.seek(self.play_rate, Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
                              Gst.SeekType.SET, int(max(0, sec) * Gst.SECOND), Gst.SeekType.NONE, -1)
        if ok:
            self._seek_busy = True
            self._seek_pending = None
            self._seek_timeout = GLib.timeout_add(1500, self._seek_unstick)
        else:
            self._seek_pending = sec          # not ready yet: try again when it is

    def _seek_unstick(self):
        self._seek_timeout = 0
        self._seek_done()
        return False

    def _seek_done(self):
        if getattr(self, "_seek_timeout", 0):
            GLib.source_remove(self._seek_timeout)
            self._seek_timeout = 0
        self._seek_busy = False
        if self._seek_pending is not None:
            self.seek_to(self._seek_pending)

    def position(self):
        ok, pos = self.player.query_position(Gst.Format.TIME) if self.player else (False, 0)
        return pos / Gst.SECOND if ok else None

    def on_bus(self, _bus, msg):
        if msg.type == Gst.MessageType.ASYNC_DONE:
            if self._rate_pending:
                self._rate_pending = False
                self.seek_to(self._seek_pending if self._seek_pending is not None else self.position() or 0)
            else:
                self._seek_done()
        elif msg.type == Gst.MessageType.EOS:
            if self.loop:
                self.seek_to(0)
            else:
                self.player.set_state(Gst.State.PAUSED)
                self.seek_to(self.trim.start if self.editing else 0)
                self._set_play_icon(False)
                self.controls.set_opacity(1)
                if self.stack.get_visible_child_name() == "photo":  # Live Photo finished
                    self.stop_video()
                    self.stack.set_visible_child_name("photo")
        elif msg.type == Gst.MessageType.ERROR:
            err, _dbg = msg.parse_error()
            self.win.toast(f"Cannot play this video: {err.message}")
            self.end_edit()
            self.stop_video()
            self.no_video.set_icon_name("camera-video-symbolic")
            self.no_video.set_title("Cannot play this video")
            self.no_video.set_description(err.message)
            self.no_video.get_child().set_visible(True)
            self.stack.set_visible_child_name("novideo")

    def tick(self):
        if self.player is None:
            return False
        ok, pos = self.player.query_position(Gst.Format.TIME)
        ok2, dur = self.player.query_duration(Gst.Format.TIME)
        if ok2 and dur > 0:
            self.seek.set_range(0, dur / Gst.SECOND)
            self.dur_label.set_label(fmt_duration(dur / Gst.SECOND))
        # while the bar is held or a seek is on its way, the bar shows where the user put it
        if ok and not self.scrubbing and not self._seek_busy and self._seek_pending is None:
            sec = pos / Gst.SECOND
            self.seek.handler_block(self.seek_handler)
            self.seek.set_value(sec)
            self.seek.handler_unblock(self.seek_handler)
            self.pos_label.set_label(fmt_duration(sec))
            if self.editing and self.trim.grab is None:
                if abs(self.trim.pos - sec) > 0.001:
                    self.trim.pos = sec
                    self.trim.area.queue_draw()
                if sec >= self.trim.end - 0.02 and self._playing():   # stop at the end of the clip
                    self.player.set_state(Gst.State.PAUSED)
                    self._set_play_icon(False)
                    self.seek_to(self.trim.start)
                    self.trim.pos = self.trim.start
        return True

    def _on_seek_event(self, ctl, event):
        event = event or ctl.get_current_event()        # some PyGObject versions pass None here
        if event is None:
            return False
        t = event.get_event_type()
        if t in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.TOUCH_BEGIN) and self.player and not self.scrubbing:
            self.scrubbing = True
            self._resume = self._playing()
            if self._resume:
                self.player.set_state(Gst.State.PAUSED)     # show each frame under the pointer
        elif t in (Gdk.EventType.BUTTON_RELEASE, Gdk.EventType.TOUCH_END, Gdk.EventType.TOUCH_CANCEL) \
                and self.scrubbing:
            self.scrubbing = False
            if self.player:
                self.seek_to(self.seek.get_value())
                if self._resume:
                    self.player.set_state(Gst.State.PLAYING)
        return False

    def on_seek(self, scale, _scroll, value):
        adj = scale.get_adjustment()
        value = min(max(value, adj.get_lower()), adj.get_upper())
        self.pos_label.set_label(fmt_duration(value))
        self.seek_to(value)
        self.show_controls()
        return False

    def set_speed(self, rate):
        self.rate = rate
        self.speed_action.set_state(GLib.Variant("s", f"{rate:g}"))
        self.speed_btn.set_label(f"{rate:g}×")
        if self.player is not None and self.item.kind == "video":
            self.play_rate = rate
            self.seek_to(self.position() or 0)       # a seek with the new rate, from where it is

    def toggle_play(self):
        if not self.player:
            if self.item.kind == "video":
                self.play(self.item.path)
            return
        playing = self._playing()
        if not playing and self.editing:
            pos = self.position() or 0
            if pos < self.trim.start or pos >= self.trim.end - 0.05:
                self.seek_to(self.trim.start)          # play the clip from its start
        self.player.set_state(Gst.State.PAUSED if playing else Gst.State.PLAYING)
        self._set_play_icon(not playing)
        self.show_controls()

    # ---------------------------------------------------------------- trim
    def start_edit(self):
        it = self.item
        if it.kind != "video" or self.editing or not HAVE_VIDEO:
            return
        if self.player is None:
            self.play(it.path)
        dur = it.duration or 0
        ok, d = self.player.query_duration(Gst.Format.TIME)
        if ok and d > 0:
            dur = d / Gst.SECOND
        if dur < MIN_CLIP * 2:
            self.win.toast("This video is too short to trim")
            return
        self.set_immersive(False)
        self.editing = True
        self.player.set_state(Gst.State.PAUSED)
        self._set_play_icon(False)
        self.trim.duration, self.trim.start, self.trim.end = dur, 0.0, dur
        self.trim.pos = self.position() or 0
        self.controls.set_visible(False)
        self.edit_bar.set_visible(True)
        for w in self.arrows + self.header_buttons + (self.edit_btn,):
            w.set_visible(False)
        self.title.set_title("Trim")
        self.title.set_subtitle("Drag the yellow ends to choose the part to keep")
        self._update_trim_label()
        self._load_strip(it, dur)

    def end_edit(self):
        if not getattr(self, "editing", False):
            return
        self.editing = False
        self.edit_bar.set_visible(False)
        self.controls.set_visible(True)
        for w in self.arrows + self.header_buttons:
            w.set_visible(True)
        it = self.item
        self.edit_btn.set_visible(it.kind == "video")
        self.title.set_title(fmt_date(it.taken, with_time=False))
        self.title.set_subtitle(datetime.fromtimestamp(it.taken or 0).strftime("%H:%M"))
        self.show_controls()

    def _load_strip(self, it, dur):
        count = 12
        self.trim.set_frames(count)
        serial = self.load_serial = self.load_serial + 1
        times = [dur * (i + 0.5) / count for i in range(count)]

        def work():
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=2) as pool:      # small pool: RAM is shared
                for i, path in enumerate(pool.map(lambda t: lib.video_frame(it.path, it.mtime, t), times)):
                    px = lib.decode(path) if path else None
                    if px:
                        GLib.idle_add(show, i, px)

        def show(i, px):
            if serial == self.load_serial and self.editing and i < len(self.trim.frames):
                self.trim.frames[i].set_paintable(to_texture(px))
            return False
        threading.Thread(target=work, daemon=True).start()

    def _update_trim_label(self):
        t = self.trim
        self.trim_label.set_label(f"{fmt_duration(t.start)} – {fmt_duration(t.end)}   ·   "
                                  f"{t.end - t.start:.1f} s of {fmt_duration(t.duration)}")

    def _on_trim_handle(self, sec):
        if self.player and self._playing():
            self.player.set_state(Gst.State.PAUSED)
            self._set_play_icon(False)
        self.trim.pos = sec
        self.trim.area.queue_draw()
        self.seek_to(sec)                     # show the frame at the handle
        self._update_trim_label()

    def _on_trim_scrub(self, sec):
        self.trim.pos = sec
        self.trim.area.queue_draw()
        self.seek_to(sec)

    def _on_trim_release(self, grab):
        if grab == "start" or grab == "end":
            self.trim.pos = self.trim.start
            self.seek_to(self.trim.start)
        self.trim.area.queue_draw()
        self._update_trim_label()

    def save_clip(self):
        """Save the chosen part as a new video next to the original (the original is kept as it is)."""
        it, start, end = self.item, self.trim.start, self.trim.end
        if start <= 0.02 and end >= self.trim.duration - 0.02:
            self.win.toast("Drag the yellow ends first to choose the part to keep")
            return
        folder = os.path.dirname(it.path)
        if not os.access(folder, os.W_OK):            # read-only drive: save in Videos instead
            folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_VIDEOS) or os.path.expanduser("~")
        self.save_clip_btn.set_sensitive(False)
        self.save_clip_btn.set_label("Saving…")

        def work():
            try:
                out, err = lib.trim_video(it.path, start, end, folder), None
            except RuntimeError as e:
                out, err = None, str(e)
            GLib.idle_add(done, out, err)

        def done(out, err):
            self.save_clip_btn.set_sensitive(True)
            self.save_clip_btn.set_label("Save as New Clip")
            if err:
                self.win.toast(f"Could not save the clip: {err}")
                return False
            self.end_edit()
            t = Adw.Toast(title=f"Saved as a new clip: {os.path.basename(out)}", button_label="Show", timeout=5)
            t.connect("button-clicked", lambda *_: Gtk.FileLauncher(
                file=Gio.File.new_for_path(out)).open_containing_folder(self.win, None, None))
            self.win.toasts.add_toast(t)
            self.win.scanner.start()                  # the new clip joins the library
            return False
        threading.Thread(target=work, daemon=True).start()

    def on_mute(self, btn):
        btn.set_icon_name("audio-volume-muted-symbolic" if btn.get_active() else "audio-volume-high-symbolic")
        if self.player:
            self.player.set_property("mute", btn.get_active())

    def play_live(self):
        it = self.item
        if not it.live_video:
            return
        self.stop_video()
        self.stack.set_visible_child_name("video")
        self.play(it.live_video, rate=1.0)

        def back():
            if self.item is it and self.player is None:
                self.stack.set_visible_child_name("photo")
            return False
        # return to the still photo when the short clip ends
        GLib.timeout_add(int((self.win.db.execute("SELECT duration FROM items WHERE path=?", (it.live_video,))
                              .fetchone() or {"duration": 3})["duration"] * 1000) + 400,
                         lambda: self.item is it and (self.stop_video(), back()) and False)

    # ---------------------------------------------------------------- actions
    def go(self, step):
        if self.editing:
            return False
        j = self.index + step
        if 0 <= j < len(self.items):
            self.index = j
            self.show_item()
            return True
        if self.slideshow_btn.get_active():
            self.slideshow_btn.set_active(False)
        return False

    def on_key(self, _ctl, keyval, _code, state):
        if keyval in (Gdk.KEY_Right, Gdk.KEY_Down):
            self.go(1)
        elif keyval in (Gdk.KEY_Left, Gdk.KEY_Up):
            self.go(-1)
        elif keyval == Gdk.KEY_Escape and self.editing:
            self.end_edit()
        elif keyval == Gdk.KEY_Escape:
            if self.immersive:
                self.set_immersive(False)
            else:
                self.win.nav.pop()
        elif keyval in (Gdk.KEY_f, Gdk.KEY_F) and self.item.kind == "video" and not self.editing:
            self.set_immersive(not self.immersive)
        elif keyval == Gdk.KEY_space:
            if self.item.kind == "video":
                self.toggle_play()
            elif self.item.live_video:
                self.play_live()
        elif keyval == Gdk.KEY_period:
            self.toggle_favorite()
        elif keyval in (Gdk.KEY_i, Gdk.KEY_I) and not state & Gdk.ModifierType.CONTROL_MASK:
            self.info_btn.set_active(not self.info_btn.get_active())
        elif keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            self.delete()
        elif keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.zoom_by(1.25)
        elif keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.zoom_by(0.8)
        else:
            return False
        return True

    def toggle_favorite(self):
        it = self.item
        it.row["favorite"] = 0 if it.favorite else 1
        self.win.db.execute("UPDATE items SET favorite=? WHERE id=?", (it.favorite, it.id))
        self.win.db.commit()
        self.show_header_only()
        self.win.reload(keep_scroll=True)

    def show_header_only(self):
        it = self.item
        self.fav_btn.set_icon_name("heart-filled-symbolic" if it.favorite else "emblem-favorite-symbolic")
        self.fav_btn.set_css_classes(["accent"] if it.favorite else [])

    def delete(self):
        it = self.item
        self.win.delete_items([it])
        del self.items[self.index]
        if not self.items:
            self.win.nav.pop()
            return
        self.index = min(self.index, len(self.items) - 1)
        self.show_item()

    def rotate(self):
        tex = self.picture.get_paintable()
        if tex is None or self.item.kind != "photo":
            return
        # rotate only what is shown (the file is never changed)
        try:
            pb = Gdk.pixbuf_get_from_texture(tex)
        except Exception:
            return
        if pb is not None:
            self.picture.set_paintable(Gdk.Texture.new_for_pixbuf(pb.rotate_simple(GdkPixbuf.PixbufRotation.CLOCKWISE)))

    def copy(self):
        self.win.copy_to_clipboard([self.item])

    def toggle_zoom(self):
        self._zoom_target = None
        if self.zoomed:
            self.picture.set_size_request(-1, -1)
            self.picture.set_content_fit(Gtk.ContentFit.CONTAIN)
            self.zoomed = False
            self._set_cursor(None)
        else:
            self.zoom_by(2.0)

    def zoom_by(self, factor, cx=None, cy=None):
        """Zoom keeping the point (cx, cy) of the view still (the middle if not given)."""
        tex = self.picture.get_paintable()
        if tex is None or self.item.kind != "photo":
            return
        w = self.picture.get_width() if not self.zoomed else self.picture.get_size_request()[0]
        h = self.picture.get_height() if not self.zoomed else self.picture.get_size_request()[1]
        if not self.zoomed:
            # current fitted size
            sw, sh = self.pic_scroll.get_width(), self.pic_scroll.get_height()
            iw, ih = tex.get_intrinsic_width(), tex.get_intrinsic_height()
            s = min(sw / max(1, iw), sh / max(1, ih))
            w, h = iw * s, ih * s
        old_w, old_h = w, h
        iw = max(1, tex.get_intrinsic_width())
        factor = min(factor, 6 * iw / max(1, w))            # at most 6x the real pixels
        w, h = int(w * factor), int(h * factor)
        if w <= self.pic_scroll.get_width() and h <= self.pic_scroll.get_height():
            self.zoomed = True
            self.toggle_zoom()
            return
        sw, sh = self.pic_scroll.get_width(), self.pic_scroll.get_height()
        cx = sw / 2 if cx is None else cx
        cy = sh / 2 if cy is None else cy
        ha, va = self.pic_scroll.get_hadjustment(), self.pic_scroll.get_vadjustment()
        # where the anchor sits on the picture (the picture is centred while it is smaller than the view)
        hv, vv = self._zoom_target or (ha.get_value(), va.get_value())   # pending pinch steps count too
        px = hv + cx - max(0, (sw - old_w) / 2)
        py = vv + cy - max(0, (sh - old_h) / 2)
        rx, ry = w / max(1, old_w), h / max(1, old_h)
        self.picture.set_content_fit(Gtk.ContentFit.FILL)
        self.picture.set_size_request(w, h)
        self.zoomed = True
        self._set_cursor("grab")

        self._zoom_target = (max(0, px * rx - cx + max(0, (sw - w) / 2)),
                             max(0, py * ry - cy + max(0, (sh - h) / 2)))
        self._apply_zoom_target()

    def _apply_zoom_target(self, *_):
        """Scroll to the wanted spot once GTK has made the scroll area big enough."""
        if not self._zoom_target:
            return
        ha, va = self.pic_scroll.get_hadjustment(), self.pic_scroll.get_vadjustment()
        tx, ty = self._zoom_target
        done = True
        for adj, t in ((ha, tx), (va, ty)):
            if adj.get_upper() - adj.get_page_size() + 1 >= t:
                adj.set_value(t)
            else:
                done = False
        if done:
            self._zoom_target = None

    def on_double_click(self, gesture, n_press, x, y):
        if n_press != 2 or self.item.kind != "photo":
            return
        if self.zoomed:
            self.toggle_zoom()
        else:
            self.zoom_by(2.5, x, y)
        self._set_cursor("grab" if self.zoomed else None)

    def on_drag_begin(self, gesture, _x, _y):
        if not self.zoomed:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        ha, va = self.pic_scroll.get_hadjustment(), self.pic_scroll.get_vadjustment()
        self._drag_from = (ha.get_value(), va.get_value())
        self._set_cursor("grabbing")

    def on_drag_update(self, gesture, dx, dy):
        start = getattr(self, "_drag_from", None)
        if not self.zoomed or start is None:
            return
        self._zoom_target = None
        self.pic_scroll.get_hadjustment().set_value(start[0] - dx)
        self.pic_scroll.get_vadjustment().set_value(start[1] - dy)

    def _set_cursor(self, name):
        self.pic_scroll.set_cursor_from_name(name)

    def on_scroll(self, ctl, _dx, dy):
        if ctl.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            self.zoom_by(0.9 if dy > 0 else 1.1, *self._pointer)
            return True
        return False

    def on_pinch_begin(self, gesture, _seq):
        self._pinch = 1.0

    def on_pinch(self, gesture, scale):
        """Touchpad pinch (two fingers apart/together) zooms where the fingers are."""
        if self.item.kind != "photo" or scale <= 0:
            return
        step = scale / self._pinch
        if abs(step - 1) < 0.01:
            return
        self._pinch = scale
        ok, cx, cy = gesture.get_bounding_box_center()
        self.zoom_by(step, *((cx, cy) if ok else (None, None)))

    def on_slideshow(self, btn):
        if btn.get_active():
            btn.set_icon_name("media-playback-pause-symbolic")
            self.slide_id = GLib.timeout_add_seconds(3, self._slide)
        else:
            btn.set_icon_name("media-playback-start-symbolic")
            if getattr(self, "slide_id", 0):
                GLib.source_remove(self.slide_id)
                self.slide_id = 0

    def _slide(self):
        if self.item.kind == "video" and self.player is not None:
            ok, pos = self.player.query_position(Gst.Format.TIME)
            ok2, dur = self.player.query_duration(Gst.Format.TIME)
            if ok and ok2 and pos < dur - Gst.SECOND:
                return True
        if not self.go(1):
            self.slide_id = 0
            return False
        return True


def save_snapshot(widget, path):
    """Debug helper: PHOTOS_SNAPSHOT=/tmp/x.png saves a picture of the window."""
    w, h = widget.get_width(), widget.get_height()
    snap = Gtk.Snapshot()
    Gtk.WidgetPaintable(widget=widget).snapshot(snap, w, h)
    node = snap.to_node()
    if node is not None:
        widget.get_native().get_renderer().render_texture(node, None).save_to_png(path)


if __name__ == "__main__":
    if os.environ.get("PHOTOS_SNAPSHOT"):
        def _shoot():
            app = Gio.Application.get_default()
            win = (app.get_windows() or [None])[0] if app else None
            if win:
                save_snapshot(win, os.environ["PHOTOS_SNAPSHOT"])
            return False
        def _open():
            app = Gio.Application.get_default()
            win = (app.get_windows() or [None])[0] if app else None
            if win and os.environ.get("PHOTOS_OPEN"):
                win.open_viewer(int(os.environ["PHOTOS_OPEN"]) % max(1, win.filtered.get_n_items()))
                if os.environ.get("PHOTOS_INFO"):
                    win.nav.get_visible_page().info_btn.set_active(True)
            if win and os.environ.get("PHOTOS_MODE"):
                win.modes.set_active_name(os.environ["PHOTOS_MODE"])
            return False
        GLib.timeout_add_seconds(2, _open)
        GLib.timeout_add_seconds(int(os.environ.get("PHOTOS_SNAPSHOT_DELAY", "6")), _shoot)
    sys.exit(Photos().run(sys.argv))
