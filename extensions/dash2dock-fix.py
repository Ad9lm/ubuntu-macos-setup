#!/usr/bin/env python3
"""Small fixes for Dash2Dock Animated (https://github.com/icedman/dash2dock-lite) on GNOME 50.

1. Monitor changes: the dock is rebuilt while its animation loop is still running, which threw
   "this.dash is null" every frame; the dock froze and disappeared. The loop now stops cleanly.
2. Launchpad button: uses the macOS Launchpad icon from ~/.local/share/macos-logo/launchpad.svg
   (copied from the MacTahoe shell theme by phase5-tahoe.sh) instead of the 9-dot grid.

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
        ("""  animate(dt) {
    let dock = this.dock;
""",
         """  animate(dt) {
    let dock = this.dock;
    if (!dock || !dock.dash) return; // ubuntu-macos-setup fix: dock rebuilt after a monitor change
"""),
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
