"""Photo library: finds pictures and videos on this computer, reads their details
(date taken, camera, location) and keeps them in a small SQLite database.

Nothing here changes or moves your files. "Recently Deleted" only hides an item
inside the app; after 30 days it is moved to the system Trash (still recoverable).
"""
import collections
import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib  # noqa: E402

try:
    gi.require_version("GExiv2", "0.10")
    from gi.repository import GExiv2  # noqa: E402
    GExiv2.log_set_level(GExiv2.LogLevel.MUTE)
except (ValueError, ImportError):
    GExiv2 = None

try:
    from PIL import Image as PILImage
except ImportError:
    PILImage = None

DATA = os.path.join(GLib.get_user_data_dir(), "macos-photos")
CACHE = os.path.join(GLib.get_user_cache_dir(), "macos-photos", "thumbs-v2")
OLD_CACHE = os.path.join(GLib.get_user_cache_dir(), "macos-photos", "thumbs")
CACHE_LIMIT = 800 * 1024 * 1024
CONFIG = os.path.join(GLib.get_user_config_dir(), "macos-photos", "config.json")
DB_PATH = os.path.join(DATA, "library.db")

PHOTO_EXT = {"jpg", "jpeg", "png", "heic", "heif", "webp", "gif", "avif", "tif", "tiff", "bmp", "jxl",
             "dng", "cr2", "cr3", "nef", "arw", "raf", "orf", "rw2"}
RAW_EXT = {"dng", "cr2", "cr3", "nef", "arw", "raf", "orf", "rw2"}
VIDEO_EXT = {"mov", "mp4", "m4v", "mkv", "webm", "avi", "3gp", "mts", "m2ts"}

# Folders never worth scanning (system folders on Windows drives, code, app data)
SKIP_DIRS = {"$recycle.bin", "system volume information", "windows", "program files", "program files (x86)",
             "programdata", "appdata", "node_modules", "__pycache__", "site-packages", "venv", ".venv",
             "$windows.~bt", "$windows.~ws", "recovery", "msocache", "perflogs", "steamapps", "trash",
             "games", "steam", "steamlibrary", "epic games", "savedata", "cache", "caches", "davincicache",
             "proxy", "proxies", "thumbnails", ".thumbnails", "temp", "tmp", "logs", "camscanner", "msi",
             "assets", "emulator", "memu", "sdk", "adobe"}
# On plugged-in drives only folders that hold camera pictures and videos are read
# (not game files, program data or work projects). Any folder name containing one
# of these words counts, for example DCIM, 01_Media, iPhone Photos, WhatsApp Images.
MEDIA_WORDS = ("dcim", "camera", "photo", "picture", "image", "video", "movie", "media", "screenshot",
               "whatsapp", "telegram", "snapchat", "instagram", "iphone", "\u0635\u0648\u0631", "\u0641\u064a\u062f\u064a\u0648")
# metadata is read again once a better reader (GExiv2) becomes available
META_LEVEL = 2 if GExiv2 is not None else 1
MIN_SIZE = 8 * 1024          # skip icons and tiny web images
THUMB = 360
THUMB_FILE = 480             # longest side of a thumbnail file
TRASH_DAYS = 30

FFMPEG = GLib.find_program_in_path("ffmpeg")

# glycin (the image loader behind GdkPixbuf and GTK) deadlocks when two threads of one
# process decode at the same time. So background threads never decode pictures
# themselves: they run GNOME's glycin-thumbnailer as a separate process (or Pillow,
# or the preview inside RAW files), and only the window's main thread loads images.
GLYCIN_THUMBNAILER = GLib.find_program_in_path("glycin-thumbnailer")
HEIF_THUMBNAILER = GLib.find_program_in_path("heif-thumbnailer")   # libheif's own tool: 8x faster than glycin
HEIF_EXT = {"heic", "heif", "avif"}
PIL_EXT = {"jpg", "jpeg", "png", "webp", "bmp", "gif", "tif", "tiff"}
VIEW_CACHE = os.path.join(GLib.get_user_cache_dir(), "macos-photos", "view")
VIEW_SIZE = 2560
FFPROBE = GLib.find_program_in_path("ffprobe")


# ------------------------------------------------------------------ settings
def default_config():
    dirs = [GLib.UserDirectory.DIRECTORY_PICTURES, GLib.UserDirectory.DIRECTORY_VIDEOS,
            GLib.UserDirectory.DIRECTORY_DESKTOP, GLib.UserDirectory.DIRECTORY_DOWNLOAD]
    folders = [d for d in (GLib.get_user_special_dir(x) for x in dirs) if d and d != GLib.get_home_dir()]
    return {"folders": folders, "external_drives": True,
            "excluded": [os.path.join(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or "", "Wallpapers")]}


def load_config():
    cfg = default_config()
    try:
        with open(CONFIG) as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


def scan_roots(cfg):
    roots = [p for p in cfg["folders"] if os.path.isdir(p)]
    if cfg.get("external_drives"):
        media = os.path.join("/run/media", GLib.get_user_name())
        if os.path.isdir(media):
            roots += [os.path.join(media, d) for d in sorted(os.listdir(media))]
    return roots


# ------------------------------------------------------------------ database
SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, kind TEXT NOT NULL, ext TEXT,
  size INTEGER, mtime REAL, added REAL, taken REAL, width INTEGER, height INTEGER, duration REAL,
  camera TEXT, lens TEXT, iso INTEGER, fnumber REAL, exposure TEXT, focal REAL,
  lat REAL, lon REAL, front INTEGER DEFAULT 0, screenshot INTEGER DEFAULT 0,
  live_video TEXT, live_part INTEGER DEFAULT 0,
  favorite INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0, deleted_at REAL, caption TEXT,
  seen INTEGER DEFAULT 1, meta_done INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS items_taken ON items(taken);
CREATE TABLE IF NOT EXISTS albums (id INTEGER PRIMARY KEY, name TEXT NOT NULL, created REAL);
CREATE TABLE IF NOT EXISTS album_items (album_id INTEGER, item_id INTEGER, added REAL,
  PRIMARY KEY (album_id, item_id));
"""


def connect():
    os.makedirs(DATA, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


# ------------------------------------------------------------------ metadata
def _local_ts(text):
    """'2024:05:01 18:22:10' (EXIF, local time) -> epoch seconds."""
    m = re.match(r"(\d{4})[:\-](\d\d)[:\-](\d\d)[ T](\d\d):(\d\d):(\d\d)", text or "")
    if not m or m.group(1) == "0000":
        return None
    try:
        return time.mktime(datetime(*map(int, m.groups())).timetuple())
    except ValueError:
        return None


def _iso_ts(text):
    """ISO 8601 with or without zone (videos) -> epoch seconds."""
    if not text:
        return None
    try:
        d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return _local_ts(text)
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def _sane(ts):
    """Dates before 1990 or in the future are broken metadata."""
    return ts if ts and 631152000 <= ts <= time.time() + 86400 else None


ARABIC_DIGITS = str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9", "01234567890123456789")


def _name_ts(name):
    name = name.translate(ARABIC_DIGITS)
    # IMG_20240523_150050, Screenshot 2026-12-08 00-12-01, 2024-05-23 ... (not long ID numbers)
    m = re.search(r"(?<!\d)(19[9]\d|20[0-4]\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])"
                  r"(?:[-_ T]?([01]\d|2[0-3])[-_.:]?([0-5]\d)[-_.:]?([0-5]\d))?(?!\d)", name)
    if not m:
        return None
    parts = [int(x) if x else 0 for x in m.groups()]
    try:
        return _sane(time.mktime(datetime(*parts).timetuple()))
    except ValueError:
        return None


def _photo_meta(path, ext):
    info = {}
    if GExiv2 is not None:
        try:
            md = GExiv2.Metadata()
            md.open_path(path)

            def tag(name):
                try:
                    return md.try_get_tag_string(name) if md.try_has_tag(name) else None
                except Exception:
                    return None
            info["taken"] = _local_ts(tag("Exif.Photo.DateTimeOriginal") or tag("Exif.Image.DateTime")
                                      or tag("Xmp.photoshop.DateCreated"))
            make, model = tag("Exif.Image.Make") or "", tag("Exif.Image.Model") or ""
            info["camera"] = (model if model.startswith(make) else f"{make} {model}").strip() or None
            info["lens"] = tag("Exif.Photo.LensModel")
            for key, fn in (("iso", "try_get_iso_speed"), ("fnumber", "try_get_fnumber"),
                            ("focal", "try_get_focal_length")):
                try:
                    v = getattr(md, fn)()
                    info[key] = v if v else None
                except Exception:
                    pass
            try:
                num, den = md.try_get_exposure_time()
                if num and den:
                    info["exposure"] = f"1/{round(den / num)} s" if num < den else f"{num / den:g} s"
            except Exception:
                pass
            try:
                gps = md.try_get_gps_info()
                lon, lat = (gps[1], gps[2]) if len(gps) == 4 else (gps[0], gps[1])
                if (len(gps) == 3 or gps[0]) and (lat or lon):
                    info["lat"], info["lon"] = lat, lon
            except Exception:
                pass
            w, h = md.get_pixel_width(), md.get_pixel_height()
            try:
                if int(md.try_get_orientation()) >= 5:
                    w, h = h, w
            except Exception:
                pass
            if w and h:
                info["width"], info["height"] = w, h
            info["front"] = int("front" in (info.get("lens") or "").lower())
            soft = tag("Exif.Photo.UserComment") or ""
            info["screenshot"] = int(soft.strip().lower() == "screenshot")
        except Exception:
            pass
    if PILImage is not None and ext in ("jpg", "jpeg", "png", "webp", "gif", "tif", "tiff", "bmp") \
            and not info.get("width"):
        try:
            with PILImage.open(path) as im:
                info["width"], info["height"] = im.size
                ex = im.getexif()
                sub = ex.get_ifd(0x8769)
                info.setdefault("taken", _local_ts(sub.get(36867) or ex.get(306)))
                if ex.get(272):
                    info.setdefault("camera", str(ex.get(272)).strip("\x00 "))
                if ex.get(274) in (5, 6, 7, 8):
                    info["width"], info["height"] = info["height"], info["width"]
        except Exception:
            pass
    name = os.path.basename(path).lower()
    if any(s in name for s in ("screenshot", "screen shot", "screen_shot", "\u0644\u0642\u0637\u0629")) or \
            (ext == "png" and not info.get("camera") and name.startswith("img_")):
        info["screenshot"] = 1
    return info


def _video_meta(path):
    info = {}
    if not FFPROBE:
        return info
    try:
        out = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                             capture_output=True, timeout=30, check=False).stdout
        data = json.loads(out or b"{}")
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return info
    tags = {k.lower(): v for k, v in data.get("format", {}).get("tags", {}).items()}
    info["taken"] = _iso_ts(tags.get("com.apple.quicktime.creationdate")) or _iso_ts(tags.get("creation_time"))
    info["camera"] = tags.get("com.apple.quicktime.model")
    loc = tags.get("com.apple.quicktime.location.iso6709") or tags.get("location")
    m = re.match(r"([+-]\d+\.?\d*)([+-]\d+\.?\d*)", loc or "")
    if m:
        info["lat"], info["lon"] = float(m.group(1)), float(m.group(2))
    try:
        info["duration"] = float(data.get("format", {}).get("duration") or 0)
    except ValueError:
        pass
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and s.get("disposition", {}).get("attached_pic") != 1:
            w, h = s.get("width"), s.get("height")
            rot = 0
            for sd in s.get("side_data_list", []):
                rot = int(sd.get("rotation", rot) or 0)
            rot = rot or int(s.get("tags", {}).get("rotate", 0) or 0)
            if abs(rot) in (90, 270):
                w, h = h, w
            info["width"], info["height"] = w, h
            break
    return info


def read_meta(path, kind, ext, mtime):
    info = _photo_meta(path, ext) if kind == "photo" else _video_meta(path)
    info["taken"] = _sane(info.get("taken")) or _name_ts(os.path.basename(path)) or mtime
    return info


# ------------------------------------------------------------------ thumbnails
def thumb_path(path, mtime):
    key = hashlib.sha1(f"{path}\0{mtime}".encode()).hexdigest()
    return os.path.join(CACHE, key[:2], key + ".thumb")   # PNG or JPEG inside; GTK reads either


def _glycin_thumb(path, out, size):
    """GNOME's own thumbnailer, in its own process (so many can run at once)."""
    if not GLYCIN_THUMBNAILER:
        return False
    try:
        subprocess.run([GLYCIN_THUMBNAILER, "--input", GLib.filename_to_uri(path), "--output", out,
                        "--size", str(size)], capture_output=True, timeout=60, check=False)
    except (subprocess.TimeoutExpired, OSError, GLib.Error):
        return False
    return os.path.exists(out) and os.path.getsize(out) > 0


def _raw_preview(path, out, size):
    """RAW files (DNG, CR2, NEF...) carry a JPEG preview made by the camera."""
    if GExiv2 is None:
        return False
    try:
        md = GExiv2.Metadata()
        md.open_path(path)
        props = sorted(md.get_preview_properties(), key=lambda p: p.get_width() * p.get_height())
        if not props:
            return False
        data = md.try_get_preview_image(props[-1]).get_data() if hasattr(md, "try_get_preview_image") \
            else md.get_preview_image(props[-1]).get_data()
        orient = 1
        try:
            orient = int(md.try_get_orientation())
        except Exception:
            pass
    except Exception:
        return False
    return _pil_resize(io.BytesIO(bytes(data)), out, size, orient)


def _pil_resize(src, out, size, orient=None):
    if PILImage is None:
        return False
    try:
        from PIL import ImageOps
        with PILImage.open(src) as im:
            if im.format == "JPEG":
                im.draft("RGB", (size, size))
            im = ImageOps.exif_transpose(im) if orient is None else im
            if orient in (3, 6, 8):
                im = im.transpose({3: PILImage.Transpose.ROTATE_180, 6: PILImage.Transpose.ROTATE_270,
                                   8: PILImage.Transpose.ROTATE_90}[orient])
            im.thumbnail((size, size))
            if im.mode not in ("RGB", "L"):
                bg = PILImage.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.convert("RGBA").split()[-1])
                im = bg
            im.save(out, "JPEG", quality=88)
        return True
    except Exception:
        return False


def _glycin_jpeg(path, out, size):
    """glycin writes PNG (big); turn it into a small JPEG."""
    png = out + ".png"
    try:
        return _glycin_thumb(path, png, size) and _pil_resize(png, out, size)
    finally:
        try:
            os.remove(png)
        except OSError:
            pass


def _heif_thumb(path, out, size):
    """HEIC/HEIF/AVIF with libheif. iPhone photos carry a small preview (about 320 px) that
    is used when it is big enough for a grid cell; otherwise the full image is rendered."""
    if not HEIF_THUMBNAILER:
        return False
    png = out + ".png"
    try:
        for args in ([], ["-p"]):
            try:
                subprocess.run([HEIF_THUMBNAILER, *args, "-s", str(size), path, png],
                               capture_output=True, timeout=60, check=False)
            except (subprocess.TimeoutExpired, OSError):
                return False
            if os.path.exists(png) and os.path.getsize(png) > 0:
                if args or size > THUMB_FILE:
                    return _pil_resize(png, out, size)
                with PILImage.open(png) as im:
                    big_enough = max(im.size) >= 300
                if big_enough:
                    return _pil_resize(png, out, size)
        return False
    finally:
        try:
            os.remove(png)
        except OSError:
            pass


def _photo_image(path, ext, out, size, thumb=False):
    if ext in RAW_EXT:
        return _raw_preview(path, out, size) or _glycin_jpeg(path, out, size)
    if ext in HEIF_EXT:
        return (thumb and _heif_thumb(path, out, size)) or _glycin_jpeg(path, out, size)
    if ext in PIL_EXT:
        # Pillow decodes JPEG at 1/2..1/8 size directly (about 10 ms a photo)
        return _pil_resize(path, out, size) or _glycin_jpeg(path, out, size)
    return _glycin_jpeg(path, out, size) or _pil_resize(path, out, size)


def tidy_cache():
    """Remove the old thumbnail folder and keep the new one under CACHE_LIMIT."""
    import shutil
    shutil.rmtree(OLD_CACHE, ignore_errors=True)
    files = []
    for d, _dirs, names in os.walk(CACHE):
        for n in names:
            f = os.path.join(d, n)
            try:
                st = os.stat(f)
            except OSError:
                continue
            files.append((max(st.st_atime, st.st_mtime), st.st_size, f))
    total = sum(f[1] for f in files)
    if total <= CACHE_LIMIT:
        return
    for _t, size, f in sorted(files):          # least recently used first
        if total <= CACHE_LIMIT * 0.8:
            break
        try:
            os.remove(f)
            total -= size
        except OSError:
            pass


def view_image(path, ext, mtime):
    """A screen-sized copy of a photo for the viewer (made in another process)."""
    key = hashlib.sha1(f"{path}\0{mtime}".encode()).hexdigest()
    out = os.path.join(VIEW_CACHE, key + ".img")
    if os.path.exists(out):
        return out
    os.makedirs(VIEW_CACHE, exist_ok=True)
    tmp = out + ".tmp"
    if _photo_image(path, ext, tmp, VIEW_SIZE):
        os.replace(tmp, out)
        # keep the cache small: newest 300 pictures
        files = sorted((os.path.join(VIEW_CACHE, f) for f in os.listdir(VIEW_CACHE)), key=os.path.getmtime)
        for f in files[:-300]:
            try:
                os.remove(f)
            except OSError:
                pass
        return out
    return None


def make_thumb(path, kind, mtime):
    """Create the thumbnail if missing. Returns its path or None."""
    out = thumb_path(path, mtime)
    if os.path.exists(out):
        return out
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = f"{out}.{threading.get_native_id()}.tmp"     # a background thread may make the same one
    ext = path.rsplit(".", 1)[-1].lower()
    try:
        if kind == "video":
            if not FFMPEG:
                return None
            for seek in ("1", "0"):
                subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", seek, "-i", path, "-frames:v", "1",
                                "-vf", f"scale={THUMB}:{THUMB}:force_original_aspect_ratio=increase", "-q:v", "4",
                                "-f", "image2", "-c:v", "mjpeg", tmp],
                               capture_output=True, timeout=60, check=False)
                if os.path.exists(tmp) and os.path.getsize(tmp) > 0:
                    break
        else:
            _photo_image(path, ext, tmp, THUMB_FILE, thumb=True)
        if os.path.exists(tmp) and os.path.getsize(tmp) > 0:
            os.replace(tmp, out)
            return out
    except Exception:
        pass
    try:
        os.remove(tmp)
    except OSError:
        pass
    return None


def decode(path, max_size=None):
    """Decode an image file to raw pixels with Pillow (never glycin: see above).
    Returns (width, height, stride, bytes, has_alpha) or None."""
    if PILImage is None or not path:
        return None
    try:
        with PILImage.open(path) as im:
            if max_size:
                im.draft("RGB", (max_size, max_size))   # fast JPEG downscale while decoding
                im.thumbnail((max_size, max_size))
            im.load()
            alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
            im = im.convert("RGBA" if alpha else "RGB")
            data = im.tobytes()
            return im.width, im.height, im.width * (4 if alpha else 3), data, alpha
    except Exception:
        return None


class Thumbnailer:
    """Makes thumbnails on worker threads and calls back on the main thread.

    Cells on screen come first, newest request first (what scrolled away can be skipped
    through wanted()). When nothing is on screen to do, low-priority background threads
    make the rest of the library's thumbnails, newest photos first, so scrolling later
    finds them ready."""

    def __init__(self, workers=None, background=3):
        cores = os.cpu_count() or 4
        workers = workers or max(2, min(8, cores // 3))
        self.queue = collections.deque()        # (item_id, path, kind, mtime, callback, wanted)
        self.pending = set()
        self.later = collections.deque()        # background: (item_id, path, kind, mtime)
        self.later_ids = set()
        self.quiet_until = 0.0
        self.cond = threading.Condition()
        for _ in range(workers):
            threading.Thread(target=self._worker, daemon=True).start()
        for _ in range(background):
            threading.Thread(target=self._background, daemon=True).start()

    def request(self, item_id, path, kind, mtime, callback, wanted=None):
        """wanted(item_id) is asked again when the job starts: cells scrolled away are skipped."""
        with self.cond:
            if item_id in self.pending:
                # already queued: move it to the front
                for job in self.queue:
                    if job[0] == item_id:
                        self.queue.remove(job)
                        self.queue.append(job)
                        break
                return
            self.pending.add(item_id)
            self.queue.append((item_id, path, kind, mtime, callback, wanted))
            self.cond.notify_all()

    def hold_background(self, seconds=0.6):
        """The user is scrolling: background thumbnails wait a moment."""
        self.quiet_until = time.monotonic() + seconds

    def prefill(self, jobs):
        """jobs: (item_id, path, kind, mtime), most wanted first. Thumbnails already made are skipped."""
        with self.cond:
            self.later.clear()
            self.later_ids.clear()
            for job in jobs:
                if not os.path.exists(thumb_path(job[1], job[3])):
                    self.later.append(job)
                    self.later_ids.add(job[0])
            self.cond.notify_all()
        return len(self.later)

    def _worker(self):
        while True:
            with self.cond:
                while not self.queue:
                    self.cond.wait()
                item_id, path, kind, mtime, callback, wanted = self.queue.pop()
            try:
                skip = wanted is not None and not wanted(item_id)
                result = None if skip else decode(make_thumb(path, kind, mtime), THUMB_FILE)
            except Exception:
                result = None
                skip = False
            finally:
                with self.cond:
                    self.pending.discard(item_id)
            if not skip:
                GLib.idle_add(callback, item_id, result)

    def _background(self):
        try:     # this thread (and the decoders it starts) yields the CPU to everything else
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)
        except (OSError, AttributeError):
            pass
        while True:
            with self.cond:
                # wait while cells on screen need thumbnails or the user is scrolling: Python
                # threads share one lock, so background work would make scrolling stutter
                while not self.later or self.queue or time.monotonic() < self.quiet_until:
                    self.cond.wait(timeout=0.3)
                item_id, path, kind, mtime = self.later.popleft()
                self.later_ids.discard(item_id)
                if item_id in self.pending:
                    continue
            try:
                make_thumb(path, kind, mtime)
            except Exception:
                pass


# ------------------------------------------------------------------ scanning
class Scanner:
    """Walks the library folders on a background thread and keeps the database current."""

    def __init__(self, on_progress, on_done):
        self.on_progress, self.on_done = on_progress, on_done
        self.running = False

    def start(self):
        if self.running:
            return
        self.running = True
        threading.Thread(target=self._run, daemon=True).start()

    def _walk(self, root, excluded, media_only=False, failed=None):
        stack = [(root, not media_only)]
        while stack:
            d, ok = stack.pop()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        name = e.name
                        if name.startswith("."):
                            continue
                        try:
                            if e.is_dir(follow_symlinks=False):
                                full = e.path
                                if name.lower() in SKIP_DIRS or full in excluded or name.endswith(".app"):
                                    continue
                                low = name.lower()
                                stack.append((full, ok or any(w in low for w in MEDIA_WORDS)))
                            elif ok and e.is_file(follow_symlinks=False):
                                ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
                                kind = "photo" if ext in PHOTO_EXT else "video" if ext in VIDEO_EXT else None
                                if kind:
                                    st = e.stat()
                                    if st.st_size >= MIN_SIZE:
                                        yield e.path, kind, ext, st.st_size, st.st_mtime
                        except OSError:
                            continue
            except OSError:
                if failed is not None:
                    failed.append(d.rstrip("/") + "/")
                continue

    def _run(self):
        try:
            self._scan()
        finally:
            self.running = False
            GLib.idle_add(self.on_done)

    def _scan(self):
        db = connect()
        cfg = load_config()
        excluded = {p.rstrip("/") for p in cfg.get("excluded", []) if p}
        roots = scan_roots(cfg)
        drives = set(roots) - set(cfg["folders"])
        known = {r["path"]: (r["size"], r["mtime"]) for r in db.execute("SELECT path, size, mtime FROM items")}
        seen, new, failed = set(), [], []
        now = time.time()
        for root in roots:
            for path, kind, ext, size, mtime in self._walk(root, excluded, root in drives, failed):
                seen.add(path)
                old = known.get(path)
                if old is None:
                    new.append((path, kind, ext, size, mtime, now))
                elif old != (size, mtime):
                    db.execute("UPDATE items SET size=?, mtime=?, meta_done=0 WHERE path=?", (size, mtime, path))
                if len(new) >= 500:
                    self._insert(db, new)
                    new = []
                    GLib.idle_add(self.on_progress, len(seen), False)
        self._insert(db, new)
        GLib.idle_add(self.on_progress, len(seen), False)

        # Files that disappeared: forget them, but only under roots that are still there
        # (an unplugged drive should not wipe its favorites and albums).
        live_roots = tuple(r.rstrip("/") + "/" for r in roots)
        # Folders that could not be read (no permission, drive being unplugged...) keep their items.
        blocked = tuple(failed)
        gone = [p for p in known if p not in seen and p.startswith(live_roots)
                and not (blocked and p.startswith(blocked))]
        for i in range(0, len(gone), 500):
            chunk = gone[i:i + 500]
            q = ",".join("?" * len(chunk))
            db.execute(f"DELETE FROM album_items WHERE item_id IN (SELECT id FROM items WHERE path IN ({q}))", chunk)
            db.execute(f"DELETE FROM items WHERE path IN ({q})", chunk)
        db.commit()

        todo = db.execute("SELECT id, path, kind, ext, mtime FROM items WHERE meta_done < ?", (META_LEVEL,)).fetchall()
        if todo:
            done = 0
            with ThreadPoolExecutor(max_workers=8) as pool:
                for row, info in zip(todo, pool.map(lambda r: read_meta(r["path"], r["kind"], r["ext"], r["mtime"]), todo)):
                    cols = ["taken", "width", "height", "duration", "camera", "lens", "iso", "fnumber", "exposure",
                            "focal", "lat", "lon", "front", "screenshot"]
                    db.execute(f"UPDATE items SET {', '.join(c + '=?' for c in cols)}, meta_done=? WHERE id=?",
                               [info.get(c, 0 if c in ("front", "screenshot") else None) for c in cols]
                               + [META_LEVEL, row["id"]])
                    done += 1
                    if done % 200 == 0:
                        db.commit()
                        GLib.idle_add(self.on_progress, done, True)
            db.commit()
        self._pair_live_photos(db)
        self._empty_old_trash(db)
        tidy_cache()
        db.commit()
        db.close()

    @staticmethod
    def _insert(db, rows):
        db.executemany("INSERT OR IGNORE INTO items (path, kind, ext, size, mtime, added) VALUES (?,?,?,?,?,?)", rows)
        db.commit()

    @staticmethod
    def _pair_live_photos(db):
        """iPhone Live Photos: IMG_1234.HEIC + a short IMG_1234.MOV taken at the same moment
        (exports often put them in different folders)."""
        photos = {}
        for r in db.execute("SELECT id, path, taken FROM items WHERE kind='photo'"):
            stem = os.path.splitext(os.path.basename(r["path"]))[0].lower()
            photos.setdefault(stem, []).append((r["id"], r["taken"] or 0))
        db.execute("UPDATE items SET live_part=0")
        db.execute("UPDATE items SET live_video=NULL WHERE kind='photo'")
        for r in db.execute("SELECT id, path, duration, taken FROM items WHERE kind='video' AND duration <= 4.5").fetchall():
            stem = os.path.splitext(os.path.basename(r["path"]))[0].lower()
            near = [pid for pid, t in photos.get(stem, []) if abs(t - (r["taken"] or 0)) <= 5]
            pid = near[0] if near else None
            if pid:
                db.execute("UPDATE items SET live_part=1 WHERE id=?", (r["id"],))
                db.execute("UPDATE items SET live_video=? WHERE id=?", (r["path"], pid))

    @staticmethod
    def _empty_old_trash(db):
        limit = time.time() - TRASH_DAYS * 86400
        from gi.repository import Gio
        for r in db.execute("SELECT id, path FROM items WHERE deleted_at IS NOT NULL AND deleted_at < ?", (limit,)).fetchall():
            try:
                Gio.File.new_for_path(r["path"]).trash(None)
            except GLib.Error:
                continue
            db.execute("DELETE FROM album_items WHERE item_id=?", (r["id"],))
            db.execute("DELETE FROM items WHERE id=?", (r["id"],))


# ------------------------------------------------------------------ copies and clips
# These only ever write new files; the originals are read, never changed or moved.
STRIP_CACHE = os.path.join(GLib.get_user_cache_dir(), "macos-photos", "strip")


def unique_path(folder, name):
    """A free file name in folder, the macOS way: "IMG_1.JPG", "IMG_1 2.JPG", "IMG_1 3.JPG"…"""
    stem, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 2
    while os.path.lexists(path):
        path = os.path.join(folder, f"{stem} {n}{ext}")
        n += 1
    return path


def copy_files(paths, folder, progress=None):
    """Copy files into folder under free names, keeping their dates. Returns (copied, failed)."""
    from gi.repository import Gio
    copied, failed = [], []
    for i, src in enumerate(paths):
        if progress:
            progress(i, len(paths))
        try:
            dst = unique_path(folder, os.path.basename(src))
            Gio.File.new_for_path(src).copy(Gio.File.new_for_path(dst),
                                            Gio.FileCopyFlags.ALL_METADATA | Gio.FileCopyFlags.NOFOLLOW_SYMLINKS,
                                            None, None, None)
            copied.append(dst)
        except GLib.Error:
            failed.append(src)
    return copied, failed


def video_frame(path, mtime, t, height=112):
    """One small JPEG frame of a video at t seconds (for the trim filmstrip), cached on disk."""
    if not FFMPEG:
        return None
    key = hashlib.sha1(f"{path}\0{mtime}\0{t:.2f}\0{height}".encode()).hexdigest()
    out = os.path.join(STRIP_CACHE, key + ".jpg")
    if os.path.exists(out):
        return out
    os.makedirs(STRIP_CACHE, exist_ok=True)
    tmp = out + ".part"
    try:
        subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{max(0, t):.3f}", "-i", path, "-frames:v", "1",
                        "-vf", f"scale=-2:{height}", "-q:v", "5", "-f", "image2", tmp],
                       capture_output=True, timeout=30, check=False)
        if os.path.getsize(tmp) > 0:
            os.replace(tmp, out)
            return out
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        os.unlink(tmp)
    except OSError:
        pass
    return None


def _duration(path):
    try:
        out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=60, check=False).stdout
        return float(out.strip() or 0)
    except (OSError, ValueError, subprocess.TimeoutExpired, TypeError):
        return 0.0


MUXERS = {"mp4": "mp4", "m4v": "mp4", "mov": "mov", "3gp": "3gp", "mkv": "matroska", "webm": "webm",
          "avi": "avi", "mts": "mpegts", "m2ts": "mpegts"}


def trim_video(src, start, end, folder=None):
    """Save the part start..end (seconds) of a video as a new file next to it (or in folder).

    MP4/MOV clips are a stream copy (fast, no quality loss): an edit list hides the frames
    before the cut, so the clip still starts exactly there. Other formats, or a copy that
    fails, are encoded again as H.264 MP4. The original file is never touched.
    Returns the new file's path, or raises RuntimeError."""
    if not FFMPEG:
        raise RuntimeError("ffmpeg is not installed")
    folder = folder or os.path.dirname(src)
    stem, ext = os.path.splitext(os.path.basename(src))
    kind = ext.lower().lstrip(".")
    length = max(0.1, end - start)
    # MKV/WebM stream copies do not always start where asked, so those are encoded again
    copy = kind in ("mp4", "m4v", "mov", "3gp")
    if not copy:
        ext, kind = ".mp4", "mp4"
    dst = unique_path(folder, f"{stem} (Trimmed){ext}")
    tmp = os.path.join(folder, f".{os.path.basename(dst)}.part")     # hidden from the scanner until done
    head = [FFMPEG, "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", src, "-t", f"{length:.3f}",
            "-map_metadata", "0"]
    tail = ["-f", MUXERS[kind], tmp]
    attempts = []
    if copy:
        # main picture and sound only: iPhone spatial-audio and metadata tracks make files
        # that GStreamer players refuse (HDR and rotation live in the video track and are kept)
        attempts.append(["-map", "0:v:0", "-map", "0:a:0?", "-c", "copy"])
    # encoding again: NVIDIA GPU first (h264_nvenc), the CPU (libx264) if there is none
    enc_tail = ["-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    attempts.append(["-map", "0:v:0", "-map", "0:a:0?", "-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19"]
                    + enc_tail)
    attempts.append(["-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "fast", "-crf", "18"]
                    + enc_tail)
    if not copy:
        tail = ["-f", "mp4", tmp]
    err = ""
    try:
        for extra in attempts:
            if extra[-1] == "+faststart" and copy and not tail[-1].endswith(".mp4.part"):   # copy failed: MP4 instead
                dst = unique_path(folder, f"{stem} (Trimmed).mp4")
                tmp = os.path.join(folder, f".{os.path.basename(dst)}.part")
                tail = ["-f", "mp4", tmp]
            r = subprocess.run(head + extra + tail, capture_output=True, text=True, timeout=3600, check=False)
            if r.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 0 \
                    and abs(_duration(tmp) - length) < 1.0:
                st = os.stat(src)
                os.utime(tmp, (st.st_atime, st.st_mtime))    # sorts next to the original
                os.replace(tmp, dst)
                return dst
            err = (r.stderr or "").strip().splitlines()[-1:] or ["ffmpeg failed"]
            err = err[0]
    except (OSError, subprocess.TimeoutExpired) as e:
        err = str(e)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
    raise RuntimeError(err)
