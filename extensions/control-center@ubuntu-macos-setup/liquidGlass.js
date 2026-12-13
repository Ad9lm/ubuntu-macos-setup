// Liquid Glass tile for the top-right menu (replaces the separate Liquid Glass app).
//
// The tile turns the glass look up (Liquid Glass) or back to Normal; its arrow opens every
// control: style presets, glass strength and brightness, glass app windows, the animated dock
// (icon zoom, launch bounce), the Dynamic Island style and the iPhone-style Settings look.
// It only changes settings of Blur my Shell, Dash to Dock, Dash2Dock Animated and Dynamic
// Island, all applied live, like the app did.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import * as QuickSettings from 'resource:///org/gnome/shell/ui/quickSettings.js';
import {Slider} from 'resource:///org/gnome/shell/ui/slider.js';

const EXT_DIR = GLib.build_filenamev([GLib.get_user_data_dir(), 'gnome-shell', 'extensions']);
const BMS = 'blur-my-shell@aunetx';
const BMS_ID = 'org.gnome.shell.extensions.blur-my-shell';
const DTD = 'dash-to-dock@micxgx.gmail.com';
const D2DA = 'dash2dock-lite@icedman.github.com';
const ISLAND = 'dynamic-island@ubuntu-macos-setup';
const IOS_SETTINGS = GLib.build_filenamev([GLib.get_user_data_dir(), 'ios-settings', 'install.sh']);
const IOS_CSS = GLib.build_filenamev([GLib.get_user_config_dir(), 'gtk-4.0', 'ios-style.css']);
const STATE = GLib.build_filenamev([GLib.get_user_config_dir(), 'liquid-glass', 'state.ini']);

const PRESETS = {
    'Normal': {fx: 'pipeline_default', apps: false, appsOpacity: 230, appsDynamic: true,
        dockOpacity: 0.35, radius: 30, brightness: 0.6, refraction: 0.5, island: 65},
    'Frosted': {fx: 'pipeline_default', apps: true, appsOpacity: 225, appsDynamic: true,
        dockOpacity: 0.25, radius: 40, brightness: 0.7, refraction: 0.5, island: 58},
    'Liquid Glass': {fx: 'pipeline_liquid_glass', apps: true, appsOpacity: 215, appsDynamic: true,
        dockOpacity: 0.12, radius: 40, brightness: 0.8, refraction: 0.6, island: 48},
    'Maximum': {fx: 'pipeline_liquid_glass', apps: true, appsOpacity: 185, appsDynamic: false,
        dockOpacity: 0.0, radius: 55, brightness: 0.85, refraction: 0.9, island: 36},
};

function extSettings(uuid, schemaId) {
    const dir = GLib.build_filenamev([EXT_DIR, uuid, 'schemas']);
    if (!GLib.file_test(dir, GLib.FileTest.IS_DIR))
        return null;
    try {
        const src = Gio.SettingsSchemaSource.new_from_directory(dir, Gio.SettingsSchemaSource.get_default(), false);
        const schema = src.lookup(schemaId, false);
        return schema ? new Gio.Settings({settings_schema: schema}) : null;
    } catch (e) {
        return null;
    }
}

function readState() {
    const kf = new GLib.KeyFile();
    try {
        kf.load_from_file(STATE, GLib.KeyFileFlags.NONE);
        return kf.get_string('style', 'preset');
    } catch (e) {
        return 'Normal';
    }
}

function writeState(preset) {
    const kf = new GLib.KeyFile();
    kf.set_string('style', 'preset', preset);
    GLib.mkdir_with_parents(GLib.path_get_dirname(STATE), 0o700);
    kf.save_to_file(STATE);
}

// Blur my Shell keeps effect parameters in a nested a{sa{sv}} value.
function getPipelineParam(root, pipeline, type, param, fallback) {
    try {
        const effects = root.get_value('pipelines').deepUnpack()[pipeline]?.effects?.deepUnpack() ?? [];
        for (const e of effects) {
            const fx = e.deepUnpack();
            if (fx.type?.unpack() === type)
                return fx.params?.deepUnpack()[param]?.unpack() ?? fallback;
        }
    } catch (e) {
        logError(e, 'Liquid Glass');
    }
    return fallback;
}

function setPipelineParam(root, pipeline, type, param, value) {
    const data = root.get_value('pipelines').deepUnpack();
    const pipe = data[pipeline];
    if (!pipe?.effects)
        return;
    const effects = pipe.effects.deepUnpack().map(e => {
        const fx = e.deepUnpack();
        if (fx.type?.unpack() !== type)
            return e;
        const params = fx.params ? fx.params.deepUnpack() : {};
        params[param] = new GLib.Variant('d', value);
        fx.params = new GLib.Variant('a{sv}', params);
        return new GLib.Variant('a{sv}', fx);
    });
    pipe.effects = new GLib.Variant('av', effects);
    root.set_value('pipelines', new GLib.Variant('a{sa{sv}}', data));
}

function extensionEnabled(uuid) {
    return global.settings.get_strv('enabled-extensions').includes(uuid);
}

// A menu row with a label and a slider (0..1)
const SliderItem = GObject.registerClass(
class SliderItem extends PopupMenu.PopupBaseMenuItem {
    constructor(label, value, onChange) {
        super({activate: false, style_class: 'liquid-glass-slider-item'});
        const box = new St.BoxLayout({vertical: true, x_expand: true, style: 'spacing: 6px;'});
        box.add_child(new St.Label({text: label, style: 'font-weight: 600;'}));
        this.slider = new Slider(Math.min(Math.max(value, 0), 1));
        this.slider.x_expand = true;
        this._onChange = onChange;
        this.slider.connect('notify::value', () => {
            if (!this._syncing)
                this._onChange(this.slider.value);
        });
        box.add_child(this.slider);
        this.add_child(box);
    }

    setValue(v) {
        this._syncing = true;
        this.slider.value = Math.min(Math.max(v, 0), 1);
        this._syncing = false;
    }
});

export const LiquidGlassToggle = GObject.registerClass(
class LiquidGlassToggle extends QuickSettings.QuickMenuToggle {
    constructor() {
        super({title: 'Liquid Glass', iconName: 'weather-clear-night-symbolic', toggleMode: false, menuEnabled: true});
        this.root = extSettings(BMS, BMS_ID);
        this.panel = extSettings(BMS, `${BMS_ID}.panel`);
        this.dash = extSettings(BMS, `${BMS_ID}.dash-to-dock`);
        this.popup = extSettings(BMS, `${BMS_ID}.popup`);
        this.apps = extSettings(BMS, `${BMS_ID}.applications`);
        this.dock = extSettings(DTD, 'org.gnome.shell.extensions.dash-to-dock');
        this.anim = extSettings(D2DA, 'org.gnome.shell.extensions.dash2dock-lite');
        this.island = extSettings(ISLAND, 'org.gnome.shell.extensions.dynamic-island');
        this._preset = readState();

        this.menu.setHeader('weather-clear-night-symbolic', 'Liquid Glass', 'The glass look of the whole desktop');
        this.connect('clicked', () => this._applyPreset(this._preset === 'Normal' ? 'Liquid Glass' : 'Normal'));

        if (!this.root) {
            this.subtitle = 'Blur my Shell is missing';
            this.reactive = false;
            return;
        }

        // style presets
        this._presetItems = {};
        const styles = new PopupMenu.PopupMenuSection();
        for (const name of Object.keys(PRESETS)) {
            const item = new PopupMenu.PopupMenuItem(name);
            item.connect('activate', () => this._applyPreset(name));
            styles.addMenuItem(item);
            this._presetItems[name] = item;
        }
        this.menu.addMenuItem(styles);
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        // strength
        this._radius = new SliderItem('Glass blur',
            getPipelineParam(this.root, 'pipeline_default', 'dual_kawase_blur', 'unscaled_radius', 30) / 100,
            v => setPipelineParam(this.root, 'pipeline_default', 'dual_kawase_blur', 'unscaled_radius', Math.round(v * 100)));
        this._brightness = new SliderItem('Glass brightness',
            (getPipelineParam(this.root, 'pipeline_default', 'dual_kawase_blur', 'brightness', 0.6) - 0.2) / 0.8,
            v => setPipelineParam(this.root, 'pipeline_default', 'dual_kawase_blur', 'brightness', 0.2 + v * 0.8));
        this.menu.addMenuItem(this._radius);
        this.menu.addMenuItem(this._brightness);

        // app windows
        if (this.apps) {
            this._appsSwitch = new PopupMenu.PopupSwitchMenuItem('Glass app windows',
                this.apps.get_boolean('blur') && this.apps.get_boolean('enable-all'));
            this._appsSwitch.connect('toggled', (_i, on) => {
                this.apps.set_boolean('blur', on);
                this.apps.set_boolean('enable-all', on);
            });
            this.menu.addMenuItem(this._appsSwitch);
        }
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        // dock
        if (GLib.file_test(GLib.build_filenamev([EXT_DIR, D2DA]), GLib.FileTest.IS_DIR)) {
            this._animDock = new PopupMenu.PopupSwitchMenuItem('Animated dock (icon zoom)', extensionEnabled(D2DA));
            this._animDock.connect('toggled', (_i, on) => this._setDockAnimated(on));
            this.menu.addMenuItem(this._animDock);
            if (this.anim) {
                this._zoom = new SliderItem('Icon zoom', this.anim.get_double('animation-magnify'),
                    v => this.anim.set_double('animation-magnify', Math.round(v * 20) / 20));
                this._bounce = new PopupMenu.PopupSwitchMenuItem('Bounce when opening apps',
                    this.anim.get_boolean('open-app-animation'));
                this._bounce.connect('toggled', (_i, on) => this.anim.set_boolean('open-app-animation', on));
                this.menu.addMenuItem(this._zoom);
                this.menu.addMenuItem(this._bounce);
                this._zoom.visible = this._bounce.visible = extensionEnabled(D2DA);
            }
        }

        // Dynamic Island and iPhone-style Settings
        if (this.island) {
            this._islandGlass = new PopupMenu.PopupSwitchMenuItem('Glass Dynamic Island',
                this.island.get_string('style') === 'glass');
            this._islandGlass.connect('toggled', (_i, on) => this.island.set_string('style', on ? 'glass' : 'black'));
            this.menu.addMenuItem(this._islandGlass);
        }
        if (GLib.file_test(IOS_SETTINGS, GLib.FileTest.EXISTS)) {
            this._iosSettings = new PopupMenu.PopupSwitchMenuItem('iPhone-style Settings',
                GLib.file_test(IOS_CSS, GLib.FileTest.EXISTS));
            this._iosSettings.connect('toggled', (_i, on) => {
                try {
                    Gio.Subprocess.new(['bash', IOS_SETTINGS, ...(on ? [] : ['--undo'])],
                        Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE);
                } catch (e) {
                    logError(e, 'Liquid Glass');
                }
            });
            this.menu.addMenuItem(this._iosSettings);
        }

        this._sync();
    }

    _sync() {
        this.checked = this._preset !== 'Normal';
        this.subtitle = this._preset;
        for (const [name, item] of Object.entries(this._presetItems ?? {}))
            item.setOrnament(name === this._preset ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
    }

    _applyPreset(name) {
        const p = PRESETS[name];
        if (!p || !this.root)
            return;
        for (const s of [this.panel, this.dash, this.popup].filter(Boolean)) {
            s.set_boolean('blur', true);
            s.set_string('pipeline', p.fx);
        }
        if (this.apps) {
            this.apps.set_boolean('blur', p.apps);
            this.apps.set_boolean('enable-all', p.apps);
            this.apps.set_int('opacity', p.appsOpacity);
            this.apps.set_boolean('dynamic-opacity', p.appsDynamic);
            this._appsSwitch?.setToggleState(p.apps);
        }
        if (this.dock) {
            this.dock.set_string('transparency-mode', 'FIXED');
            this.dock.set_double('background-opacity', p.dockOpacity);
        }
        setPipelineParam(this.root, 'pipeline_default', 'dual_kawase_blur', 'unscaled_radius', p.radius);
        setPipelineParam(this.root, 'pipeline_default', 'dual_kawase_blur', 'brightness', p.brightness);
        setPipelineParam(this.root, 'pipeline_liquid_glass', 'refraction', 'strength', p.refraction);
        this.island?.set_int('glass-opacity', p.island);
        this._radius?.setValue(p.radius / 100);
        this._brightness?.setValue((p.brightness - 0.2) / 0.8);
        this._preset = name;
        writeState(name);
        this._sync();
    }

    _setDockAnimated(on) {
        const mgr = Main.extensionManager;
        if (on) {
            mgr.disableExtension(DTD);
            mgr.enableExtension(D2DA);
        } else {
            mgr.disableExtension(D2DA);
            mgr.enableExtension(DTD);
        }
        if (this._zoom)
            this._zoom.visible = on;
        if (this._bounce)
            this._bounce.visible = on;
    }
});

export const LiquidGlassIndicator = GObject.registerClass(
class LiquidGlassIndicator extends QuickSettings.SystemIndicator {
    constructor() {
        super();
        this.quickSettingsItems.push(new LiquidGlassToggle());
    }

    destroy() {
        this.quickSettingsItems.forEach(item => item.destroy());
        super.destroy();
    }
});
