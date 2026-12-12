// Live Text: a third "Text" mode in GNOME's screenshot tool (next to photo and video).
// Select an area (or a screen / window) and press capture: the picture is read with
// Tesseract OCR by ~/.local/share/live-text/live-text.py and the text goes to the clipboard.
// The picture is only kept in /tmp for the OCR and is not saved to Screenshots.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Tooltip} from 'resource:///org/gnome/shell/ui/screenshot.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const OCR_SCRIPT = GLib.build_filenamev([GLib.get_home_dir(), '.local/share/live-text/live-text.py']);

export default class LiveTextExtension extends Extension {
    enable() {
        const ui = Main.screenshotUI;
        this._ui = ui;
        this._signals = [];

        this._button = new St.Button({
            style_class: 'screenshot-ui-shot-cast-button',
            icon_name: 'insert-text-symbolic',
            toggle_mode: true,
        });
        ui._shotCastContainer.add_child(this._button);
        this._tooltip = new Tooltip(this._button, {
            text: 'Copy Text (Live Text)',
            style_class: 'screenshot-ui-tooltip',
            visible: false,
        });
        ui.add_child(this._tooltip);

        this._button.connect('notify::checked', () => this._sync());
        // choosing photo or video leaves text mode
        for (const b of [ui._shotButton, ui._castButton])
            this._signals.push([b, b.connect('clicked', () => { this._button.checked = false; })]);
        this._signals.push([ui, ui.connect('closed', () => { this._button.checked = false; })]);

        // the capture button, Enter, Space and Ctrl+C all call this method
        this._origCapture = ui._onCaptureButtonClicked;
        ui._onCaptureButtonClicked = async () => {
            if (!this._button.checked)
                return this._origCapture.call(ui);
            try {
                await this._captureText();
            } catch (e) {
                logError(e, 'Live Text');
            }
            ui.close();
            return undefined;
        };
    }

    _sync() {
        const ui = this._ui;
        if (this._button.checked) {
            ui._shotButton.checked = true;           // frozen picture of the screen, no recording
            ui._shotButton.remove_style_pseudo_class('checked');
        } else if (ui._shotButton.checked) {
            ui._shotButton.add_style_pseudo_class('checked');
        }
    }

    async _captureText() {
        const ui = this._ui;
        let texture = null, geometry = null, scale = 1;

        if (ui._selectionButton.checked || ui._screenButton.checked) {
            const content = ui._stageScreenshot.get_content();
            if (!content)
                return;
            texture = content.get_texture();
            geometry = ui._getSelectedGeometry(true);
            scale = ui._scale;
        } else if (ui._windowButton.checked) {
            const win = ui._windowSelectors.flatMap(s => s.windows()).find(w => w.checked);
            if (!win?.windowContent)
                return;
            texture = win.windowContent.get_texture();
            scale = win.bufferScale;
        }
        if (!texture)
            return;

        const [x, y, w, h] = geometry ?? [0, 0, -1, -1];
        const path = GLib.build_filenamev([GLib.get_tmp_dir(), `live-text-${GLib.get_real_time()}.png`]);
        const file = Gio.File.new_for_path(path);
        const stream = file.replace(null, false, Gio.FileCreateFlags.PRIVATE, null);
        await Shell.Screenshot.composite_to_stream(texture, x, y, w, h, scale, null, 0, 0, 1, stream);
        stream.close(null);

        // OCR + clipboard + notification run outside the shell, so it never stalls
        Gio.Subprocess.new(['python3', OCR_SCRIPT, '--file', path], Gio.SubprocessFlags.NONE);
    }

    disable() {
        const ui = this._ui;
        delete ui._onCaptureButtonClicked;  // back to the class method
        for (const [obj, id] of this._signals)
            obj.disconnect(id);
        this._signals = [];
        this._button.checked = false;
        this._tooltip?.destroy();
        this._button?.destroy();
        this._tooltip = this._button = this._ui = this._origCapture = null;
    }
}
