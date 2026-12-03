"""Render the app icon: a heart with an ECG trace, circled by gyroscope rings.

    uv run --with pillow tools/make_icon.py

Writes the iOS (full-bleed square) and macOS (rounded tile) icon PNGs into
Sources/Assets.xcassets/AppIcon.appiconset/.
"""
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

S = 2048  # draw at 2x, downsample for smooth edges
OUT = Path(__file__).resolve().parent.parent / "Sources/Assets.xcassets/AppIcon.appiconset"

# Orange / white / black palette (matches the app's orange tint).
BG_TOP = (28, 28, 30)
BG_BOTTOM = (0, 0, 0)
RING = (255, 255, 255)
DOT = (255, 149, 0)
HEART_TOP = (255, 179, 64)
HEART_BOTTOM = (240, 110, 0)
WHITE = (255, 255, 255)


def vgradient(size, top, bottom):
    w, h = size
    col = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / (h - 1)
        col.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return col.resize((w, h))


def ellipse_points(cx, cy, rx, ry, rot_deg, n=360):
    r = math.radians(rot_deg)
    pts = []
    for i in range(n + 1):
        a = 2 * math.pi * i / n
        x, y = rx * math.cos(a), ry * math.sin(a)
        pts.append((cx + x * math.cos(r) - y * math.sin(r), cy + x * math.sin(r) + y * math.cos(r)))
    return pts


def heart_mask(cx, cy, scale):
    pts = []
    for i in range(720):
        t = 2 * math.pi * i / 720
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((cx + x * scale, cy - y * scale))
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).polygon(pts, fill=255)
    return m


def render():
    img = vgradient((S, S), BG_TOP, BG_BOTTOM).convert("RGBA")
    cx, cy = S / 2, S / 2 + 20

    # Soft glow behind the heart.
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([cx - 560, cy - 560, cx + 560, cy + 560], fill=(255, 140, 0, 80))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(160)))

    # Gyroscope rings, with a small "satellite" dot on each.
    rings = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(rings)
    for rot, dot_angle in ((28, 200), (-28, 340)):
        pts = ellipse_points(cx, cy, 860, 300, rot)
        d.line(pts, fill=RING + (220,), width=40, joint="curve")
        a, r = math.radians(dot_angle), math.radians(rot)
        x, y = 860 * math.cos(a), 300 * math.sin(a)
        px, py = cx + x * math.cos(r) - y * math.sin(r), cy + x * math.sin(r) + y * math.cos(r)
        d.ellipse([px - 62, py - 62, px + 62, py + 62], fill=DOT + (255,))
    img = Image.alpha_composite(img, rings)

    # Heart with a vertical gradient and a dark outline that separates it from the rings.
    mask = heart_mask(cx, cy - 40, 38)
    outline = mask.filter(ImageFilter.MaxFilter(41))
    img.paste(Image.new("RGBA", (S, S), BG_BOTTOM + (255,)), (0, 0), outline)
    img.paste(vgradient((S, S), HEART_TOP, HEART_BOTTOM).convert("RGBA"), (0, 0), mask)

    # Highlight on the upper-left lobe.
    hl = Image.new("L", (S, S), 0)
    ImageDraw.Draw(hl).ellipse([cx - 470, cy - 560, cx - 170, cy - 330], fill=110)
    hl = ImageChops.multiply(hl.filter(ImageFilter.GaussianBlur(50)), mask)
    img.paste(Image.new("RGBA", (S, S), WHITE + (255,)), (0, 0), hl)

    # ECG trace across the heart.
    y0 = cy - 20
    ecg = [(cx - 700, y0), (cx - 330, y0), (cx - 250, y0 - 90), (cx - 170, y0),
           (cx - 90, y0), (cx - 10, y0 + 170), (cx + 90, y0 - 420), (cx + 190, y0 + 110),
           (cx + 260, y0), (cx + 700, y0)]
    trace = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(trace).line(ecg, fill=WHITE + (255,), width=58, joint="curve")
    for p in (ecg[0], ecg[-1]):
        ImageDraw.Draw(trace).ellipse([p[0] - 29, p[1] - 29, p[0] + 29, p[1] + 29], fill=WHITE + (255,))
    img = Image.alpha_composite(img, trace)

    return img.convert("RGB").resize((1024, 1024), Image.LANCZOS)


def mac_tile(square):
    """macOS icons aren't masked by the system: inset rounded tile with a shadow."""
    canvas = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    tile = 824
    inner = square.resize((tile, tile), Image.LANCZOS)
    m = Image.new("L", (tile, tile), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, tile - 1, tile - 1], radius=185, fill=255)
    shadow = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([100, 112, 924, 936], radius=185, fill=(0, 0, 0, 110))
    canvas = Image.alpha_composite(canvas, shadow.filter(ImageFilter.GaussianBlur(14)))
    canvas.paste(inner, (100, 100), m)
    return canvas


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    square = render()
    square.save(OUT / "icon-ios-1024.png")
    mac = mac_tile(square)
    for pt in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = pt * scale
            mac.resize((px, px), Image.LANCZOS).save(OUT / f"icon-mac-{pt}@{scale}x.png")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
