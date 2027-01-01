#!/usr/bin/env python3
"""Small fixes for Dash2Dock Animated (https://github.com/icedman/dash2dock-lite) on GNOME 50.

1. Monitor changes: the dock is rebuilt while its animation loop is still running, which threw
   "this.dash is null" every frame; the dock froze and disappeared. The loop now stops cleanly.
2. After waking from sleep (or a monitor change) the rebuilt dock starts transparent and fades in
   only while the animation runs; when the screen is not ready yet the fade stopped early and the
   dock stayed invisible but still took clicks. It is now shown when the animation ends.
3. Launchpad button: uses the macOS Launchpad icon from ~/.local/share/macos-logo/launchpad.svg
   (copied from the MacTahoe shell theme by phase5-tahoe.sh) instead of the 9-dot grid.
4. When the dock is kept visible, maximized windows stop right at its top edge instead of
   leaving an empty strip of wallpaper above it.
5. Minimizing a window: the Magic Lamp effect now shrinks it into its own app's icon in the dock,
   like macOS, instead of one spot at the screen edge, and lands on the icon itself (the dock
   aimed beside it because of a doubled offset). phase5-tahoe.sh turns this on; the fix lets
   the setting take effect at once instead of after the next log in.
6. Smoother dock on high refresh screens: the zoom wave and bounce update at the screen's refresh
   rate (for example 180 or 240 Hz) instead of a fixed 66 frames a second.
7. Two screens: a dock kept visible reserved its space at x = 0, which is the other screen when the
   main one is on the right, so maximized windows went under the dock. It now reserves it on the
   dock's own screen.
8. Auto-hide no longer shakes: pushing the bottom edge beside the dock showed it, hid it again and
   repeated. Once shown it stays while the pointer is along that edge, and a hidden dock comes back
   only when the edge is pushed, not when the pointer merely rests over its place.

Safe to run again: each change is applied once. Run after every Dash2Dock update.
GNOME Shell loads the new code at the next log in.
"""
import os
import sys

EXT = os.path.expanduser("~/.local/share/gnome-shell/extensions/dash2dock-lite@icedman.github.com")
MARK = "ubuntu-macos-setup fix"

PATCHES = {
    "dock.js": [
        ("""    animate(dt = 15) {
      if (this._preview) {""",
         """    animate(dt = 15) {
      // ubuntu-macos-setup fix: after a monitor change the dash is rebuilt or destroyed while
      // this loop still runs; stop it instead of throwing every frame.
      if (!this.dash || !this.animator) {
        this._fast_forward = 0;
        try { this.cancelAnimations(); } catch (e) {}
        return;
      }
      if (this._preview) {"""),
        ("""          this.animate(dt);
          this.dash.opacity = 0;""",
         """          this.animate(dt);
          if (!this.dash) break; // ubuntu-macos-setup fix
          this.dash.opacity = 0;"""),
        ("""    _findIcons() {
      if (this._icons && !this._dragging) {""",
         """    _findIcons() {
      if (!this.dash) return this._icons || []; // ubuntu-macos-setup fix: dock being rebuilt
      if (this._icons && !this._dragging) {"""),
        ("""      this.autohider._debounceCheckHide();
      this._icons = null;
""",
         """      this.autohider._debounceCheckHide();
      this._icons = null;
      // ubuntu-macos-setup fix: never leave the dock invisible (it still took clicks) when the
      // fade-in could not finish, e.g. right after waking from sleep; show it and retry once.
      if (!this._hidden && this.dash && this.opacity < 255) {
        this.opacity = 255;
        if (this.renderArea) this.renderArea.opacity = 255;
        if (!this._macRetry) {
          this._macRetry = true;
          this._beginAnimation();
          this._debounceEndAnimation();
        }
      } else {
        this._macRetry = false;
      }
"""),
        ("""          let icon = this.dash._showAppsIcon._icon;
""",
         """          let icon = this.dash._showAppsIcon._icon;
          // ubuntu-macos-setup fix: macOS Launchpad icon for the apps button
          if (!icon._macLaunchpad) {
            icon._macLaunchpad = true;
            try {
              let f = Gio.File.new_for_path(
                `${GLib.get_home_dir()}/.local/share/macos-logo/launchpad.svg`);
              if (f.query_exists(null)) {
                icon.gicon = new Gio.FileIcon({ file: f });
                icon.style = 'color: initial;';
              }
            } catch (e) {}
          }
"""),
    ],
    "animator.js": [
        ("""    const getTarget = (app_id) => {
      if (dock._dragging) return [null, null];""",
         """    const getTarget = (app_id) => {
      if (dock._dragging || !dock.dash) return [null, null]; // ubuntu-macos-setup fix"""),
        ("""  animate(dt) {
    let dock = this.dock;
""",
         """  animate(dt) {
    let dock = this.dock;
    if (!dock || !dock.dash) return; // ubuntu-macos-setup fix: dock rebuilt after a monitor change
"""),
        ("""        dock.struts.height =
          dock._background.height +
          iconSize * 0.2 * scaleFactor +
          edge_distance -""",
         """        dock.struts.height =
          dock._background.height + // ubuntu-macos-setup fix: no empty strip above a fixed dock
          edge_distance -"""),
        ("""          dock.struts.x = dock._background.x + dock._monitor.x;
          dock.struts.width = dock._background.width;
          // X11 .. click through fix ..
          // dock.struts.height *= 1.25;
        }
""",
         """          dock.struts.x = dock._background.x + dock._monitor.x;
          dock.struts.width = dock._background.width;
          // X11 .. click through fix ..
          // dock.struts.height *= 1.25;
        } else {
          // ubuntu-macos-setup fix: reserve the space on the dock's own screen, not at x = 0
          dock.struts.x = dock._monitor.x;
          dock.struts.width = dock._monitor.width;
        }
"""),
    ],
    "autohide.js": [
        ("""import Meta from 'gi://Meta';
""",
         """import Meta from 'gi://Meta';
import GLib from 'gi://GLib';
"""),
        ("""    this.show();

    this._enabled = false;""",
         """    this.show();

    // ubuntu-macos-setup fix: stop the pointer check
    if (this._recheckId) GLib.source_remove(this._recheckId);
    this._recheckId = 0;
    this._enabled = false;"""),
        ("""    if (this.dock._isWithinDash(pointer) || isInRect(arect, pointer)) {
      return false;
    }
""",
         """    // ubuntu-macos-setup fix: no shaking. While shown, the whole strip along the edge keeps the
    // dock; while hidden, only pushing the edge brings it back. (isInRect needs its third
    // argument: without it the test was never true.)
    if (!this.dock.isVertical() && this.dock._monitor) {
      arect[0] = this.dock._monitor.x;
      arect[2] = this.dock._monitor.width;
    }
    if (
      this._shown &&
      (this.dock._isWithinDash(pointer) || isInRect(arect, pointer, 0))
    ) {
      // look again shortly: leaving the strip beside the dock sends no event
      if (this._recheckId) GLib.source_remove(this._recheckId);
      this._recheckId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 250, () => {
        this._recheckId = 0;
        this._checkHide();
        return GLib.SOURCE_REMOVE;
      });
      return false;
    }
"""),
    ],
    "integrations.js": [
        ("""              dashIcon = {
                x: transformed_position[0],
                y: transformed_position[1],
                width: 0,
                height: 0,
              };""",
         """              // ubuntu-macos-setup fix: land on the icon as drawn (its left edge and width)
              let [tw] = dashElement.get_transformed_size();
              dashIcon = {
                x: transformed_position[0],
                y: transformed_position[1],
                width: tw,
                height: 0,
                sized: true,
              };"""),
        ("""    let x = dashIcon.x;
    let y = dashIcon.y;
    let w = 0; //dashIcon.width;""",
         """    if (dashIcon.sized) ofs = 0; // ubuntu-macos-setup fix: no extra offset, the width covers it
    let x = dashIcon.x;
    let y = dashIcon.y;
    let w = dashIcon.width || 0;"""),
    ],
    "extension.js": [
        ("""    this.animationInterval =
      ANIM_INTERVAL + (this.animation_fps || 0) * ANIM_INTERVAL_PAD;""",
         """    // ubuntu-macos-setup fix: animate at the screen's refresh rate (5 ms at 180 Hz, 4 ms at
    // 240 Hz) instead of a fixed 15 ms (66 fps); motion is scaled by the frame time, so the speed
    // stays the same and only gets smoother. The timer runs only while the dock animates.
    let hz = 60;
    try {
      const views = global.stage.peek_stage_views();
      if (views && views.length) hz = Math.max(...views.map((v) => v.get_refresh_rate()));
    } catch (e) {}
    const frame = Math.max(4, Math.min(ANIM_INTERVAL, Math.floor(1000 / hz)));
    this.animationInterval =
      frame + (this.animation_fps || 0) * ANIM_INTERVAL_PAD;"""),
        ("""        case 'lamp-app-animation': {
          this.integrations.hookCompiz();""",
         """        case 'lamp-app-animation': {
          // ubuntu-macos-setup fix: unhook first, or turning it on only works after the next log in
          this.integrations.hookCompiz(false);
          this.integrations.hookCompiz();"""),
    ],
}


def main():
    if not os.path.isdir(EXT):
        print("Dash2Dock Animated is not installed; nothing to do")
        return 0
    for name, edits in PATCHES.items():
        path = os.path.join(EXT, name)
        with open(path) as f:
            src = f.read()
        changed = False
        for old, new in edits:
            if new in src:
                continue
            if src.count(old) != 1:
                print(f"{name}: code changed upstream, skipped one fix (check for a newer fix)")
                continue
            src = src.replace(old, new)
            changed = True
        if name == "dock.js" and "gi://GLib" not in src:
            src = src.replace("import Gio from 'gi://Gio';", "import Gio from 'gi://Gio';\nimport GLib from 'gi://GLib';", 1)
            changed = True
        if changed:
            with open(path, "w") as f:
                f.write(src)
            print(f"{name}: fixed")
        else:
            print(f"{name}: already fixed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
