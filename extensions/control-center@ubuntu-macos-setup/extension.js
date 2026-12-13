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
import {LiquidGlassIndicator} from './liquidGlass.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class ControlCenterExtension extends Extension {
    enable() {
        this._glass = new LiquidGlassIndicator();
        Main.panel.statusArea.quickSettings.addExternalIndicator(this._glass);
        this._followDarkMode();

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

    // The animated dock (Dash2Dock Animated) keeps one fixed background colour. Make it white
    // glass in light mode and dark glass in dark mode, keeping the transparency already set.
    _followDarkMode() {
        const dir = GLib.build_filenamev([GLib.get_user_data_dir(), 'gnome-shell', 'extensions',
            'dash2dock-lite@icedman.github.com', 'schemas']);
        if (!GLib.file_test(dir, GLib.FileTest.IS_DIR))
            return;
        try {
            const src = Gio.SettingsSchemaSource.new_from_directory(dir,
                Gio.SettingsSchemaSource.get_default(), false);
            const schema = src.lookup('org.gnome.shell.extensions.dash2dock-lite', false);
            if (!schema)
                return;
            this._dock = new Gio.Settings({settings_schema: schema});
        } catch (e) {
            return;
        }
        this._iface = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        const sync = () => {
            const dark = this._iface.get_string('color-scheme') === 'prefer-dark';
            const [r, , , a] = this._dock.get_value('background-color').deepUnpack();
            const v = dark ? 0 : 1;
            if (r !== v)
                this._dock.set_value('background-color',
                    new GLib.Variant('(dddd)', [v, v, v, dark ? a : Math.max(a, 0.3)]));
        };
        this._ifaceId = this._iface.connect('changed::color-scheme', sync);
        sync();
    }

    disable() {
        if (this._ifaceId)
            this._iface.disconnect(this._ifaceId);
        this._ifaceId = 0;
        this._iface = null;
        this._dock = null;
        this._glass?.destroy();
        this._glass = null;
        if (this._dash)
            delete this._dash._adjustIconSize;   // back to the class method
        this._dash = null;
    }
}
