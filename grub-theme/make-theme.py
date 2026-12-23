#!/usr/bin/env python3
"""Draws the macOS-style boot picker theme for GRUB: background, disk icons, selection glow.

Original drawings made with Pillow, no downloaded artwork.
Usage: make-theme.py OUTDIR [WIDTH HEIGHT]   (default 2560 x 1600)
"""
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
def nine_slice(prefix, fill, edge):
    r = int(36 * S)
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

print(f"theme written to {OUT} for {W}x{H}")
