#!/usr/bin/env python3
"""Liquid Glass: one window to control how transparent and glassy GNOME looks.

It only changes settings of the Blur my Shell, Dash to Dock and Dynamic Island
extensions (and switches between Dash to Dock and Dash2Dock Animated), and turns the
iPhone Control Center and iPhone-style Settings looks on or off. Every
change is applied live and can be undone with the "Normal" preset. The Transparency slider blends the
presets, like the single Liquid Glass slider of iOS 27.
"""
import os
import subprocess
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

APP_ID = "io.github.ubuntu_macos_setup.LiquidGlass"
EXT_DIR = os.path.expanduser("~/.local/share/gnome-shell/extensions")
BMS = "blur-my-shell@aunetx"
DTD = "dash-to-dock@micxgx.gmail.com"
D2DA = "dash2dock-lite@icedman.github.com"
ISLAND = "dynamic-island@ubuntu-macos-setup"
CONTROL_CENTER = "control-center@ubuntu-macos-setup"
IOS_SETTINGS = os.path.expanduser("~/.local/share/ios-settings/install.sh")
IOS_CSS = os.path.expanduser("~/.config/gtk-4.0/ios-style.css")
ISLAND_ID = "org.gnome.shell.extensions.dynamic-island"
ISLAND_STYLES = [("black", "Black (like the MacBook notch)"), ("glass", "Glass (follows light/dark mode)")]
BMS_ID = "org.gnome.shell.extensions.blur-my-shell"

EFFECTS = [  # (pipeline id, label)
    ("pipeline_default", "Frosted glass"),
    ("pipeline_liquid_glass", "Liquid Glass"),
    ("pipeline_vapor_glass", "Vapor Glass"),
    ("pipeline_classic_light_background", "Classic light"),
    ("pipeline_classic_dark_background", "Classic dark"),
]
PANEL_STYLES = ["Transparent", "Light", "Dark", "Contrasted", "Automatic"]

PRESETS = {
    "Tinted": dict(panel=True, panel_fx="pipeline_default", dock=True, dock_fx="pipeline_default",
                   popup=True, popup_fx="pipeline_default", apps=False, apps_opacity=245,
                   apps_dynamic=True, dock_opacity=0.70, radius=25.0, brightness=0.45, refraction=0.4,
                   island=85),
    "Normal": dict(panel=True, panel_fx="pipeline_default", dock=True, dock_fx="pipeline_default",
                   popup=True, popup_fx="pipeline_default", apps=False, apps_opacity=230,
                   apps_dynamic=True, dock_opacity=0.35, radius=30.0, brightness=0.6, refraction=0.5,
                   island=65),
    "Frosted": dict(panel=True, panel_fx="pipeline_default", dock=True, dock_fx="pipeline_default",
                    popup=True, popup_fx="pipeline_default", apps=True, apps_opacity=225,
                    apps_dynamic=True, dock_opacity=0.25, radius=40.0, brightness=0.7, refraction=0.5,
                    island=58),
    "Liquid Glass": dict(panel=True, panel_fx="pipeline_liquid_glass", dock=True, dock_fx="pipeline_liquid_glass",
                         popup=True, popup_fx="pipeline_liquid_glass", apps=True, apps_opacity=215,
                         apps_dynamic=True, dock_opacity=0.12, radius=40.0, brightness=0.8, refraction=0.6,
                         island=48),
    "Maximum": dict(panel=True, panel_fx="pipeline_liquid_glass", dock=True, dock_fx="pipeline_liquid_glass",
                    popup=True, popup_fx="pipeline_liquid_glass", apps=True, apps_opacity=185,
                    apps_dynamic=False, dock_opacity=0.0, radius=55.0, brightness=0.85, refraction=0.9,
                    island=36),
}

# One transparency slider like iOS 27 (Settings > Appearance > Liquid Glass): 0 = tinted,
# the middle = the default (Normal), 100 = clearest. Numbers between two presets are blended.
SLIDER_STOPS = [(0, "Tinted"), (50, "Normal"), (67, "Frosted"), (83, "Liquid Glass"), (100, "Maximum")]
BLENDED = ("apps_opacity", "dock_opacity", "radius", "brightness", "refraction", "island")


def blend(position):
    """Preset values for a slider position (0-100)."""
    for (lo, a), (hi, b) in zip(SLIDER_STOPS, SLIDER_STOPS[1:]):
        if position <= hi:
            t = (position - lo) / (hi - lo)
            p = dict(PRESETS[a] if t < 0.5 else PRESETS[b])
            for k in BLENDED:
                p[k] = PRESETS[a][k] + (PRESETS[b][k] - PRESETS[a][k]) * t
            return p
    return dict(PRESETS[SLIDER_STOPS[-1][1]])


def slider_position(brightness):
    """Where the current glass brightness sits on the transparency slider."""
    for (lo, a), (hi, b) in zip(SLIDER_STOPS, SLIDER_STOPS[1:]):
        ba, bb = PRESETS[a]["brightness"], PRESETS[b]["brightness"]
        if brightness <= bb:
            return lo + (hi - lo) * max(0.0, (brightness - ba) / (bb - ba))
    return 100.0


def ext_settings(uuid, schema_id):
    """Gio.Settings for an extension schema, or None if the extension is missing."""
    schema_dir = os.path.join(EXT_DIR, uuid, "schemas")
    if not os.path.isdir(schema_dir):
        return None
    try:
        src = Gio.SettingsSchemaSource.new_from_directory(
            schema_dir, Gio.SettingsSchemaSource.get_default(), False)
    except GLib.Error:
        return None
    schema = src.lookup(schema_id, False)
    return Gio.Settings.new_full(schema, None, None) if schema else None


def to_variant(value):
    """Rebuild a GVariant from unpacked pipeline data (a{sv} trees)."""
    if isinstance(value, bool):
        return GLib.Variant("b", value)
    if isinstance(value, int):
        return GLib.Variant("i", value)
    if isinstance(value, float):
        return GLib.Variant("d", value)
    if isinstance(value, str):
        return GLib.Variant("s", value)
    if isinstance(value, tuple):
        return GLib.Variant("(" + "d" * len(value) + ")", tuple(float(v) for v in value))
    if isinstance(value, list):
        return GLib.Variant("av", [to_variant(v) for v in value])
    if isinstance(value, dict):
        return GLib.Variant("a{sv}", {k: to_variant(v) for k, v in value.items()})
    raise TypeError(f"unsupported value {value!r}")


class Pipelines:
    """Read and edit effect parameters inside Blur my Shell's 'pipelines' key."""

    def __init__(self, root):
        self.root = root

    def _data(self):
        return self.root.get_value("pipelines").unpack()

    def _effect(self, data, pipeline, effect_type):
        for effect in data.get(pipeline, {}).get("effects", []):
            if effect.get("type") == effect_type:
                return effect
        return None

    def get(self, pipeline, effect_type, param, default):
        effect = self._effect(self._data(), pipeline, effect_type)
        if effect is None:
            return default
        return float(effect.get("params", {}).get(param, default))

    def set(self, pipeline, effect_type, param, value):
        data = self._data()
        effect = self._effect(data, pipeline, effect_type)
        if effect is None:
            return
        effect.setdefault("params", {})[param] = float(value)
        self.root.set_value("pipelines", GLib.Variant(
            "a{sa{sv}}", {k: {kk: to_variant(vv) for kk, vv in v.items()} for k, v in data.items()}))


def set_extension(uuid, enabled):
    subprocess.run(["gnome-extensions", "enable" if enabled else "disable", uuid],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def extension_enabled(uuid):
    return uuid in Gio.Settings.new("org.gnome.shell").get_strv("enabled-extensions")


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Liquid Glass", default_width=560, default_height=780)
        self.root = ext_settings(BMS, BMS_ID)
        self.panel = ext_settings(BMS, BMS_ID + ".panel")
        self.dash = ext_settings(BMS, BMS_ID + ".dash-to-dock")
        self.popup = ext_settings(BMS, BMS_ID + ".popup")
        self.apps = ext_settings(BMS, BMS_ID + ".applications")
        self.dock = ext_settings(DTD, "org.gnome.shell.extensions.dash-to-dock")
        self.anim = ext_settings(D2DA, "org.gnome.shell.extensions.dash2dock-lite")
        self.island = ext_settings(ISLAND, ISLAND_ID)
        self.pipes = Pipelines(self.root) if self.root else None
        self._syncing = False

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        more = Gtk.Button(label="Advanced…", tooltip_text="Open Blur my Shell's full settings")
        more.connect("clicked", lambda *_: subprocess.Popen(["gnome-extensions", "prefs", BMS]))
        header.pack_end(more)
        toolbar.add_top_bar(header)
        self.toast = Adw.ToastOverlay()
        page = Adw.PreferencesPage()
        self.toast.set_child(page)
        toolbar.set_content(self.toast)
        self.set_content(toolbar)

        if self.root is None:
            group = Adw.PreferencesGroup(title="Blur my Shell is not installed",
                                         description="Install it first (run phase3-macos.sh).")
            page.add(group)
            return

        # Presets
        g = Adw.PreferencesGroup(title="Style",
                                 description="Drag Transparency or pick a preset, then fine-tune below. Normal is the default.")
        box = Gtk.Box(spacing=8, homogeneous=True, margin_top=4, margin_bottom=4)
        for name in PRESETS:
            b = Gtk.Button(label=name)
            if name == "Normal":
                b.add_css_class("suggested-action")
            b.connect("clicked", self.on_preset, name)
            box.append(b)
        g.add(box)
        row = Adw.ActionRow(title="Transparency",
                            subtitle="One slider for all the glass, like iOS 27. The middle is the default")
        self.clarity = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.clarity.set_hexpand(True)
        self.clarity.set_size_request(220, -1)
        self.clarity.set_draw_value(False)
        self.clarity.add_mark(0, Gtk.PositionType.BOTTOM, "Tinted")
        self.clarity.add_mark(50, Gtk.PositionType.BOTTOM, None)
        self.clarity.add_mark(100, Gtk.PositionType.BOTTOM, "Clear")
        self.clarity.set_value(slider_position(
            self.pipes.get("pipeline_default", "dual_kawase_blur", "brightness", 0.6)))
        self._clarity_timer = 0
        self.clarity.connect("value-changed", self.on_clarity)
        row.add_suffix(self.clarity)
        g.add(row)
        page.add(g)

        # Top bar
        g = Adw.PreferencesGroup(title="Top bar")
        self.panel_blur = self.switch(g, "Glass top bar", "Blur behind the top bar", self.panel, "blur")
        self.panel_fx = self.effect_row(g, self.panel)
        self.panel_style = self.combo(g, "Bar color", PANEL_STYLES, self.panel, "style-panel")
        page.add(g)

        # Dock
        g = Adw.PreferencesGroup(title="Dock")
        self.dock_blur = self.switch(g, "Glass dock", "Blur behind the dock", self.dash, "blur")
        self.dock_fx = self.effect_row(g, self.dash)
        self.dock_opacity = self.slider(g, "Dock background", "0 = fully clear, 100 = solid", 0, 100, 5,
                                        lambda: self.dock.get_double("background-opacity") * 100 if self.dock else 35,
                                        self.set_dock_opacity)
        if self.dock:
            self.slider(g, "Dock size", "Icon size in pixels (macOS default is about 48)", 24, 96, 2,
                        lambda: self.dock.get_int("dash-max-icon-size"),
                        lambda v: self.dock.set_int("dash-max-icon-size", int(v) // 2 * 2))
        self.d2da = Adw.SwitchRow(title="Animated dock (macOS icon zoom)",
                                  subtitle="Icons grow under the mouse and bounce. Uses Dash2Dock Animated")
        self.d2da.set_sensitive(os.path.isdir(os.path.join(EXT_DIR, D2DA)))
        self.d2da.set_active(extension_enabled(D2DA))
        self.d2da.connect("notify::active", self.on_dock_style)
        g.add(self.d2da)
        if self.anim:
            self.anim_rows = [
                self.slider(g, "Icon zoom", "How much icons grow in a wave under the mouse", 0, 100, 5,
                            lambda: self.anim.get_double("animation-magnify") * 100,
                            lambda v: self.anim.set_double("animation-magnify", v / 100)),
                self.slider(g, "Wave width", "How many neighbouring icons grow with it", 0, 100, 5,
                            lambda: self.anim.get_double("animation-spread") * 100,
                            lambda v: self.anim.set_double("animation-spread", v / 100)),
                self.switch(g, "Bounce when opening apps", "The icon jumps while the app starts, like macOS",
                            self.anim, "open-app-animation"),
            ]
            for r in self.anim_rows:
                (r.get_ancestor(Adw.ActionRow) or r).set_visible(self.d2da.get_active())
        page.add(g)

        # Menus
        g = Adw.PreferencesGroup(title="Menus and notifications")
        self.popup_blur = self.switch(g, "Glass menus", "Menus, notifications, quick settings, dialogs",
                                      self.popup, "blur")
        self.popup_fx = self.effect_row(g, self.popup)
        page.add(g)

        # App windows
        g = Adw.PreferencesGroup(title="App windows",
                                 description="Makes app windows (Settings, Files, …) see-through with blur.")
        self.apps_blur = Adw.SwitchRow(title="Glass app windows")
        self.apps_blur.set_active(self.apps.get_boolean("blur") and self.apps.get_boolean("enable-all"))
        self.apps_blur.connect("notify::active", self.on_apps_blur)
        g.add(self.apps_blur)
        self.apps_opacity = self.slider(g, "Window solidity", "Lower = more see-through", 50, 100, 1,
                                        lambda: self.apps.get_int("opacity") / 2.55,
                                        lambda v: self.apps.set_int("opacity", int(round(v * 2.55))))
        self.apps_dynamic = self.switch(g, "Keep the active window solid",
                                        "Only background windows stay glassy", self.apps, "dynamic-opacity")
        page.add(g)

        # iPhone style
        g = Adw.PreferencesGroup(title="iPhone style",
                                 description="The top-right menu and Settings in the same glass style.")
        if os.path.isdir(os.path.join(EXT_DIR, CONTROL_CENTER)):
            row = Adw.SwitchRow(title="iPhone Control Center",
                                subtitle="Rounded tiles, blue icons when on, thick white sliders")
            row.set_active(extension_enabled(CONTROL_CENTER))
            row.connect("notify::active", lambda r, _p: set_extension(CONTROL_CENTER, r.get_active()))
            g.add(row)
        if os.path.exists(IOS_SETTINGS):
            row = Adw.SwitchRow(title="iPhone-style Settings",
                                subtitle="Coloured icons, glass groups, green switches (reopen apps to see it)")
            row.set_active(os.path.exists(IOS_CSS))
            row.connect("notify::active", lambda r, _p: subprocess.Popen(
                ["bash", IOS_SETTINGS] + ([] if r.get_active() else ["--undo"]),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            g.add(row)
        page.add(g)

        # Strength
        g = Adw.PreferencesGroup(title="Glass strength")
        self.radius = self.slider(g, "Frosted blur", "How strong the blur is", 0, 100, 1,
                                  lambda: self.pipes.get("pipeline_default", "dual_kawase_blur", "unscaled_radius", 30),
                                  lambda v: self.pipes.set("pipeline_default", "dual_kawase_blur", "unscaled_radius", v))
        self.brightness = self.slider(g, "Glass brightness", "Lower = darker glass", 20, 100, 1,
                                      lambda: self.pipes.get("pipeline_default", "dual_kawase_blur", "brightness", 0.6) * 100,
                                      lambda v: self.pipes.set("pipeline_default", "dual_kawase_blur", "brightness", v / 100))
        self.refraction = self.slider(g, "Liquid Glass refraction", "How much the glass bends what is behind it",
                                      0, 100, 1,
                                      lambda: self.pipes.get("pipeline_liquid_glass", "refraction", "strength", 0.5) * 100,
                                      lambda v: self.pipes.set("pipeline_liquid_glass", "refraction", "strength", v / 100))
        page.add(g)

        # Dynamic Island
        self.island_opacity = None
        if self.island:
            g = Adw.PreferencesGroup(title="Dynamic Island",
                                     description="Glass follows light/dark mode and gets more see-through with the presets above.")
            ids = [st[0] for st in ISLAND_STYLES]
            row = Adw.ComboRow(title="Style", model=Gtk.StringList.new([st[1] for st in ISLAND_STYLES]))
            current = self.island.get_string("style")
            row.set_selected(ids.index(current) if current in ids else 0)
            row.connect("notify::selected", lambda r, _p: self.island.set_string("style", ids[r.get_selected()]))
            g.add(row)
            self.island_opacity = self.slider(g, "Glass opacity", "Lower = more see-through", 10, 100, 1,
                                              lambda: self.island.get_int("glass-opacity"),
                                              lambda v: self.island.set_int("glass-opacity", int(v)))
            page.add(g)

    # --- row builders -----------------------------------------------------
    def switch(self, group, title, subtitle, settings, key):
        row = Adw.SwitchRow(title=title, subtitle=subtitle)
        if settings:
            settings.bind(key, row, "active", Gio.SettingsBindFlags.DEFAULT)
        group.add(row)
        return row

    def combo(self, group, title, labels, settings, key):
        row = Adw.ComboRow(title=title, model=Gtk.StringList.new(labels))
        row.set_selected(min(max(settings.get_int(key), 0), len(labels) - 1))
        row.connect("notify::selected", lambda r, _p: settings.set_int(key, r.get_selected()))
        group.add(row)
        return row

    def effect_row(self, group, settings):
        ids = [e[0] for e in EFFECTS]
        row = Adw.ComboRow(title="Effect", model=Gtk.StringList.new([e[1] for e in EFFECTS]))
        current = settings.get_string("pipeline")
        row.set_selected(ids.index(current) if current in ids else 0)
        row.connect("notify::selected", lambda r, _p: settings.set_string("pipeline", ids[r.get_selected()]))
        group.add(row)
        return row

    def slider(self, group, title, subtitle, lo, hi, step, getter, setter):
        row = Adw.ActionRow(title=title, subtitle=subtitle)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
        scale.set_hexpand(True)
        scale.set_size_request(200, -1)
        scale.set_draw_value(True)
        scale.set_value(getter())
        scale.connect("value-changed", lambda s: None if self._syncing else setter(s.get_value()))
        row.add_suffix(scale)
        group.add(row)
        return scale

    # --- actions ------------------------------------------------------------
    def set_dock_opacity(self, value):
        if self.dock:
            self.dock.set_string("transparency-mode", "FIXED")
            self.dock.set_double("background-opacity", value / 100)

    def on_dock_style(self, row, _pspec):
        animated = row.get_active()
        set_extension(D2DA, animated)
        set_extension(DTD, not animated)
        for r in getattr(self, "anim_rows", []):
            (r.get_ancestor(Adw.ActionRow) or r).set_visible(animated)
        self.toast.add_toast(Adw.Toast(title="Animated dock on" if animated else "Classic dock on"))

    def on_apps_blur(self, row, _pspec):
        self.apps.set_boolean("blur", row.get_active())
        self.apps.set_boolean("enable-all", row.get_active())

    def on_clarity(self, scale):
        # wait until the slider rests for a moment: every change rewrites Blur my Shell's effects
        if self._clarity_timer:
            GLib.source_remove(self._clarity_timer)
        self._clarity_timer = GLib.timeout_add(180, self._apply_clarity)

    def _apply_clarity(self):
        self._clarity_timer = 0
        self.apply(blend(self.clarity.get_value()))
        return GLib.SOURCE_REMOVE

    def on_preset(self, _button, name):
        self.apply(PRESETS[name])
        pos = next((x for x, n in SLIDER_STOPS if n == name), None)
        if pos is not None:
            self.clarity.handler_block_by_func(self.on_clarity)
            self.clarity.set_value(pos)
            self.clarity.handler_unblock_by_func(self.on_clarity)
        self.toast.add_toast(Adw.Toast(title=f"{name} style applied"))

    def apply(self, p):
        ids = [e[0] for e in EFFECTS]
        self.panel_blur.set_active(p["panel"])
        self.panel_fx.set_selected(ids.index(p["panel_fx"]))
        self.dock_blur.set_active(p["dock"])
        self.dock_fx.set_selected(ids.index(p["dock_fx"]))
        self.popup_blur.set_active(p["popup"])
        self.popup_fx.set_selected(ids.index(p["popup_fx"]))
        self.apps_blur.set_active(p["apps"])
        self.apps_dynamic.set_active(p["apps_dynamic"])
        self.apps_opacity.set_value(p["apps_opacity"] / 2.55)
        self.dock_opacity.set_value(p["dock_opacity"] * 100)
        self.radius.set_value(p["radius"])
        self.brightness.set_value(p["brightness"] * 100)
        self.refraction.set_value(p["refraction"] * 100)
        if self.island_opacity:
            self.island_opacity.set_value(p["island"])


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self):
        win = self.props.active_window or Window(self)
        win.present()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
