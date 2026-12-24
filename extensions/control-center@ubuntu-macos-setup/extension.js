// iPhone Control Center for GNOME's top-right menu.
// The look is all in stylesheet.css, which GNOME loads while the extension is on and drops when
// it is turned off. liquidGlass.js adds the Liquid Glass tile, which holds every glass control
// (it replaces the separate Liquid Glass app).
//
// One small fix rides along: the Overview's dash is hidden in this setup (the animated dock
// replaces it), so its icons are never styled and GNOME 50's _adjustIconSize() threw
// "firstIcon.icon is null" into the log every time apps changed. It now waits until the icons exist.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {LiquidGlassIndicator, getPipelineParam} from './liquidGlass.js';
import {FocusBackdrop} from './backdrop.js';
import {applyAutoHide, autoHideWanted} from './topbar.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class ControlCenterExtension extends Extension {
    enable() {
        this._glass = new LiquidGlassIndicator();
        Main.panel.statusArea.quickSettings.addExternalIndicator(this._glass);
        // each part on its own: if one fails, the Control Center look stays
        for (const part of [
            () => this._followDarkMode(),
            () => applyAutoHide(autoHideWanted()),
            () => (this._backdrop = new FocusBackdrop(Main.panel.statusArea.quickSettings.menu)),
        ]) {
            try {
                part();
            } catch (e) {
                logError(e, 'Control Center');
            }
        }

        const dash = Main.overview.dash;
        if (!dash?._adjustIconSize)
            return;
        this._dash = dash;
        const orig = Object.getPrototypeOf(dash)._adjustIconSize;
        dash._adjustIconSize = function () {
            const first = this._box?.get_children().find(c => c.child?._delegate?.icon && !c.animatingOut) ??
                this._showAppsIcon;
            if (!first?.child?._delegate?.icon?.icon)
                return;     // icons not created yet; GNOME calls this again later
            orig.call(this);
        };
    }

    // The animated dock (Dash2Dock Animated) keeps one fixed background colour, and its own
    // blur shows the wallpaper brighter than the top bar does. Keep the two matching in every
    // Liquid Glass style and in both modes: in dark mode the dock gets as dark as the top bar
    // (its tint follows the glass darkening of the chosen style); in light mode both are white
    // glass (the top bar and dock blur use the light recipe), like macOS.
    _followDarkMode() {
        const schemaFrom = (uuid, id) => {
            const dir = GLib.build_filenamev([GLib.get_user_data_dir(), 'gnome-shell', 'extensions',
                uuid, 'schemas']);
            if (!GLib.file_test(dir, GLib.FileTest.IS_DIR))
                return null;
            try {
                const src = Gio.SettingsSchemaSource.new_from_directory(dir,
                    Gio.SettingsSchemaSource.get_default(), false);
                const schema = src.lookup(id, false);
                return schema ? new Gio.Settings({settings_schema: schema}) : null;
            } catch (e) {
                return null;
            }
        };
        const BMS = 'blur-my-shell@aunetx', BMS_ID = 'org.gnome.shell.extensions.blur-my-shell';
        this._dock = schemaFrom('dash2dock-lite@icedman.github.com', 'org.gnome.shell.extensions.dash2dock-lite');
        this._bms = schemaFrom(BMS, BMS_ID);
        this._bmsParts = ['panel', 'dash-to-dock', 'popup'].map(p => schemaFrom(BMS, `${BMS_ID}.${p}`)).filter(Boolean);
        this._iface = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        this._watch = [];

        const sync = () => {
            const dark = this._iface.get_string('color-scheme') === 'prefer-dark';
            for (const part of [Main.panel, Main.panel.statusArea.quickSettings.menu.actor]) {
                if (dark)
                    part.remove_style_class_name('cc-light');
                else
                    part.add_style_class_name('cc-light');
            }
            // top bar, dock blur and menus: light recipe in light mode, dark recipe in dark mode
            for (const part of this._bmsParts) {
                const pipe = part.get_string('pipeline');
                if (!dark && pipe === 'pipeline_default')
                    part.set_string('pipeline', 'pipeline_default_light');
                else if (dark && pipe === 'pipeline_default_light')
                    part.set_string('pipeline', 'pipeline_default');
            }
            if (!this._dock)
                return;
            // glass darkening of the chosen style: 0.45 (Tinted) .. 0.85 (Maximum)
            const bright = this._bms
                ? getPipelineParam(this._bms, 'pipeline_default', 'dual_kawase_blur', 'brightness', 0.6) : 0.6;
            const v = dark ? 0 : 1;
            const a = dark
                ? Math.min(0.75, Math.max(0.3, 1.15 - bright))
                : Math.min(0.6, Math.max(0.3, 0.2 + (1 - bright) * 0.6));
            const [r, , , cur] = this._dock.get_value('background-color').deepUnpack();
            if (r !== v || Math.abs(cur - a) > 0.01)
                this._dock.set_value('background-color', new GLib.Variant('(dddd)', [v, v, v, a]));
        };
        const watch = (obj, sig) => this._watch.push([obj, obj.connect(sig, sync)]);
        watch(this._iface, 'changed::color-scheme');
        if (this._bms)
            watch(this._bms, 'changed::pipelines');
        for (const part of this._bmsParts)
            watch(part, 'changed::pipeline');
        sync();
    }

    disable() {
        applyAutoHide(false);
        Main.panel.remove_style_class_name('cc-light');
        Main.panel.statusArea.quickSettings?.menu.actor.remove_style_class_name('cc-light');
        this._backdrop?.destroy();
        this._backdrop = null;
        for (const [obj, id] of this._watch ?? [])
            obj.disconnect(id);
        this._watch = [];
        this._iface = this._bms = this._dock = null;
        this._bmsParts = [];
        this._glass?.destroy();
        this._glass = null;
        if (this._dash)
            delete this._dash._adjustIconSize;   // back to the class method
        this._dash = null;
    }
}
