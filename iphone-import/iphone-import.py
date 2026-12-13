#!/usr/bin/env python3
"""iPhone Import: copy photos and videos from an iPhone over the cable, sorted by type and year.

    ~/Videos/iPhone/<year>/          videos (MOV, MP4)
    ~/Pictures/iPhone/Photos/<year>/ photos (HEIC, JPG, PNG, ...) and the short video of each
                                     Live Photo, kept next to its photo
    ~/Pictures/iPhone/RAW/<year>/    RAW / ProRAW photos (DNG)

The year is the date the iPhone saved the file. Files already copied are skipped (remembered
per iPhone), a copy that was cut off is redone, and nothing is deleted from the iPhone.
Progress shows in a small window (iphone-import-progress.py) with the speed, time left and
files, and in the final notification. Run it with the iPhone plugged in:

    python3 iphone-import.py            everything
    python3 iphone-import.py --videos   videos only

Reads the iPhone through GNOME's own AFC support (gvfs), so the iPhone must be unlocked and
"Trust This Computer" accepted once. Speed is set by the cable: USB 2 gives about 30 MB/s,
a 10 Gbps USB-C cable on an iPhone 15 Pro or newer several times more.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

HOME = os.path.expanduser("~")
VIDEOS = os.path.join(HOME, "Videos", "iPhone")
PHOTOS = os.path.join(HOME, "Pictures", "iPhone", "Photos")
RAW = os.path.join(HOME, "Pictures", "iPhone", "RAW")
STATE_DIR = os.path.join(HOME, ".local", "share", "iphone-import")
PHOTO_EXT = {".heic", ".heif", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".tif", ".tiff"}
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".hevc"}
RAW_EXT = {".dng"}
CHUNK = 8 * 1024 * 1024
WORKERS = 3     # a few files at once keeps the cable busy between files


class Notifier:
    """One notification that is updated in place."""

    def __init__(self):
        self.id = None

    def show(self, title, body="", icon="phone-apple-iphone-symbolic", urgency="normal"):
        cmd = ["notify-send", "--app-name=iPhone Import", f"--icon={icon}", f"--urgency={urgency}",
               "--print-id", "--hint=boolean:transient:false"]
        if self.id:
            cmd.append(f"--replace-id={self.id}")
        out = subprocess.run(cmd + [title, body], capture_output=True, text=True, check=False).stdout.strip()
        if out.isdigit():
            self.id = out


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.1f} {unit}" if unit not in ("B", "KB") else f"{n:.0f} {unit}"
        n /= 1000
    return str(n)


def link_speed():
    """USB speed the iPhone connected at, in Mbit/s (480 = USB 2)."""
    for d in glob.glob("/sys/bus/usb/devices/*"):
        try:
            if open(f"{d}/idVendor").read().strip() == "05ac" and \
                    "iphone" in open(f"{d}/product").read().lower():
                return int(open(f"{d}/speed").read().strip())
        except (OSError, ValueError):
            continue
    return None


def find_dcim():
    """DCIM folder of the connected iPhone, mounting it through gvfs if needed."""
    gvfs = f"/run/user/{os.getuid()}/gvfs"
    for _ in range(2):
        hosts = set()
        for p in glob.glob(f"{gvfs}/afc:host=*"):
            host = os.path.basename(p).split("host=", 1)[1].split(",", 1)[0]
            hosts.add(host)
            if "," not in os.path.basename(p) and os.path.isdir(f"{p}/DCIM"):
                return host, f"{p}/DCIM"
        for host in hosts:      # only the Documents part is mounted: mount the camera roll too
            subprocess.run(["gio", "mount", f"afc://{host}/"], capture_output=True, check=False)
        if not hosts:
            out = subprocess.run(["gio", "mount", "-li"], capture_output=True, text=True, check=False).stdout
            for line in out.splitlines():
                line = line.strip()
                if "afc://" in line:
                    host = line.split("afc://", 1)[1].split("/", 1)[0].split(":", 1)[0]
                    subprocess.run(["gio", "mount", f"afc://{host}/"], capture_output=True, check=False)
        time.sleep(1)
    return None, None


def plan(dcim, videos_only):
    """List what to copy: [(source, destination folder, size, mtime)]."""
    items = []
    for d in sorted(os.listdir(dcim)):
        folder = os.path.join(dcim, d)
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        photo_stems = {os.path.splitext(n)[0] for n in names if os.path.splitext(n)[1].lower() in PHOTO_EXT}
        for n in names:
            stem, ext = os.path.splitext(n)
            ext = ext.lower()
            live = ext in VIDEO_EXT and stem in photo_stems
            if ext in VIDEO_EXT and not live:
                base = VIDEOS
            elif videos_only:
                continue
            elif ext in PHOTO_EXT or live:
                base = PHOTOS
            elif ext in RAW_EXT:
                base = RAW
            else:
                continue        # .AAE edit files and the like are only useful on Apple devices
            src = os.path.join(folder, n)
            try:
                st = os.stat(src)
            except OSError:
                continue
            year = time.localtime(st.st_mtime).tm_year
            items.append((src, os.path.join(base, str(year)), st.st_size, st.st_mtime))
    return items


def main():
    videos_only = "--videos" in sys.argv
    note = Notifier()
    host, dcim = find_dcim()
    if not dcim:
        note.show("iPhone not found",
                  "Plug it in with the cable, unlock it and tap Trust if it asks, then try again.",
                  icon="dialog-warning-symbolic")
        return 1

    speed = link_speed()
    slow = speed is not None and speed <= 480
    note.show("Reading the iPhone…", "Looking for new photos and videos")
    items = plan(dcim, videos_only)

    os.makedirs(STATE_DIR, exist_ok=True)
    state_file = os.path.join(STATE_DIR, f"{host}.json")
    try:
        done = set(json.load(open(state_file)))
    except (OSError, ValueError):
        done = set()
    key = lambda src, size: f"{os.path.relpath(src, dcim)}:{size}"  # noqa: E731
    todo = [it for it in items if key(it[0], it[2]) not in done]
    total = sum(it[2] for it in todo)

    if not todo:
        note.show("iPhone is up to date", "Everything was already copied.", icon="emblem-ok-symbolic")
        return 0
    need = total + 2 * 1024 ** 3
    if shutil.disk_usage(HOME).free < need:
        note.show("Not enough space", f"Needs {human(need)} free in your home folder.",
                  icon="dialog-warning-symbolic", urgency="critical")
        return 1

    lock = threading.Lock()
    progress = {"bytes": 0, "files": 0, "failed": 0, "current": ""}
    claimed = set()     # destination paths already given to a copy in this run
    progress_file = os.path.join(STATE_DIR, "progress.json")
    where_dir = VIDEOS if videos_only else os.path.dirname(PHOTOS)

    def write_progress(state="copying", message="", rate=0.0):
        with lock:
            data = dict(progress)
        data.update(total=total, count=len(todo), elapsed=time.monotonic() - start, rate=rate,
                    link=speed, state=state, message=message, folder=where_dir,
                    where=f"Saved in {where}")
        tmp = progress_file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, progress_file)

    where = "Videos › iPhone" if videos_only else "Videos › iPhone and Pictures › iPhone"
    viewer = os.path.join(os.path.dirname(os.path.abspath(__file__)), "iphone-import-progress.py")
    start = time.monotonic()
    write_progress()
    if os.path.exists(viewer):
        subprocess.Popen([sys.executable, viewer], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)

    def copy(item):
        src, dest_dir, size, mtime = item
        os.makedirs(dest_dir, exist_ok=True)
        name = os.path.basename(src)
        stem, ext = os.path.splitext(name)
        with lock:
            # pick the name while holding the lock: the iPhone reuses names (IMG_0001 again after
            # 9999), and two copies running at once must never write to the same file
            n = 1
            while True:
                dest = os.path.join(dest_dir, name if n == 1 else f"{stem} ({n}){ext}")
                if dest not in claimed:
                    if not os.path.exists(dest) or os.path.getsize(dest) == size:
                        break
                n += 1
            claimed.add(dest)
            if os.path.exists(dest) and os.path.getsize(dest) == size:
                progress["bytes"] += size
                progress["files"] += 1
                done.add(key(src, size))
                return
        part = dest + ".part"
        with lock:
            progress["current"] = name
        try:
            with open(src, "rb", buffering=0) as fi, open(part, "wb") as fo:
                while True:
                    buf = fi.read(CHUNK)
                    if not buf:
                        break
                    fo.write(buf)
                    with lock:
                        progress["bytes"] += len(buf)
            if os.path.getsize(part) != size:
                raise OSError("short copy")
            os.utime(part, (mtime, mtime))
            os.replace(part, dest)
            with lock:
                progress["files"] += 1
                done.add(key(src, size))
        except OSError:
            try:
                os.unlink(part)
            except OSError:
                pass
            with lock:
                progress["failed"] += 1

    def save_state():
        with lock:
            data = sorted(done)
        tmp = state_file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, state_file)

    stop = threading.Event()

    def report():
        last_save = time.monotonic()
        samples = []        # (time, bytes) of the last 10 s, for the current speed
        last_note = 0.0
        while not stop.wait(1):
            with lock:
                b, f = progress["bytes"], progress["files"]
            now = time.monotonic()
            samples.append((now, b))
            samples[:] = [x for x in samples if now - x[0] <= 10]
            elapsed = max(now - start, 0.1)
            span = samples[-1][0] - samples[0][0]
            rate = (samples[-1][1] - samples[0][1]) / span if span > 2 else b / elapsed
            write_progress(rate=rate)
            if now - last_note < 15:
                continue
            last_note = now
            left = (total - b) / rate if rate > 0 else 0
            mins = int(left // 60)
            eta = f"{mins} min left" if mins else "less than a minute left"
            body = f"{f:,} of {len(todo):,} files · {human(b)} of {human(total)}\n{human(rate)}/s · {eta}"
            if slow:
                body += "\nUSB 2 speed: a 10 Gbps USB-C cable in the Thunderbolt port is much faster"
            note.show(f"Copying from iPhone · {int(100 * b / total) if total else 100}%", body)
            if time.monotonic() - last_save > 30:
                save_state()
                last_save = time.monotonic()

    reporter = threading.Thread(target=report, daemon=True)
    reporter.start()
    # big files first so the slowest part starts early; small ones fill the gaps
    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(copy, sorted(todo, key=lambda it: -it[2])))
    stop.set()
    reporter.join()
    save_state()

    elapsed = time.monotonic() - start
    copied, failed = progress["files"], progress["failed"]
    if failed:
        write_progress("done", f"Copied {copied:,} files, {failed:,} not copied: run it again")
    else:
        write_progress("done", f"Copied {copied:,} files from iPhone ✓", rate=total / max(elapsed, 0.1))
    if failed:
        note.show(f"Copied {copied:,} files, {failed:,} not copied",
                  f"Keep the iPhone unlocked and run it again to copy the rest. Saved in {where}.",
                  icon="dialog-warning-symbolic")
    else:
        note.show(f"Copied {copied:,} files from iPhone",
                  f"{human(total)} in {int(elapsed // 60)} min {int(elapsed % 60)} s "
                  f"({human(total / max(elapsed, 0.1))}/s). Saved in {where}.",
                  icon="emblem-ok-symbolic")
    return 0 if not failed else 2


if __name__ == "__main__":
    sys.exit(main())
