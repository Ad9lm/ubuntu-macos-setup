#!/usr/bin/env python3
"""Display Modes: one place to pick how the laptop screen and an external screen work together.

Extend (each screen on its own), Mirror, or only one screen on, plus which screen is the main
one and where the external screen sits. Talks to GNOME's own display service (Mutter
DisplayConfig), keeps each screen's resolution, refresh rate, scale and HDR setting, and lets
GNOME show its usual "Keep these display settings?" prompt, so a bad choice undoes itself.
"""
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

BUS = "org.gnome.Mutter.DisplayConfig"
PATH = "/org/gnome/Mutter/DisplayConfig"
VERIFY, TEMPORARY, PERSISTENT = 0, 1, 2

EXTEND, MIRROR, ONLY = "extend", "mirror", "only"


class Monitor:
    def __init__(self, raw):
        spec, modes, props = raw
        self.connector = spec[0]
        self.spec = spec
        self.builtin = bool(props.get("is-builtin"))
        self.name = "Built-in display" if self.builtin else props.get("display-name", spec[0])
        self.color_mode = props.get("color-mode")
        self.modes = modes  # (id, w, h, rate, pref_scale, scales, props)
        self.current = next((m for m in modes if m[6].get("is-current")), None)
        self.preferred = next((m for m in modes if m[6].get("is-preferred")), modes[0])

    def mode(self, mirrored=False):
        # Mirror forces a shared resolution; leaving it goes back to the screen's native mode
        if mirrored or not self.current:
            return self.preferred
        return self.current


def state(bus):
    r = bus.call_sync(BUS, PATH, BUS, "GetCurrentState", None, None, 0, -1, None).unpack()
    serial, mons, logical, props = r
    mons = [Monitor(m) for m in mons]
    scales, primary, pos = {}, None, {}
    for x, y, scale, _t, prim, specs, _p in logical:
        for s in specs:
            scales[s[0]] = scale
            pos[s[0]] = x
            if prim:
                primary = s[0]
    layout_logical = props.get("layout-mode", 1) == 1
    return serial, mons, scales, primary, pos, logical, layout_logical


def describe(mons, logical):
    """Work out the current mode from GNOME's layout."""
    if len(logical) == 1 and len(logical[0][5]) > 1:
        return MIRROR, None
    if len(logical) == 1:
        return ONLY, logical[0][5][0][0]
    return EXTEND, None


def _mon_props(m):
    p = {}
    if m.color_mode is not None:
        p["color-mode"] = GLib.Variant("u", m.color_mode)
    return p


def _size(mode, scale, layout_logical):
    w, h = mode[1], mode[2]
    if layout_logical:
        return round(w / scale), round(h / scale)
    return w, h


def _scale(m, mode, scales):
    s = scales.get(m.connector, mode[4])
    return s if any(abs(s - x) < 1e-4 for x in mode[5]) else mode[4]


def build(mons, scales, layout_logical, kind, primary, solo=None, external_side="left",
          mirrored=False):
    """Return the logical monitors for ApplyMonitorsConfig."""
    if kind == ONLY:
        m = next(x for x in mons if x.connector == solo)
        mode = m.mode(mirrored)
        return [(0, 0, _scale(m, mode, scales), 0, True, [(m.connector, mode[0], _mon_props(m))])]

    if kind == MIRROR:
        # Largest resolution every screen can show, at each screen's best refresh rate there
        common = set.intersection(*[{(md[1], md[2]) for md in m.modes} for m in mons])
        if not common:
            raise ValueError("These screens have no resolution in common")
        w, h = max(common, key=lambda wh: wh[0] * wh[1])
        picks = [max((md for md in m.modes if (md[1], md[2]) == (w, h)), key=lambda md: md[3])
                 for m in mons]
        shared = set.intersection(*[{round(s, 4) for s in md[5]} for md in picks])
        main = next((m for m in mons if m.connector == primary), mons[0])
        want = round(scales.get(main.connector, picks[0][4]), 4)
        scale = want if want in shared else min(shared, key=lambda s: abs(s - picks[0][4]))
        scale = next(s for s in picks[0][5] if round(s, 4) == scale)
        return [(0, 0, scale, 0, True,
                 [(m.connector, md[0], _mon_props(m)) for m, md in zip(mons, picks)])]

    # Extend: built-in screen and external screens side by side, tops aligned
    builtin = [m for m in mons if m.builtin]
    external = [m for m in mons if not m.builtin]
    order = (external + builtin) if external_side == "left" else (builtin + external)
    out, x = [], 0
    for m in order:
        mode = m.mode(mirrored)
        s = _scale(m, mode, scales)
        w, _h = _size(mode, s, layout_logical)
        out.append((x, 0, s, 0, m.connector == primary, [(m.connector, mode[0], _mon_props(m))]))
        x += w
    if not any(lm[4] for lm in out):
        out[0] = out[0][:4] + (True,) + out[0][5:]
    return out


def apply(bus, serial, logical, method):
    args = GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})", (serial, method, logical, {}))
    bus.call_sync(BUS, PATH, BUS, "ApplyMonitorsConfig", args, None, 0, -1, None)


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Display Modes", default_width=460,
                         default_height=620)
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.busy = False
        self.toasts = Adw.ToastOverlay()
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self.page = Adw.PreferencesPage()
        view.set_content(self.page)
        self.toasts.set_child(view)
        self.set_content(self.toasts)
        self.groups = []
        self.bus.signal_subscribe(BUS, BUS, "MonitorsChanged", PATH, None, 0,
                                  lambda *a: GLib.idle_add(self.refresh), )
        self.refresh()

    # ---- UI ----
    def refresh(self):
        if self.busy:
            return False
        for g in self.groups:
            self.page.remove(g)
        self.groups = []
        try:
            self.serial, self.mons, self.scales, self.primary, self.pos, logical, self.ll = \
                state(self.bus)
        except GLib.Error as e:
            self.toast(f"Could not read the displays: {e.message}")
            return False
        kind, solo = describe(self.mons, logical)
        self.kind = kind
        ext = [m for m in self.mons if not m.builtin]
        builtin = [m for m in self.mons if m.builtin]
        self.side = "left"
        if ext and builtin and self.pos.get(ext[0].connector, 0) > self.pos.get(builtin[0].connector, 0):
            self.side = "right"

        if len(self.mons) < 2:
            g = Adw.PreferencesGroup(title="One screen connected",
                                     description="Connect a second screen to choose how they work together.")
            self.add(g)
            self.add_settings_group()
            return False

        g = Adw.PreferencesGroup(title="How the screens work")
        self.add(g)
        first = None
        options = [(EXTEND, None, "Extend", "Each screen shows its own windows"),
                   (MIRROR, None, "Mirror", "Both screens show the same thing")]
        for m in sorted(self.mons, key=lambda m: m.builtin):
            options.append((ONLY, m.connector, f"Only {m.name}", "The other screen is turned off"))
        for k, conn, title, sub in options:
            row = Adw.ActionRow(title=title, subtitle=sub)
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            if first:
                check.set_group(first)
            else:
                first = check
            check.set_active(k == kind and conn == solo)
            check.connect("toggled", self.on_mode, k, conn)
            row.add_prefix(check)
            row.set_activatable_widget(check)
            g.add(row)

        if kind == EXTEND:
            g2 = Adw.PreferencesGroup(title="Main screen",
                                      description="The top bar and the Dock appear on the main screen.")
            self.add(g2)
            first = None
            for m in sorted(self.mons, key=lambda m: m.builtin):
                row = Adw.ActionRow(title=m.name)
                check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
                if first:
                    check.set_group(first)
                else:
                    first = check
                check.set_active(m.connector == self.primary)
                check.connect("toggled", self.on_primary, m.connector)
                row.add_prefix(check)
                row.set_activatable_widget(check)
                g2.add(row)
            if ext and builtin:
                g3 = Adw.PreferencesGroup(title="Position")
                self.add(g3)
                combo = Adw.ComboRow(title=f"{ext[0].name} is",
                                     model=Gtk.StringList.new(["Left of the laptop", "Right of the laptop"]))
                combo.set_selected(0 if self.side == "left" else 1)
                combo.connect("notify::selected", self.on_side)
                g3.add(combo)
        self.add_settings_group()
        return False

    def add_settings_group(self):
        g = Adw.PreferencesGroup(title="More",
                                 description="Resolution, refresh rate, scale, HDR and Night Light are in Settings.")
        self.add(g)
        row = Adw.ActionRow(title="Open Display Settings", activatable=True)
        row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
        row.connect("activated", lambda *_: Gio.Subprocess.new(
            ["gnome-control-center", "display"], Gio.SubprocessFlags.NONE))
        g.add(row)
        tip = Adw.ActionRow(title="Shortcut", subtitle="Super + P switches modes from anywhere")
        g.add(tip)

    def add(self, g):
        self.page.add(g)
        self.groups.append(g)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=4))

    # ---- actions ----
    def change(self, kind, primary, solo=None, side=None):
        try:
            logical = build(self.mons, self.scales, self.ll, kind, primary, solo, side or self.side,
                            self.kind == MIRROR)
            apply(self.bus, self.serial, logical, PERSISTENT)
        except (GLib.Error, ValueError, StopIteration) as e:
            msg = e.message if isinstance(e, GLib.Error) else str(e)
            self.toast(f"Could not change the displays: {msg}")
            GLib.idle_add(self.refresh)

    def on_mode(self, check, kind, conn):
        if not check.get_active():
            return
        primary = conn if kind == ONLY else (self.primary or self.mons[0].connector)
        self.change(kind, primary, conn)

    def on_primary(self, check, conn):
        if check.get_active() and conn != self.primary:
            self.change(EXTEND, conn)

    def on_side(self, combo, _p):
        side = "left" if combo.get_selected() == 0 else "right"
        if side != self.side:
            self.change(EXTEND, self.primary, side=side)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id="io.github.ubuntu_macos_setup.DisplayModes",
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self):
        win = self.props.active_window or Window(self)
        win.present()


def selftest():
    """Check every mode with GNOME's verify method: nothing on screen changes."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    serial, mons, scales, primary, pos, logical, ll = state(bus)
    print("now:", describe(mons, logical), "primary", primary)
    cases = [(EXTEND, primary, None, "left"), (EXTEND, primary, None, "right")]
    cases += [(EXTEND, m.connector, None, "left") for m in mons]
    cases += [(MIRROR, primary, None, "left")]
    cases += [(ONLY, m.connector, m.connector, "left") for m in mons]
    ok = True
    for kind, prim, solo, side in cases:
        lm = build(mons, scales, ll, kind, prim, solo, side, describe(mons, logical)[0] == MIRROR)
        try:
            apply(bus, serial, lm, VERIFY)
            print("ok  ", kind, prim, side, [(l[0], l[2], [s[0] for s in l[5]]) for l in lm])
        except GLib.Error as e:
            ok = False
            print("FAIL", kind, prim, side, e.message)
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        sys.exit(selftest())
    sys.exit(App().run(sys.argv))
