// Top bar that hides itself, like macOS "Automatically hide and show the menu bar".
//
// The bar slides up out of sight and windows get the whole screen height. Moving the pointer to
// the top edge brings it back; it slides away again a moment after the pointer leaves it, but
// stays while one of its menus is open and while the Overview is showing. The Dynamic Island is
// a separate piece and stays in place. Turned off by the file ~/.config/liquid-glass/topbar-shown.

import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const OFF_FLAG = GLib.build_filenamev([GLib.get_user_config_dir(), 'liquid-glass', 'topbar-shown']);
const SLIDE_MS = 220;
const HIDE_DELAY_MS = 700;

export function autoHideWanted() {
    return !GLib.file_test(OFF_FLAG, GLib.FileTest.EXISTS);
}

export function setAutoHideWanted(on) {
    if (on) {
        GLib.unlink(OFF_FLAG);
    } else {
        GLib.mkdir_with_parents(GLib.path_get_dirname(OFF_FLAG), 0o700);
        GLib.file_set_contents(OFF_FLAG, '');
    }
}

export class TopBarAutoHide {
    constructor() {
        this._box = Main.layoutManager.panelBox;
        this._shown = true;
        this._hideId = 0;

        // no reserved space: windows use the full height while the bar is away
        Main.layoutManager.untrackChrome(this._box);
        Main.layoutManager.trackChrome(this._box, {affectsStruts: false, trackFullscreen: true});

        // thin strip along the top edge that brings the bar back
        this._edge = new St.Widget({reactive: true, height: 2, name: 'topbar-hot-edge'});
        Main.layoutManager.addTopChrome(this._edge, {trackFullscreen: true});
        this._placeEdge();

        this._box.reactive = true;
        this._box.track_hover = true;
        this._ids = [
            [this._edge, this._edge.connect('enter-event', () => this._show())],
            [this._box, this._box.connect('notify::hover', () => this._sync())],
            [Main.overview, Main.overview.connect('showing', () => this._show())],
            [Main.overview, Main.overview.connect('hidden', () => this._sync())],
            [Main.layoutManager, Main.layoutManager.connect('monitors-changed', () => this._placeEdge())],
        ];
        this._scheduleHide(1500);
    }

    _placeEdge() {
        const m = Main.layoutManager.primaryMonitor;
        if (!m)
            return;
        this._edge.set_position(m.x, m.y);
        this._edge.set_width(m.width);
    }

    // asked from the pointer's place, not hover events, which can be missed while the bar slides
    _pointerOnBar() {
        const m = Main.layoutManager.primaryMonitor;
        const [x, y] = global.get_pointer();
        return !!m && this._shown && x >= m.x && x < m.x + m.width && y >= m.y && y < m.y + this._box.height;
    }

    _busy() {
        return this._pointerOnBar() || Main.overview.visible || !!Main.panel.menuManager.activeMenu;
    }

    _sync() {
        if (this._busy())
            this._show();
        else if (this._shown)
            this._scheduleHide(HIDE_DELAY_MS);
    }

    _show() {
        this._cancelHide();
        this._scheduleHide(HIDE_DELAY_MS);
        if (this._shown)
            return;
        this._shown = true;
        this._box.ease({translation_y: 0, duration: SLIDE_MS, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }

    _scheduleHide(ms) {
        if (this._hideId)
            return;
        this._hideId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
            // a menu, the pointer or the Overview keeps it: look again in a moment
            if (this._busy())
                return GLib.SOURCE_CONTINUE;
            this._hideId = 0;
            if (this._shown) {
                this._shown = false;
                this._box.ease({translation_y: -this._box.height, duration: SLIDE_MS,
                    mode: Clutter.AnimationMode.EASE_IN_QUAD});
            }
            return GLib.SOURCE_REMOVE;
        });
    }

    _cancelHide() {
        if (this._hideId)
            GLib.source_remove(this._hideId);
        this._hideId = 0;
    }

    destroy() {
        this._cancelHide();
        for (const [obj, id] of this._ids)
            obj.disconnect(id);
        this._ids = [];
        this._box.remove_all_transitions();
        this._box.translation_y = 0;
        this._box.track_hover = false;
        Main.layoutManager.removeChrome(this._edge);
        this._edge.destroy();
        // back to GNOME's own setting: the bar reserves its space again
        Main.layoutManager.untrackChrome(this._box);
        Main.layoutManager.trackChrome(this._box, {affectsStruts: true, trackFullscreen: true});
    }
}

let instance = null;

// turn the behaviour on or off now (the saved choice is set separately)
export function applyAutoHide(on) {
    if (on && !instance)
        instance = new TopBarAutoHide();
    else if (!on && instance) {
        instance.destroy();
        instance = null;
    }
}
