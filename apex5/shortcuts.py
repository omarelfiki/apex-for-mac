"""Which keys complete a shortcut for a held modifier combo, per app.

Reads the frontmost app's menu bar through the Accessibility API (the app
already has that permission for the media button). Every menu item with a
key equivalent contributes (modifiers, key). A few system-wide macOS
shortcuts that are not in app menus are added on top.

A combo is a frozenset of "cmd", "ctrl", "opt", "shift".
"""
import logging
import threading
import time
from collections import defaultdict

from ApplicationServices import (AXUIElementCopyAttributeValue, AXUIElementCreateApplication,
                                 AXUIElementSetMessagingTimeout)

from . import rgb

log = logging.getLogger("apex5.shortcuts")

# AXMenuItemCmdModifiers bits (Carbon kMenu*Modifier)
_MOD_SHIFT, _MOD_OPTION, _MOD_CONTROL, _MOD_NO_COMMAND = 1, 2, 4, 8

# Characters typed with Shift on a US layout -> (base key name, needs shift)
_SHIFTED = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8", "(": "9", ")": "0",
    "_": "minus", "+": "equals", "{": "lbracket", "}": "rbracket", "|": "backslash",
    ":": "semicolon", '"': "quote", "<": "comma", ">": "period", "?": "slash", "~": "grave",
}
_PLAIN = {
    "-": "minus", "=": "equals", "[": "lbracket", "]": "rbracket", "\\": "backslash",
    ";": "semicolon", "'": "quote", ",": "comma", ".": "period", "/": "slash", "`": "grave",
    " ": "space", "\t": "tab", "\r": "enter", "\x1b": "esc", "\x7f": "backspace", "\x08": "backspace",
}
# AXMenuItemCmdGlyph values (Carbon kMenu*Glyph) for keys that have no character
_GLYPHS = {
    0x02: "tab", 0x04: "enter", 0x09: "space", 0x0A: "delete", 0x0B: "enter", 0x17: "backspace",
    0x1B: "esc", 0x62: "pageup", 0x64: "left", 0x65: "right", 0x66: "home", 0x68: "up",
    0x69: "end", 0x6A: "down", 0x6B: "pagedown",
    **{0x6F + i: f"f{i + 1}" for i in range(12)},
}

# System shortcuts that live outside app menus.
GLOBAL = [
    ({"cmd"}, "tab"), ({"cmd", "shift"}, "tab"), ({"cmd"}, "space"), ({"cmd"}, "grave"),
    ({"cmd", "shift"}, "3"), ({"cmd", "shift"}, "4"), ({"cmd", "shift"}, "5"),
    ({"cmd", "opt"}, "esc"), ({"ctrl", "cmd"}, "q"), ({"ctrl", "cmd"}, "f"),
    ({"ctrl"}, "up"), ({"ctrl"}, "down"), ({"ctrl"}, "left"), ({"ctrl"}, "right"),
    ({"cmd"}, "h"), ({"cmd", "opt"}, "h"), ({"cmd"}, "q"), ({"cmd"}, "w"), ({"cmd"}, "m"),
]

MODIFIER_KEYS = {
    "cmd": ["lwin", "rwin"], "ctrl": ["lctrl", "rctrl"],
    "opt": ["lalt", "ralt"], "shift": ["lshift", "rshift"],
}


def _ax(el, attr):
    err, val = AXUIElementCopyAttributeValue(el, attr, None)
    return val if err == 0 else None


def key_for(char=None, glyph=None):
    """(key name, implied shift) for a menu item's key equivalent, or (None, False)."""
    if char:
        c = char if len(char) == 1 else char[:1]
        if c.isalpha() and c.isascii():
            return c.lower(), False
        if c.isdigit():
            return c, False
        if c in _SHIFTED:
            return _SHIFTED[c], True
        if c in _PLAIN:
            return _PLAIN[c], False
    if glyph in _GLYPHS:
        return _GLYPHS[glyph], False
    return None, False


def combo_from_ax(mods):
    combo = set() if mods & _MOD_NO_COMMAND else {"cmd"}
    if mods & _MOD_SHIFT:
        combo.add("shift")
    if mods & _MOD_OPTION:
        combo.add("opt")
    if mods & _MOD_CONTROL:
        combo.add("ctrl")
    return frozenset(combo)


def read_app_shortcuts(pid, max_depth=3, budget=1.5):
    """{combo: set(hid codes)} from the app's menu bar. Stops after `budget` seconds."""
    app = AXUIElementCreateApplication(pid)
    AXUIElementSetMessagingTimeout(app, 0.5)
    out = defaultdict(set)
    deadline = time.monotonic() + budget
    bar = _ax(app, "AXMenuBar")
    if bar is None:
        return out

    def walk(el, depth):
        if depth > max_depth or time.monotonic() > deadline:
            return
        for child in _ax(el, "AXChildren") or []:
            char = _ax(child, "AXMenuItemCmdChar")
            glyph = _ax(child, "AXMenuItemCmdGlyph")
            if char or glyph:
                name, shifted = key_for(char, glyph)
                mods = _ax(child, "AXMenuItemCmdModifiers") or 0
                if name:
                    combo = combo_from_ax(mods)
                    if shifted:
                        combo = combo | {"shift"}
                    try:
                        out[combo].update(rgb.resolve_keys(name))
                    except KeyError:
                        pass
            walk(child, depth + 1)

    walk(bar, 0)
    return out


def with_globals(table):
    t = defaultdict(set, {k: set(v) for k, v in table.items()})
    for combo, name in GLOBAL:
        t[frozenset(combo)].update(rgb.resolve_keys(name))
    return t


class ShortcutCache:
    """Per-app shortcut tables, read in the background when an app comes to the front."""

    MAX_AGE = 120  # re-read an app's menus at most every 2 minutes

    def __init__(self):
        self.tables = {}  # pid -> (read_at, table)
        self._busy = set()
        self._lock = threading.Lock()

    def prefetch(self, pid):
        with self._lock:
            entry = self.tables.get(pid)
            if pid in self._busy or (entry and time.time() - entry[0] < self.MAX_AGE):
                return
            self._busy.add(pid)
        threading.Thread(target=self._read, args=(pid,), daemon=True).start()

    def _read(self, pid):
        t0 = time.monotonic()
        try:
            table = with_globals(read_app_shortcuts(pid))
        except Exception:
            log.exception("reading menus of pid %s failed", pid)
            table = with_globals({})
        with self._lock:
            self.tables[pid] = (time.time(), table)
            self._busy.discard(pid)
        log.info("shortcuts for pid %s: %d combos in %.0f ms", pid, len(table), (time.monotonic() - t0) * 1000)

    def keys_for(self, pid, combo):
        entry = self.tables.get(pid)
        table = entry[1] if entry else with_globals({})
        return set(table.get(frozenset(combo), ()))
