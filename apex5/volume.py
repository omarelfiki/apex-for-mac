"""System output volume and mute, read directly from CoreAudio (well under 1 ms).

Returns None when the current output device has no software volume (some
HDMI/USB outputs), in which case the overlay is simply not shown.
"""
import ctypes
import ctypes.util

_ca = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreAudio"))
_at = ctypes.cdll.LoadLibrary(ctypes.util.find_library("AudioToolbox"))


def _fourcc(s):
    return int.from_bytes(s.encode(), "big")


class _Addr(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]


SYSTEM_OBJECT = 1
GLOBAL, OUTPUT = _fourcc("glob"), _fourcc("outp")
DEFAULT_OUTPUT = _fourcc("dOut")
VIRTUAL_MAIN_VOLUME = _fourcc("vmvc")
MUTE = _fourcc("mute")

for fn in (_ca.AudioObjectGetPropertyData, _at.AudioHardwareServiceGetPropertyData):
    fn.restype = ctypes.c_int32
    fn.argtypes = [ctypes.c_uint32, ctypes.POINTER(_Addr), ctypes.c_uint32, ctypes.c_void_p,
                   ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]


def _get(fn, obj, selector, scope, ctype):
    out = ctype()
    size = ctypes.c_uint32(ctypes.sizeof(out))
    addr = _Addr(selector, scope, 0)
    if fn(obj, ctypes.byref(addr), 0, None, ctypes.byref(size), ctypes.byref(out)) != 0:
        return None
    return out.value


def current():
    """(volume 0-100, muted) or None."""
    dev = _get(_ca.AudioObjectGetPropertyData, SYSTEM_OBJECT, DEFAULT_OUTPUT, GLOBAL, ctypes.c_uint32)
    if not dev:
        return None
    vol = _get(_at.AudioHardwareServiceGetPropertyData, dev, VIRTUAL_MAIN_VOLUME, OUTPUT, ctypes.c_float)
    if vol is None:
        return None
    muted = _get(_ca.AudioObjectGetPropertyData, dev, MUTE, OUTPUT, ctypes.c_uint32)
    return round(vol * 100), bool(muted)
