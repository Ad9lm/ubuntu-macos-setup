#!/usr/bin/env python3
"""Draws the macOS-style boot picker theme for GRUB: background, disk icons, selection glow.

Original drawings made with Pillow, no downloaded artwork.
Usage: make-theme.py OUTDIR [WIDTH HEIGHT [PERSONAL.json]]   (default 2560 x 1600)

PERSONAL.json (optional, kept on your own computer, never in the repo) turns it into a
personal welcome screen: {"greeting": "hello", "name": "...", "subtitle": "...",
"device": "...", "photo": "/path/to/photo.png"}. The text is drawn into the background,
the photo becomes one round avatar at the top, the rows show Tux and the Windows panes, in a dark grid style with cyan and
violet light and a Liquid Glass panel.
"""
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFilter

OUT = sys.argv[1] if len(sys.argv) > 1 else "theme"
W = int(sys.argv[2]) if len(sys.argv) > 2 else 2560
H = int(sys.argv[3]) if len(sys.argv) > 3 else 1600
S = H / 1600  # scale everything to the screen height
os.makedirs(os.path.join(OUT, "icons"), exist_ok=True)


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(len(a)))


# ---- background: deep Tahoe-like blue/violet gradient with soft light blobs, then blurred ----
bg = Image.new("RGB", (W, H))
top, bottom = (14, 20, 48), (6, 8, 18)
d = ImageDraw.Draw(bg)
for y in range(H):
    d.line([(0, y), (W, y)], fill=lerp(top, bottom, y / H))
glow = Image.new("RGB", (W, H), (0, 0, 0))
g = ImageDraw.Draw(glow)
for cx, cy, r, col in [
    (0.18, 0.25, 0.45, (70, 60, 170)),
    (0.82, 0.30, 0.40, (30, 90, 190)),
    (0.55, 0.95, 0.55, (120, 50, 140)),
]:
    g.ellipse([(cx - r) * W, cy * H - r * W, (cx + r) * W, cy * H + r * W], fill=col)
glow = glow.filter(ImageFilter.GaussianBlur(int(260 * S)))
bg = Image.blend(bg, glow, 0.55)
# a faint dark band behind the picker keeps the text readable
shade = Image.new("L", (W, H), 0)
ImageDraw.Draw(shade).rounded_rectangle(
    [W / 2 - 560 * S, H / 2 - 300 * S, W / 2 + 560 * S, H / 2 + 300 * S], radius=int(80 * S), fill=90)
shade = shade.filter(ImageFilter.GaussianBlur(int(90 * S)))
bg = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), bg, shade)
bg.save(os.path.join(OUT, "background.png"), optimize=True)


# ---- disk icons (like the Mac startup disk picker), with a small badge per system ----
def disk_icon(path, accent, badge):
    n = int(160 * S)
    big = n * 4  # draw large, then shrink for smooth edges
    im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    u = big / 160
    # soft shadow
    sh = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([18 * u, 52 * u, 142 * u, 136 * u], radius=18 * u, fill=(0, 0, 0, 150))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8 * u)))
    # body: brushed silver box
    body = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    bd = ImageDraw.Draw(body)
    for i in range(int(40 * u), int(128 * u)):
        t = (i - 40 * u) / (88 * u)
        bd.line([(14 * u, i), (146 * u, i)], fill=lerp((236, 238, 244), (168, 172, 184), t) + (255,))
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle([14 * u, 40 * u, 146 * u, 128 * u], radius=16 * u, fill=255)
    im.paste(body, (0, 0), mask)
    dr.rounded_rectangle([14 * u, 40 * u, 146 * u, 128 * u], radius=16 * u, outline=(255, 255, 255, 170), width=int(2 * u))
    # front strip with a status light in the system colour
    dr.rounded_rectangle([26 * u, 104 * u, 134 * u, 116 * u], radius=6 * u, fill=(120, 124, 136, 255))
    dr.ellipse([116 * u, 106 * u, 124 * u, 114 * u], fill=accent + (255,))
    # badge
    cx, cy, r = 80 * u, 72 * u, 22 * u
    dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=accent + (255,))
    if badge == "windows":  # four panes
        q, gap = 8 * u, 2 * u
        for dx in (-1, 1):
            for dy in (-1, 1):
                x0 = cx + (gap if dx > 0 else -gap - q)
                y0 = cy + (gap if dy > 0 else -gap - q)
                dr.rounded_rectangle([x0, y0, x0 + q, y0 + q], radius=1.5 * u, fill=(255, 255, 255, 255))
    else:  # a terminal prompt ">_"
        w = int(3.2 * u)
        dr.line([(cx - 11 * u, cy - 8 * u), (cx - 3 * u, cy), (cx - 11 * u, cy + 8 * u)], fill=(255, 255, 255, 255), width=w, joint="curve")
        dr.line([(cx + 1 * u, cy + 8 * u), (cx + 12 * u, cy + 8 * u)], fill=(255, 255, 255, 255), width=w)
    im.resize((n, n), Image.LANCZOS).save(path, optimize=True)


disk_icon(os.path.join(OUT, "icons", "linux.png"), (255, 140, 40), "linux")
disk_icon(os.path.join(OUT, "icons", "windows.png"), (10, 132, 255), "windows")


# ---- selected row: Liquid Glass pill as a 9-slice (select_c/n/s/e/w/ne/nw/se/sw.png) ----
def nine_slice(prefix, fill, edge, radius=36):
    # GRUB draws the corner pieces around the row, outside it, so r adds to the highlight's size
    r = int(radius * S)
    size = r * 2 + 4
    im = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle([0, 0, size * 4 - 1, size * 4 - 1], radius=r * 4, fill=fill, outline=edge, width=4)
    im = im.resize((size, size), Image.LANCZOS)
    c = size // 2
    parts = {
        "nw": (0, 0, r, r), "n": (r, 0, size - r, r), "ne": (size - r, 0, size, r),
        "w": (0, r, r, size - r), "c": (r, r, size - r, size - r), "e": (size - r, r, size, size - r),
        "sw": (0, size - r, r, size), "s": (r, size - r, size - r, size), "se": (size - r, size - r, size, size),
    }
    for k, box in parts.items():
        im.crop(box).save(os.path.join(OUT, f"{prefix}_{k}.png"))
    return c


nine_slice("select", (255, 255, 255, 46), (255, 255, 255, 110))
# ---- theme.txt: sizes follow the screen ----
def px(v):
    return int(round(v * S))


item_h, gap, n_items = px(190), px(24), 2
menu_w = px(900)
menu_h = n_items * item_h + (n_items - 1) * gap + px(8)
theme = f"""# macOS-style boot picker (ubuntu-macos-setup). Generated by make-theme.py for {W}x{H}.
title-text: ""
desktop-image: "background.png"
desktop-color: "#0a0c18"
terminal-font: "MacBootText Regular {px(26)}"

+ label {{
  top = 50%-{px(330)}
  left = 0
  width = 100%
  align = "center"
  text = "Choose a startup system"
  font = "MacBootText Regular {px(40)}"
  color = "#d8dbe6"
}}

+ boot_menu {{
  left = 50%-{menu_w // 2}
  top = 50%-{px(210)}
  width = {menu_w}
  height = {menu_h}
  item_font = "MacBoot Regular {px(52)}"
  item_color = "#b9bdcc"
  selected_item_color = "#ffffff"
  item_height = {item_h}
  item_spacing = {gap}
  item_padding = {px(16)}
  icon_width = {px(160)}
  icon_height = {px(160)}
  item_icon_space = {px(40)}
  selected_item_pixmap_style = "select_*.png"
  scrollbar = false
}}

+ label {{
  top = 50%+{px(300)}
  left = 0
  width = 100%
  align = "center"
  text = "Arrow keys to choose, Enter to start"
  font = "MacBootText Regular {px(28)}"
  color = "#8a8fa3"
}}
"""
open(os.path.join(OUT, "theme.txt"), "w").write(theme)


# ---------------- personal welcome screen ----------------
CONF = json.load(open(sys.argv[4])) if len(sys.argv) > 4 else None
if CONF:
    from PIL import ImageFont

    FD = "/usr/share/fonts/opentype/inter/"

    def font(name, size):
        try:
            return ImageFont.truetype(FD + name, px(size))
        except OSError:
            return ImageFont.load_default(px(size))

    CYAN, VIOLET = (34, 211, 238), (139, 92, 246)

    # background: deep navy, fine grid, cyan and violet light
    bg = Image.new("RGB", (W, H), (9, 13, 22))
    gl = Image.new("RGB", (W, H), (0, 0, 0))
    g = ImageDraw.Draw(gl)
    for cx, cy, r, col in [(0.15, 0.10, 0.35, (20, 120, 160)), (0.88, 0.85, 0.38, (90, 50, 170)),
                           (0.50, 0.42, 0.30, (16, 70, 120))]:
        g.ellipse([(cx - r) * W, cy * H - r * W, (cx + r) * W, cy * H + r * W], fill=col)
    bg = Image.blend(bg, gl.filter(ImageFilter.GaussianBlur(px(300))), 0.5).convert("RGBA")
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grid)
    step = px(64)
    for x in range(0, W, step):
        gd.line([(x, 0), (x, H)], fill=(120, 170, 220, 14), width=1)
    for y in range(0, H, step):
        gd.line([(0, y), (W, y)], fill=(120, 170, 220, 14), width=1)
    bg.alpha_composite(grid)
    d = ImageDraw.Draw(bg)

    def center_text(y, text, f, fill):
        w = d.textlength(text, font=f)
        d.text(((W - w) / 2, y), text, font=f, fill=fill)
        return w

    # greeting with a cyan to violet gradient
    gf = font("InterDisplay-Thin.otf", 130)
    greet = CONF.get("greeting", "hello")
    box = d.textbbox((0, 0), greet, font=gf)
    gw, gh = box[2] - box[0], box[3] - box[1]
    mask = Image.new("L", (gw + 4, gh + 4), 0)
    ImageDraw.Draw(mask).text((-box[0] + 2, -box[1] + 2), greet, font=gf, fill=255)
    grad = Image.new("RGBA", mask.size)
    gdr = ImageDraw.Draw(grad)
    for x in range(mask.size[0]):
        gdr.line([(x, 0), (x, mask.size[1])], fill=lerp(CYAN, VIOLET, x / max(1, mask.size[0] - 1)) + (255,))
    halo = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gx, gy = (W - gw) // 2, px(375)
    halo.paste(Image.new("RGBA", mask.size, CYAN + (120,)), (gx, gy), mask)
    bg.alpha_composite(halo.filter(ImageFilter.GaussianBlur(px(18))))
    bg.paste(grad, (gx, gy), mask)

    if CONF.get("name"):
        center_text(px(515), "Welcome, " + CONF["name"], font("Inter-SemiBold.otf", 56), (240, 243, 250))
    if CONF.get("subtitle"):
        center_text(px(590), CONF["subtitle"], font("Inter-Regular.otf", 32), (125, 220, 240))

    # Liquid Glass panel behind the two choices: clear fill, dark rim, bright top edge
    pw, ph, py = px(640), px(320), px(690)
    px0 = (W - pw) // 2
    blur = bg.crop((px0, py, px0 + pw, py + ph)).filter(ImageFilter.GaussianBlur(px(30)))
    pm = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(pm).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=px(56), fill=255)
    bg.paste(blur, (px0, py), pm)
    panel = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle([0, 0, pw - 1, ph - 1], radius=px(56), fill=(255, 255, 255, 20),
                         outline=(0, 0, 0, 110), width=max(2, px(3)))
    pd.rounded_rectangle([px(2), px(2), pw - px(3), ph - px(3)], radius=px(54), outline=(255, 255, 255, 40), width=1)
    pd.arc([px(2), px(2), px(2) + px(108), px(2) + px(108)], 180, 270, fill=(255, 255, 255, 150), width=max(1, px(2)))
    pd.line([(px(56), px(3)), (pw - px(56), px(3))], fill=(255, 255, 255, 150), width=max(1, px(2)))
    pd.arc([pw - px(110), px(2), pw - px(2), px(110)], 270, 360, fill=(255, 255, 255, 150), width=max(1, px(2)))
    bg.alpha_composite(panel, (px0, py))

    center_text(px(1055), "Arrow keys to choose, Enter to start", font("Inter-Regular.otf", 28), (130, 140, 160))

    # device name with a small chip mark at the bottom
    if CONF.get("device"):
        f = font("Inter-Medium.otf", 30)
        tw = d.textlength(CONF["device"], font=f)
        cs = px(34)
        x0 = (W - tw - cs - px(16)) / 2
        yb = px(1470)
        d.rounded_rectangle([x0, yb, x0 + cs, yb + cs], radius=px(8), outline=CYAN + (255,), width=max(2, px(3)))
        for i in range(3):
            o = px(9) + i * px(8)
            for a, b2 in (((x0 + o, yb - px(6)), (x0 + o, yb)), ((x0 + o, yb + cs), (x0 + o, yb + cs + px(6)))):
                d.line([a, b2], fill=(150, 160, 180, 255), width=max(1, px(2)))
        d.line([(x0 + px(10), yb + px(10)), (x0 + cs - px(10), yb + cs - px(10))], fill=CYAN + (255,), width=max(2, px(4)))
        d.line([(x0 + cs - px(10), yb + px(10)), (x0 + px(10), yb + cs - px(10))], fill=VIOLET + (255,), width=max(2, px(4)))
        d.text((x0 + cs + px(16), yb - px(2)), CONF["device"], font=f, fill=(200, 206, 220))
    bg.convert("RGB").save(os.path.join(OUT, "background.png"), optimize=True)

    # the photo as one round avatar at the top, with a cyan ring and glow
    def avatar(n):
        big = n * 4
        im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        src = Image.open(CONF["photo"]).convert("RGB")
        sw, sh = src.size
        side = int(min(sw, sh) * CONF.get("photo_zoom", 0.78))
        src = src.crop(((sw - side) // 2, (sh - side) // 2, (sw + side) // 2, (sh + side) // 2)).resize((big - 48, big - 48), Image.LANCZOS)
        m = Image.new("L", src.size, 0)
        ImageDraw.Draw(m).ellipse([0, 0, src.size[0] - 1, src.size[1] - 1], fill=255)
        im.paste(src, (24, 24), m)
        ImageDraw.Draw(im).ellipse([18, 18, big - 19, big - 19], outline=CYAN + (255,), width=16)
        return im.resize((n, n), Image.LANCZOS)

    if CONF.get("photo"):
        n = px(230)
        ax, ay = (W - n) // 2, px(125)
        bgi = Image.open(os.path.join(OUT, "background.png")).convert("RGBA")
        glow2 = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(glow2).ellipse([ax - px(10), ay - px(10), ax + n + px(10), ay + n + px(10)], fill=CYAN + (110,))
        bgi.alpha_composite(glow2.filter(ImageFilter.GaussianBlur(px(28))))
        bgi.alpha_composite(avatar(n), (ax, ay))
        bgi.convert("RGB").save(os.path.join(OUT, "background.png"), optimize=True)

    # system logos for the two rows, drawn here: Tux for Linux, the four panes for Windows
    def tux(path, n):
        big = n * 4
        u = big / 100
        im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        BLACK, WHITE, ORANGE, DORANGE = (22, 22, 26, 255), (250, 250, 250, 255), (250, 176, 30, 255), (220, 130, 20, 255)
        dr.ellipse([24 * u, 8 * u, 76 * u, 92 * u], fill=BLACK)               # body
        dr.ellipse([14 * u, 44 * u, 34 * u, 80 * u], fill=BLACK)              # left flipper
        dr.ellipse([66 * u, 44 * u, 86 * u, 80 * u], fill=BLACK)              # right flipper
        dr.ellipse([33 * u, 38 * u, 67 * u, 90 * u], fill=WHITE)              # belly
        dr.ellipse([36 * u, 18 * u, 48 * u, 32 * u], fill=WHITE)              # eyes
        dr.ellipse([52 * u, 18 * u, 64 * u, 32 * u], fill=WHITE)
        dr.ellipse([41 * u, 23 * u, 47 * u, 31 * u], fill=BLACK)
        dr.ellipse([53 * u, 23 * u, 59 * u, 31 * u], fill=BLACK)
        dr.ellipse([38 * u, 30 * u, 62 * u, 42 * u], fill=ORANGE)             # beak
        dr.line([(40 * u, 36 * u), (60 * u, 36 * u)], fill=DORANGE, width=int(1.5 * u))
        dr.ellipse([18 * u, 84 * u, 48 * u, 98 * u], fill=ORANGE)             # feet
        dr.ellipse([52 * u, 84 * u, 82 * u, 98 * u], fill=ORANGE)
        im.resize((n, n), Image.LANCZOS).save(path, optimize=True)

    def windows_logo(path, n):
        big = n * 4
        im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        m, gap = big * 0.14, big * 0.035
        q = (big - 2 * m - gap) / 2
        for ix in range(2):
            for iy in range(2):
                x0, y0 = m + ix * (q + gap), m + iy * (q + gap)
                tile = Image.new("RGBA", (int(q), int(q)))
                td = ImageDraw.Draw(tile)
                for k in range(int(q)):
                    td.line([(0, k), (q, k)], fill=lerp((60, 170, 255), (0, 103, 192), (k + iy * q) / (2 * q)) + (255,))
                im.paste(tile, (int(x0), int(y0)))
        im.resize((n, n), Image.LANCZOS).save(path, optimize=True)

    tux(os.path.join(OUT, "icons", "linux.png"), px(64))
    windows_logo(os.path.join(OUT, "icons", "windows.png"), px(64))
    nine_slice("select", (34, 211, 238, 40), (34, 211, 238, 150), radius=14)
    nine_slice("item", (0, 0, 0, 0), (0, 0, 0, 0), radius=14)   # same size unselected, so rows never shift

    # Small rows centred in the panel. Whole numbers only: GRUB drops the theme on "41.6%".
    # GRUB always makes room for three rows, so the list sits in a canvas that shows just two;
    # the rows after Windows are still there, one press past the last visible one scrolls to them.
    # The canvas starts at 0,0 because GRUB redraws the list at its place inside the parent.
    # Measured from the middle, like the cropped background, so nothing moves apart on a screen
    # of another shape.
    item_h, gap = px(84), px(24)
    clip = py + ph - px(24) - H // 2   # the canvas ends just above the panel's lower edge
    top = ph - px(24) - px(36)         # first row, measured up from there
    theme = f"""# Personal boot picker (ubuntu-macos-setup). Generated by make-theme.py for {W}x{H}.
title-text: ""
desktop-image: "background.png"
desktop-image-scale-method: "crop"
desktop-color: "#090d16"
terminal-font: "MacBootText Regular {px(26)}"

+ canvas {{
  left = 0
  top = 0
  width = 100%
  height = 50%+{clip}
  + boot_menu {{
    left = 50%-{px(230)}
    top = 100%-{top}
    width = {px(460)}
    height = {ph}
    item_font = "MacBoot Regular {px(40)}"
    item_color = "#aab3c5"
    selected_item_color = "#ffffff"
    item_height = {item_h}
    item_spacing = {gap}
    item_padding = {px(12)}
    icon_width = {px(64)}
    icon_height = {px(64)}
    item_icon_space = {px(28)}
    item_pixmap_style = "item_*.png"
    selected_item_pixmap_style = "select_*.png"
    scrollbar = false
  }}
}}
"""
    open(os.path.join(OUT, "theme.txt"), "w").write(theme)

print(f"theme written to {OUT} for {W}x{H}")
