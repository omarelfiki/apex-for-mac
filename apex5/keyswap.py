"""Swap Alt and Win on the Apex 5 only, so the key next to space is ⌘ (Mac order).

Uses hidutil's per-device UserKeyMapping (no admin rights needed). macOS
forgets it when the keyboard is unplugged or the Mac restarts, so the app
reapplies it whenever it (re)connects to the keyboard.
"""
import json
import logging
import subprocess

from .device import APEX5_PID, VID

log = logging.getLogger("apex5.keyswap")

_MATCH = json.dumps({"VendorID": VID, "ProductID": APEX5_PID})
_KB = 0x700000000
_SWAP = [
    (0xE2, 0xE3), (0xE3, 0xE2),  # left Alt <-> left Win
    (0xE6, 0xE7), (0xE7, 0xE6),  # right Alt <-> right Win
]


def apply(swap: bool):
    mapping = [{"HIDKeyboardModifierMappingSrc": _KB | s, "HIDKeyboardModifierMappingDst": _KB | d}
               for s, d in _SWAP] if swap else []
    r = subprocess.run(["hidutil", "property", "--matching", _MATCH, "--set",
                        json.dumps({"UserKeyMapping": mapping})], capture_output=True, text=True)
    log.info("alt/win swap=%s rc=%s", swap, r.returncode)
    return r.returncode == 0
