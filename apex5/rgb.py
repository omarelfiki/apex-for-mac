"""Per-key RGB for the Apex 5 (OpenRGB's "APEX_GEN1" legacy protocol).

Direct-mode packet, sent as one feature report of 643 bytes:
    [0x00 report id, 0x3A, key count, (key code, R, G, B) * count, zero pad]

Key codes are USB HID usage codes. The order below is OpenRGB's `keys[]`
table for the Apex family (112 entries).
"""
import json
import os
import re
from pathlib import Path

PACKET_LEN = 643
CMD_DIRECT = 0x3A
CMD_ONBOARD = 0x3B  # hand lighting back to the keyboard's own profile
WRITE_LEN = 65      # 64-byte output report + report id

# (canonical name, HID code, aliases)
KEYS = [
    *[(chr(c), 0x04 + i, ()) for i, c in enumerate(range(ord("a"), ord("z") + 1))],
    *[(str(n), 0x1E + i, ()) for i, n in enumerate([1, 2, 3, 4, 5, 6, 7, 8, 9, 0])],
    ("enter", 0x28, ("return",)),
    ("esc", 0x29, ("escape",)),
    ("backspace", 0x2A, ("bksp",)),
    ("tab", 0x2B, ()),
    ("space", 0x2C, ("spacebar",)),
    ("minus", 0x2D, ("-",)),
    ("equals", 0x2E, ("=",)),
    ("lbracket", 0x2F, ("[",)),
    ("rbracket", 0x30, ("]",)),
    ("iso_hash", 0x32, ("pound",)),
    ("semicolon", 0x33, (";",)),
    ("quote", 0x34, ("'", "apostrophe")),
    ("grave", 0x35, ("`", "backtick", "tilde")),
    ("comma", 0x36, (",",)),
    ("period", 0x37, (".", "dot")),
    ("slash", 0x38, ("/",)),
    ("capslock", 0x39, ("caps",)),
    *[(f"f{n}", 0x3A + n - 1, ()) for n in range(1, 13)],
    ("printscreen", 0x46, ("prtsc", "print")),
    ("scrolllock", 0x47, ("scrlk",)),
    ("pause", 0x48, ("break",)),
    ("insert", 0x49, ("ins",)),
    ("home", 0x4A, ()),
    ("pageup", 0x4B, ("pgup",)),
    ("delete", 0x4C, ("del",)),
    ("end", 0x4D, ()),
    ("pagedown", 0x4E, ("pgdn",)),
    ("right", 0x4F, ()),
    ("left", 0x50, ()),
    ("down", 0x51, ()),
    ("up", 0x52, ()),
    ("iso_backslash", 0x64, ()),
    ("lctrl", 0xE0, ("ctrl", "control")),
    ("lshift", 0xE1, ("shift",)),
    ("lalt", 0xE2, ("alt", "option", "lopt")),
    ("lwin", 0xE3, ("win", "cmd", "lcmd", "super")),
    ("rctrl", 0xE4, ()),
    ("rshift", 0xE5, ()),
    ("ralt", 0xE6, ("ropt", "altgr")),
    ("rwin", 0xE7, ("rcmd",)),
    ("fn", 0xF0, ("steelseries",)),
    ("backslash", 0x31, ("\\",)),
    ("jp_ro", 0x87, ()),
    ("jp_kana", 0x88, ()),
    ("jp_yen", 0x89, ()),
    ("jp_henkan", 0x8A, ()),
    ("jp_muhenkan", 0x8B, ()),
    ("numlock", 0x53, ()),
    ("kp_divide", 0x54, ("kp/",)),
    ("kp_multiply", 0x55, ("kp*",)),
    ("kp_minus", 0x56, ("kp-",)),
    ("kp_plus", 0x57, ("kp+",)),
    ("kp_enter", 0x58, ()),
    *[(f"kp{n}", 0x59 + i, (f"kp_{n}",)) for i, n in enumerate([1, 2, 3, 4, 5, 6, 7, 8, 9, 0])],
    ("kp_period", 0x63, ("kp.",)),
    ("media", 0xFB, ("playpause", "media_play_pause")),
]
assert len(KEYS) == 112

KEY_CODES = [code for _, code, _ in KEYS]
_LOOKUP = {}
for _name, _code, _aliases in KEYS:
    for _n in (_name, *_aliases):
        _LOOKUP[_n] = _code

GROUPS = {
    "letters": [code for name, code, _ in KEYS if len(name) == 1 and name.isalpha()],
    "numbers": [code for name, code, _ in KEYS if len(name) == 1 and name.isdigit()],
    "fkeys": [code for name, code, _ in KEYS if re.fullmatch(r"f\d+", name)],
    "arrows": [0x4F, 0x50, 0x51, 0x52],
    "numpad": [code for name, code, _ in KEYS if name.startswith("kp") or name == "numlock"],
    "wasd": [0x1A, 0x04, 0x16, 0x07],
    "modifiers": [0xE0, 0xE1, 0xE2, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xF0],
}

NAMED_COLORS = {
    "off": (0, 0, 0), "black": (0, 0, 0), "white": (255, 255, 255),
    "red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255),
    "yellow": (255, 255, 0), "cyan": (0, 255, 255), "magenta": (255, 0, 255),
    "orange": (255, 96, 0), "purple": (128, 0, 255), "pink": (255, 40, 120),
}


def parse_color(s: str):
    s = s.strip().lower()
    if s in NAMED_COLORS:
        return NAMED_COLORS[s]
    h = s.removeprefix("#").removeprefix("0x")
    if re.fullmatch(r"[0-9a-f]{3}", h):
        h = "".join(c * 2 for c in h)
    if not re.fullmatch(r"[0-9a-f]{6}", h):
        raise ValueError(f"not a colour: {s!r} (use RRGGBB, RGB, or a name like red)")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def resolve_keys(name: str):
    """Key name, alias or group -> list of HID codes."""
    n = name.strip().lower()
    if n in GROUPS:
        return list(GROUPS[n])
    if n in _LOOKUP:
        return [_LOOKUP[n]]
    raise KeyError(f"unknown key {name!r}; run `apex keys` to list names")


def build_direct_packet(colors: dict) -> bytes:
    """colors: {hid_code: (r, g, b)} -> 643-byte feature report."""
    if len(colors) > 112:
        raise ValueError("at most 112 keys per packet")
    buf = bytearray(PACKET_LEN)
    buf[0] = 0x00
    buf[1] = CMD_DIRECT
    buf[2] = len(colors)
    for i, (code, (r, g, b)) in enumerate(colors.items()):
        buf[3 + 4 * i: 7 + 4 * i] = bytes((code, r, g, b))
    return bytes(buf)


def build_onboard_packet() -> bytes:
    buf = bytearray(WRITE_LEN)
    buf[1] = CMD_ONBOARD
    return bytes(buf)


# --- Persisted colour state -------------------------------------------------
# The keyboard has no "read colours" command, so we remember what we set and
# always send the full 112-key frame. That way `apex color key w red` keeps
# every other key as it was.

def state_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "apex5" / "colors.json"


def load_state() -> dict:
    try:
        raw = json.loads(state_path().read_text())
        return {int(k): tuple(v) for k, v in raw.items()}
    except (FileNotFoundError, ValueError):
        return {code: (0, 0, 0) for code in KEY_CODES}


def save_state(colors: dict):
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({str(k): list(v) for k, v in colors.items()}))


def full_frame(colors: dict) -> dict:
    return {code: tuple(colors.get(code, (0, 0, 0))) for code in KEY_CODES}


# --- Physical layout and presets ---------------------------------------------
# OpenRGB's MATRIX_MAP_ANSI for the Apex family: 6 rows x 22 columns of
# indices into KEYS (None = no key). Used for position-based effects.
_NA = None
MATRIX_ANSI = [
    [37, _NA, 53, 54, 55, 56, _NA, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, _NA, _NA, _NA, _NA],
    [48, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 41, 42, 38, _NA, 68, 69, 70, 94, 95, 96, 97],
    [39, _NA, 16, 22, 4, 17, 19, 24, 20, 8, 14, 15, 43, 44, 88, 71, 72, 73, 106, 107, 108, 98],
    [52, _NA, 0, 18, 3, 5, 6, 7, 9, 10, 11, 46, 47, 36, _NA, _NA, _NA, _NA, 103, 104, 105, _NA],
    [80, _NA, 25, 23, 2, 21, 1, 13, 12, 49, 50, 51, 84, _NA, _NA, _NA, 77, _NA, 100, 101, 102, 99],
    [79, 82, 81, _NA, _NA, _NA, _NA, 40, _NA, _NA, _NA, 85, 86, 87, 83, 75, 76, 74, 109, _NA, 110, _NA],
]
MATRIX_COLS = len(MATRIX_ANSI[0])


def key_columns():
    """HID code -> (row, column) for keys present in the ANSI matrix."""
    pos = {}
    for r, row in enumerate(MATRIX_ANSI):
        for c, idx in enumerate(row):
            if idx is not None:
                pos[KEY_CODES[idx]] = (r, c)
    return pos


def solid(color):
    return {code: tuple(color) for code in KEY_CODES}


def rainbow():
    """Hue sweeps left to right across the keyboard."""
    import colorsys
    pos = key_columns()
    frame = {}
    for code in KEY_CODES:
        r, c = pos.get(code, (0, 0))
        h = (c + r * 0.6) / (MATRIX_COLS + 3)
        frame[code] = tuple(round(v * 255) for v in colorsys.hsv_to_rgb(h % 1.0, 1.0, 1.0))
    return frame


def accent(base, highlight, group):
    """One colour everywhere, `group` keys in another (e.g. gaming WASD)."""
    frame = solid(base)
    for code in resolve_keys(group):
        frame[code] = tuple(highlight)
    return frame
