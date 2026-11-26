#!/usr/bin/python3
"""Build a self-contained GNOME Shell extension ZIP."""
import argparse
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from install import EXTENSIONS, UUID, detect_shell_version, files_for_version


def build(shell_version, output_dir=None):
    files = files_for_version(shell_version)
    destination = (output_dir or ROOT / "dist") / f"gnome-{shell_version}" / f"{UUID}.shell-extension.zip"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for source, relative in files.items():
            archive.write(ROOT / source, relative)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shell-version", choices=EXTENSIONS, help="Target GNOME version (default: auto-detect)")
    args = parser.parse_args()
    try:
        print(build(args.shell_version or detect_shell_version()))
    except (OSError, RuntimeError) as error:
        print(f"Could not build: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
