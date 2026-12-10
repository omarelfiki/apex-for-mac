"""Actions for the Apex's spare keys.

Print Screen / Scroll Lock / Pause arrive on macOS as F13 / F14 / F15 and no
Mac keyboard sends those, so they are always taken over. Insert, Delete,
Home, End, Page Up and Page Down also come from a Mac's own keyboard
(Fn+arrows, Fn+⌫), so those are only taken over when the Apex itself
reported the press (see MediaButton.key_from_apex).
"""
import logging
import subprocess

import Quartz
from AppKit import NSEvent

from .lockscreen import lock

log = logging.getLogger("apex5.actions")

# key id -> (label, macOS virtual keycode, Apex HID usage, only-when-from-Apex)
SPARE_KEYS = {
    "printscreen": ("Print Screen", 0x69, 0x46, False),  # F13
    "scrolllock": ("Scroll Lock", 0x6B, 0x47, False),    # F14
    "pause": ("Pause / Break", 0x71, 0x48, False),       # F15
    "insert": ("Insert", 0x72, 0x49, True),              # Help
    "home": ("Home", 0x73, 0x4A, True),
    "pageup": ("Page Up", 0x74, 0x4B, True),
    "delete": ("Delete (forward)", 0x75, 0x4C, True),
    "end": ("End", 0x77, 0x4D, True),
    "pagedown": ("Page Down", 0x79, 0x4E, True),
}

DEFAULTS = {
    "printscreen": "lock", "scrolllock": "screenshot", "pause": "spotlight",
    "insert": "mic", "home": "mission_control", "pageup": "prev_track",
    "delete": "show_desktop", "end": "app_windows", "pagedown": "next_track",
}

CMD, SHIFT, CTRL = (Quartz.kCGEventFlagMaskCommand, Quartz.kCGEventFlagMaskShift,
                    Quartz.kCGEventFlagMaskControl)
FN = Quartz.kCGEventFlagMaskSecondaryFn


def press(keycode, flags=0):
    """Post a keystroke with modifiers, as if typed."""
    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, keycode, down)
        Quartz.CGEventSetFlags(ev, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def media_key(key_type):
    """Post a media key (NX_KEYTYPE_*), e.g. 16 play, 17 next, 18 previous."""
    for state in (0x0A, 0x0B):
        ev = NSEvent.otherEventWithType_location_modifierFlags_timestamp_windowNumber_context_subtype_data1_data2_(
            14, (0, 0), state << 8, 0, 0, None, 8, (key_type << 16) | (state << 8), -1)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev.CGEvent())


_dock = None


def dock(notification):
    """Ask the Dock for Mission Control / App windows / Show desktop (what Hammerspoon etc. use)."""
    global _dock
    import ctypes
    import ctypes.util
    if _dock is None:
        lib = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        lib.CoreDockSendNotification.argtypes = [ctypes.c_void_p, ctypes.c_int]
        cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        _dock = (lib, cf)
    lib, cf = _dock
    name = cf.CFStringCreateWithCString(None, notification.encode(), 0x08000100)  # UTF-8
    lib.CoreDockSendNotification(name, 0)


def _osa(script):
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True).stdout.strip()


_mic_restore = {"level": 75}


def toggle_mic():
    """Mute/unmute the microphone by setting input volume to 0 and back. Returns a message."""
    level = int(_osa("input volume of (get volume settings)") or 0)
    if level > 0:
        _mic_restore["level"] = level
        _osa("set volume input volume 0")
        return "Mic muted"
    _osa(f"set volume input volume {_mic_restore['level']}")
    return "Mic on"


def open_app(path):
    if path:
        subprocess.run(["open", path])


# action id -> (menu label, function(context) -> optional OLED message)
ACTIONS = {
    "lock": ("Lock screen", lambda ctx: lock()),
    "screenshot": ("Screenshot of an area (⌘⇧4)", lambda ctx: press(0x15, CMD | SHIFT)),
    "screenshot_full": ("Screenshot of the screen (⌘⇧3)", lambda ctx: press(0x14, CMD | SHIFT)),
    "screenshot_tools": ("Screenshot toolbar (⌘⇧5)", lambda ctx: press(0x17, CMD | SHIFT)),
    "spotlight": ("Spotlight (⌘Space)", lambda ctx: press(0x31, CMD)),
    "mission_control": ("Mission Control", lambda ctx: dock("com.apple.expose.awake")),
    "app_windows": ("App windows", lambda ctx: dock("com.apple.expose.front.awake")),
    "show_desktop": ("Show desktop", lambda ctx: dock("com.apple.showdesktop.awake")),
    "emoji": ("Emoji & symbols (⌃⌘Space)", lambda ctx: press(0x31, CTRL | CMD)),
    "mic": ("Mute / unmute microphone", lambda ctx: toggle_mic()),
    "play_pause": ("Play / pause", lambda ctx: media_key(16)),
    "next_track": ("Next track", lambda ctx: media_key(17)),
    "prev_track": ("Previous track", lambda ctx: media_key(18)),
    "display_sleep": ("Turn display off", lambda ctx: subprocess.run(["pmset", "displaysleepnow"])),
    "open_app": ("Open app…", lambda ctx: open_app(ctx.get("app"))),
}


def run(action, ctx=None):
    """Run an action; returns a short message for the OLED, or None."""
    entry = ACTIONS.get(action)
    if not entry:
        return None
    log.info("spare key -> %s", action)
    try:
        return entry[1](ctx or {})
    except Exception:
        log.exception("action %s failed", action)
        return None
