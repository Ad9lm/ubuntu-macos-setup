// Focus behind the Control Center, like the iPhone: while it is open, everything behind it is
// blurred and a little darker, so the panel stands apart from whatever window is there.
// The blur only exists while the menu is open, so it costs nothing the rest of the time.

import Clutter from 'gi://Clutter';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const BLUR_RADIUS = 60;
const BRIGHTNESS = 0.72;
const FADE_MS = 200;

export class FocusBackdrop {
    constructor(menu) {
        this._menu = menu;
        this._id = menu.connect('open-state-changed', (_m, open) => open ? this._show() : this._hide());
    }

    _show() {
        this._drop();
        const monitor = Main.layoutManager.findMonitorForActor(this._menu.sourceActor) ??
            Main.layoutManager.primaryMonitor;
        if (!monitor)
            return;
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        this._actor = new St.Widget({reactive: false, opacity: 0, name: 'control-center-backdrop',
            x: monitor.x, y: monitor.y, width: monitor.width, height: monitor.height});
        this._actor.add_effect(new Shell.BlurEffect({
            mode: Shell.BlurMode.BACKGROUND,
            radius: BLUR_RADIUS * scale,
            brightness: BRIGHTNESS,
        }));
        // above the windows, the dock and the top bar, right under the menu itself
        let top = this._menu.actor;
        while (top.get_parent() && top.get_parent() !== Main.uiGroup)
            top = top.get_parent();
        Main.uiGroup.add_child(this._actor);
        if (top.get_parent() === Main.uiGroup) {
            Main.uiGroup.set_child_above_sibling(top, null);
            Main.uiGroup.set_child_below_sibling(this._actor, top);
        }
        this._actor.ease({opacity: 255, duration: FADE_MS, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }

    _hide() {
        this._actor?.ease({opacity: 0, duration: FADE_MS, mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => this._drop()});
    }

    _drop() {
        const actor = this._actor;
        this._actor = null;
        actor?.remove_all_transitions();
        actor?.destroy();
    }

    destroy() {
        this._menu.disconnect(this._id);
        this._drop();
    }
}
