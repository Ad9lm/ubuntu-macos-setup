#!/usr/bin/env python3
"""Draws the iPhone-style filled glyphs used in the Settings sidebar (original drawings made
from simple shapes, not Apple's artwork). Writes ios-settings/icons/org.gnome.Settings-*-symbolic.svg.

Only filled shapes are used (no strokes) because GTK recolours symbolic icons through their
fill. Shapes in one <path> are drawn with the same winding so overlaps join together; holes
use a separate path with fill-rule evenodd.
"""
import math
import os

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")


def _orient(pts):
    area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))
    return pts if area > 0 else pts[::-1]


def poly(pts):
    pts = _orient(pts)
    return "M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in pts) + " Z"


def circle(cx, cy, r, n=40):
    return poly([(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n))
                 for i in range(n)])


def rrect(x, y, w, h, r, n=8):
    r = min(r, w / 2, h / 2)
    pts = []
    for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                       (x + r, y + h - r, 90), (x + r, y + r, 180)):
        for i in range(n + 1):
            a = math.radians(a0 + 90 * i / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return poly(pts)


def line(x1, y1, x2, y2, w):
    """A thick line with round ends."""
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1
    nx, ny = -dy / length * w / 2, dx / length * w / 2
    body = poly([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)])
    return " ".join([body, circle(x1, y1, w / 2, 20), circle(x2, y2, w / 2, 20)])


def arc(cx, cy, r, a1, a2, w, n=24):
    """A thick arc (degrees, 0 = right, clockwise on screen) with round ends."""
    r1, r2 = r - w / 2, r + w / 2
    angs = [math.radians(a1 + (a2 - a1) * i / n) for i in range(n + 1)]
    pts = [(cx + r2 * math.cos(a), cy + r2 * math.sin(a)) for a in angs]
    pts += [(cx + r1 * math.cos(a), cy + r1 * math.sin(a)) for a in reversed(angs)]
    ends = [circle(cx + r * math.cos(a), cy + r * math.sin(a), w / 2, 16) for a in (angs[0], angs[-1])]
    return " ".join([poly(pts)] + ends)


def holes(*parts):
    """Shapes combined with even-odd: a shape inside another cuts a hole."""
    return ("evenodd", " ".join(parts))


def gear(cx, cy, ro, ri, teeth, hole):
    pts = []
    for i in range(teeth * 4):
        a = 2 * math.pi * i / (teeth * 4) - math.pi / 2
        r = ro if i % 4 in (0, 1) else ri
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return holes(poly(pts), circle(cx, cy, hole))


GLYPHS = {
    # Network / Mobile: antenna with radio waves
    "network": [circle(8, 6, 1.7), line(8, 7, 8, 14.2, 1.7),
                arc(8, 6, 3.6, 140, 220, 1.5), arc(8, 6, 3.6, -40, 40, 1.5),
                arc(8, 6, 6.3, 145, 215, 1.5), arc(8, 6, 6.3, -35, 35, 1.5)],
    # Bluetooth rune
    "bluetooth": [line(8, 1.8, 8, 14.2, 1.6), line(8, 1.8, 11.6, 5.1, 1.6),
                  line(11.6, 5.1, 4.4, 11, 1.6), line(4.4, 5, 11.6, 10.9, 1.6),
                  line(11.6, 10.9, 8, 14.2, 1.6)],
    # Displays: sun
    "display": [circle(8, 8, 2.9)] + [line(8 + 4.6 * math.cos(a), 8 + 4.6 * math.sin(a),
                                           8 + 6.1 * math.cos(a), 8 + 6.1 * math.sin(a), 1.5)
                                      for a in (math.pi * k / 4 for k in range(8))],
    # Sound: speaker with waves
    "sound": [poly([(1.2, 5.6), (4.4, 5.6), (8.6, 2), (8.6, 14), (4.4, 10.4), (1.2, 10.4)]),
              arc(8.2, 8, 3.1, -42, 42, 1.5), arc(8.2, 8, 5.7, -46, 46, 1.5)],
    # Power: battery, like the iPhone
    "power": [holes(rrect(0.8, 4.4, 12.8, 7.2, 2.3), rrect(2.2, 5.8, 10, 4.4, 1.3)),
              rrect(3.2, 6.8, 6.6, 2.4, 0.7), rrect(14.1, 6.5, 1.3, 3, 0.65)],
    # Multitasking: two windows side by side
    "multitasking": [rrect(1.2, 2.5, 6.2, 11, 1.7), rrect(8.6, 2.5, 6.2, 11, 1.7)],
    # Appearance: half-filled circle (dark / light)
    "appearance": [holes(circle(8, 8, 6.8), circle(8, 8, 5.3)),
                   poly([(8, 2.7)] + [(8 + 5.3 * math.cos(a), 8 + 5.3 * math.sin(a))
                                      for a in (math.radians(-90 + 180 * i / 30) for i in range(31))])],
    # Apps: four rounded squares
    "applications": [rrect(1.5, 1.5, 5.8, 5.8, 1.7), rrect(8.7, 1.5, 5.8, 5.8, 1.7),
                     rrect(1.5, 8.7, 5.8, 5.8, 1.7), rrect(8.7, 8.7, 5.8, 5.8, 1.7)],
    # Notifications: rounded square with a badge
    "notifications": [holes(rrect(1.2, 3.6, 11.2, 11.2, 3.2), rrect(2.8, 5.2, 8, 8, 2)),
                      circle(12.4, 3.6, 2.8)],
    # Search: magnifier
    "search": [holes(circle(6.7, 6.7, 5.4), circle(6.7, 6.7, 3.7)), line(10.6, 10.6, 14.2, 14.2, 2.1)],
    # Online Accounts: person
    "online-accounts": [circle(8, 5, 3.1),
                        poly([(2.4, 14.6)] + [(8 + 5.6 * math.cos(a), 14.6 + 5.1 * math.sin(a))
                                              for a in (math.radians(180 + 180 * i / 30) for i in range(31))])],
    # Sharing: box with an arrow up
    "sharing": [line(3, 7, 3, 14, 1.6), line(3, 14, 13, 14, 1.6), line(13, 14, 13, 7, 1.6),
                line(3, 7, 5, 7, 1.6), line(11, 7, 13, 7, 1.6),
                line(8, 1.9, 8, 10.2, 1.6), line(5.1, 4.8, 8, 1.9, 1.6), line(8, 1.9, 10.9, 4.8, 1.6)],
    # Wellbeing (Screen Time): hourglass
    "wellbeing": [poly([(3.3, 1.4), (12.7, 1.4), (12.7, 3.1), (9.1, 8), (12.7, 12.9), (12.7, 14.6),
                        (3.3, 14.6), (3.3, 12.9), (6.9, 8), (3.3, 3.1)])],
    # Mouse & Touchpad
    "mouse": [holes(rrect(3.8, 1.3, 8.4, 13.4, 4.2), rrect(5.3, 2.8, 5.4, 10.4, 2.7)),
              rrect(7.3, 4, 1.4, 3.1, 0.7)],
    # Keyboard: keys cut out of a rounded body
    "keyboard": [holes(rrect(0.8, 3.4, 14.4, 9.2, 2),
                       *[rrect(2.3 + 2.4 * i, 5.1 + 2.3 * j, 1.5, 1.4, 0.4) for i in range(5) for j in range(2)],
                       rrect(4.4, 9.8, 7.2, 1.3, 0.5))],
    # Color: three overlapping drops
    "color": [circle(8, 5.2, 3.7), circle(5, 10.3, 3.7), circle(11, 10.3, 3.7)],
    # Printers
    "printers": [rrect(4.2, 1.3, 7.6, 3.5, 0.7),
                 holes(rrect(1.2, 5.6, 13.6, 6.6, 1.9), rrect(3.6, 9.6, 8.8, 3.4, 0.4)),
                 rrect(4.6, 10.2, 6.8, 4.5, 0.6)],
    # Accessibility: figure in a circle
    "accessibility": [holes(circle(8, 8, 7.1), circle(8, 8, 5.8)), circle(8, 4.6, 1.35),
                      line(4.3, 6.7, 11.7, 6.7, 1.3), line(8, 6.7, 8, 9.4, 1.6),
                      line(8, 9.4, 6.1, 12.6, 1.3), line(8, 9.4, 9.9, 12.6, 1.3)],
    # Privacy & Security: raised hand
    "privacy": [rrect(3.8, 7, 8.8, 7.8, 3.3), line(5, 8.5, 5, 3.6, 1.9), line(7.2, 8, 7.2, 2.1, 1.9),
                line(9.4, 8, 9.4, 2.5, 1.9), line(11.5, 8.5, 11.5, 4.2, 1.9), line(4.6, 11, 2.3, 8.4, 1.9)],
    # System (General): gear
    "system": [gear(8, 8, 7.2, 5.6, 8, 2.4)],
}
GLYPHS["mobile-network"] = GLYPHS["network"]
GLYPHS["about"] = GLYPHS["system"]


def svg(parts):
    out = []
    plain = [p for p in parts if not isinstance(p, tuple)]
    if plain:
        out.append(f'<path d="{" ".join(plain)}"/>')
    for p in parts:
        if isinstance(p, tuple):
            out.append(f'<path fill-rule="evenodd" d="{p[1]}"/>')
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
            '<g fill="#2e3436">' + "".join(out) + "</g></svg>\n")


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, parts in GLYPHS.items():
        with open(os.path.join(OUT, f"org.gnome.Settings-{name}-symbolic.svg"), "w") as f:
            f.write(svg(parts))
    print(f"{len(GLYPHS)} icons written to {OUT}")


if __name__ == "__main__":
    main()
