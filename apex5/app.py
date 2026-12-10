"""Menu-bar app: keeps the Apex OLED showing a clock, now playing, or CPU.

Run with `apex menubar` (or `python -m apex5.app`).

- Redraws 5x a second but only sends a frame when the picture changed.
- Survives unplug/replug and sleep/wake: it reopens the keyboard and, if
  "Restore lighting" is on, resends the colours last set with `apex color`.
"""
import json
import logging
import plistlib
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

import psutil
import rumps
import objc
import Quartz
from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSColor, NSColorPanel,
                    NSColorSpace, NSOpenPanel, NSWorkspace)
from Foundation import NSObject

from . import actions, cal, keyswap, nowplaying, rgb, screens, shortcuts, volume, weather
from .mediabutton import MediaButton
from .device import Apex5, DeviceNotFound
from .oled import blank, image_to_report

MODES = [("clock", "Clock"), ("nowplaying", "Now Playing (clock when idle)"), ("system", "CPU / Memory"), ("calendar", "Next event"), ("weather", "Weather"),
         ("cycle", "Cycle all"), ("off", "Off (blank)")]
CYCLE_SECONDS = 10
TICK = 0.2
REOPEN_EVERY = 2.0
NOWPLAYING_POLL = 2.0
BUTTON_CYCLE = ["nowplaying", "clock", "calendar", "weather", "system"]  # what a double-tap steps through
FLASH_SECONDS = 0.8
VOLUME_SECONDS = 1.5
HINT_COLOUR = (255, 0, 0)
GLOW_COLOUR = (255, 255, 255)
GLOW_FADE = 0.5   # seconds for a released key to fade back to its colour
GLOW_FPS = 40
HINT_DELAY = 0.15  # hold a modifier this long before keys light up (avoids flicker on quick ⌘C)
VOLUME_READ_DELAY = 0.04  # let macOS apply the roller step before reading
AX_RETRY = 3.0

# Lighting menu: (setting key, label, frame builder). None = separator.
LIGHTING_PRESETS = [
    ("white", "White", lambda: rgb.solid((255, 255, 255))),
    ("warm", "Warm white", lambda: rgb.solid((255, 170, 90))),
    ("red", "Red", lambda: rgb.solid((255, 0, 0))),
    ("orange", "Orange", lambda: rgb.solid((255, 96, 0))),
    ("green", "Green", lambda: rgb.solid((0, 255, 0))),
    ("cyan", "Cyan", lambda: rgb.solid((0, 255, 255))),
    ("blue", "Blue", lambda: rgb.solid((0, 0, 255))),
    ("purple", "Purple", lambda: rgb.solid((128, 0, 255))),
    ("pink", "Pink", lambda: rgb.solid((255, 40, 120))),
    None,
    ("rainbow", "Rainbow", rgb.rainbow),
    ("wasd", "Gaming (WASD + arrows red)", lambda: {**rgb.accent((0, 0, 60), (255, 0, 0), "wasd"),
                                                    **{c: (255, 0, 0) for c in rgb.resolve_keys("arrows")}}),
    None,
    ("off", "Off", lambda: rgb.solid((0, 0, 0))),
]

LAUNCH_AGENT = Path.home() / "Library/LaunchAgents/com.apex5.menubar.plist"


def settings_path():
    return rgb.state_path().with_name("app.json")


def load_settings():
    s = {"mode": "nowplaying", "restore_lighting": True, "button_cycle": True, "meeting_alerts": True,
         "weather_place": None,
         "lighting": None, "shortcut_hints": True,
         "spare_keys": dict(actions.DEFAULTS), "spare_apps": {}, "swap_alt_win": True,
         "sleep_with_display": True, "key_glow": True}
    try:
        s.update(json.loads(settings_path().read_text()))
    except (FileNotFoundError, ValueError):
        pass
    if "lock_key" in s:  # older setting: one lock key
        old = s.pop("lock_key")
        s["spare_keys"] = {k: v for k, v in s["spare_keys"].items() if v != "lock"}
        if old:
            s["spare_keys"][old] = "lock"
    for key, action in actions.DEFAULTS.items():  # keys added in later versions get their default
        if s["spare_keys"].get(key) is None and not s.get("spare_keys_v2"):
            s["spare_keys"][key] = action
    s["spare_keys_v2"] = True
    return s


class ApexApp(rumps.App):
    def __init__(self):
        from .icon import menubar_icon_path
        super().__init__("Apex", icon=menubar_icon_path(), template=True, quit_button=None)
        self.settings = load_settings()
        self.kb = None
        self.last_frame = None
        self.last_open_attempt = 0.0
        self.np_info = None
        self.cpu = deque(maxlen=128)
        self.last_cpu_sample = 0.0
        psutil.cpu_percent(None)  # prime the counter
        self.flash = None  # (text, until) shown briefly after a double-tap
        self.dark = False  # keyboard blanked because the display / Mac is asleep
        self.checks_dirty = False
        self.last_ax_try = 0.0

        self.status_item = rumps.MenuItem("Keyboard: looking…")
        self.ax_item = rumps.MenuItem("", callback=self.open_ax_settings)
        self.cal_item = rumps.MenuItem("", callback=self.fix_calendar)
        self.ax_item._menuitem.setHidden_(True)   # warnings only appear when a permission is missing
        self.cal_item._menuitem.setHidden_(True)

        # Screen ▸ what the OLED shows, and the things that drive it
        self.screen_menu = rumps.MenuItem("Screen")
        self.mode_items = {}
        for key, label in MODES:
            item = rumps.MenuItem(label, callback=self.set_mode)
            item._mode = key
            self.mode_items[key] = item
            self.screen_menu.add(item)
        self.button_item = rumps.MenuItem("Double-tap media button to change screen", callback=self.toggle_button)
        self.alerts_item = rumps.MenuItem("Meeting alerts (5 min before)", callback=self.toggle_alerts)
        self.city_item = rumps.MenuItem("", callback=self.set_city)
        for item in (rumps.separator, self.button_item, self.alerts_item,
                     rumps.separator, self.city_item):
            self.screen_menu.add(item)

        # Lighting ▸ colours, then behaviour
        self.lighting_menu = rumps.MenuItem("Lighting")
        self.lighting_items = {}
        for preset in LIGHTING_PRESETS:
            if preset is None:
                self.lighting_menu.add(rumps.separator)
                continue
            key, label, _ = preset
            item = rumps.MenuItem(label, callback=self.apply_preset)
            item._preset = key
            self.lighting_items[key] = item
            self.lighting_menu.add(item)
        self.custom_item = rumps.MenuItem("Custom colour…", callback=self.pick_colour)
        self.onboard_item = rumps.MenuItem("Keyboard's own lighting", callback=self.hand_back_lighting)
        self.hints_item = rumps.MenuItem("Light shortcut keys while holding ⌘ ⌃ ⌥", callback=self.toggle_hints)
        self.glow_item = rumps.MenuItem("Keys light up white when pressed", callback=self.toggle_glow)
        self.restore_item = rumps.MenuItem("Restore after sleep / reconnect", callback=self.toggle_restore)
        self.sleep_item = rumps.MenuItem("Turn off when the display sleeps", callback=self.toggle_sleep)
        for item in (self.custom_item, self.onboard_item, rumps.separator, self.hints_item, self.glow_item, self.sleep_item,
                     self.restore_item,
                     rumps.MenuItem("Resend lighting now", callback=lambda _: self.restore_lighting(force=True))):
            self.lighting_menu.add(item)
        self._colour_target = ColourTarget.alloc().initWithApp_(self)

        # Keys ▸ one submenu per spare key (titled with its action), then the Alt/Win swap
        self.keys_menu = rumps.MenuItem("Keys")
        self.spare_items = {}  # (key, action) -> item
        self.spare_subs = {}   # key -> submenu item
        for key, (label, _code, _usage, _apex_only) in actions.SPARE_KEYS.items():
            sub = rumps.MenuItem(label)
            for action, (alabel, _fn) in [*actions.ACTIONS.items(), (None, ("Nothing (normal key)", None))]:
                item = rumps.MenuItem(alabel, callback=self.set_spare_key)
                item._spare = (key, action)
                self.spare_items[(key, action)] = item
                sub.add(item)
            self.spare_subs[key] = sub
            self.keys_menu.add(sub)
        self.swap_item = rumps.MenuItem("Swap Alt and Win (⌘ next to space)", callback=self.toggle_swap)
        self.keys_menu.add(rumps.separator)
        self.keys_menu.add(self.swap_item)

        self.login_item = rumps.MenuItem("Launch at login", callback=self.toggle_login)
        self.menu = [
            self.status_item, self.ax_item, self.cal_item, None,
            self.screen_menu, self.lighting_menu, self.keys_menu, None,
            self.login_item,
            rumps.MenuItem("Quit Apex", callback=self.quit),
        ]
        self.refresh_checks()

        self.vol_overlay = None  # (level, muted, until)
        self.shortcut_cache = shortcuts.ShortcutCache()
        self.front_pid = None
        self.hint_combo = None     # combo currently lit, or None
        self.hint_timer = None
        self.hint_lock = threading.Lock()
        self.hint_send_lock = threading.Lock()  # keeps light-up/restore sends in order
        self.button = MediaButton(self.cycle_screen, self.on_volume_key, self.on_flags, self.on_key)
        self.button.watch_usages = {u for _l, _c, u, apex_only in actions.SPARE_KEYS.values() if apex_only}
        self.hint_keys = set()     # keys lit red by the current shortcut hint
        self.glow = {}             # key code -> None while held, release time while fading
        self.glow_lock = threading.Lock()
        self.glow_evt = threading.Event()
        self._base = (None, None)  # (colors.json mtime, frame) cache
        self.button.on_apex_key = self.on_apex_key
        threading.Thread(target=self._glow_loop, daemon=True).start()
        self.taken_keys = set()  # spare keys whose current press we swallowed
        self.button.enabled = self.settings["button_cycle"]
        self.button.start_hid()
        if not self.button.start_tap():
            MediaButton.accessibility_ok(prompt=True)  # shows the macOS permission dialog
        self.update_ax_item()

        self.dismissed = set()  # meeting alerts dismissed with a double-tap
        self.cal = cal.Calendar()
        logging.getLogger("apex5.app").info("calendar authorized=%s bundle=%s",
                                            self.cal.authorized(), in_bundle_with_calendar_permission())
        if self.cal.authorized():
            pass
        elif in_bundle_with_calendar_permission():
            self.cal.request_access()
        self.cal.start_polling(60)
        self.update_cal_item()

        self.weather = weather.Weather(lambda: self.settings)
        self.weather.start_polling()

        threading.Thread(target=self.poll_nowplaying, daemon=True).start()
        self.timer = rumps.Timer(self.tick, TICK)
        self.timer.start()

    # --- settings / menu ---------------------------------------------------
    def save_settings(self):
        p = settings_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.settings))

    def refresh_checks(self):
        for key, item in self.mode_items.items():
            item.state = int(key == self.settings["mode"])
        self.restore_item.state = int(self.settings["restore_lighting"])
        self.sleep_item.state = int(self.settings["sleep_with_display"])
        self.glow_item.state = int(self.settings["key_glow"])
        self.login_item.state = int(LAUNCH_AGENT.exists())
        self.button_item.state = int(self.settings["button_cycle"])
        self.alerts_item.state = int(self.settings["meeting_alerts"])
        current = self.settings["lighting"]
        for key, item in self.lighting_items.items():
            item.state = int(key == current)
        self.custom_item.state = int(current == "custom")
        self.onboard_item.state = int(current == "onboard")
        self.hints_item.state = int(self.settings["shortcut_hints"])
        self.swap_item.state = int(self.settings["swap_alt_win"])
        self.screen_menu.title = "Screen: " + dict(MODES)[self.settings["mode"]].split(" (")[0]
        light = self.settings["lighting"]
        names = {p[0]: p[1] for p in LIGHTING_PRESETS if p}
        names.update(custom="Custom", onboard="Keyboard's own")
        self.lighting_menu.title = "Lighting: " + names[light] if light in names else "Lighting"
        for key, sub in self.spare_subs.items():
            action = self.settings["spare_keys"].get(key)
            label = actions.SPARE_KEYS[key][0]
            if action == "open_app" and self.settings["spare_apps"].get(key):
                what = "Open " + Path(self.settings["spare_apps"][key]).stem
            else:
                what = actions.ACTIONS[action][0].split(" (")[0] if action in actions.ACTIONS else "normal key"
            sub.title = f"{label}  →  {what}"
        for (key, action), item in self.spare_items.items():
            item.state = int(self.settings["spare_keys"].get(key) == action)
            if action == "open_app":
                app = self.settings["spare_apps"].get(key)
                item.title = f"Open {Path(app).stem}… (click to change)" if app else "Open app…"
        place = self.settings["weather_place"]
        self.city_item.title = f"Weather city: {place['name']}…" if place else "Set weather city…"

    def set_city(self, _):
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        cur = (self.settings["weather_place"] or {}).get("name", "")
        resp = rumps.Window("City for the weather screen (sent only to open-meteo.com):",
                            "Weather city", default_text=cur, ok="Set", cancel="Cancel",
                            dimensions=(260, 24)).run()
        if not resp.clicked or not resp.text.strip():
            return
        try:
            place = weather.geocode(resp.text.strip())
        except Exception as e:
            rumps.alert("Weather", f"Couldn't reach open-meteo.com: {e}")
            return
        if not place:
            rumps.alert("Weather", f"No place called “{resp.text.strip()}” found.")
            return
        self.settings["weather_place"] = place
        self.save_settings()
        self.refresh_checks()
        self.weather.refresh_soon()

    def on_volume_key(self):
        """Roller turned or pressed (HID thread). Read the volume once macOS has applied it."""
        def read():
            v = volume.current()
            if v:
                self.vol_overlay = (v[0], v[1], time.time() + VOLUME_SECONDS)
        threading.Timer(VOLUME_READ_DELAY, read).start()

    def update_cal_item(self):
        if self.cal.authorized():
            self.cal_item._menuitem.setHidden_(True)
            return
        self.cal_item._menuitem.setHidden_(False)
        self.cal_item.title = ("⚠︎ Calendar access needed (click to fix)" if in_bundle_with_calendar_permission()
                               else "⚠︎ Calendar needs Apex.app (run: apex install-app)")

    def fix_calendar(self, _):
        if in_bundle_with_calendar_permission():
            self.cal.request_access()
            subprocess.run(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Calendars"])

    # --- lighting --------------------------------------------------------------
    def set_lighting(self, frame, name):
        """Save as the current colours (so `apex color key` and reconnects build on it) and send."""
        rgb.save_state(frame)
        self.settings["lighting"] = name
        self.save_settings()
        self.refresh_checks()
        if self.kb:
            try:
                self.kb.send_feature(rgb.build_direct_packet(rgb.full_frame(frame)))
            except OSError:
                self.drop_device()  # reconnect sends the saved colours

    def apply_preset(self, item):
        builder = next(p[2] for p in LIGHTING_PRESETS if p and p[0] == item._preset)
        self.set_lighting(builder(), item._preset)

    def pick_colour(self, _):
        panel = NSColorPanel.sharedColorPanel()
        panel.setShowsAlpha_(False)
        panel.setContinuous_(True)
        panel.setTarget_(self._colour_target)
        panel.setAction_("colourChanged:")
        r, g, b = self.settings.get("custom_colour") or (255, 255, 255)
        panel.setColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(r / 255, g / 255, b / 255, 1.0))
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        panel.makeKeyAndOrderFront_(None)

    def custom_colour_changed(self, colour):
        c = colour.colorUsingColorSpace_(NSColorSpace.sRGBColorSpace())
        if c is None:
            return
        rgb_ = tuple(round(max(0.0, min(1.0, v)) * 255) for v in (c.redComponent(), c.greenComponent(), c.blueComponent()))
        self.settings["custom_colour"] = list(rgb_)
        self.set_lighting(rgb.solid(rgb_), "custom")

    # --- lock key ------------------------------------------------------------------
    def toggle_swap(self, _):
        self.settings["swap_alt_win"] = not self.settings["swap_alt_win"]
        self.save_settings()
        self.refresh_checks()
        keyswap.apply(self.settings["swap_alt_win"])

    def set_spare_key(self, item):
        key, action = item._spare
        if action == "open_app" and not self.choose_app(key):
            return
        self.settings["spare_keys"][key] = action
        self.save_settings()
        self.refresh_checks()

    def choose_app(self, key):
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        panel = NSOpenPanel.openPanel()
        panel.setTitle_(f"App to open with {actions.SPARE_KEYS[key][0]}")
        panel.setCanChooseFiles_(True)
        panel.setCanChooseDirectories_(False)
        panel.setAllowedFileTypes_(["app"])
        panel.setDirectoryURL_(__import__("Foundation").NSURL.fileURLWithPath_("/Applications"))
        if panel.runModal() != 1:  # NSModalResponseOK
            return False
        self.settings["spare_apps"][key] = panel.URLs()[0].path()
        return True

    def on_key(self, keycode, down, repeat=False):
        """Event tap: a spare key with an action is swallowed and runs it on press."""
        for key, (_label, code, usage, apex_only) in actions.SPARE_KEYS.items():
            if keycode != code:
                continue
            action = self.settings["spare_keys"].get(key)
            if not action:
                return False
            if not down:
                if key in self.taken_keys:
                    self.taken_keys.discard(key)
                    return True
                return False
            if repeat:
                return key in self.taken_keys  # held key: swallow repeats, act once
            if apex_only and not self.button.key_from_apex(usage):
                logging.getLogger("apex5.app").info("%s: not from Apex (usage 0x%x)", key, usage)
                return False  # same key from the Mac's own keyboard (e.g. Fn+→ = End): leave it
            self.taken_keys.add(key)
            ctx = {"app": self.settings["spare_apps"].get(key)}
            threading.Thread(target=self.run_action, args=(action, ctx), daemon=True).start()
            return True
        return False

    def run_action(self, action, ctx):
        msg = actions.run(action, ctx)
        if msg:
            self.flash = (msg, time.time() + 1.2)

    # --- shortcut hints ----------------------------------------------------------
    def toggle_hints(self, _):
        self.settings["shortcut_hints"] = not self.settings["shortcut_hints"]
        self.save_settings()
        self.refresh_checks()

    def watch_front_app(self):
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        pid = app.processIdentifier() if app else None
        if pid and pid != self.front_pid:
            self.front_pid = pid
            self.shortcut_cache.prefetch(pid)

    def on_flags(self, flags):
        """Modifier state changed (main thread, from the event tap)."""
        if not self.settings["shortcut_hints"]:
            return
        combo = set()
        if flags & Quartz.kCGEventFlagMaskCommand:
            combo.add("cmd")
        if flags & Quartz.kCGEventFlagMaskControl:
            combo.add("ctrl")
        if flags & Quartz.kCGEventFlagMaskAlternate:
            combo.add("opt")
        if flags & Quartz.kCGEventFlagMaskShift:
            combo.add("shift")
        combo = frozenset(combo)
        with self.hint_lock:
            if self.hint_timer:
                self.hint_timer.cancel()
                self.hint_timer = None
            if not combo & {"cmd", "ctrl", "opt"}:   # Shift alone is just capitals
                if self.hint_combo is not None:
                    self.hint_combo = None
                    threading.Thread(target=self.end_hint, daemon=True).start()
                return
            if self.hint_combo is not None:           # already showing: follow the new combo now
                self.hint_combo = combo
                threading.Thread(target=self.show_hint, args=(combo,), daemon=True).start()
                return
            self.hint_timer = threading.Timer(HINT_DELAY, self._hint_due, args=(combo,))
            self.hint_timer.daemon = True
            self.hint_timer.start()

    def _hint_due(self, combo):
        with self.hint_lock:
            self.hint_timer = None
            self.hint_combo = combo
        self.show_hint(combo)

    def show_hint(self, combo):
        with self.hint_send_lock:
            if self.kb and self.hint_combo == combo:
                self._send_hint(combo)

    def _send_hint(self, combo):
        keys = self.shortcut_cache.keys_for(self.front_pid, combo)
        lit = set(keys)
        physical = dict(shortcuts.MODIFIER_KEYS)
        if self.settings["swap_alt_win"]:  # ⌘ is on the Alt keys, ⌥ on the Win keys
            physical["cmd"], physical["opt"] = physical["opt"], physical["cmd"]
        for mod in combo:
            for name in physical[mod]:
                lit.update(rgb.resolve_keys(name))
        self.hint_keys = lit
        try:
            self.kb.send_feature(rgb.build_direct_packet(self._lit_frame(time.monotonic())))
        except (OSError, AttributeError):
            pass

    def end_hint(self):
        with self.hint_send_lock:
            if self.kb and self.hint_combo is None:
                self._send_restore()

    def _send_restore(self):
        try:
            self.hint_keys = set()
            if self.settings["lighting"] == "onboard":
                self.kb.write(rgb.build_onboard_packet())
            else:
                self.kb.send_feature(rgb.build_direct_packet(self._lit_frame(time.monotonic())))
        except (OSError, AttributeError):
            pass

    # --- key glow: pressed keys light up white, then fade back --------------
    def base_frame(self):
        """The chosen lighting (colors.json), re-read only when it changes."""
        try:
            mtime = rgb.state_path().stat().st_mtime_ns
        except FileNotFoundError:
            mtime = None
        if self._base[0] != mtime or self._base[1] is None:
            self._base = (mtime, rgb.full_frame(rgb.load_state()))
        return self._base[1]

    def _lit_frame(self, now):
        """Chosen lighting + red shortcut hints + white key glow."""
        frame = dict(self.base_frame())
        for code in self.hint_keys:
            frame[code] = HINT_COLOUR
        with self.glow_lock:
            glow = dict(self.glow)
        for code, released in glow.items():
            if code not in frame:
                continue
            k = 1.0 if released is None else max(0.0, 1.0 - (now - released) / GLOW_FADE)
            frame[code] = tuple(round(c + (w - c) * k) for c, w in zip(frame[code], GLOW_COLOUR))
        return frame

    def on_apex_key(self, usage, down):
        """Every Apex key press/release (HID thread). Only the key code is kept, briefly."""
        if not self.settings["key_glow"] or self.settings["lighting"] == "onboard" or self.dark:
            return
        with self.glow_lock:
            if down:
                self.glow[usage] = None
            elif usage in self.glow:
                self.glow[usage] = time.monotonic()
        self.glow_evt.set()

    def _glow_loop(self):
        while True:
            self.glow_evt.wait()
            self.glow_evt.clear()
            while True:
                now = time.monotonic()
                with self.hint_send_lock:
                    if self.kb and not self.dark:
                        try:
                            self.kb.send_feature(rgb.build_direct_packet(self._lit_frame(now)))
                        except (OSError, AttributeError):
                            pass
                with self.glow_lock:  # forget keys that finished fading
                    for code, released in list(self.glow.items()):
                        if released is not None and now - released >= GLOW_FADE:
                            del self.glow[code]
                    if not self.glow:
                        break
                    animating = any(r is not None for r in self.glow.values())
                if animating:
                    time.sleep(1 / GLOW_FPS)
                else:  # only held keys: nothing changes until the next press/release
                    self.glow_evt.wait()
                    self.glow_evt.clear()
            # all keys have faded: send the plain lighting once more
            with self.hint_send_lock:
                if self.kb and not self.dark and self.settings["lighting"] != "onboard":
                    try:
                        self.kb.send_feature(rgb.build_direct_packet(self._lit_frame(time.monotonic())))
                    except (OSError, AttributeError):
                        pass

    def hand_back_lighting(self, _):
        self.settings["lighting"] = "onboard"
        self.save_settings()
        self.refresh_checks()
        if self.kb:
            try:
                self.kb.write(rgb.build_onboard_packet())
            except OSError:
                self.drop_device()

    def toggle_alerts(self, _):
        self.settings["meeting_alerts"] = not self.settings["meeting_alerts"]
        self.save_settings()
        self.refresh_checks()

    def update_ax_item(self):
        self.ax_item.title = "⚠︎ Needs Accessibility permission (click to fix)"
        self.ax_item._menuitem.setHidden_(bool(self.button.tap))

    def open_ax_settings(self, _):
        MediaButton.accessibility_ok(prompt=True)
        subprocess.run(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"])

    def toggle_button(self, _):
        self.settings["button_cycle"] = not self.settings["button_cycle"]
        self.button.enabled = self.settings["button_cycle"]
        self.save_settings()
        self.refresh_checks()

    def cycle_screen(self):
        """Called (from a background thread) on a double-tap of the media button."""
        alert = self.current_alert(time.time())
        if alert:  # a double-tap during a meeting alert dismisses it
            self.dismissed.add(cal.event_key(alert))
            return
        cur = self.settings["mode"]
        nxt = BUTTON_CYCLE[(BUTTON_CYCLE.index(cur) + 1) % len(BUTTON_CYCLE)] if cur in BUTTON_CYCLE else BUTTON_CYCLE[0]
        self.settings["mode"] = nxt
        self.save_settings()
        label = dict(MODES)[nxt].split(" (")[0]
        self.flash = (label, time.time() + FLASH_SECONDS)
        self.checks_dirty = True

    def set_mode(self, item):
        self.settings["mode"] = item._mode
        self.save_settings()
        self.refresh_checks()

    def toggle_glow(self, _):
        self.settings["key_glow"] = not self.settings["key_glow"]
        self.save_settings()
        self.refresh_checks()

    def toggle_sleep(self, _):
        self.settings["sleep_with_display"] = not self.settings["sleep_with_display"]
        self.save_settings()
        self.refresh_checks()

    def toggle_restore(self, _):
        self.settings["restore_lighting"] = not self.settings["restore_lighting"]
        self.save_settings()
        self.refresh_checks()

    def toggle_login(self, _):
        if LAUNCH_AGENT.exists():
            LAUNCH_AGENT.unlink()
        else:
            LAUNCH_AGENT.parent.mkdir(parents=True, exist_ok=True)
            with LAUNCH_AGENT.open("wb") as f:
                plistlib.dump({
                    "Label": "com.apex5.menubar",
                    "ProgramArguments": login_command(),
                    "RunAtLoad": True,
                    "ProcessType": "Interactive",
                    "StandardErrorPath": str(settings_path().with_name("menubar.log")),
                }, f)
        self.refresh_checks()

    def quit(self, _):
        if self.kb:
            try:
                self.kb.send_feature(image_to_report(blank()))
            except OSError:
                pass
        rumps.quit_application()

    # --- device ------------------------------------------------------------
    def set_status(self, text):
        if self.status_item.title != text:
            self.status_item.title = text

    def drop_device(self):
        if self.kb:
            try:
                self.kb.__exit__(None, None, None)
            except Exception:
                pass
        self.kb = None
        self.last_frame = None

    def ensure_device(self, now):
        if self.kb:
            return True
        if now - self.last_open_attempt < REOPEN_EVERY:
            return False
        self.last_open_attempt = now
        try:
            self.kb = Apex5().__enter__()
        except DeviceNotFound as e:
            if self.status_item.title != "Keyboard: not connected":
                logging.getLogger("apex5.app").info("keyboard: %s", e)
            self.set_status("Keyboard: not connected")
            return False
        logging.getLogger("apex5.app").info("keyboard connected: %s", self.kb.model.name)
        threading.Thread(target=keyswap.apply, args=(self.settings["swap_alt_win"],), daemon=True).start()
        m = self.kb.model
        self.set_status(f"{m.name}: connected" + ("" if m.tested else " (untested model)"))
        if self.dark:
            self.send_dark()  # reconnected while asleep (e.g. after a system wake): stay off
        else:
            self.restore_lighting()
        return True

    # --- sleep ---------------------------------------------------------------
    @staticmethod
    def display_asleep():
        return bool(Quartz.CGDisplayIsAsleep(Quartz.CGMainDisplayID()))

    def send_dark(self):
        """Blank the OLED and turn every key off."""
        if not self.kb:
            return
        with self.hint_send_lock:
            try:
                self.kb.send_feature(image_to_report(blank()))
                self.kb.send_feature(rgb.build_direct_packet({code: (0, 0, 0) for _n, code, _a in rgb.KEYS}))
            except OSError:
                self.drop_device()
        self.last_frame = None

    def go_dark(self, why):
        if self.dark or not self.settings["sleep_with_display"]:
            return
        logging.getLogger("apex5.app").info("keyboard off (%s)", why)
        self.dark = True
        self.send_dark()

    def wake_up(self):
        if not self.dark:
            return
        logging.getLogger("apex5.app").info("keyboard on (display awake)")
        self.dark = False
        self.last_frame = None  # the next tick redraws the OLED
        with self.hint_send_lock:
            if self.kb:
                self._send_restore()

    def restore_lighting(self, force=False):
        if not (force or self.settings["restore_lighting"]):
            return
        if self.settings["lighting"] == "onboard" and not force:
            return
        if not rgb.state_path().exists() or not self.kb:
            return
        try:
            self.kb.send_feature(rgb.build_direct_packet(rgb.full_frame(rgb.load_state())))
        except OSError:
            self.drop_device()

    # --- data --------------------------------------------------------------
    def poll_nowplaying(self):
        while True:
            if self.settings["mode"] in ("nowplaying", "cycle"):
                try:
                    self.np_info = nowplaying.current()
                except Exception:
                    self.np_info = None
            time.sleep(NOWPLAYING_POLL)

    def sample_cpu(self, now):
        if now - self.last_cpu_sample >= 1.0:
            self.last_cpu_sample = now
            self.cpu.append(psutil.cpu_percent(None))

    # --- render loop -------------------------------------------------------
    def current_alert(self, now):
        if not self.settings["meeting_alerts"] or self.settings["mode"] == "off":
            return None
        e = cal.alert_event(self.cal.events, now)
        return e if e and cal.event_key(e) not in self.dismissed else None

    def render(self, now):
        if self.flash and now < self.flash[1]:
            return screens.message(self.flash[0])
        if self.vol_overlay and now < self.vol_overlay[2]:
            return screens.volume_overlay(self.vol_overlay[0], self.vol_overlay[1])
        alert = self.current_alert(now)
        if alert:
            return screens.meeting_alert(alert, cal.when_text(alert, "upcoming", now), now)
        mode = self.settings["mode"]
        info = self.np_info
        has_music = bool(info and info.get("state") in ("playing", "paused"))
        if mode == "cycle":
            screens_avail = ["clock"] + (["nowplaying"] if info and info["state"] == "playing" else []) + (["calendar"] if cal.next_event(self.cal.events, now)[0] else []) + (["weather"] if self.weather.current else []) + ["system"]
            mode = screens_avail[int(now // CYCLE_SECONDS) % len(screens_avail)]
        if mode == "off":
            return blank()
        if mode == "nowplaying" and has_music:
            return screens.now_playing(info, now)
        if mode == "calendar":
            e, kind = cal.next_event(self.cal.events, now)
            return screens.next_event(e, cal.when_text(e, kind, now) if e else "", now)
        if mode == "weather":
            return screens.weather(self.weather.current, "°", now)
        if mode == "system":
            return screens.system(list(self.cpu), psutil.virtual_memory().percent)
        return screens.clock(now)

    def tick(self, _):
        now = time.time()
        self.sample_cpu(now)
        if self.checks_dirty:
            self.checks_dirty = False
            self.refresh_checks()
        if int(now) % 5 == 0:
            self.update_cal_item()
        self.watch_front_app()
        if not self.button.tap and now - self.last_ax_try > AX_RETRY:
            self.last_ax_try = now
            self.button.start_tap()  # starts working as soon as permission is granted
            self.update_ax_item()
        if not self.ensure_device(now):
            return
        if self.display_asleep() and self.settings["sleep_with_display"]:
            self.go_dark("display asleep")
            return
        self.wake_up()
        frame = image_to_report(self.render(now))
        if frame == self.last_frame:
            return
        try:
            self.kb.send_feature(frame)
            self.last_frame = frame
        except OSError:
            self.set_status("Keyboard: reconnecting…")
            self.drop_device()


_APP = None


class ColourTarget(NSObject):
    """Receives live updates from the macOS colour picker."""

    def initWithApp_(self, app):
        self = objc.super(ColourTarget, self).init()
        if self is not None:
            self.app = app
        return self

    def colourChanged_(self, panel):
        self.app.custom_colour_changed(panel.color())


def login_command():
    """How launchd should start us: the Apex.app executable if we are it, else Python."""
    from Foundation import NSBundle
    bundle = NSBundle.mainBundle()
    if bundle.bundleIdentifier() == "com.apex5.menubar":
        return [bundle.executablePath()]
    return [sys.executable, "-m", "apex5.app"]


def in_bundle_with_calendar_permission():
    from Foundation import NSBundle
    return bool(NSBundle.mainBundle().objectForInfoDictionaryKey_("NSCalendarsFullAccessUsageDescription"))


@rumps.events.on_sleep
def _on_sleep():
    if _APP:
        _APP.go_dark("Mac going to sleep")  # USB stays powered while asleep, so switch it off first
        _APP.drop_device()


@rumps.events.on_wake
def _on_wake():
    if _APP:
        _APP.drop_device()
        _APP.last_open_attempt = 0.0  # reopen (and restore lighting) on next tick


def main():
    global _APP
    import logging
    log_path = settings_path().with_name("menubar.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=log_path, level=logging.INFO,
                        format="%(asctime)s.%(msecs)03d %(name)s %(message)s", datefmt="%H:%M:%S")
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    _APP = ApexApp()
    _APP.run()


if __name__ == "__main__":
    main()
