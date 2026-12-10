# Contributing

Thanks for helping out! Bug reports, model reports and pull requests are all welcome.

## Reporting a bug

Please include:
- Your keyboard model and the output of `apex devices`
- Your macOS version and Mac (Apple Silicon or Intel)
- What you did, what you expected, and what happened
- The relevant lines from `~/.config/apex5/menubar.log` (if it's about Apex.app)

## Testing an untested keyboard

The Apex 7, Apex 7 TKL, Apex Pro and Apex Pro TKL should work, but nobody has confirmed it yet. If you own one, an issue with these answers is very useful:

1. Does `apex devices` mark it as `OLED + RGB`?
2. `apex oled "Hello"`: does the text show correctly?
3. `apex color all red`, then `apex color key wasd 00ff00`: do the right keys light up?
4. In Apex.app: does a double-tap on the media button change the screen? Does the volume roller show the overlay?
5. Do the spare keys (Print Screen, Scroll Lock, Pause, Insert, Home, End, Page Up, Page Down, Delete) run their actions?

Adding a **new model** usually means an entry in `MODELS` in [`apex5/device.py`](apex5/device.py). Only do this if it uses the same OLED format (128×40, 642-byte feature report `0x61` on interface 1) and the same RGB packet (`0x3A`). Models with other formats need new code in `oled.py` / `rgb.py`.

## Development setup

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest
```

- Quit SteelSeries GG while testing. It holds the same interface.
- Only one program can open the keyboard's control interface at a time. Quit Apex.app before running `apex` commands that send to the keyboard.
- Changes in `apex5/` take effect when you quit and reopen Apex.app. Run `apex install-app` only if you change the launcher or `Info.plist` (see `bundle.py`). Rebuilding re-signs the app, so macOS may ask for its permissions again.
- Logs: `~/.config/apex5/menubar.log`.

## Project layout

| File                                                 | What it does                                                          |
|------------------------------------------------------|-----------------------------------------------------------------------|
| `device.py`                                          | Finding and opening the keyboard; supported models                    |
| `oled.py`, `rgb.py`                                  | OLED frames and RGB packets                                           |
| `screens.py`                                         | Drawing each OLED screen                                              |
| `app.py`                                             | The menu-bar app                                                      |
| `mediabutton.py`                                     | Media button, volume roller and key events (IOHIDManager + event tap) |
| `actions.py`                                         | Spare-key actions                                                     |
| `shortcuts.py`                                       | Shortcut hints (reads the front app's menu shortcuts)                 |
| `cal.py`, `weather.py`, `nowplaying.py`, `volume.py` | Data sources                                                          |
| `keyswap.py`                                         | Alt/Win swap via `hidutil`                                            |
| `bundle.py`, `icon.py`                               | Building Apex.app and its icons                                       |
| `cli.py`                                             | The `apex` command                                                    |

## Pull requests

- Keep changes focused: one fix or feature per PR.
- Add or update tests in `tests/` where it makes sense. Hardware can't be tested in CI, so protocol code should have byte-level tests.
- Say in the PR which keyboard and macOS version you tested on.
- No new network services or telemetry. The only network call is the weather lookup, and it should stay opt-in.

By contributing, you agree that your contributions are licensed under the [MIT License](LICENSE).
