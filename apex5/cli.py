"""`apex` command line.

    apex color all <hex>             every key one colour
    apex color key <name> <hex>      one key (or a group: wasd, arrows, fkeys...)
    apex color reset                 hand lighting back to the keyboard's profile
    apex oled "<text>"               text, auto-sized
    apex oled <image.png>            image, fitted and dithered to 1-bit
    apex oled --clear                blank the screen
    apex keys                        list key names and groups
    apex devices                     list the Apex's HID interfaces (troubleshooting)
    apex menubar                     menu-bar app driving the OLED
    apex install-app                 build ~/Applications/Apex.app (calendar needs it)
"""
import argparse
import sys
from pathlib import Path

from . import oled, rgb
from .device import Apex5, DeviceNotFound

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}


def cmd_color(args):
    if args.target == "reset":
        with Apex5() as kb:
            kb.write(rgb.build_onboard_packet())
        print("lighting handed back to the keyboard's onboard profile")
        return

    if args.target == "all":
        if len(args.values) != 1:
            raise SystemExit("usage: apex color all <hex>")
        color = rgb.parse_color(args.values[0])
        colors = {code: color for code in rgb.KEY_CODES}
    else:  # key
        if len(args.values) < 2:
            raise SystemExit("usage: apex color key <name> [<name> ...] <hex>")
        *names, hexval = args.values
        color = rgb.parse_color(hexval)
        colors = rgb.full_frame(rgb.load_state())
        for name in names:
            for code in rgb.resolve_keys(name):
                colors[code] = color

    with Apex5() as kb:
        kb.send_feature(rgb.build_direct_packet(colors))
    rgb.save_state(colors)


def cmd_oled(args):
    if args.clear:
        img = oled.blank()
    elif not args.content:
        raise SystemExit('usage: apex oled "<text>" | <image> | --clear')
    else:
        p = Path(args.content).expanduser()
        if p.suffix.lower() in IMAGE_EXTS and not args.text:
            if not p.exists():
                raise SystemExit(f"no such image: {p}  (use --text to show this as text)")
            img = oled.from_file(p, dither=not args.no_dither, invert=args.invert)
        else:
            text = args.content.replace("\\n", "\n")
            img = oled.from_text(text, font_path=args.font, size=args.size, invert=args.invert)

    if args.preview:
        img.convert("L").resize((oled.WIDTH * 4, oled.HEIGHT * 4), 0).save(args.preview)
        print(f"preview written to {args.preview}")
        return
    with Apex5() as kb:
        kb.send_feature(oled.image_to_report(img))


def cmd_install_app(_args):
    from .bundle import build
    app = build()
    print(f"built {app}\nstart it with: open -a {app}")


def cmd_devices(_args):
    import hid

    from .device import CONTROL_INTERFACE, MODELS, VID
    devs = hid.enumerate(VID, 0)
    if not devs:
        print("no SteelSeries (0x1038) HID devices found")
        return
    for d in sorted(devs, key=lambda d: (d["product_id"], d["interface_number"], d["usage_page"])):
        model = MODELS.get(d["product_id"])
        note = ""
        if model and d["interface_number"] == CONTROL_INTERFACE:
            note = f"  <- {model.name}: OLED + RGB" + ("" if model.tested else " (untested model)")
        elif not model and d["interface_number"] == 0:
            note = "  (not a supported model)"
        print(f"pid=0x{d['product_id']:04X}  iface={d['interface_number']:>2}  "
              f"usage_page=0x{d['usage_page']:04X}  usage=0x{d['usage']:04X}  "
              f"{d['product_string'] or ''}{note}")


def cmd_keys(_args):
    for name, code, aliases in rgb.KEYS:
        extra = f"  ({', '.join(aliases)})" if aliases else ""
        print(f"  {name:<14} 0x{code:02X}{extra}")
    print("\ngroups: " + ", ".join(rgb.GROUPS))


def main(argv=None):
    p = argparse.ArgumentParser(prog="apex", description="SteelSeries Apex RGB + OLED control (Apex 5, 7, Pro)")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("color", aliases=["colour"], help="set key colours")
    c.add_argument("target", choices=["all", "key", "reset"])
    c.add_argument("values", nargs="*")
    c.set_defaults(func=cmd_color)

    o = sub.add_parser("oled", help="draw text or an image on the OLED")
    o.add_argument("content", nargs="?", help="text, or a path to an image")
    o.add_argument("--clear", action="store_true", help="blank the screen")
    o.add_argument("--text", action="store_true", help="treat content as text even if it looks like a filename")
    o.add_argument("--font", help="path to a .ttf/.ttc font")
    o.add_argument("--size", type=int, help="fixed font size (default: largest that fits)")
    o.add_argument("--invert", action="store_true", help="white background, black content")
    o.add_argument("--no-dither", action="store_true", help="hard threshold instead of Floyd-Steinberg")
    o.add_argument("--preview", metavar="PNG", help="write a 4x preview PNG instead of sending")
    o.set_defaults(func=cmd_oled)

    m = sub.add_parser("menubar", help="run the menu-bar app (clock / now playing / CPU on the OLED)")
    m.set_defaults(func=lambda _a: __import__("apex5.app").app.main())

    i = sub.add_parser("install-app", help="build ~/Applications/Apex.app (needed for calendar access)")
    i.set_defaults(func=cmd_install_app)

    dv = sub.add_parser("devices", help="list SteelSeries HID interfaces (troubleshooting)")
    dv.set_defaults(func=cmd_devices)

    k = sub.add_parser("keys", help="list key names")
    k.set_defaults(func=cmd_keys)

    args = p.parse_args(argv)
    try:
        args.func(args)
    except (DeviceNotFound, ValueError, KeyError, OSError) as e:
        msg = e.args[0] if isinstance(e, KeyError) and e.args else e
        print(f"apex: {msg}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
