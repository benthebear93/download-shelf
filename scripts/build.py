#!/usr/bin/python3
"""Build a self-contained GNOME Shell extension ZIP."""
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from install import FILES, UUID

destination = ROOT / "dist" / f"{UUID}.shell-extension.zip"
destination.parent.mkdir(exist_ok=True)
with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
    for source, relative in FILES.items():
        archive.write(ROOT / source, relative)
print(destination)
