// macOS window buttons for apps that draw their own title bar.
//
// Some apps (Electron apps like the Claude desktop app) ask for no window frame and draw their own
// buttons, so GNOME cannot give them a title bar. This adds the three macOS buttons (red close,
// yellow minimize, green zoom) to the top-left corner of those windows. The buttons are part of
// the window on screen: they move, stack and hide with it, and the app itself is not changed.
// Like macOS, they are grey while the window is in the background and show ×, − and + on hover.

import Clutter from 'gi://Clutter';
import Meta from 'gi://Meta';
import St from 'gi://St';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Config from 'resource:///org/gnome/shell/misc/config.js';

const SHELL_MAJOR = parseInt(Config.PACKAGE_VERSION.split('.')[0]);

// Window classes that get the buttons, and where they sit (logical pixels from the top-left).
// The Claude app already draws its own grey close/minimize/maximize icons on the left (it follows
// GNOME's button layout); the coloured buttons sit right on top of them and hide them.
const APPS = ['com.anthropic.Claude', 'Claude'];
const OFFSET_X = 13;
const OFFSET_Y = 14;

function wantsButtons(win) {
    if (!win || win.get_window_type() !== Meta.WindowType.NORMAL)
        return false;
    const cls = win.get_wm_class() ?? '';
    return APPS.some(a => a.toLowerCase() === cls.toLowerCase());
}

function isMaximized(win) {
    if (typeof win.is_maximized === 'function')
        return win.is_maximized();
    return win.get_maximized() === Meta.MaximizeFlags.BOTH;
}

function toggleMaximize(win) {
    // GNOME 49+ takes no direction argument; older versions need BOTH
    const both = SHELL_MAJOR < 49 ? [Meta.MaximizeFlags.BOTH] : [];
    if (isMaximized(win))
        win.unmaximize(...both);
    else
        win.maximize(...both);
}

class Buttons {
    constructor(actor) {
        this._actor = actor;
        this._win = actor.get_meta_window();
        this.box = new St.BoxLayout({style_class: 'tl-box', reactive: true, track_hover: true});
        const make = (cls, glyph, action) => {
            const b = new St.Button({style_class: `tl-button ${cls}`, can_focus: false,
                label: glyph, y_align: Clutter.ActorAlign.CENTER});
            b.connect('clicked', action);
            this.box.add_child(b);
            return b;
        };
        make('tl-close', '×', () => this._win.delete(global.get_current_time()));
        make('tl-min', '−', () => this._win.minimize());
        make('tl-max', '+', () => toggleMaximize(this._win));
        actor.add_child(this.box);

        this._ids = [
            [this._win, this._win.connect('size-changed', () => this._place())],
            [this._win, this._win.connect('notify::appears-focused', () => this._sync())],
            [this._win, this._win.connect('notify::fullscreen', () => this._sync())],
        ];
        this._place();
        this._sync();
    }

    // the frame (what you see) sits inside the window's buffer, which can have a shadow margin
    _place() {
        const buf = this._win.get_buffer_rect();
        const frame = this._win.get_frame_rect();
        this.box.set_position(frame.x - buf.x + OFFSET_X, frame.y - buf.y + OFFSET_Y);
    }

    _sync() {
        this.box.visible = !this._win.fullscreen;
        if (this._win.appears_focused)
            this.box.remove_style_pseudo_class('backdrop');
        else
            this.box.add_style_pseudo_class('backdrop');
    }

    destroy() {
        for (const [obj, id] of this._ids)
            obj.disconnect(id);
        this._ids = [];
        this.box.destroy();
    }
}

export default class TrafficLightsExtension extends Extension {
    enable() {
        this._buttons = new Map();
        for (const actor of global.get_window_actors())
            this._track(actor);
        this._createdId = global.display.connect('window-created', (_d, win) => {
            // the class and actor are only ready a moment later
            const wait = () => {
                const actor = win.get_compositor_private();
                if (actor)
                    this._track(actor);
            };
            const id = win.connect('shown', () => {
                win.disconnect(id);
                wait();
            });
        });
    }

    _track(actor) {
        const win = actor.get_meta_window?.();
        if (!wantsButtons(win) || this._buttons.has(actor))
            return;
        this._buttons.set(actor, new Buttons(actor));
        actor.connectObject('destroy', () => {
            this._buttons.get(actor)?.destroy();
            this._buttons.delete(actor);
        }, this);
    }

    disable() {
        global.display.disconnect(this._createdId);
        for (const [actor, b] of this._buttons) {
            actor.disconnectObject(this);
            b.destroy();
        }
        this._buttons.clear();
        this._buttons = null;
    }
}
