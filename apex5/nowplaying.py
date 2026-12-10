"""What's playing, read from Music.app and Spotify via AppleScript.

macOS 15.4+ blocks third-party access to the system-wide MediaRemote
"Now Playing" API, so we ask the two big players directly. Only apps that
are already running are queried (AppleScript `tell` would launch them).
The first query triggers a macOS Automation prompt ("... wants to control
Music"); allow it once.
"""
import subprocess
import time

from AppKit import NSWorkspace

SEP = "\x1f"

PLAYERS = {
    # bundle id: (app name, duration unit divisor)
    "com.spotify.client": ("Spotify", 1000.0),  # Spotify reports duration in ms
    "com.apple.Music": ("Music", 1.0),
}

SCRIPT = """
tell application "{app}"
    set s to player state as text
    if s is "stopped" then return "stopped"
    set t to current track
    return s & "{sep}" & (name of t) & "{sep}" & (artist of t) & "{sep}" & ((duration of t) as text) & "{sep}" & ((player position) as text)
end tell
"""


def _num(s):
    try:
        return float(s.strip().replace(",", "."))  # some locales use a decimal comma
    except ValueError:
        return 0.0


def _running_bundle_ids():
    return {a.bundleIdentifier() for a in NSWorkspace.sharedWorkspace().runningApplications()}


def query_app(app, divisor):
    out = subprocess.run(
        ["osascript", "-e", SCRIPT.format(app=app, sep=SEP)],
        capture_output=True, text=True, timeout=3,
    )
    if out.returncode != 0:
        return None
    parts = out.stdout.rstrip("\n").split(SEP)
    if len(parts) != 5:
        return None
    state, title, artist, dur, pos = parts
    return {
        "source": app,
        "state": state,  # "playing" | "paused"
        "title": title,
        "artist": artist,
        "duration": _num(dur) / divisor,
        "position": _num(pos),
        "fetched_at": time.time(),
    }


def current():
    """Best current track: a playing app beats a paused one. None if nothing."""
    running = _running_bundle_ids()
    found = []
    for bundle, (app, divisor) in PLAYERS.items():
        if bundle in running:
            try:
                info = query_app(app, divisor)
            except subprocess.TimeoutExpired:
                info = None
            if info:
                found.append(info)
    if not found:
        return None
    found.sort(key=lambda i: i["state"] != "playing")
    return found[0]
