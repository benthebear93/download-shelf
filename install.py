#!/usr/bin/python3
"""Install Download Shelf for the current user; no root privileges needed."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
UUID = "upperbar-downloads@local"
APP_ID = "io.github.local.UpperbarDownloads"
EXTENSIONS = {"42": "extension", "46": "extension/gnome-46"}
COMMON_FILES = {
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


def files_for_version(shell_version):
    directory = EXTENSIONS.get(str(shell_version))
    if directory is None:
        raise RuntimeError(f"GNOME Shell {shell_version} is not supported; supported versions: "
                           + ", ".join(EXTENSIONS))
    return {**COMMON_FILES, f"{directory}/extension.js": "extension.js",
            f"{directory}/metadata.json": "metadata.json"}


def shell_major(version):
    match = re.search(r"(?:^|\s)(\d+)(?:\.|$)", version.strip())
    if not match:
        raise RuntimeError(f"Could not determine GNOME Shell version from: {version!r}")
    return match.group(1)


def shell_call(interface, method, parameters):
    from gi.repository import Gio
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    return bus.call_sync("org.gnome.Shell", "/org/gnome/Shell", interface, method,
                         parameters, None, Gio.DBusCallFlags.NO_AUTO_START, 3000, None).unpack()


def running_shell_version():
    try:
        from gi.repository import GLib
    except ImportError:
        return None
    try:
        return shell_call("org.freedesktop.DBus.Properties", "Get",
                          GLib.Variant("(ss)", ("org.gnome.Shell", "ShellVersion")))[0]
    except GLib.Error:
        return None


def detect_shell_version():
    # Prefer the running Shell: an OS upgrade may already have replaced its binary.
    version = running_shell_version()
    if version is None:
        try:
            result = subprocess.run(["gnome-shell", "--version"], capture_output=True,
                                    text=True, check=True, timeout=5)
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError("Could not detect GNOME Shell. For staging or packaging, "
                               "specify --shell-version 42 or 46.") from error
        version = result.stdout
    major = shell_major(version)
    files_for_version(major)
    return major


def read_os_release():
    try:
        return platform.freedesktop_os_release()
    except OSError:
        return {}


def dependency_hint(os_release):
    family = {os_release.get("ID", ""), *os_release.get("ID_LIKE", "").split()}
    if family & {"ubuntu", "debian"}:
        return "sudo apt install python3-gi gir1.2-gtk-3.0 gnome-shell"
    return "Install GTK 3, the Python 3 GObject bindings, and GNOME Shell using your distribution's package manager."


def check_environment():
    if platform.system() != "Linux":
        raise RuntimeError("Download Shelf requires Linux with GNOME Shell 42 or 46 on X11.")
    os_release = read_os_release()
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if not session:
        session = "wayland" if os.environ.get("WAYLAND_DISPLAY") else (
            "x11" if os.environ.get("DISPLAY") else "unknown")
    print(f"Detected: {os_release.get('PRETTY_NAME', 'Linux')} · {session}")
    if session != "x11":
        raise RuntimeError(f"Session {session!r} is not supported. Log in to GNOME on Xorg "
                           "(Ubuntu on Xorg on Ubuntu), then run the installer again.")
    if not shutil.which("gnome-extensions"):
        raise RuntimeError("gnome-extensions is required. " + dependency_hint(os_release))
    check = subprocess.run(
        ["/usr/bin/python3", "-c",
         "import gi; gi.require_version('Gtk', '3.0'); gi.require_version('Gdk', '3.0'); "
         "from gi.repository import Gtk, Gdk; "
         "assert Gtk.init_check([])[0], 'Cannot connect to the desktop display'; "
         "assert Gdk.Display.get_default().__gtype__.name == 'GdkX11Display', 'GTK must use X11'; "
         "print(f'GTK {Gtk.MAJOR_VERSION}.{Gtk.MINOR_VERSION}.{Gtk.MICRO_VERSION}')"],
        capture_output=True, text=True, timeout=10)
    if check.returncode:
        raise RuntimeError("GTK 3 / PyGObject and an accessible X11 display are required.\n"
                           + check.stderr.strip() + "\n" + dependency_hint(os_release))
    version = running_shell_version()
    if version is None:
        raise RuntimeError("Cannot reach the running GNOME Shell. Run the installer "
                           "in a terminal in your GNOME session, without sudo.")
    major = shell_major(version)
    files_for_version(major)
    print(f"GNOME Shell {version} · {check.stdout.strip()} · selected GNOME {major} extension")
    return major


def quote_desktop(value):
    value = str(value).replace("%", "%%")
    for character in ("\\", '"', "`", "$"):
        value = value.replace(character, "\\" + character)
    return '"' + value + '"'


def install(data_dir, shell_version):
    files = files_for_version(shell_version)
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
        for source, relative in files.items():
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


def enable_extension(updated=False):
    from gi.repository import Gio, GLib
    settings = Gio.Settings.new("org.gnome.shell")
    # Register new installs for the next Shell startup, preserving other extensions.
    disabled = list(settings.get_strv("disabled-extensions"))
    if UUID in disabled:
        if not settings.set_strv("disabled-extensions", [item for item in disabled if item != UUID]):
            raise RuntimeError("Could not save disabled GNOME extensions")
    enabled = list(settings.get_strv("enabled-extensions"))
    if UUID not in enabled:
        if not settings.set_strv("enabled-extensions", enabled + [UUID]):
            raise RuntimeError("Could not save enabled GNOME extensions")
    Gio.Settings.sync()
    if settings.get_boolean("disable-user-extensions"):
        print("Installed, but user extensions are disabled in GNOME. Turn on Extensions to use Download Shelf.")
    else:
        result = subprocess.run(["gnome-extensions", "enable", UUID], capture_output=True,
                                text=True, timeout=10)
        try:
            info = shell_call("org.gnome.Shell.Extensions", "GetExtensionInfo",
                              GLib.Variant("(s)", (UUID,)))[0]
        except GLib.Error as error:
            raise RuntimeError(f"Could not verify extension activation: {error.message}") from error
        if not updated and info.get("state") == 1:
            print("Download Shelf is active in the top bar.")
            return
        if not updated and info.get("state") in (3, 4):
            raise RuntimeError("GNOME could not load Download Shelf: " + info.get("error", ""))
        if result.returncode and info and not updated:
            raise RuntimeError(result.stderr.strip() or "Could not enable Download Shelf")
    # Existing ESM modules are cached too: enabling again does not reload new code.
    print("Restart GNOME Shell to load the installed extension.")
    print("On X11: press Alt+F2, type r, and press Enter, or log out and back in.")


def stop_running_helper(destination):
    """Let the next panel click load the updated Python app, even after an upgrade."""
    result = subprocess.run(["/usr/bin/python3", str(destination / "app" / "main.py"), "--quit"],
                            capture_output=True, text=True, timeout=10)
    if result.returncode:
        print("Could not stop the running panel. Restart GNOME Shell or log in again to load the update.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stage", type=Path, help="Build a test installation here without changing desktop settings")
    mode.add_argument("--check", action="store_true", help="Check compatibility without installing or changing settings")
    parser.add_argument("--shell-version", choices=EXTENSIONS, help="Target GNOME version (only with --stage)")
    args = parser.parse_args(argv)
    if args.shell_version and not args.stage:
        parser.error("--shell-version is only allowed with --stage; live installs detect the running Shell")
    data_dir = (args.stage.absolute() if args.stage else
                Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"))
    try:
        version = (args.shell_version or detect_shell_version()) if args.stage else check_environment()
        if args.check:
            print("Ready to install. Run /usr/bin/python3 install.py")
            return 0
        updated = (data_dir / "gnome-shell" / "extensions" / UUID).exists()
        destination = install(data_dir, version)
        print(f"Installed: {destination}")
        if not args.stage:
            stop_running_helper(destination)
            enable_extension(updated)
    except (OSError, RuntimeError, ValueError, ImportError, subprocess.TimeoutExpired) as error:
        print(f"Installation could not finish: {error}", file=sys.stderr)
        print("Run /usr/bin/python3 install.py in a terminal in your GNOME session.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
