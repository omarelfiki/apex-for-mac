"""Swap Alt and Win on the Apex keyboard only, so the key next to space is ⌘ (Mac order).

Uses hidutil's per-device UserKeyMapping (no admin rights needed). macOS
forgets it when the keyboard is unplugged or the Mac restarts, so the app
reapplies it whenever it (re)connects to the keyboard.
"""
import json
import logging
import subprocess

from .device import SUPPORTED_PIDS, VID

log = logging.getLogger("apex5.keyswap")

_KB = 0x700000000
_SWAP = [
    (0xE2, 0xE3), (0xE3, 0xE2),  # left Alt <-> left Win
    (0xE6, 0xE7), (0xE7, 0xE6),  # right Alt <-> right Win
]


def apply(swap: bool):
    mapping = [{"HIDKeyboardModifierMappingSrc": _KB | s, "HIDKeyboardModifierMappingDst": _KB | d}
               for s, d in _SWAP] if swap else []
    ok = True
    for pid in SUPPORTED_PIDS:  # hidutil ignores the ones that aren't plugged in
        r = subprocess.run(["hidutil", "property", "--matching", json.dumps({"VendorID": VID, "ProductID": pid}),
                            "--set", json.dumps({"UserKeyMapping": mapping})], capture_output=True, text=True)
        ok = ok and r.returncode == 0
    log.info("alt/win swap=%s ok=%s", swap, ok)
    return ok
