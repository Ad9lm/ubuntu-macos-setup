# ubuntu-macos-setup

Scripts that update an Ubuntu 26.04 LTS laptop (GNOME 50, Wayland, NVIDIA hybrid graphics) and give it a macOS Sequoia/Sonoma look.

Scripts that update Ubuntu 26.04, install drivers and tools, then give GNOME a macOS look, with a script to undo it.

## Scripts

| Script | Needs sudo | What it does |
|---|---|---|
| `phase2-system.sh` | yes | Enables os-prober and a visible 5 s GRUB menu (backs up `/etc/default/grub` to `grub.bak`), runs `apt full-upgrade` + `autoremove`, installs the recommended NVIDIA driver only if `nvidia-smi` fails, installs `ubuntu-restricted-extras` and the tools below, refreshes snaps, runs `update-grub` and reports whether Windows Boot Manager was detected. |
| `phase3-macos.sh` | no | Backs up current GNOME settings, installs WhiteSur GTK (with libadwaita `-l`), icons, cursors, wallpaper, Inter + JetBrains Mono fonts, user-level Flatpak overrides, and the GNOME extensions below via `gext`, then applies the settings. |
| `phase4-extras.sh` | yes | Optional extras: switches a country apt mirror to archive.ubuntu.com (original backed up to `/etc/apt/ubuntu.sources.bak`), adds the Flathub remote, installs the GitHub CLI, installs the WhiteSur Firefox theme (skipped while Firefox is open) and the WhiteSur GDM login-screen theme (WhiteSur keeps a backup of the original). |
| `run-all.sh` | asks once | Asks for the sudo password once, keeps sudo alive, waits for a running phase 2 to finish, then runs phase 3 and phase 4 unattended. |
| `revert-macos.sh` | no (GDM part asks for sudo) | Disables the macOS extensions, re-enables Ubuntu Dock, removes the libadwaita override, resets Flatpak overrides, restores the GNOME settings saved by phase 3, and removes the Firefox and login-screen themes. |

Tools installed by phase 2: `git curl wget sassc gtk2-engines-murrine gnome-tweaks gnome-shell-extension-manager gnome-browser-connector python3-pip pipx dconf-cli flatpak`.

Extensions installed by phase 3: Dash to Dock (bottom, auto-hide, translucent; Ubuntu Dock disabled), Blur my Shell, User Themes, Logo Menu, Compiz alike magic lamp effect, Just Perfection. An extension without a build for the running GNOME Shell version is skipped with a message.

Settings applied: WhiteSur-Dark theme, WhiteSur icons and cursors, Inter 11 interface/document font, JetBrains Mono 11 monospace font, window buttons on the left (`close,minimize,maximize:`), natural scrolling and tap-to-click.

## Usage

```bash
bash phase2-system.sh   # asks for your sudo password
bash phase3-macos.sh    # then log out and back in
bash phase4-extras.sh   # optional extras, asks for your sudo password
```

To undo the look:

```bash
bash revert-macos.sh    # then log out and back in
```

If an extension ever breaks the desktop, switch to a text console (Ctrl+Alt+F3), log in, and run:

```bash
gsettings set org.gnome.shell disable-user-extensions true
```

## Credits

This repository contains only setup scripts. It does not copy or redistribute anyone else's code: the scripts download each project below from its official source at install time, and every project keeps its own license and copyright. All credit for the themes, fonts and extensions goes to their authors.

This repository only holds install scripts and its own apps; it does not copy anyone else's code. The scripts download each project from its official source, and all credit goes to their authors.

**Themes and wallpaper**, by [vinceliuice](https://github.com/vinceliuice):
- [WhiteSur-gtk-theme](https://github.com/vinceliuice/WhiteSur-gtk-theme)
- [WhiteSur-icon-theme](https://github.com/vinceliuice/WhiteSur-icon-theme)
- [WhiteSur-cursors](https://github.com/vinceliuice/WhiteSur-cursors)
- [WhiteSur-wallpapers](https://github.com/vinceliuice/WhiteSur-wallpapers)

**GNOME extensions:**
- [Dash to Dock](https://github.com/micheleg/dash-to-dock) by micheleg and contributors
- [Blur my Shell](https://github.com/aunetx/blur-my-shell) by aunetx
- [User Themes](https://gitlab.gnome.org/GNOME/gnome-shell-extensions) by the GNOME Shell Extensions project
- [Logo Menu](https://github.com/Aryan20/Logomenu) by Aryan20
- [Compiz alike magic lamp effect](https://github.com/hermes83/compiz-alike-magic-lamp-effect) by hermes83
- [Just Perfection](https://gitlab.gnome.org/jrahmatzadeh/just-perfection) by Javad Rahmatzadeh

**Fonts:**
- [Inter](https://github.com/rsms/inter) by Rasmus Andersson (SIL Open Font License 1.1)
- [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) by JetBrains (SIL Open Font License 1.1)

**Tools:**
- [gnome-extensions-cli (`gext`)](https://github.com/essembeh/gnome-extensions-cli) by essembeh, used to install the extensions

macOS is a trademark of Apple Inc. This project is not affiliated with or endorsed by Apple.
