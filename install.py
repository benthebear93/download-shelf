#!/usr/bin/python3
"""Install Download Shelf for the current user; no root privileges needed."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
UUID = "upperbar-downloads@local"
APP_ID = "io.github.local.UpperbarDownloads"
FILES = {
    "extension/extension.js": "extension.js",
    "extension/metadata.json": "metadata.json",
    "app/main.py": "app/main.py",
    "app/files.py": "app/files.py",
    "app/style.css": "app/style.css",
    "LICENSE": "LICENSE",
    "README.md": "README.md",
    "NOTICE.md": "NOTICE.md",
    "docs/DEVELOPMENT.md": "docs/DEVELOPMENT.md",
    "docs/images/downloads-panel.png": "docs/images/downloads-panel.png",
    "docs/images/drag-and-drop.png": "docs/images/drag-and-drop.png",
}


def quote_desktop(value):
    value = str(value).replace("%", "%%")
    for character in ("\\", '"', "`", "$"):
        value = value.replace(character, "\\" + character)
    return '"' + value + '"'


def install(data_dir):
    destination = data_dir / "gnome-shell" / "extensions" / UUID
    if destination.is_symlink():
        raise RuntimeError(f"Refusing to overwrite a symlink: {destination}")
    if destination.exists():
        metadata = json.loads((destination / "metadata.json").read_text())
        if metadata.get("uuid") != UUID:
            raise RuntimeError(f"Unexpected extension at {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".upperbar-stage-", dir=destination.parent))
    try:
        for source, relative in FILES.items():
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / source, target)
        if destination.exists():
            # Existing installs belong to this app. Keep a source backup on updates.
            backups = data_dir / "upperbar-downloads" / "backups"
            backups.mkdir(parents=True, exist_ok=True)
            backup = Path(tempfile.mkdtemp(prefix="version-", dir=backups)) / UUID
            shutil.copytree(destination, backup)
            shutil.rmtree(destination)
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    applications = data_dir / "applications"
    applications.mkdir(parents=True, exist_ok=True)
    desktop = applications / f"{APP_ID}.desktop"
    desktop.write_text(
        "[Desktop Entry]\nType=Application\nName=Download Shelf\n"
        "Comment=Drag, open, and manage recent downloads\n"
        f"Exec=/usr/bin/python3 {quote_desktop(destination / 'app' / 'main.py')} --show\n"
        "TryExec=/usr/bin/python3\nIcon=folder-download\nTerminal=false\n"
        "Categories=Utility;FileTools;\nStartupNotify=true\n"
        f"StartupWMClass={APP_ID}\n", encoding="utf-8")
    return destination


def enable_extension():
    result = subprocess.run(["gnome-extensions", "enable", UUID], capture_output=True, text=True)
    if result.returncode == 0:
        print("Download Shelf is enabled in the top bar.")
        return
    # Newly installed local extensions are discovered on the next Shell startup.
    # Preserve every other extension and register ours for that startup.
    import gi
    from gi.repository import Gio
    settings = Gio.Settings.new("org.gnome.shell")
    enabled = list(settings.get_strv("enabled-extensions"))
    if UUID not in enabled:
        if not settings.set_strv("enabled-extensions", enabled + [UUID]):
            raise RuntimeError("Could not save enabled GNOME extensions")
        Gio.Settings.sync()
    print("Installed. Restart GNOME Shell to discover the new extension.")
    print("On X11: press Alt+F2, type r, and press Enter, or log out and back in.")


def stop_running_helper(destination):
    """Let the next panel click load the updated Python app, even after an upgrade."""
    result = subprocess.run(["/usr/bin/python3", str(destination / "app" / "main.py"), "--quit"],
                            capture_output=True, text=True, timeout=10)
    if result.returncode:
        print("Could not stop the running panel. Restart GNOME Shell or log in again to load the update.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, help="Build a test installation here without changing desktop settings")
    args = parser.parse_args()
    data_dir = (args.stage.absolute() if args.stage else
                Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))))
    if not args.stage:
        check = subprocess.run(["/usr/bin/python3", "-c",
                                "import gi; gi.require_version('Gtk', '3.0'); from gi.repository import Gtk"],
                               capture_output=True, text=True)
        if check.returncode:
            print("GTK 3 / PyGObject required: sudo apt install python3-gi gir1.2-gtk-3.0", file=sys.stderr)
            return 1
    try:
        destination = install(data_dir)
        print(f"Installed: {destination}")
        if not args.stage:
            stop_running_helper(destination)
            enable_extension()
    except (OSError, RuntimeError, ValueError, ImportError, subprocess.TimeoutExpired) as error:
        print(f"Installation could not finish: {error}", file=sys.stderr)
        print("Run /usr/bin/python3 install.py in a terminal in your GNOME session.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
