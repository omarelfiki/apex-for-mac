"""Screens for the OLED: each returns a 128x40 mode-'1' image."""
import time
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .oled import HEIGHT, WIDTH, blank

BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
REGULAR = "/System/Library/Fonts/Supplemental/Arial.ttf"
SCROLL_PX_PER_SEC = 24
SCROLL_GAP = 24


@lru_cache(maxsize=None)
def font(size, bold=False):
    path = BOLD if bold else REGULAR
    if Path(path).exists():
        return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _draw(img):
    d = ImageDraw.Draw(img)
    d.fontmode = "1"
    return d


def _text_width(text, f):
    l, _, r, _ = f.getbbox(text)
    return r - l


def marquee(d, text, y, f, now):
    """Draw text at row y; centred if it fits, otherwise scrolling left forever."""
    w = _text_width(text, f)
    left = f.getbbox(text)[0]
    if w <= WIDTH:
        d.text(((WIDTH - w) // 2 - left, y), text, font=f, fill=1)
        return False
    span = w + SCROLL_GAP
    off = int(now * SCROLL_PX_PER_SEC) % span
    d.text((-off - left, y), text, font=f, fill=1)
    d.text((-off - left + span, y), text, font=f, fill=1)
    return True


def clock(now=None):
    now = time.time() if now is None else now
    t = time.localtime(now)
    img = blank()
    d = _draw(img)
    hm = time.strftime("%H:%M", t)
    big = font(28, bold=True)
    l, tp, r, b = d.textbbox((0, 0), hm, font=big)
    sec = f"{t.tm_sec:02d}"
    small = font(12, bold=True)
    sw = _text_width(sec, small)
    total = (r - l) + 3 + sw
    x = (WIDTH - total) // 2 - l
    d.text((x, -tp + 1), hm, font=big, fill=1)
    d.text((x + l + (r - l) + 3, (b - tp) - 12), sec, font=small, fill=1)
    date = time.strftime("%a %d %b", t)
    marquee(d, date, 29, font(10), now)
    return img


def now_playing(info, now=None):
    """info: dict(title, artist, state, position, duration, fetched_at)."""
    now = time.time() if now is None else now
    img = blank()
    d = _draw(img)
    marquee(d, info.get("title") or "Unknown", 0, font(14, bold=True), now)
    marquee(d, info.get("artist") or "", 17, font(11), now)

    dur = info.get("duration") or 0
    pos = info.get("position") or 0
    if info.get("state") == "playing":
        pos += now - info.get("fetched_at", now)
    if dur > 0:
        pos = max(0, min(pos, dur))
        d.rectangle((0, 35, WIDTH - 1, 38), outline=1)
        d.rectangle((0, 35, int((WIDTH - 1) * pos / dur), 38), fill=1)
    if info.get("state") == "paused":
        # small pause glyph, bottom-left above the bar, on a cleared patch
        d.rectangle((0, 28, 8, 34), fill=0)
        d.rectangle((1, 29, 2, 33), fill=1)
        d.rectangle((5, 29, 6, 33), fill=1)
    return img


def system(cpu_history, mem_percent):
    """cpu_history: list of recent CPU % values (newest last)."""
    img = blank()
    d = _draw(img)
    cpu = cpu_history[-1] if cpu_history else 0
    f = font(11, bold=True)
    d.text((0, -1), f"CPU {cpu:3.0f}%", font=f, fill=1)
    mem = f"MEM {mem_percent:3.0f}%"
    d.text((WIDTH - _text_width(mem, f) - f.getbbox(mem)[0], -1), mem, font=f, fill=1)

    top, bottom = 13, HEIGHT - 1
    d.line((0, bottom, WIDTH - 1, bottom), fill=1)
    h = bottom - top
    samples = cpu_history[-WIDTH:]
    x0 = WIDTH - len(samples)
    for i, v in enumerate(samples):
        y = bottom - round(h * max(0, min(v, 100)) / 100)
        if y < bottom:
            d.line((x0 + i, y, x0 + i, bottom), fill=1)
    return img


def message(text):
    img = blank()
    d = _draw(img)
    marquee(d, text, 14, font(11, bold=True), 0)
    return img


def next_event(event, when, now=None):
    """'Next event' screen. event None -> a quiet 'no events' screen."""
    now = time.time() if now is None else now
    img = blank()
    d = _draw(img)
    if event is None:
        marquee(d, "No upcoming events", 13, font(11, bold=True), now)
        return img
    marquee(d, event["title"], 1, font(14, bold=True), now)
    marquee(d, when, 19, font(11), now)
    if event.get("location"):
        marquee(d, event["location"], 30, font(9), now)
    return img


def meeting_alert(event, when, now=None):
    """Full-screen alert before a meeting: inverted; blinks in the last minute."""
    now = time.time() if now is None else now
    img = Image.new("1", (WIDTH, HEIGHT), 1)
    d = _draw(img)
    marquee_fill(d, event["title"], 2, font(13, bold=True), now, fill=0)
    marquee_fill(d, when, 19, font(16, bold=True), now, fill=0)
    if event["start"] - now <= 60 and int(now * 2) % 2:
        img = Image.eval(img.convert("L"), lambda v: 255 - v).convert("1")
    return img


def marquee_fill(d, text, y, f, now, fill):
    w = _text_width(text, f)
    left = f.getbbox(text)[0]
    if w <= WIDTH:
        d.text(((WIDTH - w) // 2 - left, y), text, font=f, fill=fill)
        return
    span = w + SCROLL_GAP
    off = int(now * SCROLL_PX_PER_SEC) % span
    d.text((-off - left, y), text, font=f, fill=fill)
    d.text((-off - left + span, y), text, font=f, fill=fill)


def volume_overlay(level, muted):
    """Speaker glyph + bar + number, shown briefly while the roller turns."""
    img = blank()
    d = _draw(img)
    # speaker
    d.rectangle((2, 15, 6, 24), fill=1)
    d.polygon([(6, 15), (13, 8), (13, 31), (6, 24)], fill=1)
    if muted:
        d.line((17, 13, 27, 26), fill=1, width=2)
        d.line((17, 26, 27, 13), fill=1, width=2)
    else:
        for r, show in ((5, level > 0), (10, level > 33), (15, level > 66)):
            if show:
                d.arc((13 - r, 20 - r, 13 + r, 20 + r), -45, 45, fill=1, width=2)
    # bar
    x0, x1, y0, y1 = 32, 100, 15, 24
    d.rectangle((x0, y0, x1, y1), outline=1)
    if not muted and level > 0:
        d.rectangle((x0 + 2, y0 + 2, x0 + 2 + round((x1 - x0 - 4) * level / 100), y1 - 2), fill=1)
    f = font(14, bold=True)
    text = "--" if muted else str(level)
    d.text((WIDTH - _text_width(text, f) - f.getbbox(text)[0], 12), text, font=f, fill=1)
    return img


def _weather_icon(d, kind, x, y):
    """~30x30 icon with its top-left at (x, y)."""
    cx, cy = x + 15, y + 15

    def cloud(ox=0, oy=0, fill=1):
        d.ellipse((x + 3 + ox, y + 12 + oy, x + 15 + ox, y + 24 + oy), fill=fill)
        d.ellipse((x + 9 + ox, y + 6 + oy, x + 23 + ox, y + 20 + oy), fill=fill)
        d.ellipse((x + 17 + ox, y + 12 + oy, x + 29 + ox, y + 24 + oy), fill=fill)
        d.rectangle((x + 9 + ox, y + 16 + oy, x + 23 + ox, y + 24 + oy), fill=fill)

    if kind == "clear":
        d.ellipse((cx - 7, cy - 7, cx + 7, cy + 7), fill=1)
        for dx, dy in ((0, -13), (0, 13), (-13, 0), (13, 0), (-9, -9), (9, 9), (-9, 9), (9, -9)):
            d.line((cx + dx * 0.75, cy + dy * 0.75, cx + dx, cy + dy), fill=1, width=2)
    elif kind == "moon":
        d.ellipse((cx - 11, cy - 11, cx + 11, cy + 11), fill=1)
        d.ellipse((cx - 4, cy - 15, cx + 16, cy + 5), fill=0)
    elif kind == "partly":
        sx, sy = x + 20, y + 8
        d.ellipse((sx - 7, sy - 7, sx + 7, sy + 7), fill=1)
        for dx, dy in ((0, -11), (11, 0), (8, -8), (8, 8)):
            d.line((sx + dx * 0.75, sy + dy * 0.75, sx + dx, sy + dy), fill=1, width=2)
        cloud(-3, 3, fill=0)
        cloud(-3, 4)
    elif kind == "fog":
        for i, yy in enumerate((9, 15, 21)):
            d.line((x + 3 + 3 * (i % 2), y + yy, x + 27 - 3 * (i % 2), y + yy), fill=1, width=3)
    else:
        cloud(0, -4)
        if kind == "rain":
            for dx in (8, 15, 22):
                d.line((x + dx, y + 23, x + dx - 3, y + 29), fill=1, width=2)
        elif kind == "snow":
            for dx in (8, 15, 22):
                d.rectangle((x + dx - 1, y + 25, x + dx + 1, y + 27), fill=1)
        elif kind == "storm":
            d.polygon([(x + 16, y + 21), (x + 10, y + 27), (x + 15, y + 27), (x + 12, y + 32),
                       (x + 20, y + 25), (x + 15, y + 25), (x + 18, y + 21)], fill=1)


def weather(w, unit="°", now=None):
    """w: dict from weather.fetch(), or None (no city set / not fetched yet)."""
    now = time.time() if now is None else now
    img = blank()
    d = _draw(img)
    if w is None:
        marquee(d, "Set a city in the ⌨ menu", 14, font(11, bold=True), now)
        return img
    _weather_icon(d, w["icon"], 1, 5)
    big = font(22, bold=True)
    temp = f"{w['temp']:.0f}{unit}"
    l, t, r, b = d.textbbox((0, 0), temp, font=big)
    d.text((36 - l, 1 - t), temp, font=big, fill=1)
    hl = f"H{w['high']:.0f} L{w['low']:.0f}"
    sf = font(10)
    d.text((WIDTH - _text_width(hl, sf) - sf.getbbox(hl)[0], 4), hl, font=sf, fill=1)
    # bottom line: condition · place (scrolls if long), right of the icon
    line = f"{w['label']} · {w['place']}"
    sub = Image.new("1", (WIDTH - 36, 12), 0)
    sd = _draw(sub)
    f = font(10)
    tw = _text_width(line, f)
    if tw <= sub.width:
        sd.text((-f.getbbox(line)[0], 0), line, font=f, fill=1)
    else:
        span = tw + SCROLL_GAP
        off = int(now * SCROLL_PX_PER_SEC) % span
        sd.text((-off - f.getbbox(line)[0], 0), line, font=f, fill=1)
        sd.text((-off - f.getbbox(line)[0] + span, 0), line, font=f, fill=1)
    img.paste(sub, (36, 27))
    return img
