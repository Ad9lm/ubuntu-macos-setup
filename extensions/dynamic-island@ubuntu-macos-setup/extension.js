// Dynamic Island for GNOME Shell 50.
// A black pill at the top center that changes with what is happening:
// media, volume/brightness, charging, Bluetooth, Do Not Disturb,
// notifications, screenshots, screen recording and a built-in timer.
// Hover or click it to expand. When two things run at once (for example
// music and a timer) the second one shows in a small bubble next to it.
// It is solid black by default, like the MacBook notch; a glass style that
// follows light/dark mode and the Liquid Glass transparency is optional.

import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as Mpris from 'resource:///org/gnome/shell/ui/mpris.js';
import * as Screenshot from 'resource:///org/gnome/shell/ui/screenshot.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const ANIM_MS = 380;

// Damped spring for the island's shape changes, the way the iPhone Dynamic Island moves: a quick
// start, then a soft settle with one small rebound (no fixed easing curve). Runs on the actor's
// frame clock, so it follows the screen's refresh rate.
const SPRING_RESPONSE = 0.45;   // seconds for one swing
const SPRING_DAMPING = 0.72;    // 1 = no rebound, lower = bouncier
const INT_PROPS = new Set(['x', 'y', 'width', 'height']);

function stopSpring(actor) {
    if (actor._diSpring) {
        actor._diSpring.stop();
        actor._diSpring = null;
    }
}

function springTo(actor, target, onDone = null) {
    stopSpring(actor);
    const keys = Object.keys(target);
    const from = Object.fromEntries(keys.map(k => [k, actor[k]]));
    const w0 = 2 * Math.PI / SPRING_RESPONSE;
    const wd = w0 * Math.sqrt(1 - SPRING_DAMPING * SPRING_DAMPING);
    const set = f => {
        for (const k of keys) {
            let v = from[k] + (target[k] - from[k]) * f;
            if (INT_PROPS.has(k))
                v = Math.round(v);
            else if (k === 'opacity')
                v = Math.max(0, Math.min(255, Math.round(v)));
            actor[k] = v;
        }
    };
    const tl = new Clutter.Timeline({actor, duration: Math.round(SPRING_RESPONSE * 2200)});
    tl.connect('new-frame', () => {
        const t = tl.get_elapsed_time() / 1000;
        const e = Math.exp(-SPRING_DAMPING * w0 * t);
        set(1 - e * (Math.cos(wd * t) + (SPRING_DAMPING * w0 / wd) * Math.sin(wd * t)));
    });
    tl.connect('completed', () => {
        set(1);
        actor._diSpring = null;
        onDone?.();
    });
    actor._diSpring = tl;
    tl.start();
}
const HOVER_OPEN_MS = 350;
const HOVER_CLOSE_MS = 450;
const EXPANDED_WIDTH = 420;
const BUBBLE = 30;

const UPOWER_CHARGING = 1;
const UPOWER_DISCHARGING = 2;
const UPOWER_FULL = 4;

// MprisSource has no destroy(); keep one for the whole session so
// lock/unlock (which disables and re-enables extensions) does not leak.
let sharedMpris = null;

const URGENCY_LOW = 0;
const URGENCY_CRITICAL = 3;

function label(text, styleClass, extra = {}) {
    const l = new St.Label({text: text ?? '', style_class: styleClass, y_align: Clutter.ActorAlign.CENTER, ...extra});
    l.clutter_text.ellipsize = Pango.EllipsizeMode.END;
    return l;
}

function icon(params, size, styleClass = '') {
    return new St.Icon({...params, icon_size: size, style_class: styleClass, y_align: Clutter.ActorAlign.CENTER});
}

function hbox(spacing = 8, extra = {}) {
    return new St.BoxLayout({style: `spacing: ${spacing}px;`, ...extra});
}

function vbox(spacing = 2, extra = {}) {
    return new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style: `spacing: ${spacing}px;`, ...extra});
}

function spacer() {
    return new St.Widget({x_expand: true});
}

function fmtTime(totalSeconds) {
    const s = Math.max(0, Math.round(totalSeconds));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const sec = s % 60;
    const mm = h > 0 ? String(m).padStart(2, '0') : String(m);
    return `${h > 0 ? `${h}:` : ''}${mm}:${String(sec).padStart(2, '0')}`;
}

function cssUrl(path) {
    return path.replace(/\\/g, '\\\\').replace(/"/g, '\\"');
}

class Island {
    constructor(settings) {
        this._settings = settings;
        this._timeouts = new Map();
        this._sources = new Set();
        this._event = null;
        this._expanded = false;
        this._timer = null;
        this._live = [];
        this._recording = false;
        this._recStart = 0;
        this._bubbleWanted = false;
        this._lastPlayer = null;
        this._battery = {state: 0, percent: -1, lowWarned: 101};
        this._destroyed = false;

        this._actor = new St.Widget({
            style_class: 'di-island',
            reactive: true,
            track_hover: true,
            layout_manager: new Clutter.BinLayout(),
        });
        this._clip = new St.Widget({
            layout_manager: new Clutter.BinLayout(),
            clip_to_allocation: true,
            x_expand: true,
            y_expand: true,
        });
        this._actor.add_child(this._clip);
        Main.layoutManager.addTopChrome(this._actor, {trackFullscreen: true});

        // Second live activity (iPhone style): a small circle next to the island
        this._bubble = new St.Widget({
            style_class: 'di-island di-bubble',
            reactive: true,
            visible: false,
            opacity: 0,
            width: BUBBLE,
            height: BUBBLE,
            layout_manager: new Clutter.BinLayout(),
        });
        this._bubble.set_pivot_point(0.5, 0.5);
        Main.layoutManager.addTopChrome(this._bubble, {trackFullscreen: true});
        this._bubble.connect('button-release-event', () => {
            this._cancel('hover-open');
            this._expanded = true;
            this._render();
            return Clutter.EVENT_STOP;
        });

        this._actor.connect('notify::hover', () => this._onHover());
        this._actor.connect('button-release-event', () => {
            if (this._event) {
                const action = this._event.onClick;
                this._clearEvent();
                action?.();
            } else if (!this._expanded) {
                this._cancel('hover-open');
                this._expanded = true;
                this._render();
            }
            return Clutter.EVENT_PROPAGATE;
        });

        Main.layoutManager.connectObject('monitors-changed', () => this._render(false), this);

        this._setupMedia();
        this._setupOsd();
        this._setupNotifications();
        this._setupDnd();
        this._setupBattery();
        this._setupBluetooth();
        this._setupCapture();
        this._setupTheme();

        this._render(false);
    }

    // ---------------------------------------------------------------- utils
    _later(key, ms, fn) {
        this._cancel(key);
        const id = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
            this._timeouts.delete(key);
            try {
                return fn() === true ? GLib.SOURCE_CONTINUE : GLib.SOURCE_REMOVE;
            } catch (e) {
                logError(e, 'Dynamic Island');
                return GLib.SOURCE_REMOVE;
            }
        });
        this._timeouts.set(key, id);
    }

    _repeat(key, ms, fn) {
        this._cancel(key);
        const id = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
            try {
                if (fn() === false) {
                    this._timeouts.delete(key);
                    return GLib.SOURCE_REMOVE;
                }
            } catch (e) {
                logError(e, 'Dynamic Island');
            }
            return GLib.SOURCE_CONTINUE;
        });
        this._timeouts.set(key, id);
    }

    _cancel(key) {
        const id = this._timeouts.get(key);
        if (id) {
            GLib.source_remove(id);
            this._timeouts.delete(key);
        }
    }

    _button(child, styleClass, onClick) {
        const b = new St.Button({style_class: styleClass, can_focus: true, y_align: Clutter.ActorAlign.CENTER});
        if (typeof child === 'string')
            b.label = child;
        else
            b.child = child;
        b.connect('clicked', () => {
            try {
                onClick();
            } catch (e) {
                logError(e, 'Dynamic Island');
            }
        });
        return b;
    }

    // --------------------------------------------------------------- render
    _onHover() {
        if (this._actor.hover) {
            this._cancel('hover-close');
            if (!this._expanded)
                this._later('hover-open', HOVER_OPEN_MS, () => {
                    this._expanded = true;
                    this._render();
                });
        } else {
            this._cancel('hover-open');
            if (this._expanded)
                this._later('hover-close', HOVER_CLOSE_MS, () => {
                    this._expanded = false;
                    this._render();
                });
        }
    }

    _render(animate = true) {
        if (this._destroyed)
            return;
        let view;
        let secondary = null;
        try {
            if (this._event) {
                view = this._event.build();
            } else if (this._expanded) {
                view = this._buildExpanded();
            } else {
                const acts = this._activities();
                view = acts.length ? this._buildCompactFor(acts[0]) : this._buildIdle();
                secondary = acts[1] ?? null;
            }
        } catch (e) {
            logError(e, 'Dynamic Island: render');
            view = this._buildIdle();
            secondary = null;
        }
        this._swap(view, animate, secondary);
    }

    // Live activities, most important first
    _activities() {
        const acts = [];
        if (this._recording)
            acts.push({type: 'recording'});
        if (this._timer)
            acts.push({type: 'timer'});
        const player = this._activePlayer();
        if (player)
            acts.push({type: 'media', player});
        return acts;
    }

    _buildCompactFor(act) {
        if (act.type === 'recording')
            return this._buildRecordingCompact();
        if (act.type === 'timer')
            return this._buildTimerCompact();
        return this._buildMediaCompact(act.player);
    }

    _swap(view, animate, secondary = null) {
        this._cancel('bars');
        this._live = view.live ?? [];
        const old = this._clip.get_first_child();
        if (old) {
            old.remove_all_transitions();
            old.destroy();
        }
        view.actor.x_expand = true;
        view.actor.y_expand = true;
        this._clip.add_child(view.actor);
        view.onShown?.();

        const monitor = Main.layoutManager.primaryMonitor;
        if (!monitor)
            return;
        const w = view.width;
        const h = view.height;
        const r = view.radius ?? Math.round(h / 2);
        const raised = h > 30;
        const panelHeight = Main.panel?.height ?? 32;
        const x = Math.round(monitor.x + (monitor.width - w) / 2);
        const y = Math.round(monitor.y + Math.max(2, (panelHeight - 30) / 2));
        this._actor.set_style(`border-radius: ${r}px; background-color: ${this._bg(raised)};`);
        if (raised)
            this._actor.add_style_class_name('di-raised');
        else
            this._actor.remove_style_class_name('di-raised');
        this._placeBubble(secondary, x + w + 8, y, animate);

        const kind = view.kind ?? 'other';
        if (!animate) {
            this._kind = kind;
            this._actor.remove_all_transitions();
            stopSpring(this._actor);
            this._actor.set_position(x, y);
            this._actor.set_size(w, h);
            return;
        }
        if (kind !== this._kind) {
            view.actor.opacity = 0;
            view.actor.ease({opacity: 255, duration: 220, delay: 90, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        }
        this._kind = kind;
        springTo(this._actor, {x, y, width: w, height: h});
    }

    _placeBubble(act, x, y, animate) {
        const b = this._bubble;
        b.destroy_all_children();
        this._bubbleWanted = !!act;
        if (!act) {
            if (b.visible) {
                stopSpring(b);
                b.ease({
                    opacity: 0, scale_x: 0.4, scale_y: 0.4,
                    duration: 180,
                    mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                    onStopped: finished => {
                        if (finished && !this._bubbleWanted)
                            b.visible = false;
                    },
                });
            }
            return;
        }
        const content = this._bubbleContent(act);
        content.x_align = Clutter.ActorAlign.CENTER;
        content.y_align = Clutter.ActorAlign.CENTER;
        b.add_child(content);
        b.set_style(`border-radius: ${BUBBLE / 2}px; background-color: ${this._bg(false)};`);
        const showing = b.visible && b.opacity > 0;
        b.visible = true;
        if (!animate) {
            b.remove_all_transitions();
            stopSpring(b);
            b.set_position(x, y);
            b.opacity = 255;
            b.scale_x = b.scale_y = 1;
            return;
        }
        if (!showing) {
            // grows out of the island's right edge
            b.remove_all_transitions();
            stopSpring(b);
            b.set_position(x - BUBBLE, y);
            b.opacity = 0;
            b.scale_x = b.scale_y = 0.4;
        }
        b.remove_all_transitions();
        springTo(b, {x, y, opacity: 255, scale_x: 1, scale_y: 1});
    }

    _bubbleContent(act) {
        if (act.type === 'recording')
            return this._recDot(10);
        if (act.type === 'timer')
            return icon({icon_name: 'alarm-symbolic'}, 15, 'di-orange');
        return this._art(act.player, 18, 'di-art-small');
    }

    // ---------------------------------------------------------------- views
    _buildIdle() {
        return {kind: 'idle', actor: new St.Widget(), width: 120, height: 30};
    }

    _compact(left, right) {
        const box = hbox(8, {style_class: 'di-content', y_align: Clutter.ActorAlign.CENTER});
        box.add_child(left);
        box.add_child(spacer());
        box.add_child(right);
        return box;
    }

    _art(player, size, styleClass) {
        const url = player.trackCoverUrl ?? '';
        if (url.startsWith('file://')) {
            const file = Gio.File.new_for_uri(url);
            if (file.query_exists(null)) {
                return new St.Bin({
                    style_class: styleClass,
                    width: size,
                    height: size,
                    y_align: Clutter.ActorAlign.CENTER,
                    style: `background-image: url("${cssUrl(file.get_path())}"); background-size: cover;`,
                });
            }
        }
        const gicon = player.app?.get_icon();
        return icon(gicon ? {gicon} : {icon_name: 'audio-x-generic-symbolic'}, Math.round(size * 0.9));
    }

    _bars(playing) {
        const box = hbox(2, {style_class: 'di-bars', y_align: Clutter.ActorAlign.CENTER});
        const bars = [];
        for (let i = 0; i < 4; i++) {
            const b = new St.Widget({style_class: 'di-bar', width: 3, height: 4, y_align: Clutter.ActorAlign.CENTER});
            bars.push(b);
            box.add_child(b);
        }
        const animateBars = () => {
            for (const b of bars)
                b.ease({height: 3 + Math.floor(Math.random() * 13), duration: 230, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        };
        return {box, start: () => {
            if (!playing)
                return;
            animateBars();
            this._repeat('bars', 260, () => {
                animateBars();
                return true;
            });
        }};
    }

    _buildMediaCompact(player) {
        const playing = player.status === 'Playing';
        const bars = this._bars(playing);
        const right = playing ? bars.box : icon({icon_name: 'media-playback-pause-symbolic'}, 14);
        return {
            kind: 'media',
            actor: this._compact(this._art(player, 20, 'di-art-small'), right),
            width: 220, height: 30,
            onShown: bars.start,
        };
    }

    // Bring the window that is playing to the front (on its workspace), then ask the
    // player to show the media itself: Firefox and Chrome switch to the playing tab.
    _openPlayer(player) {
        const title = (player.trackTitle ?? '').trim().toLowerCase();
        const matches = w => title.length > 0 && (w.get_title() ?? '').toLowerCase().includes(title);
        let windows = player.app?.get_windows() ?? [];
        let win = windows.find(matches) ?? null;
        if (!win) {
            const all = global.get_window_actors().map(a => a.meta_window)
                .filter(w => !w.skip_taskbar);
            win = all.find(matches) ?? windows[0] ?? null;
        }
        if (win)
            Main.activateWindow(win);
        // The player's own Raise() selects the tab that plays (browsers); its window is
        // already in front, so focus-stealing prevention does not block it
        const proxy = player._mprisProxy;
        if (proxy?.CanRaise)
            proxy.RaiseAsync().catch(e => console.debug(`Dynamic Island: raise failed: ${e.message}`));
        else if (!win)
            player.raise();
        this._expanded = false;
        this._render();
    }

    _buildTimerCompact() {
        const t = label(fmtTime(this._timerRemaining()), 'di-label di-orange');
        return {
            kind: 'timer',
            actor: this._compact(icon({icon_name: 'alarm-symbolic'}, 15, 'di-orange'), t),
            width: 200, height: 30,
            live: [{label: t, text: () => fmtTime(this._timerRemaining())}],
        };
    }

    _mediaSection(player) {
        const box = vbox(10);
        const top = hbox(12);
        // Artwork and title together are one button: it opens what is playing
        const art = this._art(player, 56, 'di-art');
        const text = vbox(2, {x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        text.add_child(label(player.trackTitle, 'di-title'));
        text.add_child(label((player.trackArtists ?? []).join(', '), 'di-sub'));
        if (player.app)
            text.add_child(label(player.app.get_name(), 'di-sub'));
        const info = hbox(12, {x_expand: true});
        info.add_child(art);
        info.add_child(text);
        const openBtn = this._button(info, 'di-open', () => this._openPlayer(player));
        openBtn.x_expand = true;
        top.add_child(openBtn);
        const playing = player.status === 'Playing';
        const bars = this._bars(playing);
        top.add_child(bars.box);
        box.add_child(top);

        const controls = hbox(18, {x_align: Clutter.ActorAlign.CENTER});
        controls.add_child(this._button(icon({icon_name: 'media-skip-backward-symbolic'}, 16), 'di-round',
            () => player.previous()));
        controls.add_child(this._button(icon({icon_name: playing ? 'media-playback-pause-symbolic' : 'media-playback-start-symbolic'}, 20),
            'di-round di-round-big', () => player.playPause()));
        controls.add_child(this._button(icon({icon_name: 'media-skip-forward-symbolic'}, 16), 'di-round',
            () => player.next()));
        box.add_child(controls);
        return {actor: box, height: 56 + 10 + 40, start: bars.start};
    }

    _timerSection() {
        const box = hbox(10);
        box.add_child(icon({icon_name: 'alarm-symbolic'}, 22, 'di-orange'));
        const t = label(fmtTime(this._timerRemaining()), 'di-big di-orange', {x_expand: true});
        box.add_child(t);
        box.add_child(this._button('+1 min', 'di-chip', () => this._timerAdd(60)));
        box.add_child(this._button(icon({icon_name: this._timer.paused ? 'media-playback-start-symbolic' : 'media-playback-pause-symbolic'}, 14),
            'di-round', () => this._timerToggle()));
        box.add_child(this._button(icon({icon_name: 'window-close-symbolic'}, 14), 'di-round', () => this._timerCancel()));
        return {actor: box, height: 40, live: [{label: t, text: () => fmtTime(this._timerRemaining())}]};
    }

    _infoSection() {
        const box = hbox(12);
        const now = GLib.DateTime.new_now_local();
        const left = vbox(0, {x_expand: true});
        left.add_child(label(now.format('%H:%M'), 'di-clock'));
        left.add_child(label(now.format('%A, %e %B'), 'di-sub'));
        box.add_child(left);
        if (this._battery.percent >= 0) {
            const charging = this._battery.state === UPOWER_CHARGING || this._battery.state === UPOWER_FULL;
            const pct = Math.round(this._battery.percent);
            const cls = charging ? 'di-green' : pct <= 20 ? 'di-red' : '';
            const b = hbox(6, {y_align: Clutter.ActorAlign.CENTER});
            b.add_child(icon({icon_name: this._batteryIcon()}, 18, cls));
            b.add_child(label(`${pct}%`, `di-label ${cls}`));
            box.add_child(b);
        }
        return {actor: box, height: 54};
    }

    _quickSection() {
        const box = hbox(6, {x_align: Clutter.ActorAlign.CENTER});
        if (!this._timer) {
            for (const min of [1, 5, 10, 25])
                box.add_child(this._button(`${min} min`, 'di-chip', () => this._timerStart(min * 60)));
        }
        const dndOn = !this._notifSettings.get_boolean('show-banners');
        box.add_child(this._button(icon({icon_name: dndOn ? 'notifications-disabled-symbolic' : 'preferences-system-notifications-symbolic'}, 14),
            dndOn ? 'di-round di-chip-on' : 'di-round',
            () => this._notifSettings.set_boolean('show-banners', dndOn)));
        box.add_child(this._button(icon({icon_name: 'camera-photo-symbolic'}, 14), 'di-round', () => {
            this._expanded = false;
            this._render();
            Screenshot.showScreenshotUI();
        }));
        if (!this._recording) {
            box.add_child(this._button(icon({icon_name: 'media-record-symbolic'}, 14, 'di-red'), 'di-round', () => {
                this._expanded = false;
                this._render();
                Screenshot.showScreenRecordingUI();
            }));
        }
        return {actor: box, height: 32};
    }

    _buildExpanded() {
        const outer = vbox(10, {style_class: 'di-content-expanded'});
        const sections = [];
        if (this._recording)
            sections.push(this._recordingSection());
        const player = this._activePlayer();
        if (player)
            sections.push(this._mediaSection(player));
        else
            sections.push(this._infoSection());
        if (this._timer)
            sections.push(this._timerSection());
        sections.push(this._quickSection());
        for (const s of sections)
            outer.add_child(s.actor);
        const height = 28 + sections.reduce((a, s) => a + s.height, 0) + 10 * (sections.length - 1);
        return {
            kind: 'expanded',
            actor: outer,
            width: EXPANDED_WIDTH,
            height,
            radius: 30,
            live: sections.flatMap(sec => sec.live ?? []),
            onShown: () => sections.forEach(s => s.start?.()),
        };
    }

    _eventView({gicon, iconName, iconClass = '', title, detail, detailClass = '', level = null, maxLevel = 1, width = 320}) {
        const left = hbox(10, {y_align: Clutter.ActorAlign.CENTER});
        left.add_child(icon(gicon ? {gicon} : {icon_name: iconName}, 18, iconClass));
        left.add_child(label(title, 'di-label'));
        let right;
        if (level !== null) {
            right = hbox(8, {y_align: Clutter.ActorAlign.CENTER});
            const track = new St.Widget({style_class: 'di-level', width: 110, height: 6,
                layout_manager: new Clutter.BinLayout(), y_align: Clutter.ActorAlign.CENTER});
            const fill = new St.Widget({style_class: 'di-level-fill', height: 6,
                width: Math.round(110 * Math.min(1, Math.max(0, level / maxLevel))), x_align: Clutter.ActorAlign.START});
            track.add_child(fill);
            right.add_child(track);
            right.add_child(label(`${Math.round(level * 100)}`, 'di-label', {style: 'min-width: 26px;'}));
        } else {
            right = label(detail ?? '', `di-label ${detailClass}`);
        }
        return {kind: `event:${title}`, actor: this._compact(left, right), width, height: 36};
    }

    _showEvent(build, ms, onClick = null) {
        this._event = {build, onClick};
        this._render();
        this._later('event', ms, () => this._clearEvent());
    }

    _clearEvent() {
        this._cancel('event');
        if (!this._event)
            return;
        this._event = null;
        this._render();
    }

    // ---------------------------------------------------------------- media
    _setupMedia() {
        sharedMpris ??= new Mpris.MprisSource();
        this._mpris = sharedMpris;
        this._seen = new Set();
        this._mpris.connectObject(
            'player-added', (_s, player) => {
                this._watchPlayer(player);
                this._render();
            },
            'player-removed', (_s, player) => {
                player.disconnectObject(this);
                this._seen.delete(player);
                if (this._lastPlayer === player)
                    this._lastPlayer = null;
                this._render();
            }, this);
    }

    _watchPlayer(player) {
        if (this._seen.has(player))
            return;
        this._seen.add(player);
        player.connectObject('changed', () => {
            if (player.status === 'Playing')
                this._lastPlayer = player;
            this._later('media-render', 120, () => this._render());
        }, this);
    }

    _activePlayer() {
        let players = [];
        try {
            players = this._mpris?.players ?? [];
        } catch (e) {
            return null;
        }
        players.forEach(p => this._watchPlayer(p));
        const playing = players.find(p => p.status === 'Playing');
        if (playing)
            return playing;
        if (this._lastPlayer && players.includes(this._lastPlayer) &&
            this._lastPlayer.status === 'Paused' && this._lastPlayer.trackTitle)
            return this._lastPlayer;
        return null;
    }

    // ------------------------------------------------------------------ OSD
    _setupOsd() {
        const mgr = Main.osdWindowManager;
        this._osdOrig = {show: mgr.show, showAll: mgr.showAll};
        const self = this;
        mgr.show = function (gicon, text, levels) {
            try {
                const values = Object.values(levels ?? {});
                const lv = levels?.[Main.layoutManager.primaryIndex] ?? values[0];
                if (!lv)
                    return self._osdOrig.show.call(this, gicon, text, levels);
                self._showOsd(gicon, text, lv.level, lv.maxLevel);
            } catch (e) {
                logError(e, 'Dynamic Island: osd');
                self._osdOrig.show.call(this, gicon, text, levels);
            }
            return undefined;
        };
        mgr.showAll = function (gicon, text, level, maxLevel) {
            try {
                self._showOsd(gicon, text, level, maxLevel);
            } catch (e) {
                logError(e, 'Dynamic Island: osd');
                self._osdOrig.showAll.call(this, gicon, text, level, maxLevel);
            }
        };
    }

    _showOsd(gicon, text, level, maxLevel) {
        const hasLevel = typeof level === 'number' && level >= 0;
        const max = typeof maxLevel === 'number' && maxLevel > 0 ? maxLevel : 1;
        const name = gicon?.to_string?.() ?? '';
        let title = text || '';
        if (!title) {
            if (name.includes('audio-volume') || name.includes('audio-'))
                title = 'Volume';
            else if (name.includes('brightness'))
                title = 'Brightness';
            else if (name.includes('keyboard'))
                title = 'Keyboard';
        }
        this._showEvent(() => this._eventView({
            gicon, title,
            level: hasLevel ? Math.min(level, max) : null,
            maxLevel: max,
            width: hasLevel ? 330 : 260,
        }), 1500);
    }

    // -------------------------------------------------------- notifications
    _setupNotifications() {
        const tray = Main.messageTray;
        this._oldBannerAlign = tray.bannerAlignment;
        tray.bannerAlignment = Clutter.ActorAlign.END;
        for (const source of tray.getSources())
            this._watchSource(source);
        tray.connectObject('source-added', (_t, source) => this._watchSource(source), this);
    }

    _watchSource(source) {
        if (this._sources.has(source))
            return;
        this._sources.add(source);
        source.connectObject(
            'notification-request-banner', (_s, n) => this._onBanner(n),
            'destroy', () => this._sources.delete(source), this);
    }

    _onBanner(n) {
        if (n.acknowledged)
            return;
        if (this._isCapture(n.source)) {
            this._onCaptureNotification(n);
            return;
        }
        if (n.urgency === URGENCY_LOW)
            return;
        if (!n.source?.policy?.showBanners && n.urgency !== URGENCY_CRITICAL)
            return;
        const gicon = n.gicon ?? n.source?.icon ?? null;
        const appName = n.source?.title ?? '';
        this._showEvent(() => {
            const left = hbox(10, {y_align: Clutter.ActorAlign.CENTER, x_expand: true});
            left.add_child(icon(gicon ? {gicon} : {icon_name: 'preferences-system-notifications-symbolic'}, 24));
            const text = vbox(0, {x_expand: true, y_align: Clutter.ActorAlign.CENTER});
            text.add_child(label(n.title || appName, 'di-title'));
            text.add_child(label((n.body || appName).replace(/\s+/g, ' '), 'di-sub'));
            left.add_child(text);
            const box = hbox(8, {style_class: 'di-content', y_align: Clutter.ActorAlign.CENTER});
            box.add_child(left);
            return {kind: 'notification', actor: box, width: 360, height: 52, radius: 26};
        }, 3500, () => {
            try {
                n.activate();
            } catch (e) {
                logError(e, 'Dynamic Island');
            }
        });
    }

    // ---------------------------------------------------------------- DND
    _setupDnd() {
        this._notifSettings = new Gio.Settings({schema_id: 'org.gnome.desktop.notifications'});
        this._notifSettings.connectObject('changed::show-banners', () => {
            const on = !this._notifSettings.get_boolean('show-banners');
            this._showEvent(() => this._eventView({
                iconName: on ? 'notifications-disabled-symbolic' : 'preferences-system-notifications-symbolic',
                iconClass: 'di-purple',
                title: 'Do Not Disturb',
                detail: on ? 'On' : 'Off',
                detailClass: on ? 'di-purple' : '',
                width: 280,
            }), 2000);
        }, this);
    }

    // ------------------------------------------------------------- battery
    _batteryIcon() {
        const p = this._battery.percent;
        const charging = this._battery.state === UPOWER_CHARGING;
        if (this._battery.state === UPOWER_FULL)
            return 'battery-full-charged-symbolic';
        const lvl = p >= 90 ? 'full' : p >= 50 ? 'good' : p >= 20 ? 'low' : 'caution';
        return `battery-${lvl}${charging ? '-charging' : ''}-symbolic`;
    }

    _setupBattery() {
        Gio.DBusProxy.new_for_bus(Gio.BusType.SYSTEM, Gio.DBusProxyFlags.NONE, null,
            'org.freedesktop.UPower', '/org/freedesktop/UPower/devices/DisplayDevice',
            'org.freedesktop.UPower.Device', null, (_o, res) => {
                try {
                    this._upower = Gio.DBusProxy.new_for_bus_finish(res);
                } catch (e) {
                    return;
                }
                if (this._destroyed)
                    return;
                const read = () => {
                    const isPresent = this._upower.get_cached_property('IsPresent')?.unpack();
                    const state = this._upower.get_cached_property('State')?.unpack() ?? 0;
                    const percent = this._upower.get_cached_property('Percentage')?.unpack() ?? -1;
                    return {state, percent: isPresent === false ? -1 : percent};
                };
                const first = read();
                this._battery = {...this._battery, ...first};
                this._upower.connectObject('g-properties-changed', () => this._onBattery(read()), this);
            });
    }

    _onBattery(next) {
        const prev = this._battery;
        this._battery = {...prev, ...next};
        if (next.percent < 0)
            return;
        const pct = Math.round(next.percent);
        if (next.state !== prev.state) {
            if (next.state === UPOWER_CHARGING) {
                this._battery.lowWarned = 101;
                this._showEvent(() => this._eventView({
                    iconName: this._batteryIcon(), iconClass: 'di-green',
                    title: 'Charging', detail: `${pct}%`, detailClass: 'di-green', width: 260,
                }), 3000);
                return;
            }
            if (next.state === UPOWER_FULL) {
                this._showEvent(() => this._eventView({
                    iconName: 'battery-full-charged-symbolic', iconClass: 'di-green',
                    title: 'Fully Charged', detail: '100%', detailClass: 'di-green', width: 280,
                }), 3000);
                return;
            }
        }
        if (next.state === UPOWER_DISCHARGING) {
            for (const limit of [20, 10, 5]) {
                if (pct <= limit && this._battery.lowWarned > limit) {
                    this._battery.lowWarned = limit;
                    this._showEvent(() => this._eventView({
                        iconName: 'battery-caution-symbolic', iconClass: 'di-red',
                        title: 'Low Battery', detail: `${pct}%`, detailClass: 'di-red', width: 270,
                    }), 4000);
                    break;
                }
            }
        }
    }

    // ----------------------------------------------------------- bluetooth
    _setupBluetooth() {
        this._btSub = Gio.DBus.system.signal_subscribe('org.bluez', 'org.freedesktop.DBus.Properties',
            'PropertiesChanged', null, 'org.bluez.Device1', Gio.DBusSignalFlags.NONE,
            (conn, _sender, path, _iface, _signal, params) => {
                try {
                    const [, changed] = params.deepUnpack();
                    if (!('Connected' in changed))
                        return;
                    const connected = changed.Connected.unpack();
                    conn.call('org.bluez', path, 'org.freedesktop.DBus.Properties', 'GetAll',
                        new GLib.Variant('(s)', ['org.bluez.Device1']), new GLib.VariantType('(a{sv})'),
                        Gio.DBusCallFlags.NONE, 2000, null, (c, res) => {
                            let alias = 'Device';
                            let devIcon = 'bluetooth-active-symbolic';
                            try {
                                const [props] = c.call_finish(res).deepUnpack();
                                alias = props.Alias?.unpack() ?? alias;
                                const i = props.Icon?.unpack();
                                if (i)
                                    devIcon = `${i}-symbolic`;
                            } catch (e) {
                                // keep defaults
                            }
                            if (this._destroyed)
                                return;
                            this._showEvent(() => this._eventView({
                                iconName: devIcon, iconClass: connected ? 'di-blue' : '',
                                title: alias, detail: connected ? 'Connected' : 'Disconnected',
                                detailClass: connected ? 'di-blue' : '', width: 320,
                            }), 3000);
                        });
                } catch (e) {
                    logError(e, 'Dynamic Island: bluetooth');
                }
            });
    }

    // --------------------------------------------------------------- timer
    _timerRemaining() {
        if (!this._timer)
            return 0;
        if (this._timer.paused)
            return this._timer.remaining;
        return (this._timer.end - GLib.get_monotonic_time()) / 1e6;
    }

    _timerStart(seconds) {
        this._timer = {end: GLib.get_monotonic_time() + seconds * 1e6, paused: false, remaining: seconds};
        this._expanded = false;
        this._ensureTicker();
        this._render();
    }

    _timerAdd(seconds) {
        if (!this._timer)
            return;
        if (this._timer.paused)
            this._timer.remaining += seconds;
        else
            this._timer.end += seconds * 1e6;
        this._updateLive();
    }

    _timerToggle() {
        if (!this._timer)
            return;
        if (this._timer.paused) {
            this._timer.end = GLib.get_monotonic_time() + this._timer.remaining * 1e6;
            this._timer.paused = false;
            this._ensureTicker();
        } else {
            this._timer.remaining = this._timerRemaining();
            this._timer.paused = true;
        }
        this._render(false);
    }

    _timerCancel() {
        this._timer = null;
        this._render();
    }

    _updateLive() {
        for (const l of this._live)
            l.label.text = l.text();
    }

    // Updates the timer and recording clocks; stops when neither is running
    _ensureTicker() {
        if (this._timeouts.has('tick'))
            return;
        this._repeat('tick', 250, () => {
            if (this._timer && !this._timer.paused && this._timerRemaining() <= 0) {
                this._timer = null;
                this._timerDone();
            }
            this._updateLive();
            return !!((this._timer && !this._timer.paused) || this._recording);
        });
    }

    _timerDone() {
        try {
            global.display.get_sound_player().play_from_theme('complete', 'Timer finished', null);
        } catch (e) {
            logError(e, 'Dynamic Island');
        }
        this._showEvent(() => this._eventView({
            iconName: 'alarm-symbolic', iconClass: 'di-orange',
            title: 'Timer', detail: 'Done', detailClass: 'di-orange', width: 240,
        }), 8000);
    }

    // ----------------------------------------------- screenshots, recording
    _setupCapture() {
        const ui = Main.screenshotUI;
        if (!ui)
            return;
        this._recording = !!ui.screencast_in_progress;
        if (this._recording) {
            this._recStart = GLib.get_monotonic_time();
            this._ensureTicker();
        }
        ui.connectObject('notify::screencast-in-progress', () => {
            const on = !!ui.screencast_in_progress;
            if (on === this._recording)
                return;
            this._recording = on;
            if (on) {
                this._recStart = GLib.get_monotonic_time();
                this._ensureTicker();
            }
            this._render();
        }, this);
    }

    _recElapsed() {
        return (GLib.get_monotonic_time() - this._recStart) / 1e6;
    }

    _recDot(size) {
        const dot = new St.Widget({
            style_class: 'di-rec-dot',
            width: size,
            height: size,
            style: `border-radius: ${size / 2}px;`,
            y_align: Clutter.ActorAlign.CENTER,
        });
        dot.connect('notify::mapped', () => {
            if (!dot.mapped)
                return;
            dot.remove_all_transitions();
            dot.opacity = 255;
            dot.ease({
                opacity: 70,
                duration: 850,
                mode: Clutter.AnimationMode.EASE_IN_OUT_SINE,
                repeatCount: -1,
                autoReverse: true,
            });
        });
        return dot;
    }

    _buildRecordingCompact() {
        const t = label(fmtTime(this._recElapsed()), 'di-label di-red');
        return {
            kind: 'recording',
            actor: this._compact(this._recDot(10), t),
            width: 190, height: 30,
            live: [{label: t, text: () => fmtTime(this._recElapsed())}],
        };
    }

    _recordingSection() {
        const box = hbox(10);
        box.add_child(this._recDot(12));
        const text = vbox(0, {x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        text.add_child(label('Screen Recording', 'di-title'));
        const t = label(fmtTime(this._recElapsed()), 'di-sub di-red');
        text.add_child(t);
        box.add_child(text);
        const stop = hbox(6, {y_align: Clutter.ActorAlign.CENTER});
        stop.add_child(icon({icon_name: 'media-playback-stop-symbolic'}, 12));
        stop.add_child(label('Stop', 'di-label'));
        box.add_child(this._button(stop, 'di-chip di-chip-red', () => this._stopRecording()));
        return {actor: box, height: 40, live: [{label: t, text: () => fmtTime(this._recElapsed())}]};
    }

    _stopRecording() {
        this._expanded = false;
        Main.screenshotUI?.stopScreencast()?.catch?.(e => logError(e, 'Dynamic Island'));
    }

    // The shell posts screenshots and recordings from its "Screen Capture" source
    _isCapture(source) {
        if (!source)
            return false;
        let name = '';
        try {
            name = source.iconName ?? source.icon?.to_string?.() ?? '';
        } catch (e) {
            name = '';
        }
        return String(name).includes('screenshooter');
    }

    _onCaptureNotification(n) {
        const open = () => {
            try {
                n.activate();
            } catch (e) {
                logError(e, 'Dynamic Island');
            }
        };
        if (n.gicon instanceof St.ImageContent) {
            this._showEvent(() => {
                let ratio = 16 / 9;
                try {
                    const [ok, cw, ch] = n.gicon.get_preferred_size();
                    if (ok && cw > 0 && ch > 0)
                        ratio = cw / ch;
                } catch (e) {
                    // keep 16:9
                }
                const th = 40;
                const tw = Math.round(Math.min(72, Math.max(26, th * ratio)));
                const thumb = new St.Widget({
                    style_class: 'di-shot',
                    width: tw,
                    height: th,
                    content: n.gicon,
                    content_gravity: Clutter.ContentGravity.RESIZE_ASPECT,
                    y_align: Clutter.ActorAlign.CENTER,
                });
                const box = hbox(12, {style_class: 'di-content', y_align: Clutter.ActorAlign.CENTER});
                box.add_child(thumb);
                const text = vbox(0, {x_expand: true, y_align: Clutter.ActorAlign.CENTER});
                text.add_child(label(n.title || 'Screenshot', 'di-title'));
                text.add_child(label(n.body || '', 'di-sub'));
                box.add_child(text);
                box.add_child(icon({icon_name: 'object-select-symbolic'}, 16, 'di-green'));
                return {kind: 'screenshot', actor: box, width: 390, height: 56, radius: 28};
            }, 4000, open);
            return;
        }
        // Recording saved (has "click to view" text) or failed (no body)
        const saved = !!n.body;
        this._showEvent(() => this._eventView({
            iconName: 'camera-video-symbolic',
            iconClass: saved ? 'di-green' : 'di-red',
            title: n.title || 'Screen Recording',
            detail: '',
            width: 320,
        }), 4000, saved ? open : null);
    }

    // ---------------------------------------------------------------- theme
    _setupTheme() {
        this._iface = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        const update = () => {
            this._applyTheme();
            this._render(false);
        };
        this._iface.connectObject('changed::color-scheme', update, this);
        this._settings?.connectObject('changed', update, this);
        this._applyTheme();
    }

    _applyTheme() {
        const style = this._settings?.get_string('style') ?? 'black';
        const dark = this._iface.get_string('color-scheme') === 'prefer-dark';
        const pct = this._settings?.get_int('glass-opacity') ?? 65;
        this._theme = {
            black: style === 'black',
            light: style !== 'black' && !dark,
            opacity: Math.min(100, Math.max(10, pct)) / 100,
        };
        for (const a of [this._actor, this._bubble]) {
            for (const [cls, on] of [['di-light', this._theme.light], ['di-black', this._theme.black]]) {
                if (on)
                    a.add_style_class_name(cls);
                else
                    a.remove_style_class_name(cls);
            }
        }
    }

    // Background color: see-through glass in the top bar, more solid when open
    _bg(raised) {
        const t = this._theme ?? {black: true};
        if (t.black)
            return 'rgba(0, 0, 0, 1)';
        let a = t.opacity;
        if (raised)
            a += (1 - a) * 0.6;
        const rgb = t.light ? '246, 246, 248' : '28, 28, 30';
        return `rgba(${rgb}, ${a.toFixed(2)})`;
    }

    // ------------------------------------------------------------- cleanup
    destroy() {
        this._destroyed = true;
        for (const id of this._timeouts.values())
            GLib.source_remove(id);
        this._timeouts.clear();

        const mgr = Main.osdWindowManager;
        if (this._osdOrig) {
            delete mgr.show;
            delete mgr.showAll;
            if (mgr.show !== this._osdOrig.show)
                mgr.show = this._osdOrig.show;
            if (mgr.showAll !== this._osdOrig.showAll)
                mgr.showAll = this._osdOrig.showAll;
        }

        for (const source of this._sources)
            source.disconnectObject(this);
        this._sources.clear();
        Main.messageTray.disconnectObject(this);
        if (this._oldBannerAlign !== undefined)
            Main.messageTray.bannerAlignment = this._oldBannerAlign;
        this._notifSettings?.disconnectObject(this);
        this._upower?.disconnectObject(this);
        if (this._btSub)
            Gio.DBus.system.signal_unsubscribe(this._btSub);
        for (const p of this._seen ?? [])
            p.disconnectObject(this);
        this._seen?.clear();
        this._lastPlayer = null;
        this._mpris?.disconnectObject(this);
        this._mpris = null;
        Main.layoutManager.disconnectObject(this);
        Main.screenshotUI?.disconnectObject(this);
        this._iface?.disconnectObject(this);
        this._settings?.disconnectObject(this);
        this._settings = null;

        for (const a of [this._bubble, this._actor]) {
            stopSpring(a);
            a.remove_all_transitions();
            Main.layoutManager.removeChrome(a);
            a.destroy();
        }
    }
}

export default class DynamicIslandExtension extends Extension {
    enable() {
        let settings = null;
        try {
            settings = this.getSettings();
        } catch (e) {
            logError(e, 'Dynamic Island: settings missing, using defaults');
        }
        this._island = new Island(settings);
    }

    disable() {
        this._island?.destroy();
        this._island = null;
    }
}
