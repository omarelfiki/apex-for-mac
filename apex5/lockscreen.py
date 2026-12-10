"""Lock the Mac, as Apple menu > Lock Screen does."""
import ctypes
import logging

import Quartz

log = logging.getLogger("apex5.lock")

def lock():
    try:
        login = ctypes.CDLL("/System/Library/PrivateFrameworks/login.framework/Versions/Current/login")
        login.SACLockScreenImmediate.restype = ctypes.c_int
        rc = login.SACLockScreenImmediate()
        log.info("locked (SACLockScreenImmediate rc=%s)", rc)
        if rc == 0:
            return
    except (OSError, AttributeError) as e:
        log.info("SACLockScreenImmediate unavailable: %s", e)
    # Fallback: the standard Lock Screen shortcut, ⌃⌘Q.
    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, 0x0C, down)  # Q
        Quartz.CGEventSetFlags(ev, Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskCommand)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
    log.info("locked via ⌃⌘Q")
