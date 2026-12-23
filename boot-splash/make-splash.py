#!/usr/bin/env python3
"""Linux loading screen (Plymouth) where "hello" writes itself, like a new Mac.

    python3 make-splash.py OUT_DIR [WIDTH HEIGHT] [PERSONAL.json]

Draws the same dark navy grid with cyan and violet light as the boot picker, then the greeting
in a cyan-to-violet gradient appears letter stroke by stroke from left to right (a soft-edged
wipe with a glowing pen tip), holds, and gently breathes while Linux starts. The optional
PERSONAL.json is the boot picker's file; only its "greeting" is used (default "hello").
"""
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = sys.argv[1] if len(sys.argv) > 1 else "macos-hello"
W = int(sys.argv[2]) if len(sys.argv) > 2 else 2560
H = int(sys.argv[3]) if len(sys.argv) > 3 else 1600
CONF = json.load(open(sys.argv[4])) if len(sys.argv) > 4 else {}
S = H / 1600
FRAMES = 48                      # writing frames (about 1.6 s at 30 per second)
CYAN, VIOLET = (34, 211, 238), (139, 92, 246)
FD = "/usr/share/fonts/opentype/inter/"
os.makedirs(OUT, exist_ok=True)


def px(v):
    return int(round(v * S))


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(len(a)))


def font(name, size):
    try:
        return ImageFont.truetype(FD + name, px(size))
    except OSError:
        return ImageFont.load_default(px(size))


# background, same look as the boot picker
bg = Image.new("RGB", (W, H), (9, 13, 22))
gl = Image.new("RGB", (W, H), (0, 0, 0))
g = ImageDraw.Draw(gl)
for cx, cy, r, col in [(0.15, 0.10, 0.35, (20, 120, 160)), (0.88, 0.85, 0.38, (90, 50, 170)),
                       (0.50, 0.42, 0.30, (16, 70, 120))]:
    g.ellipse([(cx - r) * W, cy * H - r * W, (cx + r) * W, cy * H + r * W], fill=col)
bg = Image.blend(bg, gl.filter(ImageFilter.GaussianBlur(px(300))), 0.5).convert("RGBA")
grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
gd = ImageDraw.Draw(grid)
for x in range(0, W, px(64)):
    gd.line([(x, 0), (x, H)], fill=(120, 170, 220, 14), width=1)
for y in range(0, H, px(64)):
    gd.line([(0, y), (W, y)], fill=(120, 170, 220, 14), width=1)
bg.alpha_composite(grid)
bg.convert("RGB").save(os.path.join(OUT, "background.png"), optimize=True)

# the greeting: gradient text with a cyan glow, on a transparent canvas
greet = CONF.get("greeting", "hello")
gf = font("InterDisplay-Thin.otf", 240)
probe = ImageDraw.Draw(Image.new("L", (1, 1)))
box = probe.textbbox((0, 0), greet, font=gf)
pad = px(60)
gw, gh = box[2] - box[0] + 2 * pad, box[3] - box[1] + 2 * pad
mask = Image.new("L", (gw, gh), 0)
ImageDraw.Draw(mask).text((pad - box[0], pad - box[1]), greet, font=gf, fill=255)
grad = Image.new("RGBA", (gw, gh))
gr = ImageDraw.Draw(grad)
for x in range(gw):
    gr.line([(x, 0), (x, gh)], fill=lerp(CYAN, VIOLET, x / max(1, gw - 1)) + (255,))
text = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
text.paste(grad, (0, 0), mask)
glow = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
glow.paste(Image.new("RGBA", (gw, gh), CYAN + (130,)), (0, 0), mask)
glow = glow.filter(ImageFilter.GaussianBlur(px(22)))
full = glow.copy()
full.alpha_composite(text)

# the ink's left and right edges, so the wipe spends its time on the letters
cols = [x for x in range(gw) if mask.crop((x, 0, x + 1, gh)).getbbox()]
x0, x1 = (cols[0], cols[-1]) if cols else (0, gw)
soft = px(40)


def ease(t):                     # quick start, gentle finish, like a pen stroke
    return 1 - (1 - t) ** 2.2


for i in range(FRAMES + 1):
    t = ease(i / FRAMES)
    edge = x0 - soft + (x1 - x0 + 2 * soft) * t
    wipe = Image.new("L", (gw, gh), 0)
    wd = ImageDraw.Draw(wipe)
    for x in range(int(max(0, edge - soft)), gw):
        if x >= edge:
            break
        wd.line([(x, 0), (x, gh)], fill=int(255 * min(1, (edge - x) / soft)))
    if edge - soft > 0:
        wd.rectangle([0, 0, int(edge - soft), gh], fill=255)
    frame = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
    frame.paste(full, (0, 0), wipe)
    if 0 < i < FRAMES:           # glowing pen tip where the ink is being laid down
        tip = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
        cx = int(edge - soft / 2)
        col_mask = mask.crop((max(0, cx - px(6)), 0, min(gw, cx + px(6)), gh))
        bb = col_mask.getbbox()
        cy = (bb[1] + bb[3]) // 2 if bb else gh // 2
        r = px(16)
        ImageDraw.Draw(tip).ellipse([cx - r, cy - r, cx + r, cy + r],
                                    fill=lerp(CYAN, VIOLET, cx / gw) + (200,))
        frame.alpha_composite(tip.filter(ImageFilter.GaussianBlur(px(10))))
    frame.save(os.path.join(OUT, f"hello-{i:02d}.png"), optimize=True)

script = f"""# "hello" writes itself while Linux starts (ubuntu-macos-setup boot-splash)
Window.SetBackgroundTopColor(0.035, 0.05, 0.086);
Window.SetBackgroundBottomColor(0.035, 0.05, 0.086);

bg_image = Image("background.png");
sw = Window.GetWidth(); sh = Window.GetHeight();
bg = Sprite(bg_image.Scale(sw, sh));
bg.SetZ(-10);

frames = 0;
for (i = 0; i <= {FRAMES}; i++) {{
    n = "" + i;
    if (i < 10) n = "0" + n;
    img[i] = Image("hello-" + n + ".png");
    frames++;
}}
scale = sh / {H};
for (i = 0; i < frames; i++) img[i] = img[i].Scale(img[i].GetWidth() * scale, img[i].GetHeight() * scale);

hello = Sprite(img[0]);
hello.SetX(sw / 2 - img[0].GetWidth() / 2);
hello.SetY(sh * 0.42 - img[0].GetHeight() / 2);
tick = 0;

fun refresh() {{
    tick++;
    f = Math.Int(tick / 2);             # 50 updates a second, a new frame every 2
    if (f < frames) {{
        hello.SetImage(img[f]);
    }} else {{
        # done writing: breathe softly while the system starts
        hello.SetOpacity(0.82 + 0.18 * Math.Cos((tick - frames * 2) / 40));
    }}
}}
Plymouth.SetRefreshFunction(refresh);

# disk password (encrypted disks): a simple prompt under the greeting
prompt = Sprite(); bullets = Sprite();
fun show_password(message, count) {{
    prompt.SetImage(Image.Text(message, 0.8, 0.85, 0.95, 1, "Inter 20"));
    prompt.SetPosition(sw / 2 - prompt.GetImage().GetWidth() / 2, sh * 0.62, 10);
    s = ""; for (i = 0; i < count; i++) s += "*";
    bullets.SetImage(Image.Text(s, 1, 1, 1, 1, "Inter 28"));
    bullets.SetPosition(sw / 2 - bullets.GetImage().GetWidth() / 2, sh * 0.62 + 50, 10);
}}
fun hide_password() {{ prompt.SetOpacity(0); bullets.SetOpacity(0); }}
fun display_normal() {{ prompt.SetOpacity(0); bullets.SetOpacity(0); }}
fun display_password(message, count) {{ prompt.SetOpacity(1); bullets.SetOpacity(1); show_password(message, count); }}
Plymouth.SetDisplayPasswordFunction(display_password);
Plymouth.SetDisplayNormalFunction(display_normal);
"""
open(os.path.join(OUT, "macos-hello.script"), "w").write(script)
open(os.path.join(OUT, "macos-hello.plymouth"), "w").write("""[Plymouth Theme]
Name=macOS hello
Description="hello" writes itself while Linux starts, like a new Mac
ModuleName=script

[script]
ImageDir=/usr/share/plymouth/themes/macos-hello
ScriptFile=/usr/share/plymouth/themes/macos-hello/macos-hello.script
""")
print(f"splash written to {OUT} for {W}x{H} ({FRAMES + 1} frames)")
