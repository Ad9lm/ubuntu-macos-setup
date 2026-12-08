// Dynamic Island for GNOME Shell 50.
// A black pill at the top center that changes with what is happening:
// media, volume/brightness, charging, Bluetooth, Do Not Disturb,
// notifications and a built-in timer. Hover or click it to expand.

import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as Mpris from 'resource:///org/gnome/shell/ui/mpris.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const ANIM_MS = 380;
const HOVER_OPEN_MS = 350;
const HOVER_CLOSE_MS = 450;
const EXPANDED_WIDTH = 400;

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
    constructor() {
        this._timeouts = new Map();
        this._sources = new Set();
        this._event = null;
        this._expanded = false;
        this._timer = null;
        this._timerLabels = [];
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
        try {
            if (this._event)
                view = this._event.build();
            else if (this._expanded)
                view = this._buildExpanded();
            else if (this._timer)
                view = this._buildTimerCompact();
            else if (this._activePlayer())
                view = this._buildMediaCompact(this._activePlayer());
            else
                view = this._buildIdle();
        } catch (e) {
            logError(e, 'Dynamic Island: render');
            view = this._buildIdle();
        }
        this._swap(view, animate);
    }

    _swap(view, animate) {
        this._cancel('bars');
        this._timerLabels = view.timerLabels ?? [];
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
        const [w, h, r] = [view.width, view.height, view.radius ?? Math.round(view.height / 2)];
        const panelHeight = Main.panel?.height ?? 32;
        const x = Math.round(monitor.x + (monitor.width - w) / 2);
        const y = Math.round(monitor.y + Math.max(2, (panelHeight - 30) / 2));
        this._actor.set_style(`border-radius: ${r}px;`);

        if (!animate) {
            this._kind = view.kind ?? 'other';
            this._actor.remove_all_transitions();
            this._actor.set_position(x, y);
            this._actor.set_size(w, h);
            return;
        }
        const kind = view.kind ?? 'other';
        if (kind !== this._kind) {
            view.actor.opacity = 0;
            view.actor.ease({opacity: 255, duration: 220, delay: 90, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        }
        this._kind = kind;
        this._actor.ease({
            x, y, width: w, height: h,
            duration: ANIM_MS,
            mode: Clutter.AnimationMode.EASE_OUT_BACK,
        });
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

    _buildTimerCompact() {
        const t = label(fmtTime(this._timerRemaining()), 'di-label di-orange');
        return {
            kind: 'timer',
            actor: this._compact(icon({icon_name: 'alarm-symbolic'}, 15, 'di-orange'), t),
            width: 200, height: 30,
            timerLabels: [t],
        };
    }

    _mediaSection(player) {
        const box = vbox(10);
        const top = hbox(12);
        const art = this._art(player, 56, 'di-art');
        const artBtn = this._button(art, '', () => player.raise());
        top.add_child(artBtn);
        const text = vbox(2, {x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        text.add_child(label(player.trackTitle, 'di-title'));
        text.add_child(label((player.trackArtists ?? []).join(', '), 'di-sub'));
        if (player.app)
            text.add_child(label(player.app.get_name(), 'di-sub'));
        top.add_child(text);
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
        return {actor: box, height: 40, timerLabel: t};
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
            Main.screenshotUI?.open().catch(e => logError(e, 'Dynamic Island'));
        }));
        return {actor: box, height: 32};
    }

    _buildExpanded() {
        const outer = vbox(10, {style_class: 'di-content-expanded'});
        const sections = [];
        const player = this._activePlayer();
        if (player)
            sections.push(this._mediaSection(player));
        else
            sections.push(this._infoSection());
        let timerLabels = [];
        if (this._timer) {
            const ts = this._timerSection();
            sections.push(ts);
            timerLabels = [ts.timerLabel];
        }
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
            timerLabels,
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
        if (n.acknowledged || n.urgency === URGENCY_LOW)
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
        this._tickTimer();
        this._render();
    }

    _timerAdd(seconds) {
        if (!this._timer)
            return;
        if (this._timer.paused)
            this._timer.remaining += seconds;
        else
            this._timer.end += seconds * 1e6;
        this._updateTimerLabels();
    }

    _timerToggle() {
        if (!this._timer)
            return;
        if (this._timer.paused) {
            this._timer.end = GLib.get_monotonic_time() + this._timer.remaining * 1e6;
            this._timer.paused = false;
            this._tickTimer();
        } else {
            this._timer.remaining = this._timerRemaining();
            this._timer.paused = true;
            this._cancel('timer');
        }
        this._render(false);
    }

    _timerCancel() {
        this._cancel('timer');
        this._timer = null;
        this._render();
    }

    _updateTimerLabels() {
        const text = fmtTime(this._timerRemaining());
        for (const l of this._timerLabels)
            l.text = text;
    }

    _tickTimer() {
        this._repeat('timer', 250, () => {
            if (!this._timer || this._timer.paused)
                return false;
            if (this._timerRemaining() <= 0) {
                this._timer = null;
                this._timerDone();
                return false;
            }
            this._updateTimerLabels();
            return true;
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

        this._actor.remove_all_transitions();
        Main.layoutManager.removeChrome(this._actor);
        this._actor.destroy();
    }
}

export default class DynamicIslandExtension extends Extension {
    enable() {
        this._island = new Island();
    }

    disable() {
        this._island?.destroy();
        this._island = null;
    }
}
