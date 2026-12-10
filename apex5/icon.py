"""The Apex.app icon, drawn in code: a dark keyboard with rainbow-lit keys,
the little OLED (showing a pixel clock) and the white media button."""
import colorsys
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024

# 3x5 pixel digits for the OLED clock
_DIGITS = {
    "0": ["111", "101", "101", "101", "111"], "1": ["010", "110", "010", "010", "111"],
    "2": ["111", "001", "111", "100", "111"], "3": ["111", "001", "111", "001", "111"],
    "4": ["101", "101", "111", "001", "001"], "5": ["111", "100", "111", "001", "111"],
    "6": ["111", "100", "111", "101", "111"], "7": ["111", "001", "010", "010", "010"],
    "8": ["111", "101", "111", "101", "111"], "9": ["111", "101", "111", "001", "111"],
    ":": ["0", "1", "0", "1", "0"],
}


def _vertical_gradient(size, top, bottom):
    w, h = size
    grad = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(1, h - 1)
        grad.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(top, bottom)))
    return grad.resize((w, h))


def _hue(t, v=1.0):
    return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(t % 1.0, 0.85, v))


def draw():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # Squircle background with a soft drop shadow (macOS icon grid: 824px body).
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((100, 116, 924, 940), 186, fill=(0, 0, 0, 120))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((100, 100, 924, 924), 186, fill=255)
    bg = _vertical_gradient((S, S), (40, 44, 54), (12, 13, 17)).convert("RGBA")
    img.paste(bg, (0, 0), mask)

    # Keyboard body
    d = ImageDraw.Draw(img)
    body = (168, 300, 856, 742)
    d.rounded_rectangle(body, 52, fill=(30, 33, 40), outline=(64, 70, 82), width=6)

    # Keys: 4 rows of rainbow keys, glowing
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    keys = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    kd = ImageDraw.Draw(keys)
    left, right, top = 214, 810, 452
    cols, key, gap = 11, 46, 8
    pitch = (right - left - key) / (cols - 1)
    rows = [(0, cols), (0.35, cols - 1), (0.7, cols - 1)]
    y = top
    for offset, n in rows:
        for i in range(n):
            x = left + (i + offset) * pitch
            colour = _hue(0.0 + (x - left) / (right - left) * 0.8)
            box = (x, y, x + key, y + key)
            gd.rounded_rectangle(box, 12, fill=colour + (255,))
            kd.rounded_rectangle(box, 12, fill=colour + (255,))
            kd.rounded_rectangle((x + 8, y + 7, x + key - 8, y + 16), 5, fill=(255, 255, 255, 70))
        y += key + gap
    # space bar row: modifiers + long bar
    for x0, x1 in ((left, left + 92), (left + 104, right - 104), (right - 92, right)):
        colour = _hue(((x0 + x1) / 2 - left) / (right - left) * 0.8)
        gd.rounded_rectangle((x0, y, x1, y + key), 12, fill=colour + (255,))
        kd.rounded_rectangle((x0, y, x1, y + key), 12, fill=colour + (255,))
        kd.rounded_rectangle((x0 + 8, y + 7, x1 - 8, y + 16), 5, fill=(255, 255, 255, 70))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(22)))
    img.alpha_composite(keys)

    # OLED screen with a pixel clock, and the white media button
    d = ImageDraw.Draw(img)
    screen = (540, 334, 748, 420)
    d.rounded_rectangle(screen, 10, fill=(4, 4, 6), outline=(80, 86, 98), width=4)
    px, text = 9, "12:34"
    widths = [len(_DIGITS[c][0]) for c in text]
    total = (sum(widths) + len(text) - 1) * px
    x = (screen[0] + screen[2] - total) // 2
    y0 = (screen[1] + screen[3] - 5 * px) // 2
    for c in text:
        for r, row in enumerate(_DIGITS[c]):
            for k, bit in enumerate(row):
                if bit == "1":
                    d.rectangle((x + k * px, y0 + r * px, x + (k + 1) * px - 2, y0 + (r + 1) * px - 2),
                                fill=(235, 240, 255))
        x += (len(_DIGITS[c][0]) + 1) * px
    d.ellipse((774, 352, 824, 402), fill=(245, 245, 245), outline=(180, 184, 192), width=3)
    return img


def make_icns(out_path):
    """Write a .icns with all the sizes macOS wants."""
    base = draw()
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "Apex.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            base.resize((size, size), Image.LANCZOS).save(iconset / f"icon_{size}x{size}.png")
            base.resize((size * 2, size * 2), Image.LANCZOS).save(iconset / f"icon_{size}x{size}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out_path)], check=True)
    return out_path


def draw_menubar(height=36):
    """Menu-bar template image (black on transparent; macOS tints it for light/dark).

    Same motif as the app icon: keyboard outline, OLED screen, media button,
    key rows. Drawn at 8x and scaled down for clean edges. 36 px = 18 pt @2x.
    """
    k = 8
    w, h = round(height * 1.25), height
    W, H = w * k, h * k
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink = (0, 0, 0, 255)
    u = H / 36  # design units: 36 tall, 45 wide
    s = lambda *v: tuple(round(x * u) for x in v)

    d.rounded_rectangle(s(2, 6, 43, 32), radius=round(5 * u), outline=ink, width=round(2.6 * u))
    d.rounded_rectangle(s(24, 9.6, 35, 14.8), radius=round(1.2 * u), fill=ink)   # OLED
    d.ellipse(s(36.5, 9.6, 40, 13.1), fill=ink)                                    # media button
    for row, (y, offset, n) in enumerate(((17.4, 6.5, 8), (21.7, 8.3, 7))):         # key rows
        for i in range(n):
            x = offset + i * 4.3
            d.rounded_rectangle(s(x, y, x + 2.9, y + 2.9), radius=round(0.7 * u), fill=ink)
    d.rounded_rectangle(s(12, 25.9, 33, 27.8), radius=round(1 * u), fill=ink)    # space bar
    return img.resize((w, h), Image.LANCZOS)


def menubar_icon_path():
    """Write the template PNG (once per version) and return its path."""
    from .rgb import state_path
    p = state_path().with_name("menubar-icon-v2.png")
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        art = draw_menubar(height=36)
        # rumps shows menu-bar icons as a 20x20 pt square: pad to square so it isn't squashed
        side = max(art.size)
        sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        sq.alpha_composite(art, ((side - art.width) // 2, (side - art.height) // 2))
        sq.save(p)
    return str(p)
