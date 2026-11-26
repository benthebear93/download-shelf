#!/usr/bin/python3
"""Real GTK smoke test. Requires a display; uses only temporary test files."""
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from main import DownloadsApplication, DownloadsWindow, GLib, Gtk


def wait_until(predicate, timeout=4):
    deadline = time.monotonic() + timeout
    context = GLib.MainContext.default()
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Timed out waiting for GTK state")


def main():
    if not Gtk.init_check([])[0]:
        print("SKIP: no desktop display; GTK window and external DnD are not verified.")
        return 77
    with tempfile.TemporaryDirectory(prefix="upperbar-gui-") as directory:
        folder = Path(directory)
        (folder / "논문 #1.pdf").write_text("fixture")
        (folder / "notes.txt").write_text("fixture")
        (folder / "incomplete.crdownload").write_text("fixture")
        app = DownloadsApplication(standalone=True)
        app.register(None)
        window = DownloadsWindow(app, folder)
        try:
            window.show_panel()
            wait_until(lambda: len(window.model) == 2)
            window.tree.get_selection().select_all()
            assert len(window.selected_entries()) == 2
            window.search.set_text("논문")
            wait_until(lambda: len(window.model) == 1)
            window.search.set_text("")
            wait_until(lambda: len(window.model) == 2)
            (folder / "incomplete.crdownload").rename(folder / "completed.pdf")
            window.show_panel()
            wait_until(lambda: len(window.model) == 3)
            window.dragging = True
            window.drag_snapshot = tuple(window.selected_entries())
            (folder / "during-drag.txt").write_text("fixture")
            window.refresh()
            assert len(window.model) == 3
            window.dragging = False
            window.refresh()
            wait_until(lambda: len(window.model) == 4)
            window.search.set_text("no-match")
            wait_until(lambda: window.stack.get_visible_child_name() == "empty")
            window.search.set_text("")
            wait_until(lambda: len(window.model) == 4)
            print("PASS: GTK window, selection, search, monitor, completed downloads, and drag-time refresh deferral")
            print("External application/file-manager drops still require interactive validation.")
        finally:
            window.close_resources()
            window.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
