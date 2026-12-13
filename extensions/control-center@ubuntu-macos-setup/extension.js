// iPhone Control Center look for GNOME's top-right menu.
// The look is all in stylesheet.css, which GNOME loads while the extension is on and drops when
// it is turned off.
//
// One small fix rides along: the Overview's dash is hidden in this setup (the animated dock
// replaces it), so its icons are never styled and GNOME 50's _adjustIconSize() threw
// "firstIcon.icon is null" into the log every time apps changed. It now waits until the icons exist.
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class ControlCenterExtension extends Extension {
    enable() {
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

    disable() {
        if (this._dash)
            delete this._dash._adjustIconSize;   // back to the class method
        this._dash = null;
    }
}
