# Download Shelf

**Drag, open, and tidy up downloads from the GNOME top bar.**

Click the download icon to bring up a small file panel, then drag files straight into an app or another folder.

![GNOME Shell 42 and 46](https://img.shields.io/badge/GNOME-42%20%7C%2046-4a86cf)
![Session: X11](https://img.shields.io/badge/session-X11-555)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

<p align="center">
  <img src="docs/images/downloads-panel.png" width="49%" alt="Illustrative Download Shelf panel with fictional sample filenames">
  <img src="docs/images/drag-and-drop.png" width="49%" alt="Illustration of two selected files being dragged into an example folder">
</p>

*Illustrative demos with fictional filenames.*

- Drag one or multiple files into other apps and folders.
- Search by filename and double-click to open.
- Move selected files and folders to Trash.
- See new downloads automatically, with native theme colors and icons.

## Install

Supports **GNOME Shell 42 and 46 on Linux/X11**, including Ubuntu 22.04 and
Ubuntu 24.04. The installer detects your distribution, running GNOME version,
session type, and GTK dependencies, then selects the matching extension.
Other GNOME versions and Wayland are not currently supported; the installer
stops before changing files or settings on unsupported systems.

```bash
git clone https://github.com/benthebear93/download-shelf.git
cd download-shelf
/usr/bin/python3 install.py
```

Requires GTK 3 and PyGObject (`python3-gi` and `gir1.2-gtk-3.0` on Ubuntu). No pip packages or root privileges are needed for installation.

To check compatibility without installing, run `/usr/bin/python3 install.py --check`.
Missing system packages are reported with installation guidance; they are not
installed automatically. Run the installer as your normal desktop user, without `sudo`.

After installation or an update, follow the installer's restart instructions:
press **Alt+F2**, type `r`, and press **Enter** to reload GNOME Shell.
If the command dialog does not open, save your work, choose **Log Out** from the
system menu, and sign back in. The top-bar icon appears after GNOME loads the
installed extension. If user extensions are disabled, turn them on in **Extensions**.

## Update

From your existing checkout:

```bash
git pull --ff-only
/usr/bin/python3 install.py
```

The installer backs up the previous installation and preserves your other
extensions. After upgrading from GNOME 42 to 46, run it again to install the
matching extension, then restart GNOME Shell or log out and back in.

## Controls

| Action | Control |
| --- | --- |
| Open a file | Double-click or Enter |
| Add/remove an individual file from the selection | Ctrl + click |
| Select a range | Click the first file, then Shift + click the last |
| Select all listed files | Ctrl+A with the file list focused |
| Move selection to Trash | Trash button or Delete |
| Search / open Downloads folder | Ctrl+F / Ctrl+O |
| Clear search / close panel | Esc |

**Drag the whole selection:** release Ctrl/Shift, then press and drag any highlighted file. Keep the mouse button held until you drop the group into an app or folder. Clicking and releasing a selected file first reduces the selection to that file.

Files are sorted by modification time. Hidden files and unfinished downloads are omitted. Drag-and-drop behavior follows the receiving app; folder selections offer copy/link only. Deleted items can be restored from your file manager’s Trash.

## Development

```bash
/usr/bin/python3 -m unittest discover -s tests -v
/usr/bin/python3 scripts/build.py
```

See [development notes](docs/DEVELOPMENT.md) for diagnostics, packaging, and manual checks.

[MIT license](LICENSE) · [Acknowledgments](NOTICE.md)
