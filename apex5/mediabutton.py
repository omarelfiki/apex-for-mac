"""The Apex 5's white media button: double-tap = change OLED screen.

The keyboard's firmware does its own multi-tap detection on that button:
one press sends Play/Pause (HID 0x0C/0xCD), a double press sends Next Track
(0x0C/0xB5). So we leave Play/Pause alone and repurpose the Apex's Next
Track:

1. An IOHIDManager (opened *non-exclusively*, so macOS still gets every key)
   watches the Apex's consumer-control interface and records when Next
   Track goes down. That tells an Apex press apart from the Mac's own keys,
   AirPods, etc.
2. A CGEventTap sees the system Next Track media-key event. If the Apex
   reported one just now, the event is swallowed and on_double_tap() runs.

The event tap needs Accessibility permission. Without it nothing is
swallowed and the button keeps its normal behaviour.
"""
import ctypes
import ctypes.util
import logging
import threading
import time

import objc
import Quartz
from AppKit import NSEvent
from ApplicationServices import AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt
from Foundation import NSArray, NSDictionary

from .device import SUPPORTED_PIDS, VID

log = logging.getLogger("apex5.button")

APEX_MATCH_WINDOW = 0.15   # system event must follow an Apex press within this
APEX_WAIT = 0.05           # how long the tap may wait for the HID report to land
NX_SYSDEFINED = 14
NX_SUBTYPE_AUX_CONTROL = 8
NX_KEYTYPE_NEXT = 17
HID_SCAN_NEXT = 0xB5
HID_VOLUME_KEYS = {0xE2, 0xE9, 0xEA}  # mute, volume up, volume down (the roller)
KEY_DOWN, KEY_UP = 0x0A, 0x0B

# --- IOKit via ctypes ---------------------------------------------------------
_iokit = ctypes.cdll.LoadLibrary(ctypes.util.find_library("IOKit"))
_cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
_vp = ctypes.c_void_p

_iokit.IOHIDManagerCreate.restype = _vp
_iokit.IOHIDManagerCreate.argtypes = [_vp, ctypes.c_uint32]
_iokit.IOHIDManagerSetDeviceMatching.argtypes = [_vp, _vp]
_iokit.IOHIDManagerSetDeviceMatchingMultiple.argtypes = [_vp, _vp]
_iokit.IOHIDManagerOpen.restype = ctypes.c_int32
_iokit.IOHIDManagerOpen.argtypes = [_vp, ctypes.c_uint32]
_iokit.IOHIDManagerScheduleWithRunLoop.argtypes = [_vp, _vp, _vp]
_INPUT_CB = ctypes.CFUNCTYPE(None, _vp, ctypes.c_int32, _vp, _vp)
_iokit.IOHIDManagerRegisterInputValueCallback.argtypes = [_vp, _INPUT_CB, _vp]
_iokit.IOHIDValueGetElement.restype = _vp
_iokit.IOHIDValueGetElement.argtypes = [_vp]
_iokit.IOHIDValueGetIntegerValue.restype = ctypes.c_long
_iokit.IOHIDValueGetIntegerValue.argtypes = [_vp]
_iokit.IOHIDElementGetUsagePage.restype = ctypes.c_uint32
_iokit.IOHIDElementGetUsagePage.argtypes = [_vp]
_iokit.IOHIDElementGetUsage.restype = ctypes.c_uint32
_iokit.IOHIDElementGetUsage.argtypes = [_vp]
_iokit.IOHIDRequestAccess.restype = ctypes.c_bool
_iokit.IOHIDRequestAccess.argtypes = [ctypes.c_uint32]
_cf.CFRunLoopGetCurrent.restype = _vp
K_IOHID_REQUEST_LISTEN = 1  # kIOHIDRequestTypeListenEvent -> Input Monitoring
K_IORETURN_NOT_PERMITTED = 0xE00002E2
_cf.CFRunLoopRun.restype = None
_kCFRunLoopDefaultMode = _vp.in_dll(_cf, "kCFRunLoopDefaultMode")


class MediaButton:
    def __init__(self, on_double_tap, on_volume_key=None, on_flags=None, on_key=None):
        self.on_key = on_key  # (keycode, is_down, is_repeat) -> True to swallow the key
        self.on_double_tap = on_double_tap
        self.on_flags = on_flags  # modifier keys changed: called with CGEventFlags
        self.on_volume_key = on_volume_key
        self.enabled = True
        self.hid_ok = False
        self.tap = None
        self._apex_down_at = 0.0
        self._apex_down_evt = threading.Event()
        self._swallowing = False
        self.watch_usages = set()   # keyboard-page usages to timestamp (keys we may take over)
        self.on_apex_key = None     # (usage, is_down) for every Apex key; used for lighting only, never logged
        self._key_down_at = {}
        self._key_evt = threading.Event()
        self._cb = _INPUT_CB(self._on_hid_value)  # keep a reference alive

    # --- 1. Apex HID watcher (own thread + run loop) -------------------------
    def start_hid(self):
        threading.Thread(target=self._hid_thread, daemon=True).start()

    def _hid_thread(self):
        mgr = _iokit.IOHIDManagerCreate(None, 0)
        match = NSArray.arrayWithArray_([
            {"VendorID": VID, "ProductID": pid, "PrimaryUsagePage": page, "PrimaryUsage": usage}
            for pid in SUPPORTED_PIDS
            # consumer controls (media button + volume roller), and the keyboard itself
            # (to tell an Apex nav-key press from the Mac's own Fn+arrow etc.)
            for page, usage in ((0x0C, 0x01), (0x01, 0x06))
        ])
        _iokit.IOHIDManagerSetDeviceMatchingMultiple(mgr, objc.pyobjc_id(match))
        _iokit.IOHIDManagerRegisterInputValueCallback(mgr, self._cb, None)
        _iokit.IOHIDManagerScheduleWithRunLoop(mgr, _cf.CFRunLoopGetCurrent(), _kCFRunLoopDefaultMode)
        asked = False
        while True:
            rc = _iokit.IOHIDManagerOpen(mgr, 0) & 0xFFFFFFFF  # 0 = shared, not seized
            self.hid_ok = rc == 0
            log.info("HID manager open rc=0x%x", rc)
            if rc != K_IORETURN_NOT_PERMITTED:
                break
            if not asked:  # shows the macOS Input Monitoring dialog once
                _iokit.IOHIDRequestAccess(K_IOHID_REQUEST_LISTEN)
                asked = True
            time.sleep(3)
        self._match = match  # keep alive
        _cf.CFRunLoopRun()

    def _on_hid_value(self, _ctx, _result, _sender, value):
        el = _iokit.IOHIDValueGetElement(value)
        page = _iokit.IOHIDElementGetUsagePage(el)
        if page == 0x07:  # keyboard
            usage = _iokit.IOHIDElementGetUsage(el)
            down = bool(_iokit.IOHIDValueGetIntegerValue(value))
            if self.on_apex_key and 0x04 <= usage <= 0xE7:
                try:
                    self.on_apex_key(usage, down)
                except Exception:
                    log.exception("key light handler failed")
            if usage in self.watch_usages and down:
                self._key_down_at[usage] = time.monotonic()
                self._key_evt.set()
            return
        if page != 0x0C or not _iokit.IOHIDValueGetIntegerValue(value):
            return
        usage = _iokit.IOHIDElementGetUsage(el)
        if usage == HID_SCAN_NEXT:
            self._apex_down_at = time.monotonic()
            self._apex_down_evt.set()
        elif usage in HID_VOLUME_KEYS and self.on_volume_key:
            self.on_volume_key()

    # --- 2. Event tap --------------------------------------------------------
    @staticmethod
    def accessibility_ok(prompt=False):
        return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: prompt}))

    def start_tap(self):
        """Install the tap on the main run loop. False if not permitted yet."""
        if self.tap:
            return True
        tap = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionDefault,
            Quartz.CGEventMaskBit(NX_SYSDEFINED) | Quartz.CGEventMaskBit(Quartz.kCGEventFlagsChanged)
            | Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown) | Quartz.CGEventMaskBit(Quartz.kCGEventKeyUp),
            self._on_event, None,
        )
        if not tap:
            return False
        src = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
        Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetMain(), src, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(tap, True)
        self.tap, self._src = tap, src
        log.info("event tap installed")
        return True

    def key_from_apex(self, usage):
        """True if the Apex itself just reported this keyboard usage going down."""
        recent = lambda: time.monotonic() - self._key_down_at.get(usage, 0.0) <= APEX_MATCH_WINDOW
        if recent():
            return True
        self._key_evt.clear()
        self._key_evt.wait(APEX_WAIT)
        return recent()

    def _from_apex(self):
        if time.monotonic() - self._apex_down_at <= APEX_MATCH_WINDOW:
            return True
        # The system event can beat our HID callback by a hair; wait briefly.
        self._apex_down_evt.clear()
        self._apex_down_evt.wait(APEX_WAIT)
        return time.monotonic() - self._apex_down_at <= APEX_MATCH_WINDOW

    def _on_event(self, _proxy, etype, event, _refcon):
        if etype in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            Quartz.CGEventTapEnable(self.tap, True)
            return event
        if etype in (Quartz.kCGEventKeyDown, Quartz.kCGEventKeyUp):
            if self.on_key:
                code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
                repeat = bool(Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventAutorepeat))
                try:
                    if self.on_key(code, etype == Quartz.kCGEventKeyDown, repeat):
                        return None
                except Exception:
                    log.exception("key handler failed")
            return event
        if etype == Quartz.kCGEventFlagsChanged:
            if self.on_flags:
                try:
                    self.on_flags(Quartz.CGEventGetFlags(event))
                except Exception:
                    log.exception("modifier handler failed")
            return event
        if not self.enabled:
            return event
        try:
            ev = NSEvent.eventWithCGEvent_(event)
            if ev.subtype() != NX_SUBTYPE_AUX_CONTROL:
                return event
            data1 = ev.data1()
        except Exception:
            return event
        if (data1 >> 16) & 0xFFFF != NX_KEYTYPE_NEXT:
            return event
        state = (data1 >> 8) & 0xFF

        if state == KEY_DOWN:
            if self._swallowing and data1 & 0x1:  # auto-repeat of a press we took
                return None
            self._swallowing = self._from_apex()
            if not self._swallowing:
                return event
            log.info("Apex double-tap -> change screen")
            threading.Thread(target=self.on_double_tap, daemon=True).start()
            return None
        if state == KEY_UP and self._swallowing:
            self._swallowing = False
            return None
        return event
