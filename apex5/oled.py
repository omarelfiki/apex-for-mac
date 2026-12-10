"""128x40 monochrome OLED for the Apex 5 (apex-tux "Legacy" protocol).

One feature report of 642 bytes: report id 0x61, then 40 rows of 16 bytes
(row-major, MSB = leftmost pixel), then one pad byte.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

WIDTH, HEIGHT = 128, 40
REPORT_ID = 0x61
REPORT_LEN = 642

DEFAULT_FONTS = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]


def image_to_report(img: Image.Image) -> bytes:
    """A 128x40 mode-'1' image -> 642-byte feature report."""
    if img.size != (WIDTH, HEIGHT):
        raise ValueError(f"image must be {WIDTH}x{HEIGHT}, got {img.size}")
    # Mode '1' tobytes() is already row-major, 1 bit per pixel, MSB first,
    # 16 bytes per row: exactly the OLED layout.
    bits = img.convert("1").tobytes()
    assert len(bits) == WIDTH * HEIGHT // 8
    return bytes([REPORT_ID]) + bits + b"\x00"


def blank() -> Image.Image:
    return Image.new("1", (WIDTH, HEIGHT), 0)


def from_file(path, dither=True, invert=False) -> Image.Image:
    """Load any image, fit it inside 128x40 (keeping aspect), convert to 1-bit."""
    src = Image.open(path)
    src = ImageOps.exif_transpose(src)
    if src.mode in ("RGBA", "LA", "P"):
        src = src.convert("RGBA")
        bg = Image.new("RGBA", src.size, (0, 0, 0, 255))
        src = Image.alpha_composite(bg, src)
    gray = src.convert("L")
    if invert:
        gray = ImageOps.invert(gray)
    gray.thumbnail((WIDTH, HEIGHT), Image.LANCZOS)
    canvas = Image.new("L", (WIDTH, HEIGHT), 0)
    canvas.paste(gray, ((WIDTH - gray.width) // 2, (HEIGHT - gray.height) // 2))
    return canvas.convert("1", dither=Image.FLOYDSTEINBERG if dither else Image.NONE)


def _load_font(size, font_path=None):
    for p in [font_path] if font_path else DEFAULT_FONTS:
        if p and Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size=size)


def _wrap(draw, text, font):
    """Greedy word wrap to the OLED width; explicit newlines are kept."""
    lines = []
    for para in text.split("\n"):
        line = ""
        for word in para.split(" "):
            trial = f"{line} {word}" if line else word
            if draw.textlength(trial, font=font) <= WIDTH or not line:
                line = trial
            else:
                lines.append(line)
                line = word
        lines.append(line)
    return lines


def from_text(text, font_path=None, size=None, invert=False) -> Image.Image:
    """Render text centred, using the largest font size that fits (or `size`)."""
    img = blank()
    draw = ImageDraw.Draw(img)
    draw.fontmode = "1"  # no anti-aliasing: crisp on a 1-bit panel
    sizes = [size] if size else range(40, 5, -1)
    for s in sizes:
        font = _load_font(s, font_path)
        lines = _wrap(draw, text, font)
        block = "\n".join(lines)
        l, t, r, b = draw.multiline_textbbox((0, 0), block, font=font, spacing=1, align="center")
        if (r - l <= WIDTH and b - t <= HEIGHT) or size:
            break
    x = (WIDTH - (r - l)) // 2 - l
    y = (HEIGHT - (b - t)) // 2 - t
    draw.multiline_text((x, y), block, font=font, fill=1, spacing=1, align="center")
    return ImageOps.invert(img.convert("L")).convert("1") if invert else img
