#!/usr/bin/env python3
"""AI Webcam Pro: control panel for engine.py (GTK4 / libadwaita).

Live preview of what the virtual camera sends, with toggles and sliders that change
the running pipeline instantly, and an FPS / GPU-time / latency readout.
"""
import os
import sys
import threading

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
APP_ID = "io.github.ubuntu_macos_setup.AIWebcam"

CSS = b"""
.cam-preview { background: #000; border-radius: 14px; }
.cam-stats { font-feature-settings: "tnum"; }
.cam-badge { background: alpha(#000, 0.55); color: white; border-radius: 8px; padding: 4px 8px;
             font-size: 0.85em; font-weight: bold; }
"""


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="AI Webcam Pro", default_width=1280, default_height=720)
        self.engine = None
        self.settings = None
        self.latest = None
        self.lock = threading.Lock()
        self.pending = False

        # ---------------- preview
        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, hexpand=True, vexpand=True,
                                   css_classes=["cam-preview"])
        self.status = Adw.StatusPage(icon_name="camera-web-symbolic", title="Starting the GPU…",
                                     description="Loading the AI models")
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self.status, "status")
        over = Gtk.Overlay(child=self.picture)
        self.badge_l = Gtk.Label(label="ORIGINAL", css_classes=["cam-badge"], halign=Gtk.Align.START,
                                 valign=Gtk.Align.START, margin_start=12, margin_top=12, visible=False)
        self.badge_r = Gtk.Label(label="AI ENHANCED", css_classes=["cam-badge"], halign=Gtk.Align.END,
                                 valign=Gtk.Align.START, margin_end=12, margin_top=12, visible=False)
        over.add_overlay(self.badge_l)
        over.add_overlay(self.badge_r)
        self.stack.add_named(over, "preview")
        preview_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=12, margin_end=6,
                              margin_top=6, margin_bottom=12)
        preview_box.append(self.stack)

        # ---------------- controls
        page = Adw.PreferencesPage()
        page.set_size_request(340, -1)

        g = Adw.PreferencesGroup(title="Status")
        self.fps_row = Adw.ActionRow(title="Speed", subtitle="–", css_classes=["cam-stats"])
        self.gpu_row = Adw.ActionRow(title="GPU time", subtitle="–", css_classes=["cam-stats"])
        self.out_row = Adw.ActionRow(title="Virtual camera", subtitle="–", subtitle_lines=2)
        for r in (self.fps_row, self.gpu_row, self.out_row):
            g.add(r)
        page.add(g)

        g = Adw.PreferencesGroup(title="Camera")
        from engine import video_devices, VCAM_LABEL
        cams = [(p, n) for p, n in video_devices() if n != VCAM_LABEL and "dummy" not in n.lower()]
        self.cams = cams or [("/dev/video0", "Camera")]
        self.cam_row = Adw.ComboRow(title="Webcam", model=Gtk.StringList.new(
            [f"{n} ({p.rsplit('/', 1)[-1]})" for p, n in self.cams]))
        g.add(self.cam_row)
        self.output_sw = Adw.SwitchRow(title="Send to virtual camera", active=True,
                                       subtitle=f"Shows up as “{VCAM_LABEL}” in Zoom, OBS, browsers")
        g.add(self.output_sw)
        self.mirror_sw = Adw.SwitchRow(title="Mirror", active=False)
        g.add(self.mirror_sw)
        page.add(g)

        g = Adw.PreferencesGroup(title="AI enhancement")
        self.up_sw = Adw.SwitchRow(title="AI upscale and denoise", subtitle="720p → 1080p (Real-ESRGAN)", active=True)
        g.add(self.up_sw)
        self.quality = Adw.ComboRow(title="Upscale quality", model=Gtk.StringList.new(
            ["Fast (30 fps)", "Quality (slower)"]), selected=0)
        g.add(self.quality)
        self.strength = self._slider(g, "AI strength", 0.7)
        self.denoise = self._slider(g, "Denoise", 0.6)
        self.color = self._slider(g, "Low light and colour boost", 0.5)
        self.sharp = self._slider(g, "Sharpen face details", 0.4)
        self.up_sw.bind_property("active", self.quality, "sensitive", 2)
        self.up_sw.bind_property("active", self.denoise, "sensitive", 2)
        self.up_sw.bind_property("active", self.strength, "sensitive", 2)
        page.add(g)

        g = Adw.PreferencesGroup(title="Background")
        self.blur = Adw.ToggleGroup(halign=Gtk.Align.CENTER, margin_top=6)
        for name, label in (("0", "Off"), ("1", "Light"), ("2", "Strong")):
            self.blur.add(Adw.Toggle(name=name, label=label))
        self.blur.set_active_name("0")
        brow = Adw.ActionRow(title="Background blur")
        brow.add_suffix(self.blur)
        g.add(brow)
        page.add(g)

        g = Adw.PreferencesGroup(title="Preview")
        self.split_sw = Adw.SwitchRow(title="Before / after", subtitle="Left: camera, right: AI")
        g.add(self.split_sw)
        page.add(g)

        split = Adw.OverlaySplitView(content=preview_box, sidebar=page, sidebar_position=Gtk.PackType.END,
                                     min_sidebar_width=340, max_sidebar_width=380)
        hb = Adw.HeaderBar()
        tv = Adw.ToolbarView(content=split)
        tv.add_top_bar(hb)
        self.set_content(tv)

        for w, sig in ((self.cam_row, "notify::selected"), (self.output_sw, "notify::active"),
                       (self.mirror_sw, "notify::active"), (self.up_sw, "notify::active"),
                       (self.quality, "notify::selected"), (self.blur, "notify::active-name"),
                       (self.split_sw, "notify::active")):
            w.connect(sig, self.apply)
        for sc in (self.strength, self.denoise, self.color, self.sharp):
            sc.connect("value-changed", self.apply)

        self.connect("close-request", self.on_close)
        threading.Thread(target=self._boot, daemon=True).start()
        GLib.timeout_add(500, self.update_stats)

    def _slider(self, group, title, value):
        row = Adw.ActionRow(title=title)
        sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 1, 0.05)
        sc.set_value(value)
        sc.set_hexpand(True)
        sc.set_size_request(150, -1)
        sc.set_draw_value(False)
        row.add_suffix(sc)
        group.add(row)
        return sc

    # ------------------------------------------------------------------ engine
    def _boot(self):
        try:
            import engine
            self.settings = engine.Settings()
            self.engine = engine.Engine(self.settings, on_preview=self.on_frame)
        except Exception as e:  # missing CUDA, models, packages...
            GLib.idle_add(self._fail, f"{type(e).__name__}: {e}")
            return
        GLib.idle_add(self._started)

    def _fail(self, msg):
        self.status.set_title("Could not start")
        self.status.set_description(msg + "\n\nRun ai-webcam/setup.sh, then try again.")
        self.status.set_icon_name("dialog-warning-symbolic")
        return False

    def _started(self):
        self.apply()
        self.engine.start()
        return False

    def apply(self, *_):
        s = self.settings
        if s is None:
            return
        s.camera = self.cams[self.cam_row.get_selected()][0]
        s.output_on = self.output_sw.get_active()
        s.mirror = self.mirror_sw.get_active()
        s.upscale = self.up_sw.get_active()
        s.sr_quality = self.quality.get_selected()
        s.denoise = self.denoise.get_value()
        s.ai_strength = self.strength.get_value()
        s.color = self.color.get_value()
        s.sharpen = self.sharp.get_value()
        s.blur = int(self.blur.get_active_name() or 0)
        s.split = self.split_sw.get_active()
        self.badge_l.set_visible(s.split)
        self.badge_r.set_visible(s.split)

    def on_frame(self, rgb):            # engine thread
        with self.lock:
            self.latest = rgb
            if self.pending:
                return
            self.pending = True
        GLib.idle_add(self._show)

    def _show(self):
        with self.lock:
            rgb, self.latest, self.pending = self.latest, None, False
        if rgb is not None:
            h, w = rgb.shape[:2]
            tex = Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(rgb.tobytes()), w * 3)
            self.picture.set_paintable(tex)
            if self.stack.get_visible_child_name() != "preview":
                self.stack.set_visible_child_name("preview")
        return False

    def update_stats(self):
        e = self.engine
        if e is not None:
            st = e.stats
            budget = "✓" if st.frame_ms and st.frame_ms < 25 else "⚠" if st.frame_ms else ""
            self.fps_row.set_subtitle(f"{st.fps:.0f} fps   ·   latency {st.latency_ms:.0f} ms")
            self.gpu_row.set_subtitle(f"GPU {st.gpu_ms:.1f} ms   ·   frame {st.frame_ms:.1f} ms {budget}"
                                      f"   ·   VRAM {st.vram_mb:.0f} MB")
            self.out_row.set_subtitle(st.error or st.output or "–")
            note = e.trt.status if e.trt else ""
            self.gpu_row.set_title(f"GPU · {st.backend}" if st.backend else "GPU time")
            if note:
                self.gpu_row.set_subtitle(note)
            if not e.running and st.error:
                self._fail(st.error)
                self.stack.set_visible_child_name("status")
        return True

    def on_close(self, *_):
        if self.engine:
            self.engine.stop()
        return False


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.connect("activate", self.on_activate)

    def on_activate(self, app):
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        win = self.props.active_window or Window(self)
        win.present()


if __name__ == "__main__":
    sys.exit(App().run(sys.argv))
