"""Finding and talking to the keyboard's control interface.

On the supported Apex models, interface 1 (usage page 0xFFC0) carries both
OLED frames and RGB packets, using the "legacy" OLED format from apex-tux and
OpenRGB's Gen 1 direct-colour packet.
"""
import threading
from dataclasses import dataclass

import hid

VID = 0x1038
CONTROL_INTERFACE = 1


@dataclass(frozen=True)
class Model:
    pid: int
    name: str
    tkl: bool = False      # no number pad
    tested: bool = False   # confirmed on real hardware by this project


# Models that share the legacy OLED format and Gen 1 RGB packet.
# Only the Apex 5 has been tested; the others are expected to work (same
# protocol per apex-tux / OpenRGB) and reports are welcome.
MODELS = {
    0x161C: Model(0x161C, "Apex 5", tested=True),
    0x1612: Model(0x1612, "Apex 7"),
    0x1618: Model(0x1618, "Apex 7 TKL", tkl=True),
    0x1610: Model(0x1610, "Apex Pro"),
    0x1614: Model(0x1614, "Apex Pro TKL", tkl=True),
}
APEX5_PID = 0x161C  # kept for older imports
SUPPORTED_PIDS = tuple(MODELS)


class DeviceNotFound(RuntimeError):
    pass


def find_control():
    """(hid path, Model) of the first supported keyboard plugged in."""
    for d in hid.enumerate(VID, 0):
        model = MODELS.get(d["product_id"])
        if model and d["interface_number"] == CONTROL_INTERFACE:
            return d["path"], model
    raise DeviceNotFound("no supported SteelSeries Apex keyboard found "
                         "(is it plugged in? is SteelSeries GG running?)")


def find_control_path():
    return find_control()[0]


class Apex5:
    """Context manager around the control interface (any supported model).

    with Apex5() as kb:
        kb.send_feature(...)
    """

    def __init__(self):
        self.model = None
        self._dev = None
        self._lock = threading.Lock()  # the app sends from several threads

    def __enter__(self):
        path, self.model = find_control()
        self._dev = hid.device()
        try:
            self._dev.open_path(path)
        except OSError as e:
            raise DeviceNotFound(f"could not open the {self.model.name} control interface: {e}") from e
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


Keyboard = Apex5  # model-neutral name
