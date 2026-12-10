# Apex for macOS

Control a **SteelSeries Apex 5** (and, untested, Apex 7 / Apex Pro) keyboard on macOS without SteelSeries GG: per-key RGB lighting, the 128×40 OLED screen, and the extra keys. It's a small Python package with an `apex` command and a menu-bar app, **Apex.app**.

![icon](assets/icon.png)

## Requirements

|                              |                                                                                                                                                   |
|------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| **Keyboard**                 | SteelSeries Apex 5, connected by USB. Apex 7 / 7 TKL / Pro / Pro TKL (original) should also work; see [Supported keyboards](#supported-keyboards) |
| **Mac**                      | macOS 14 or later, Apple Silicon (built and tested on macOS 27)                                                                                   |
| **Python**                   | 3.10+ *framework build* (Homebrew `python@3.x` or python.org). Apex.app embeds it, so Python from conda/pyenv won't work for the app              |
| **Xcode Command Line Tools** | `xcode-select --install`. Needed for `clang` and `codesign` when building Apex.app                                                                |
| **SteelSeries GG**           | Should be **quit**. It controls the same interface and the two will conflict                                                                      |

Python dependencies (installed for you): `hidapi`, `pillow`, `rumps`, `psutil`, and PyObjC (`Quartz`, `ApplicationServices`, `EventKit`).

### macOS permissions (Apex.app asks for these on first launch)

| Permission | Used for |
|---|---|
| **Accessibility** | Media-button double-tap, shortcut hints, spare-key actions, Alt/Win swap hints |
| **Input Monitoring** | Telling the Apex's keys apart from your Mac's own keyboard |
| **Calendars** | Next-event screen and meeting alerts |
| **Automation → Music / Spotify** | Now Playing |

The `apex` command line on its own needs no permissions.

## Supported keyboards

| Model | USB ID | Status |
|---|---|---|
| Apex 5 | `1038:161C` | ✅ Tested |
| Apex 7 | `1038:1612` | Untested, same protocol |
| Apex 7 TKL | `1038:1618` | Untested, same protocol |
| Apex Pro (original) | `1038:1610` | Untested, same protocol |
| Apex Pro TKL (original) | `1038:1614` | Untested, same protocol |

The untested models use the same OLED and RGB protocols as the Apex 5, according to [apex-tux](https://github.com/not-jan/apex-tux) and [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB), so they are detected automatically. The menu shows "(untested model)" next to the name. If you have one, please open an issue saying what works: the media button and spare-key positions are the most likely to differ.

**Not supported:** Apex Pro Gen 3 and Apex Pro TKL Wireless (different OLED and RGB formats), Apex 9 (no OLED, different RGB packet), Apex 3 and other zone-lit boards. Pull requests welcome.

Run `apex devices` to see what's plugged in and whether it's recognised.

## Capabilities

### Lighting
- Per-key RGB: set every key, single keys, or groups (`wasd`, `arrows`, `fkeys`, `numpad`, …)
- Menu presets: solid colours, **Rainbow**, **Gaming** (WASD + arrows), Off, a **custom colour picker**, or hand control back to the keyboard's built-in lighting
- **Key glow**: keys light up white while pressed and fade back to their colour, on top of any preset. Only the key code is used, for the light; keystrokes are never logged or stored
- **Shortcut hints**: hold ⌘, ⌃ or ⌥ and the keys that complete a shortcut in the app in front light up red. The shortcuts are read from that app's menu bar
- The keyboard (lights and OLED) turns off when the display or Mac sleeps and comes back on wake. You can turn this off under Lighting
- Colours are sent again automatically after sleep or after unplugging the keyboard

### OLED screen
- **Now Playing** (Apple Music and Spotify): title, artist, progress bar. Long text scrolls
- **Clock**, **Next calendar event**, **Weather** (Open-Meteo, no account needed), **CPU / memory** graph
- **Meeting alerts**: a full-screen countdown 5 minutes before a meeting
- **Volume overlay** while turning the volume roller
- Any text or image from the command line (images are dithered to 1-bit)

### Keys
- **Media button**: tap = play/pause, double-tap = next OLED screen (or dismiss a meeting alert)
- **Spare keys**: Print Screen, Scroll Lock, Pause, Insert, Home, End, Page Up, Page Down and Delete can each run an action: lock screen, screenshot (⌘⇧3/4/5), Spotlight, Mission Control, App windows, Show desktop, emoji picker, mic mute, play/pause, next/previous track, display off, or **open any app**. The navigation keys are only taken over when pressed on the Apex, so Fn+arrows on a Mac keyboard keep working
- **Swap Alt and Win** so ⌘ sits next to the space bar, as on a Mac keyboard (this keyboard only)

## Quick start

```bash
git clone <this repo> apex5-mac && cd apex5-mac
python3 -m venv .venv
.venv/bin/pip install -e .
```

Try the command line:

```bash
.venv/bin/apex devices                 # is the keyboard found?
.venv/bin/apex color all 0040ff        # all keys blue
.venv/bin/apex color key wasd red      # WASD red, the rest unchanged
.venv/bin/apex oled "Hello"            # text on the OLED
.venv/bin/apex oled ~/Pictures/cat.png # an image, dithered
```

Install the menu-bar app:

```bash
.venv/bin/apex install-app             # builds ~/Applications/Apex.app
open ~/Applications/Apex.app
```

Grant the permissions macOS asks for. Then, from the keyboard icon in the menu bar:
1. **Screen ▸ Weather city…**: set your city
2. **Lighting ▸**: pick a preset
3. **Keys ▸**: choose what each spare key does
4. **Launch at login**: start Apex.app automatically

Optional: put `apex` on your PATH:

```bash
ln -s "$PWD/.venv/bin/apex" /opt/homebrew/bin/apex
```

## Command reference

```
apex color all <hex|name>          every key one colour (ff0000, f00, red, off, …)
apex color key <name...> <hex>     keys or groups; others keep their colour
apex color reset                   hand lighting back to the keyboard's profile
apex oled "<text>"                 auto-sized text ("\n" for a line break)
apex oled <image> [--no-dither] [--invert]
apex oled --clear
apex keys                          all key names, aliases and groups
apex devices                       the Apex's HID interfaces (troubleshooting)
apex menubar                       run the menu-bar app from the terminal
apex install-app                   build ~/Applications/Apex.app
```

## Notes

- **Lighting isn't saved to the keyboard.** Colours set by this tool stay until the keyboard loses power, by being unplugged or when the Mac restarts. After that, until Apex.app sets them again, the keyboard shows the lighting profile stored in it, usually SteelSeries' default. You'll see it at the login screen, before Apex.app starts, and on other computers. Writing a new profile into the keyboard's memory needs SteelSeries GG. **Lighting ▸ Keyboard's own lighting** (or `apex color reset`) switches back to that stored profile at any time.
- **Settings and logs** are in `~/.config/apex5/`: `app.json` (settings), `colors.json` (current key colours), `menubar.log`.
- **Code changes** in `apex5/` take effect when you quit and reopen Apex.app, with no rebuild. Rebuilding with `apex install-app` re-signs the app, and macOS may ask for its permissions again.
- **Weather** sends only the city name you enter, and its coordinates, to open-meteo.com. It updates every 15 minutes.
- **Protocols** come from [apex-tux](https://github.com/not-jan/apex-tux) (OLED) and [OpenRGB](https://gitlab.com/CalcProgrammer1/OpenRGB) (per-key RGB). Neither project is affiliated with SteelSeries, and neither is this one.

## Tests

```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest
```

## Contributing

Bug reports, reports from owners of untested models, and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE). Not affiliated with or endorsed by SteelSeries.
