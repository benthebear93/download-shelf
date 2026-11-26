"""Verify transfer lifecycle decisions without a display or touching real files."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from main import DownloadsWindow, Gdk, Gtk, Gio, icon_for, rectangle
from files import scan_directory


class DragTest(unittest.TestCase):
    def test_no_source_deletion_for_copy_or_link(self):
        for action in (Gdk.DragAction.COPY, Gdk.DragAction.LINK):
            state = SimpleNamespace(delete_requested=False, executor=Mock())
            context = Mock()
            context.get_selected_action.return_value = action
            with patch("main.GObject.signal_stop_emission_by_name"):
                DownloadsWindow._drag_data_delete(state, None, context)
            state.executor.submit.assert_not_called()

    def test_move_delete_request_processed_once(self):
        state = SimpleNamespace(delete_requested=False, drag_snapshot=("frozen-entry",), executor=Mock())
        context = Mock()
        context.get_selected_action.return_value = Gdk.DragAction.MOVE
        with patch("main.GObject.signal_stop_emission_by_name"):
            DownloadsWindow._drag_data_delete(state, None, context)
            DownloadsWindow._drag_data_delete(state, None, context)
        self.assertEqual(state.executor.submit.call_count, 1)
        self.assertEqual(state.executor.submit.call_args.args[1], ("frozen-entry",))

    def test_uri_payload_uses_frozen_drag_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "a # 한글.pdf"
            path.write_text("pdf")
            entries = tuple(scan_directory(Path(directory)))
            state = SimpleNamespace(drag_snapshot=entries)
            data = Mock()
            with patch("main.GObject.signal_stop_emission_by_name"):
                DownloadsWindow._drag_data_get(state, None, None, data, 0, 0)
            data.set_uris.assert_called_once_with([path.as_uri()])
            self.assertEqual(path.read_text(), "pdf")

    def test_cancelled_drag_keeps_panel_and_never_moves_source(self):
        state = SimpleNamespace(dragging=True, drag_failed=True, drag_snapshot=("file",),
                                present=Mock(), refresh=Mock(), hide=Mock(), executor=Mock())
        DownloadsWindow._drag_end(state, None, None)
        state.present.assert_called_once()
        state.refresh.assert_called_once()
        state.hide.assert_not_called()
        state.executor.submit.assert_not_called()
        self.assertEqual(state.drag_snapshot, ())

    def test_successful_drag_end_alone_never_deletes(self):
        state = SimpleNamespace(dragging=True, drag_failed=False, drag_snapshot=("file",),
                                hide=Mock(), executor=Mock())
        DownloadsWindow._drag_end(state, None, None)
        state.hide.assert_called_once()
        state.executor.submit.assert_not_called()

    def test_model_supports_real_native_icon_and_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "paper.pdf").write_text("pdf")
            entry = scan_directory(Path(directory))[0]
            model = Gtk.ListStore(Gio.Icon, str, object, str)
            model.append([icon_for(entry), "paper.pdf", entry, entry.name])
            self.assertIs(model[0][2], entry)
            self.assertIsInstance(model[0][0], Gio.Icon)

    def test_css_parses_in_installed_gtk(self):
        provider = Gtk.CssProvider()
        provider.load_from_path(str(Path(__file__).resolve().parents[1] / "app" / "style.css"))

    def test_invalid_geometry_is_rejected(self):
        import argparse
        for value in ('[]', '[0,0,-1,10]', '[0,0,10,0]', '[0,0,"10",20]', '{}'):
            with self.assertRaises(argparse.ArgumentTypeError):
                rectangle(value)

    def test_press_preserves_multiple_selection_until_drag_or_release(self):
        state = SimpleNamespace()
        tree = Mock()
        path = Gtk.TreePath.new_first()
        tree.get_path_at_pos.return_value = (path, None, 0, 0)
        tree.get_selection.return_value.path_is_selected.return_value = True
        tree.get_selection.return_value.count_selected_rows.return_value = 2
        event = SimpleNamespace(button=1, type=Gdk.EventType.BUTTON_PRESS, x=10, y=10, state=0)
        self.assertTrue(DownloadsWindow._button_press(state, tree, event))
        self.assertIsNotNone(state.deferred_selection)
        tree.set_cursor.assert_not_called()

    def test_single_selection_keeps_native_keyboard_and_click_behavior(self):
        state = SimpleNamespace()
        tree = Mock()
        tree.get_path_at_pos.return_value = (Gtk.TreePath.new_first(), None, 0, 0)
        tree.get_selection.return_value.path_is_selected.return_value = True
        tree.get_selection.return_value.count_selected_rows.return_value = 1
        event = SimpleNamespace(button=1, type=Gdk.EventType.BUTTON_PRESS, x=10, y=10, state=0)
        self.assertFalse(DownloadsWindow._button_press(state, tree, event))

    def test_double_click_opens_clicked_file_once(self):
        state = SimpleNamespace(model=[[None, None, SimpleNamespace(uri="file:///tmp/paper.pdf")]], _open_uri=Mock())
        tree = Mock()
        tree.get_path_at_pos.return_value = (0, None, 0, 0)
        event = SimpleNamespace(button=1, type=Gdk.EventType.DOUBLE_BUTTON_PRESS, x=10, y=10, state=0)
        self.assertTrue(DownloadsWindow._button_press(state, tree, event))
        state._open_uri.assert_called_once_with("file:///tmp/paper.pdf")


if __name__ == "__main__":
    unittest.main()
