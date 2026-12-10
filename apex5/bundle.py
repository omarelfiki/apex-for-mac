"""Build ~/Applications/Apex.app: a real app bundle around the menu-bar app.

macOS only grants Calendar access to an app whose Info.plist explains
why it wants it, and lists permissions under the app's own name. The bundle's
executable is a tiny C launcher that embeds this Python (the same Homebrew
framework the venv uses) and runs apex5.app in-process, so the process *is*
Apex.app as far as macOS privacy (TCC) is concerned.

Rebuilding re-signs the app, which may make macOS ask for permissions again.
"""
import plistlib
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

APP = Path.home() / "Applications" / "Apex.app"
BUNDLE_ID = "com.apex5.menubar"

LAUNCHER_C = r"""
#include <Python.h>

int main(int argc, char **argv) {
    (void)argc;
    char *args[] = { argv[0], "-c",
        "import site; site.addsitedir(%(site)s); "
        "import apex5.app; apex5.app.main()", NULL };
    return Py_BytesMain(3, args);
}
"""


def _c_string(s):
    """A Python string literal, escaped to sit inside the C string above."""
    if '"' in s or "\\" in s:
        raise ValueError(f"unsupported path: {s}")
    return '\\"' + s + '\\"'


def build(app=APP):
    site = sysconfig.get_paths()["purelib"]  # the venv's site-packages (has the editable apex5)
    ver = f"{sys.version_info.major}.{sys.version_info.minor}"
    cfg = shutil.which(f"python{ver}-config") or str(Path(sys.base_prefix) / "bin" / f"python{ver}-config")
    cflags = subprocess.run([cfg, "--includes"], capture_output=True, text=True, check=True).stdout.split()
    ldflags = subprocess.run([cfg, "--embed", "--ldflags"], capture_output=True, text=True, check=True).stdout.split()
    framework_lib = Path(sys.base_prefix)  # .../Python.framework/Versions/3.x

    if app.exists():
        shutil.rmtree(app)
    macos = app / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    resources = app / "Contents" / "Resources"
    resources.mkdir()
    from .icon import make_icns
    make_icns(resources / "Apex.icns")

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "launcher.c"
        src.write_text(LAUNCHER_C % {"site": _c_string(site)})
        subprocess.run(
            ["clang", "-O2", "-o", str(macos / "Apex"), str(src), *cflags, *ldflags,
             f"-Wl,-rpath,{framework_lib}"],
            check=True,
        )

    with (app / "Contents" / "Info.plist").open("wb") as f:
        plistlib.dump({
            "CFBundleIdentifier": BUNDLE_ID,
            "CFBundleName": "Apex",
            "CFBundleDisplayName": "Apex",
            "CFBundleExecutable": "Apex",
            "CFBundleIconFile": "Apex",
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": "0.1.0",
            "CFBundleVersion": "1",
            "LSMinimumSystemVersion": "14.0",
            "LSUIElement": True,  # menu-bar only, no Dock icon
            "NSCalendarsFullAccessUsageDescription":
                "Apex shows your next event and meeting alerts on the keyboard's OLED screen.",
            "NSCalendarsUsageDescription":
                "Apex shows your next event and meeting alerts on the keyboard's OLED screen.",
            "NSAppleEventsUsageDescription":
                "Apex asks Music and Spotify what is playing to show it on the keyboard's OLED.",
        }, f)

    subprocess.run(["codesign", "--force", "--sign", "-", "--identifier", BUNDLE_ID, str(app)], check=True)
    return app
