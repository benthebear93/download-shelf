# Development notes

## Architecture

- `extension/extension.js`: GNOME Shell 42 panel button (legacy imports).
- `extension/gnome-46/`: GNOME Shell 46 panel button (ES modules).
- `install.py`: Linux/X11 checks, running Shell version detection, and version-specific installation.
- `app/main.py`: GTK 3 window, selection, search, file monitoring, drag-and-drop, and Trash actions.
- `app/files.py`: directory scanning, sorting, URI encoding, and source-file checks.
- `tests/`: filesystem and interaction tests, plus an optional GTK smoke test.

The app uses the XDG Downloads directory, runs as a single instance, and starts on
the first panel click. Disabling the extension stops it. Directory changes are
debounced for 300 ms, scanning runs on a worker thread, and the list stays fixed
during a drag or Trash operation.

The legacy extension UUID `upperbar-downloads@local` and application ID
`io.github.local.UpperbarDownloads` are retained so existing installations update
in place. User-facing names use Download Shelf.

Both extension variants launch the same Python helper for file operations. They
must be packaged separately: GNOME 45 introduced ES modules, which cannot be
loaded as legacy GNOME 42 extensions. See the
[GNOME porting guide](https://gjs.guide/extensions/upgrading/gnome-shell-45.html).
Only GNOME 42 and 46 are currently targeted; do not add unverified versions to metadata.

## Run and diagnose

Run these commands from a terminal in your GNOME session:

```bash
/usr/bin/python3 app/main.py --show
/usr/bin/python3 app/main.py --diagnose
/usr/bin/python3 install.py --check
```

To preview a separate directory without sharing the running instance:

```bash
/usr/bin/python3 app/main.py --standalone --directory /path/to/test-files
```

Python 3.10+, GTK 3, PyGObject, and `gnome-extensions` are required. On Ubuntu,
missing GTK bindings can be installed with:

```bash
sudo apt install python3-gi gir1.2-gtk-3.0
```

## Test and package

```bash
/usr/bin/python3 -m unittest discover -s tests -v
/usr/bin/python3 tests/gui_smoke.py
/usr/bin/python3 scripts/build.py
```

The GUI smoke test uses temporary files and exits with status 77 when no display
is available. Unit tests do not require a display. External application drops and
monitor placement need interactive validation.

The build detects the running Shell (or the installed `gnome-shell` binary when
there is no session) and produces
`dist/gnome-<version>/upperbar-downloads@local.shell-extension.zip`, including the
Python app. Build either target explicitly, including on a machine without GNOME:

```bash
/usr/bin/python3 scripts/build.py --shell-version 42
/usr/bin/python3 scripts/build.py --shell-version 46
```

Validate an installation without changing desktop settings with:

```bash
/usr/bin/python3 install.py --stage /tmp/download-shelf-install-test
/usr/bin/python3 install.py --stage /tmp/download-shelf-42-test --shell-version 42
/usr/bin/python3 install.py --stage /tmp/download-shelf-46-test --shell-version 46
```

The regular installer backs up an existing installation, preserves other enabled
extensions, and stops the running helper so the next click loads the update.
Live installs always detect the running Shell; `--shell-version` only overrides
the target for staging and packaging. The compatibility check requires a running
GNOME 42 or 46 session on X11 and an accessible GTK 3 X11 display. It does not
disable GNOME's extension version validation. GNOME caches loaded JavaScript,
so an update may need a Shell restart even if the extension is already active.

## File behavior

- Sorting uses modification time, which may differ from download completion time.
- Hidden entries and `.crdownload`, `.part`, `.partial`, `.download`, and `.tmp`
  entries are omitted.
- Transfers use standard `text/uri-list` data. The receiver chooses copy, move, or
  link; selections containing folders offer copy/link only.
- A receiver's successful MOVE/delete request is handled only if the original
  still matches its snapshot. Already moved files are ignored, changed originals
  are preserved, and source cleanup uses Trash.
- Explicit Trash actions support files, folders, and symlinks. A failed Trash
  operation never falls back to permanent deletion. Symlinks are not resolved.
- Delete in the search field edits text. Delete in the file list trashes the
  selection; holding the key does not intentionally start additional batches.

## Manual checks

1. Drag one and several temporary files into an app and a file manager.
2. Check copy/move modifiers, failed drops, and cancellation with Esc.
3. Add a download during a drag; the original selection should remain unchanged.
4. Try Unicode names, spaces, `#`, long filenames, and an empty Downloads folder.
5. Check placement on multiple monitors and at different display scales.
6. Trash temporary files and folders, then restore them in your file manager.
7. Check that Delete in the search field affects only the query.

To disable the extension:

```bash
gnome-extensions disable upperbar-downloads@local
```
