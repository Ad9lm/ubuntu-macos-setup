// Liquid Glass tile for the top-right menu (replaces the separate Liquid Glass app).
//
// The tile turns the glass look up (Liquid Glass) or back to Normal; its arrow opens every
// control: one Transparency slider (Tinted to Clear, like iOS 27), style presets, glass app windows, the animated dock
// (icon zoom, launch bounce), the Dynamic Island style and the iPhone-style Settings look.
// It only changes settings of Blur my Shell, Dash to Dock, Dash2Dock Animated and Dynamic
// Island, all applied live, like the app did.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import * as QuickSettings from 'resource:///org/gnome/shell/ui/quickSettings.js';
import {Slider} from 'resource:///org/gnome/shell/ui/slider.js';
import {applyAutoHide, autoHideWanted, setAutoHideWanted} from './topbar.js';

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
    'Tinted': {fx: 'pipeline_default', apps: false, appsOpacity: 245, appsDynamic: true,
        dockOpacity: 0.70, radius: 25, brightness: 0.45, refraction: 0.4, island: 85},
    'Normal': {fx: 'pipeline_default', apps: false, appsOpacity: 230, appsDynamic: true,
        dockOpacity: 0.35, radius: 30, brightness: 0.6, refraction: 0.5, island: 65},
    'Frosted': {fx: 'pipeline_default', apps: true, appsOpacity: 225, appsDynamic: true,
        dockOpacity: 0.25, radius: 40, brightness: 0.7, refraction: 0.5, island: 58},
    'Liquid Glass': {fx: 'pipeline_liquid_glass', apps: true, appsOpacity: 215, appsDynamic: true,
        dockOpacity: 0.12, radius: 40, brightness: 0.8, refraction: 0.6, island: 48},
    'Maximum': {fx: 'pipeline_liquid_glass', apps: true, appsOpacity: 185, appsDynamic: false,
        dockOpacity: 0.0, radius: 55, brightness: 0.85, refraction: 0.9, island: 36},
};

// One Transparency slider like iOS 27 (Settings > Appearance > Liquid Glass): 0 = tinted,
// the middle = Normal, 1 = clearest. Positions between two presets blend their numbers.
const STOPS = [[0, 'Tinted'], [0.5, 'Normal'], [0.67, 'Frosted'], [0.83, 'Liquid Glass'], [1, 'Maximum']];
const BLENDED = ['appsOpacity', 'dockOpacity', 'radius', 'brightness', 'refraction', 'island'];

function blend(pos) {
    for (let i = 0; i < STOPS.length - 1; i++) {
        const [lo, a] = STOPS[i], [hi, b] = STOPS[i + 1];
        if (pos <= hi) {
            const t = (pos - lo) / (hi - lo);
            const p = {...(t < 0.5 ? PRESETS[a] : PRESETS[b])};
            for (const k of BLENDED)
                p[k] = PRESETS[a][k] + (PRESETS[b][k] - PRESETS[a][k]) * t;
            return [p, t < 0.5 ? a : b];
        }
    }
    return [{...PRESETS.Maximum}, 'Maximum'];
}

function sliderPosition(brightness) {
    for (let i = 0; i < STOPS.length - 1; i++) {
        const [lo, a] = STOPS[i], [hi, b] = STOPS[i + 1];
        const ba = PRESETS[a].brightness, bb = PRESETS[b].brightness;
        if (brightness <= bb)
            return lo + (hi - lo) * Math.max(0, (brightness - ba) / (bb - ba));
    }
    return 1;
}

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
export function getPipelineParam(root, pipeline, type, param, fallback) {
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

// A switch row that leaves the list open, so several can be changed in one go (like iOS)
function switchItem(label, on) {
    const item = new PopupMenu.PopupSwitchMenuItem(label, on);
    item.activate = () => item.toggle();
    return item;
}

// A menu row with a label and a slider (0..1)
const SliderItem = GObject.registerClass(
class SliderItem extends PopupMenu.PopupBaseMenuItem {
    constructor(label, value, onChange) {
        super({activate: false, style_class: 'liquid-glass-slider-item'});
        const box = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, x_expand: true, style: 'spacing: 6px;'});
        this.label = new St.Label({text: label, style: 'font-weight: 600;'});
        box.add_child(this.label);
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

        // style presets: one row of buttons, like an iOS segmented control, so the list fits
        this.menu.box.add_style_class_name('liquid-glass-menu');
        this._presetItems = {};
        const row = new PopupMenu.PopupBaseMenuItem({activate: false, can_focus: false,
            style_class: 'liquid-glass-presets-item'});
        const seg = new St.BoxLayout({style_class: 'liquid-glass-presets', x_expand: true});
        for (const name of Object.keys(PRESETS)) {
            const b = new St.Button({style_class: 'liquid-glass-preset', x_expand: true, can_focus: true});
            const l = new St.Label({text: name, x_align: Clutter.ActorAlign.CENTER});
            l.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;    // never cut the name
            b.set_child(l);
            b.connect('clicked', () => this._applyPreset(name));
            seg.add_child(b);
            this._presetItems[name] = b;
        }
        row.add_child(seg);
        this.menu.addMenuItem(row);

        // one Transparency slider, like iOS 27
        this._transparency = new SliderItem('Transparency',
            sliderPosition(getPipelineParam(this.root, 'pipeline_default', 'dual_kawase_blur', 'brightness', 0.6)),
            v => {
                const [p, nearest] = blend(v);
                this._apply(p, nearest, false);
            });
        this.menu.addMenuItem(this._transparency);

        const dock = this._group('Dock');
        const desktop = this._group('Desktop');

        // app windows
        if (this.apps) {
            this._appsSwitch = switchItem('Glass app windows',
                this.apps.get_boolean('blur') && this.apps.get_boolean('enable-all'));
            this._appsSwitch.connect('toggled', (_i, on) => {
                this.apps.set_boolean('blur', on);
                this.apps.set_boolean('enable-all', on);
            });
            desktop.addMenuItem(this._appsSwitch);
        }

        // dock
        if (GLib.file_test(GLib.build_filenamev([EXT_DIR, D2DA]), GLib.FileTest.IS_DIR)) {
            this._animDock = switchItem('Animated dock', extensionEnabled(D2DA));
            this._animDock.connect('toggled', (_i, on) => this._setDockAnimated(on));
            dock.addMenuItem(this._animDock);
            if (this.anim) {
                this._zoom = new SliderItem('Icon zoom', this.anim.get_double('animation-magnify'),
                    v => this.anim.set_double('animation-magnify', Math.round(v * 20) / 20));
                this._bounce = switchItem('Bounce when opening',
                    this.anim.get_boolean('open-app-animation'));
                this._bounce.connect('toggled', (_i, on) => this.anim.set_boolean('open-app-animation', on));
                // on: the dock stays put and maximized windows stop above it;
                // off: it steps aside when a window reaches it (push the pointer down to bring it back)
                this._keepDock = switchItem('Always visible',
                    !this.anim.get_boolean('autohide-dash'));
                this._keepDock.connect('toggled', (_i, on) => this.anim.set_boolean('autohide-dash', !on));
                dock.addMenuItem(this._zoom);
                dock.addMenuItem(this._bounce);
                dock.addMenuItem(this._keepDock);
                this._zoom.visible = this._bounce.visible = this._keepDock.visible = extensionEnabled(D2DA);
            }
        }

        // top bar that hides itself (like macOS) and comes back at the top edge
        this._topbar = switchItem('Auto-hide top bar', autoHideWanted());
        this._topbar.connect('toggled', (_i, on) => {
            setAutoHideWanted(on);
            applyAutoHide(on);
        });
        desktop.addMenuItem(this._topbar);

        // Dynamic Island and iPhone-style Settings
        if (this.island) {
            this._islandGlass = switchItem('Glass Dynamic Island',
                this.island.get_string('style') === 'glass');
            this._islandGlass.connect('toggled', (_i, on) => this.island.set_string('style', on ? 'glass' : 'black'));
            desktop.addMenuItem(this._islandGlass);
        }
        if (GLib.file_test(IOS_SETTINGS, GLib.FileTest.EXISTS)) {
            this._iosSettings = switchItem('iPhone-style Settings',
                GLib.file_test(IOS_CSS, GLib.FileTest.EXISTS));
            this._iosSettings.connect('toggled', (_i, on) => {
                try {
                    Gio.Subprocess.new(['bash', IOS_SETTINGS, ...(on ? [] : ['--undo'])],
                        Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE);
                } catch (e) {
                    logError(e, 'Liquid Glass');
                }
            });
            desktop.addMenuItem(this._iosSettings);
        }

        this._makeScrollable();
        this._sync();
    }

    // A titled card of rows, like the groups in iPhone Settings
    _group(title) {
        this.menu.box.add_child(new St.Label({text: title, style_class: 'liquid-glass-group-title'}));
        const section = new PopupMenu.PopupMenuSection();
        section.actor.add_style_class_name('liquid-glass-group');
        this.menu.addMenuItem(section);
        return section;
    }

    // Like the iPhone, the opened list takes the place of the other tiles, so it fits on the
    // screen as a whole; on a very low screen the rest scrolls inside it under a fixed header.
    _makeScrollable() {
        const content = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, x_expand: true});
        for (const child of this.menu.box.get_children()) {
            if (child === this.menu._header)
                continue;
            this.menu.box.remove_child(child);
            content.add_child(child);
        }
        this._scroll = new St.ScrollView({
            style_class: 'liquid-glass-scroll',
            hscrollbar_policy: St.PolicyType.NEVER,
            vscrollbar_policy: St.PolicyType.AUTOMATIC,
            overlay_scrollbars: false,
            x_expand: true,
            child: content,
        });
        this.menu.box.add_child(this._scroll);
        const open = this.menu.open.bind(this.menu);
        this.menu.open = animate => {
            this._hideOthers();
            this._fitToScreen();
            open(animate);
        };
        this.menu.connect('open-state-changed', (_m, isOpen) => {
            if (!isOpen)
                this._showOthers();
        });
    }

    _hideOthers() {
        this._showOthers();
        this._hidden = (this.get_parent()?.get_children() ?? []).filter(c =>
            c !== this && c.visible &&
            (c instanceof QuickSettings.QuickToggle || c instanceof QuickSettings.QuickMenuToggle));
        // the tile moves up to the first of the hidden rows
        this._top = Math.min(...[this, ...this._hidden].map(c => c.get_transformed_position()[1]));
        this._hidden.forEach(c => c.hide());
    }

    _showOthers() {
        this._hidden?.forEach(c => c.show());
        this._hidden = null;
    }

    _fitToScreen() {
        const monitor = Main.layoutManager.findMonitorForActor(this) ?? Main.layoutManager.primaryMonitor;
        if (!monitor || !this._scroll)
            return;
        const [, headerH] = this.menu._header?.visible ? this.menu._header.get_preferred_height(-1) : [0, 0];
        // what is left down to the screen's bottom edge, minus the menus' own padding
        const avail = monitor.y + monitor.height - (this._top + this.height) - headerH - 64;
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        // rows keep their full height: scroll rather than squeeze them into each other
        const content = this._scroll.child;
        content.min_height_set = false;
        content.min_height = content.get_preferred_height(-1)[1];
        // no empty scroll bar when everything fits
        const max = Math.max(140, Math.floor(avail / scale));
        this._scroll.vscrollbar_policy = content.min_height / scale > max
            ? St.PolicyType.AUTOMATIC : St.PolicyType.NEVER;
        this._scroll.style = `max-height: ${max}px;`;
        this._scroll.vadjustment.value = 0;
    }

    _sync() {
        this.checked = this._preset !== 'Normal';
        this.subtitle = this._preset;
        if (this._transparency)
            this._transparency.label.text = `Transparency: ${this._preset}`;
        for (const [name, b] of Object.entries(this._presetItems ?? {})) {
            if (name === this._preset)
                b.add_style_pseudo_class('checked');
            else
                b.remove_style_pseudo_class('checked');
        }
    }

    _applyPreset(name) {
        if (!PRESETS[name] || !this.root)
            return;
        this._apply(PRESETS[name], name, true);
        this._transparency?.setValue(STOPS.find(([, n]) => n === name)?.[0] ?? 0.5);
    }

    // p: preset numbers; name: preset shown as chosen; switches: also set the on/off choices
    _apply(p, name, switches) {
        for (const s of [this.panel, this.dash, this.popup].filter(Boolean)) {
            s.set_boolean('blur', true);
            s.set_string('pipeline', p.fx);
        }
        if (this.apps) {
            if (switches) {
                this.apps.set_boolean('blur', p.apps);
                this.apps.set_boolean('enable-all', p.apps);
                this.apps.set_boolean('dynamic-opacity', p.appsDynamic);
                this._appsSwitch?.setToggleState(p.apps);
            }
            this.apps.set_int('opacity', Math.round(p.appsOpacity));
        }
        if (this.dock) {
            this.dock.set_string('transparency-mode', 'FIXED');
            this.dock.set_double('background-opacity', p.dockOpacity);
        }
        setPipelineParam(this.root, 'pipeline_default', 'dual_kawase_blur', 'unscaled_radius', Math.round(p.radius));
        setPipelineParam(this.root, 'pipeline_default', 'dual_kawase_blur', 'brightness', p.brightness);
        setPipelineParam(this.root, 'pipeline_liquid_glass', 'refraction', 'strength', p.refraction);
        this.island?.set_int('glass-opacity', Math.round(p.island));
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
        if (this._keepDock)
            this._keepDock.visible = on;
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
