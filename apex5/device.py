"""Finding and talking to the Apex 5's control interface.

Interface 1 (usage page 0xFFC0) carries both OLED frames and RGB packets.
Opening it does not need macOS Input Monitoring permission; the keyboard
interfaces (0 and 2) do, and we never touch them.
"""
import threading

import hid

VID = 0x1038
APEX5_PID = 0x161C
CONTROL_INTERFACE = 1


class DeviceNotFound(RuntimeError):
    pass


def find_control_path():
    for d in hid.enumerate(VID, APEX5_PID):
        if d["interface_number"] == CONTROL_INTERFACE:
            return d["path"]
    raise DeviceNotFound("SteelSeries Apex 5 not found (is it plugged in? is SteelSeries GG running?)")


class Apex5:
    """Context manager around the control interface.

    with Apex5() as kb:
        kb.send_feature(...)
    """

    def __init__(self):
        self._dev = None
        self._lock = threading.Lock()  # the app sends from several threads

    def __enter__(self):
        self._dev = hid.device()
        try:
            self._dev.open_path(find_control_path())
        except OSError as e:
            raise DeviceNotFound(f"could not open the Apex 5 control interface: {e}") from e
        return self

    def __exit__(self, *exc):
        self._dev.close()
        self._dev = None

    def send_feature(self, data: bytes) -> int:
        with self._lock:
            n = self._dev.send_feature_report(data)
        if n < 0:
            raise OSError("send_feature_report failed")
        return n

    def write(self, data: bytes) -> int:
        with self._lock:
            n = self._dev.write(data)
        if n < 0:
            raise OSError("hid write failed")
        return n
