// Screenshot tool extras: one tool for screenshot, screen video and text.
//
// 1. Text mode (Live Text): a third "Text" button next to photo and video. The frozen screen is
//    read with Tesseract OCR (~/.local/share/live-text/live-text.py --boxes), then you drag over
//    words like in a document: they are highlighted and copied when you let go. Enter or the
//    capture button copies the selection (or all text if nothing is selected) and closes.
// 2. Sound in screen videos: GNOME's recorder has none on its own; videos now include the mic
//    chosen in the top-right menu or Settings > Sound > Input (mute it there for a silent video).
// 3. No microphone slider in the top-right menu (the mic is chosen in Settings > Sound > Input);
//    the top-bar mic icon still shows while something records.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Tooltip} from 'resource:///org/gnome/shell/ui/screenshot.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const OCR_SCRIPT = GLib.build_filenamev([GLib.get_home_dir(), '.local/share/live-text/live-text.py']);

// Same software H.264 encoder GNOME uses, plus the default microphone as AAC, in one MP4.
const MIC_PIPELINE =
    'videoconvert chroma-mode=none dither=none matrix-mode=output-only n-threads=%T ! queue ! ' +
    'openh264enc deblocking=off background-detection=false complexity=low adaptive-quantization=false ' +
    'qp-max=26 qp-min=26 multi-thread=%T slice-mode=auto ! queue ! h264parse ! mux. ' +
    'pulsesrc ! audioconvert ! audioresample ! audio/x-raw,rate=48000,channels=2 ! queue ! ' +
    'voaacenc bitrate=160000 ! aacparse ! queue ! mux. ' +
    'mp4mux name=mux fragment-duration=500 fragment-mode=first-moov-then-finalise';

const WORD_STYLE = 'background-color: rgba(255,255,255,0.10); border-radius: 3px;';
const SELECTED_STYLE = 'background-color: rgba(10,132,255,0.45); border-radius: 2px;';
const HINT_STYLE = 'margin-top: 48px; padding: 8px 16px; border-radius: 99px; ' +
    'background-color: rgba(30,30,30,0.85); color: white; font-weight: bold;';

export default class LiveTextExtension extends Extension {
    enable() {
        const ui = Main.screenshotUI;
        this._ui = ui;
        this._signals = [];
        this._words = null;      // [{x, y, w, h, t, line, box}]
        this._ocrRun = 0;
        this._sel = null;        // [from, to] word indexes
        this._connect = (obj, sig, fn) => this._signals.push([obj, obj.connect(sig, fn)]);

        this._buildTextMode();
        this._alwaysShowMicInMenu();

        // the capture button, Enter, Space and Ctrl+C all call this method
        this._origCapture = ui._onCaptureButtonClicked;
        ui._onCaptureButtonClicked = async () => {
            if (this._textButton.checked) {
                this._copy(true);
                ui.close();
                return undefined;
            }
            if (ui._castButton.checked)
                this._wrapRecorder();
            return this._origCapture.call(ui);
        };
    }

    // ---------------------------------------------------------------- text mode

    _buildTextMode() {
        const ui = this._ui;
        this._textButton = new St.Button({
            style_class: 'screenshot-ui-shot-cast-button',
            icon_name: 'insert-text-symbolic',
            toggle_mode: true,
        });
        ui._shotCastContainer.add_child(this._textButton);
        this._textTooltip = new Tooltip(this._textButton, {
            text: 'Copy Text (Live Text)',
            style_class: 'screenshot-ui-tooltip',
            visible: false,
        });
        ui.add_child(this._textTooltip);

        // layer over the cropped area (step 2), under the bottom panel; outside it the normal
        // area selector still works, so dragging outside picks another area
        this._overlay = new St.Widget({reactive: true, visible: false, clip_to_allocation: true});
        ui.insert_child_below(this._overlay, ui._primaryMonitorBin);
        this._overlay.set_cursor_type(Clutter.CursorType.TEXT);   // I-beam over the text
        this._rect = null;

        this._hint = new St.Label({
            style: HINT_STYLE, visible: false,
            x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.START,
        });
        ui._primaryMonitorBin.add_child(this._hint);

        this._connect(this._textButton, 'notify::checked', () => this._setTextMode(this._textButton.checked));
        for (const b of [ui._shotButton, ui._castButton])
            this._connect(b, 'clicked', () => { this._textButton.checked = false; });
        this._connect(ui, 'closed', () => {
            this._textButton.checked = false;
            this._clearWords();
        });

        // step 1: crop like a normal screenshot; reading starts when the drag ends
        this._connect(ui._areaSelector, 'drag-started', () => {
            if (!this._textButton.checked)
                return;
            this._clearWords();
            this._overlay.hide();
            this._showHint('Let go to read the text in the area');
        });
        this._connect(ui._areaSelector, 'drag-ended', () => {
            if (this._textButton.checked)
                this._readArea();
        });

        this._connect(this._overlay, 'button-press-event', (_a, event) => {
            if (event.get_button() !== Clutter.BUTTON_PRIMARY || !this._words?.length)
                return Clutter.EVENT_STOP;
            const i = this._wordAt(...event.get_coords());
            this._dragging = true;
            this._anchor = i;
            this._setSelection(i, i);
            return Clutter.EVENT_STOP;
        });
        this._connect(this._overlay, 'motion-event', (_a, event) => {
            if (this._dragging)
                this._setSelection(this._anchor, this._wordAt(...event.get_coords()));
            return Clutter.EVENT_STOP;
        });
        this._connect(this._overlay, 'button-release-event', () => {
            if (this._dragging) {
                this._dragging = false;
                if (this._copy(false))
                    this._showHint('Copied ✓  Select again, or press Esc to close');
            }
            return Clutter.EVENT_STOP;
        });
    }

    _setTextMode(on) {
        const ui = this._ui;
        if (on) {
            ui._shotButton.checked = true;          // frozen screen, no recording
            ui._selectionButton.checked = true;     // text always starts from a cropped area
            ui._typeButtonContainer.hide();
            this._readArea();
        } else {
            this._dragging = false;
            this._clearWords();
            this._overlay.hide();
            this._hint.hide();
            ui._typeButtonContainer.show();
        }
        // the photo button looks unselected while text mode is on
        GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
            if (!this._ui)
                return GLib.SOURCE_REMOVE;
            const shotLit = ui._shotButton.checked && !ui._castButton.checked && !this._textButton.checked;
            if (shotLit)
                ui._shotButton.add_style_pseudo_class('checked');
            else
                ui._shotButton.remove_style_pseudo_class('checked');
            return GLib.SOURCE_REMOVE;
        });
    }

    _showHint(text) {
        this._hint.text = text;
        this._hint.show();
    }

    _readArea() {
        const [x, y, w, h] = this._ui._areaSelector.getGeometry();
        this._clearWords();
        if (!(w >= 8 && h >= 8)) {
            this._overlay.hide();
            this._showHint('Drag over the part of the screen with the text');
            return;
        }
        this._rect = [x, y, w, h];
        this._overlay.set({x, y, width: w, height: h});
        this._overlay.show();
        this._startOcr();
    }

    async _startOcr(tries = 0) {
        const ui = this._ui;
        const run = ++this._ocrRun;
        const [rx, ry, rw, rh] = this._rect;
        const content = ui._stageScreenshot.get_content();
        if (!content) {     // the frozen screen is still being taken
            if (tries < 30)
                GLib.timeout_add(GLib.PRIORITY_DEFAULT, 100, () => {
                    if (run === this._ocrRun && this._textButton?.checked)
                        this._startOcr(tries + 1);
                    return GLib.SOURCE_REMOVE;
                });
            return;
        }
        this._showHint('Reading text…');
        try {
            const texture = content.get_texture();
            const scale = ui._scale || 1;
            const path = GLib.build_filenamev([GLib.get_tmp_dir(), `live-text-${GLib.get_real_time()}.png`]);
            const stream = Gio.File.new_for_path(path).replace(null, false, Gio.FileCreateFlags.PRIVATE, null);
            await Shell.Screenshot.composite_to_stream(texture,
                Math.round(rx * scale), Math.round(ry * scale), Math.round(rw * scale), Math.round(rh * scale),
                scale, null, 0, 0, 1, stream);
            stream.close(null);

            const proc = Gio.Subprocess.new(['python3', OCR_SCRIPT, '--boxes', path],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            const [stdout] = await new Promise((resolve, reject) => {
                proc.communicate_utf8_async(null, null, (p, res) => {
                    try {
                        const [, out, err] = p.communicate_utf8_finish(res);
                        resolve([out, err]);
                    } catch (e) {
                        reject(e);
                    }
                });
            });
            if (run !== this._ocrRun || !this._ui || !this._rect)
                return;     // closed or reopened meanwhile
            this._words = JSON.parse(stdout || '[]').map(([x, y, w, h, t, line]) => ({
                x: rx + x / scale, y: ry + y / scale, w: w / scale, h: h / scale, t, line, box: null,
            }));
            if (this._textButton.checked)
                this._showWords();
        } catch (e) {
            logError(e, 'Live Text');
            if (run === this._ocrRun)
                this._showHint('Could not read the text');
        }
    }

    _showWords() {
        for (const w of this._words) {
            if (!w.box) {
                const [ox, oy] = this._rect;
                w.box = new St.Widget({style: WORD_STYLE, x: w.x - ox - 2, y: w.y - oy - 2, width: w.w + 4, height: w.h + 4});
                this._overlay.add_child(w.box);
            }
        }
        this._showHint(this._words.length
            ? 'Drag over the words to copy them  ·  drag outside for another area'
            : 'No text here  ·  drag to pick another area');
    }

    _clearWords() {
        this._ocrRun++;
        this._overlay.destroy_all_children();
        this._words = null;
        this._sel = null;
    }

    _wordAt(x, y) {
        let best = 0, bestD = Infinity;
        this._words.forEach((w, i) => {
            const dx = x < w.x ? w.x - x : x > w.x + w.w ? x - (w.x + w.w) : 0;
            const dy = y < w.y ? w.y - y : y > w.y + w.h ? y - (w.y + w.h) : 0;
            const d = dx + dy * 4;  // prefer words on the same line
            if (d < bestD) {
                bestD = d;
                best = i;
            }
        });
        return best;
    }

    _setSelection(a, b) {
        const [from, to] = a <= b ? [a, b] : [b, a];
        this._sel = [from, to];
        this._words.forEach((w, i) => {
            const on = i >= from && i <= to;
            let x0 = w.x - 2, x1 = w.x + w.w + 2;
            const next = this._words[i + 1];
            if (on && i < to && next && next.line === w.line) {
                // fill the gap to the next word, like a text selection (works right-to-left too)
                x0 = Math.min(x0, next.x + next.w);
                x1 = Math.max(x1, next.x);
            }
            w.box.set({style: on ? SELECTED_STYLE : WORD_STYLE, x: x0 - this._rect[0], width: x1 - x0});
        });
    }

    _copy(allIfNone) {
        if (!this._words?.length)
            return false;
        const [from, to] = this._sel ?? (allIfNone ? [0, this._words.length - 1] : [1, 0]);
        if (from > to)
            return false;
        let text = '', line = null;
        for (const w of this._words.slice(from, to + 1)) {
            if (line !== null)
                text += w.line === line ? ' ' : '\n';
            text += w.t;
            line = w.line;
        }
        St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, text);
        if (allIfNone)
            Main.notify('Text copied', text.length > 120 ? `${text.slice(0, 120)}…` : text);
        return true;
    }

    // ---------------------------------------------------------------- microphone

    // The microphone slider in the top-right menu is left out, so the Control Center keeps only
    // volume and brightness (the mic is set in Settings > Sound > Input, and screen videos use
    // that one); the top-bar mic icon still shows while something is recording.
    _alwaysShowMicInMenu() {
        const input = Main.panel.statusArea.quickSettings?._volumeInput;
        const slider = input?._input;
        if (!slider)
            return;
        this._micSlider = slider;
        this._micIndicator = input._indicator;
        slider._shouldBeVisible = () => false;
        const syncIcon = () => {
            this._micIndicator.visible = slider._stream != null && !!slider._showInput;
        };
        this._connect(slider, 'notify::visible', syncIcon);
        this._connect(slider, 'stream-updated', syncIcon);
        // an app starting or stopping to record (the slider updates its flag first)
        for (const sig of ['stream-added', 'stream-removed'])
            this._connect(slider._control, sig, syncIcon);
        slider._sync();
        syncIcon();
    }

    _restoreMicMenu() {
        const slider = this._micSlider;
        if (!slider)
            return;
        delete slider._shouldBeVisible;     // back to the class method
        slider._sync();
        this._micIndicator.visible = slider.visible;
        this._micSlider = this._micIndicator = null;
    }

    // Adds the microphone to GNOME's recorder by giving it a pipeline; the recorder then names
    // the file ".undefined", so it is renamed to ".mp4" once the recording stops.
    _wrapRecorder() {
        const p = this._ui._screencastProxy;
        if (!p || this._proxy === p)
            return;
        this._unwrapRecorder();
        this._proxy = p;
        this._saved = {};
        for (const name of ['ScreencastAsync', 'ScreencastAreaAsync', 'StopScreencastAsync'])
            this._saved[name] = [Object.prototype.hasOwnProperty.call(p, name), p[name]];

        const withMic = opts => ({...opts, pipeline: new GLib.Variant('s', MIC_PIPELINE)});
        const [, cast] = this._saved.ScreencastAsync;
        const [, area] = this._saved.ScreencastAreaAsync;
        const [, stop] = this._saved.StopScreencastAsync;
        p.ScreencastAsync = (tmpl, opts, ...rest) => cast.call(p, tmpl, withMic(opts), ...rest);
        p.ScreencastAreaAsync = (x, y, w, h, tmpl, opts, ...rest) =>
            area.call(p, x, y, w, h, tmpl, withMic(opts), ...rest);
        p.StopScreencastAsync = async (...args) => {
            const result = await stop.call(p, ...args);
            this._fixVideoName();
            return result;
        };
    }

    _fixVideoName() {
        const ui = this._ui;
        const path = ui?._screencastPath;
        if (!path?.endsWith('.undefined'))
            return;
        const mp4 = `${path.slice(0, -'.undefined'.length)}.mp4`;
        try {
            Gio.File.new_for_path(path).move(Gio.File.new_for_path(mp4), Gio.FileCopyFlags.NONE, null, null);
            ui._screencastPath = mp4;
        } catch (e) {
            logError(e, 'Live Text: rename video');
        }
    }

    _unwrapRecorder() {
        if (!this._proxy)
            return;
        for (const [name, [own, fn]] of Object.entries(this._saved)) {
            if (own)
                this._proxy[name] = fn;
            else
                delete this._proxy[name];
        }
        this._proxy = this._saved = null;
    }

    // ---------------------------------------------------------------- cleanup

    disable() {
        const ui = this._ui;
        delete ui._onCaptureButtonClicked;  // back to the class method
        this._unwrapRecorder();
        this._restoreMicMenu();
        for (const [obj, id] of this._signals)
            obj.disconnect(id);
        this._signals = [];
        if (this._textButton.checked)
            this._setTextMode(false);
        this._ocrRun++;
        for (const a of [this._textTooltip, this._textButton, this._hint, this._overlay])
            a?.destroy();
        this._textTooltip = this._textButton = null;
        this._hint = this._overlay = this._words = this._ui = this._origCapture = null;
    }
}
