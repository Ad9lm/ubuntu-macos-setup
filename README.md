# ubuntu-macos-setup

Scripts that update an Ubuntu 26.04 LTS laptop (GNOME 50, Wayland, NVIDIA hybrid graphics) and give it a macOS look: first Sequoia/Sonoma (WhiteSur), then macOS Tahoe with Liquid Glass controls (MacTahoe).

Scripts that update Ubuntu 26.04, install drivers and tools, then give GNOME a macOS look, with a script to undo it.

## Scripts

| Script | Needs sudo | What it does |
|---|---|---|
| `phase2-system.sh` | yes | Enables os-prober and a visible 5 s GRUB menu (backs up `/etc/default/grub` to `grub.bak`), runs `apt full-upgrade` + `autoremove`, installs the recommended NVIDIA driver only if `nvidia-smi` fails, installs `ubuntu-restricted-extras` and the tools below, refreshes snaps, runs `update-grub` and reports whether Windows Boot Manager was detected. |
| `phase3-macos.sh` | no | Backs up current GNOME settings, installs WhiteSur GTK (with libadwaita `-l`), icons, cursors, wallpaper, Inter + JetBrains Mono fonts, user-level Flatpak overrides, and the GNOME extensions below via `gext`, then applies the settings. |
| `phase4-extras.sh` | yes | Optional extras: switches a country apt mirror to archive.ubuntu.com (original backed up to `/etc/apt/ubuntu.sources.bak`), adds the Flathub remote, installs the GitHub CLI, installs the WhiteSur Firefox theme (skipped while Firefox is open) and the WhiteSur GDM login-screen theme (WhiteSur keeps a backup of the original). |
| `phase5-tahoe.sh` | no | Switches to the macOS Tahoe look (MacTahoe GTK/libadwaita/shell theme, icons, cursors, wallpaper), installs the **Liquid Glass** control app, adds Rounded Window Corners Reborn and this project's own **Dynamic Island** extension (clock moved to the right), turns on Dash2Dock Animated (icons grow in a wave under the pointer and bounce when an app opens, like macOS), with a dot under running apps and minimized windows shrinking into their own app's icon (Magic Lamp, like macOS), and the dock steps aside when a window reaches it (push the pointer against the bottom edge to bring it back) with `extensions/dash2dock-fix.py`, which stops the dock vanishing after a monitor change on GNOME 50, keeps maximized windows above the dock when two screens are connected, stops auto-hide shaking at the bottom edge and gives it the Launchpad button, fixes a Logo Menu error on GNOME 50 and turns off a duplicate tray icon extension if Ubuntu's own is present, installs the GNOME Showtime video player from Flathub (user install) and decodes video on the Intel GPU, adds our own Photos app and the camera app (Snapshot, named Photo Booth), makes Image Viewer and Showtime the defaults for photos and videos, uses GNOME Software as the App Store when it is installed, renames App Center to App Store and Firefox to Safari with Apple-style icons, and installs the MacTahoe Firefox theme when Firefox is closed. |
| `photos/` | no (extras need sudo) | Our own macOS-style **Photos** app (GTK4/libadwaita). It finds pictures and videos by itself in Pictures, Videos, Desktop and Downloads, and in media folders (DCIM, Photos, Videos, Camera…) on plugged-in drives, then sorts them by the date they were taken. Years / Months / All Photos views, Favorites, Recently Saved, Videos, Selfies, Live Photos, Panoramas, Screenshots, RAW, Animated, Hidden, Recently Deleted (30 days, then the system Trash) and your own albums. Opens photos and plays videos inside the app (on the Intel GPU), with an info panel (camera, lens, exposure, location), slideshow, zoom and set-as-wallpaper. Videos work like Photos on a Mac: drag the progress bar to jump to the exact frame (playing or paused), choose the playback speed (0.5×, 1×, 1.25×, 1.5×, 2×, voices keep their pitch), and **Edit** a video to trim it with a filmstrip and yellow start/end handles, then **Save as New Clip** (a new file next to the original; MP4/MOV clips are a lossless ffmpeg stream copy). Select photos and videos and use **Copy** (Ctrl+C, then paste in Files) or **Copy to…** (Ctrl+Shift+E) to copy the original files into any folder; a Live Photo's video comes along. Built to stay fluid: only the thumbnails on screen are made first, background work pauses while you scroll, and the photos next to the open one are preloaded so the arrow keys show them instantly. Your files are never changed or moved. For iPhone HEIC photos, in-app video, video on the Intel GPU and photo details: `sudo apt install libheif-plugin-libde265 gstreamer1.0-gtk4 gstreamer1.0-plugins-bad gir1.2-gexiv2-0.10 intel-media-va-driver-non-free` (trimming uses ffmpeg). Installed by `phase5-tahoe.sh`. |
| `ai-webcam/` | `setup.sh` no, `setup_vcam.sh` yes | **AI Webcam Pro**: turns the 720p laptop webcam into a 1080p virtual camera (`AI_Webcam_Pro`, `/dev/video10`) for Zoom, OBS, Discord and browsers. On the NVIDIA GPU in FP16: Real-ESRGAN `realesr-general-x4v3` upscale + denoise (TensorRT, built once for your GPU; PyTorch until then), low-light and colour boost, edge-aware sharpening, and background blur with Robust Video Matting. Control panel with live toggles, before/after preview, FPS, GPU time and latency. About 16 ms per frame at 30 fps (20 ms with strong blur), under 200 MB of VRAM. Run `ai-webcam/setup.sh` (Python packages in `~/.local/share/ai-webcam/venv`, model weights, app launcher), then `ai-webcam/setup_vcam.sh --persist` once. Test without a camera: `python3 engine.py --bench --camera photo.jpg`. |
| `memory-guard.sh` | yes | Stops the computer freezing when memory runs out: zram (compressed swap in RAM), kernel settings that suit it, and systemd-oomd acting after 10 s of memory pressure. Run once; undo with `--undo`. Remember `/tmp` is in RAM on Ubuntu 26.04, so big renders belong on disk. |
| `fix-brightness-keys.sh` | yes | Lets GNOME alone handle the brightness keys (turns off the kernel ACPI video handling that also changed the laptop screen on MSI laptops). Run once. |
| `fix-sleep.sh` | yes | Makes sleep work when a USB mouse or keyboard is plugged in. On the MSI Crosshair 16 HX AI the Intel USB controller otherwise refuses to suspend (`error -16`), so sleep is cancelled after a few seconds: the keyboard stays lit, the screen goes black and only the power button brings it back. Turns off wake-from-USB; the lid, power button and built-in keyboard still wake the laptop. Undo with `--undo`. |
| `extensions/control-center@ubuntu-macos-setup` | installed by `phase5-tahoe.sh` | **iPhone Control Center look** for the top-right menu: dark glass (white glass with dark text in light mode) with big rounded corners, rounded tiles whose round icon turns blue when on, thick white sliders without a knob (volume and brightness; no microphone slider), round buttons for battery, settings, lock and power, each tile with a darkened rim and a bright specular highlight along its top edge that keep it apart from what is behind (iOS 27). It also adds a **Liquid Glass tile**, the one place for every glass control (it replaced the separate Liquid Glass app): click it to switch between Normal and Liquid Glass, or open its arrow for one Transparency slider from Tinted to Clear (like iOS 27), the presets (Tinted, Normal, Frosted, Liquid Glass, Maximum) as one row of buttons where the chosen one is a pane of glass (iOS 27.3), glass app windows, the animated dock with icon zoom and launch bounce, the Dynamic Island style and iPhone-style Settings. The list is grouped into Dock and Desktop, the other tiles step aside while it is open, and it only scrolls on a screen too small to show it all. It also makes the **top bar hide itself** like macOS (Auto-hide top bar, on by default): it slides away, windows get the full height, and it comes back when the pointer touches the top edge, while one of its menus is open, or in the Overview; the Dynamic Island stays. It also keeps the animated dock and the top bar matching: white glass for both in light mode, and in dark mode a dock as dark as the top bar in every glass style and silences a GNOME 50 log error from the hidden Overview dash. |
| `ios-settings/` | installed by `phase5-tahoe.sh` | **iPhone-style Settings** in the same Liquid Glass style: every Settings section gets an iOS-coloured rounded square with a filled glyph (battery, sun, speaker, hand, gear, …; original drawings made by `make-icons.py`), grouped cells become glass panes with the iOS 27 darkened rim and top highlight, group titles small grey capitals, switches iOS green with a white knob and sliders with a blue fill in every GTK4 app; while pressed or dragged the knob stretches and turns to clear glass, like iOS 27. Segmented controls mark the choice with a pane of glass, and the button that clears a search is a round glass X (iOS 27.3). Turn it on or off from the **Liquid Glass tile** in the top-right menu. Undo: `bash ios-settings/install.sh --undo`. |
| `extensions/traffic-lights@ubuntu-macos-setup` | installed by `phase5-tahoe.sh` | **macOS window buttons for apps that draw their own title bar**, like the Claude desktop app: GNOME can't give those a frame, so the red close, yellow minimize and green zoom buttons are added to their top-left corner (grey in the background, ×, − and + on hover). They move and hide with the window; the app itself is not changed, so it survives app updates. The app's own buttons on the right stay. Add more apps in `APPS` at the top of `extension.js`. |
| `live-text/` | `install.sh` asks for sudo once | One screenshot tool (Print Screen) for **screenshot, screen video and text**. **Text** (Live Text like macOS): first crop the part of the screen you want, like a screenshot; it is read in under a second and its words show up, then drag over the words you want: they are highlighted and copied when you let go (English and Arabic, right-to-left too). Drag outside the area to pick another one; Enter copies the selection, or all text in the area. **Sound in screen videos** (GNOME's recorder has none on its own): videos include the microphone chosen for the whole system. Pick the mic in Settings > Sound > Input (the top-right menu has no mic slider, to keep it simple); mute it there for a silent video. **Shift+Super+T** copies text from a selected area from anywhere. Uses Tesseract OCR; nothing runs in the background. Extension in `extensions/live-text@ubuntu-macos-setup`. Undo with `bash live-text/install.sh --undo`. |
| `firefox/` | no | Chrome-style tabs for the MacTahoe Firefox theme (tabs on top, shrinking widths, window buttons in the tab row) and no search box on new tabs. Run by `phase5-tahoe.sh`, or `bash firefox/install.sh`; restart Firefox. For tabs stacked in a column on the left, like Safari in iOS 27.3: `bash firefox/install.sh --vertical-tabs` (back with `--horizontal-tabs`). |
| [MSI Control](https://github.com/Ad9lm/msi-control) | separate repo | Companion app for MSI laptops in the same macOS style: battery charging limit and Super Battery, MysticLight keyboard lighting (effects, zones, colors), MSI user scenarios, fan mode, Cooler Boost and sensors. Lives in its own repository. |
| `extensions/dynamic-island@ubuntu-macos-setup` | no | Our own GNOME Shell 50 extension: an island at the top center that changes with what is happening. It shows the playing song with album art and moving bars, a red dot and clock while the screen is recording (with a Stop button), a thumbnail when you take a screenshot (click it to open the picture), and replaces the volume/brightness pop-up with a level bar. It also flashes charging, fully charged, low battery, Bluetooth connect/disconnect, Do Not Disturb and new notifications (notification banners move to the top right, like macOS). When two things run at once, the second shows in a small bubble next to it, like the iPhone. Shape changes move with a soft spring (a quick start and a gentle settle), the way the iPhone island moves. Hover or click it to open controls: play/pause/next, clock, battery, a timer (1/5/10/25 min, with sound when done), Do Not Disturb, screenshot and screen recording. It is solid black by default, like the MacBook notch; an optional glass style follows light/dark mode and the Transparency slider of the Liquid Glass tile in the top-right menu. Installed by `phase5-tahoe.sh`. |
| `grub-theme/` | yes | **macOS-style boot picker** for dual boot: a dark graphical screen with two choices, **Linux** and **Windows** (the Windows whose boot manager is on the EFI partition at `/boot/efi`), with disk icons like the Mac startup disk picker (original drawings made by `make-theme.py`, sized to the screen). The menu waits until you choose; Arrow keys and Enter. Old Windows entries from other disks are left out; Ubuntu's Advanced options and UEFI settings are still there after Windows (keep pressing Down). For a personal welcome screen (a greeting, your name and a line under it, the device name, your photo at the top, Tux and Windows logos on the two choices, in a dark grid style with cyan and violet light and a Liquid Glass panel): `bash grub-theme/install.sh --personal ~/my-boot.json` (fields listed in `make-theme.py`; keep the file and photo outside the repo). Undo: `bash grub-theme/install.sh --undo`. Preview: `grub-theme/preview.png`. |
| `speed-up.sh` | no | Snappier desktop: Performance power mode (fans may spin up more), GNOME animations 20% shorter but still smooth, the file indexer skips developer folders (`node_modules`, `.git`, build output, caches), and the animated dock updates at the screen's refresh rate (180/240 Hz) instead of 66 frames a second. Undo: `bash speed-up.sh --undo`. |
| `wallpapers.sh` | no | Adds 19 macOS-style wallpapers to Settings > Appearance, newest first: Tahoe, Sequoia, Sonoma, Ventura, Monterey, Big Sur (plus color, morning and Nord versions). Light/dark pairs follow dark mode, and six **Dynamic** versions change through the day like macOS. Any picture you put in `~/Pictures/Wallpapers/macOS` is added too (name a pair `name-light.jpg` + `name-dark.jpg`); run the script again after adding pictures. |
| `run-all.sh` | asks once | Asks for the sudo password once, keeps sudo alive, waits for a running phase 2 to finish, then runs phase 3 and phase 4 unattended. |
| `iphone-import/` | no | **iPhone Import**: copies photos and videos from an iPhone over the USB cable into `~/Videos/iPhone/<year>`, `~/Pictures/iPhone/Photos/<year>` (Live Photo clips stay next to their photo) and `~/Pictures/iPhone/RAW/<year>`. A small progress window shows percent, speed, time left and files. Files already copied are skipped, so it can be stopped and run again; nothing is deleted from the iPhone. Uses GNOME's own iPhone support (gvfs AFC). Speed is set by the cable: USB 2 cables give about 30 MB/s; a 10 Gbps USB-C cable on an iPhone 15 Pro or newer is several times faster. Run `python3 iphone-import/iphone-import.py` (`--videos` for videos only). |
| `revert-macos.sh` | no (GDM part asks for sudo) | Disables the macOS extensions, re-enables Ubuntu Dock, removes the libadwaita override, resets Flatpak overrides, removes the Liquid Glass app, the wallpaper list and the App Store/Safari renames, restores the GNOME settings saved by phase 3, and removes the Firefox and login-screen themes. |

Tools installed by phase 2: `git curl wget sassc gtk2-engines-murrine gnome-tweaks gnome-shell-extension-manager gnome-browser-connector python3-pip pipx dconf-cli flatpak`.

Extensions installed by phase 3: Dash to Dock (bottom, auto-hide, translucent; Ubuntu Dock disabled), Blur my Shell, User Themes, Logo Menu, Compiz alike magic lamp effect, Just Perfection. An extension without a build for the running GNOME Shell version is skipped with a message.

Settings applied: WhiteSur-Dark theme, WhiteSur icons and cursors, Inter 11 interface/document font, JetBrains Mono 11 monospace font, window buttons on the left (`close,minimize,maximize:`), natural scrolling and tap-to-click.

## Usage

```bash
bash phase2-system.sh   # asks for your sudo password
bash phase3-macos.sh    # then log out and back in
bash phase4-extras.sh   # optional extras, asks for your sudo password
bash phase5-tahoe.sh    # macOS Tahoe look + iPhone Control Center with the Liquid Glass tile, then log out and back in
```

Open the top-right menu and use the **Liquid Glass** tile: click it to switch between Normal and Liquid Glass, or open its arrow for presets and fine-tuning. "Normal" is the default.

Apps that draw their own title bar (Electron apps, Flutter snaps like App Center) keep their own window buttons; GTK and libadwaita apps get the macOS buttons.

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
- [MacTahoe-gtk-theme](https://github.com/vinceliuice/MacTahoe-gtk-theme)
- [MacTahoe-icon-theme](https://github.com/vinceliuice/MacTahoe-icon-theme) (icons and cursors)
- [MacSequoia-kde](https://github.com/vinceliuice/MacSequoia-kde) (only its Sequoia wallpaper)

**GNOME extensions:**
- [Dash to Dock](https://github.com/micheleg/dash-to-dock) by micheleg and contributors
- [Blur my Shell](https://github.com/aunetx/blur-my-shell) by aunetx
- [User Themes](https://gitlab.gnome.org/GNOME/gnome-shell-extensions) by the GNOME Shell Extensions project
- [Logo Menu](https://github.com/Aryan20/Logomenu) by Aryan20
- [Compiz alike magic lamp effect](https://github.com/hermes83/compiz-alike-magic-lamp-effect) by hermes83
- [Just Perfection](https://gitlab.gnome.org/jrahmatzadeh/just-perfection) by Javad Rahmatzadeh
- [Rounded Window Corners Reborn](https://github.com/flexagoon/rounded-window-corners) by flexagoon
- [Dash2Dock Animated](https://github.com/icedman/dash2dock-lite) by icedman

The Liquid Glass presets use the Liquid Glass, Vapor Glass and frosted effects built into Blur my Shell.

**Apps:**
- [Showtime](https://apps.gnome.org/Showtime/) and [Image Viewer (Loupe)](https://apps.gnome.org/Loupe/) by the GNOME project

**Fonts:**
- [Inter](https://github.com/rsms/inter) by Rasmus Andersson (SIL Open Font License 1.1)
- [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) by JetBrains (SIL Open Font License 1.1)

**Tools:**
- [gnome-extensions-cli (`gext`)](https://github.com/essembeh/gnome-extensions-cli) by essembeh, used to install the extensions

macOS is a trademark of Apple Inc. This project is not affiliated with or endorsed by Apple.

## License

MIT, see [LICENSE](LICENSE). Themes, icons, wallpapers and AI models downloaded by the scripts keep their own licenses.
