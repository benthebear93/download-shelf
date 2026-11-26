"""Trash command routing and async operation guards; no real user files touched."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from main import DownloadsWindow, Gdk, Gtk
from files import TrashResult


class TrashCommandTest(unittest.TestCase):
    def state(self, entries=("selected",), **overrides):
        state = SimpleNamespace(closed=False, trashing=False, dragging=False,
                                selected_entries=Mock(return_value=list(entries)),
                                tree=Mock(), search=Mock(), executor=Mock(),
                                _selection_changed=Mock(), _trash_finished=Mock())
        state.__dict__.update(overrides)
        return state

    def test_selection_is_frozen_and_duplicate_commands_ignored(self):
        state = self.state()
        DownloadsWindow._trash_selected(state)
        self.assertTrue(state.trashing)
        state.tree.set_sensitive.assert_called_once_with(False)
        self.assertEqual(state.executor.submit.call_args.args[1], ("selected",))
        state.selected_entries.return_value = ["different-file"]
        DownloadsWindow._trash_selected(state)
        self.assertEqual(state.executor.submit.call_count, 1)

    def test_empty_selection_drag_or_shutdown_never_trashes(self):
        for state in (self.state(entries=()), self.state(dragging=True), self.state(closed=True)):
            DownloadsWindow._trash_selected(state)
            state.executor.submit.assert_not_called()

    def test_delete_key_repeat_only_trashes_once_until_released(self):
        state = SimpleNamespace(delete_key_down=False, _trash_selected=Mock())
        event = SimpleNamespace(keyval=Gdk.KEY_Delete, state=0)
        self.assertTrue(DownloadsWindow._tree_key(state, None, event))
        self.assertTrue(DownloadsWindow._tree_key(state, None, event))
        state._trash_selected.assert_called_once()
        DownloadsWindow._key_release(state, None, event)
        DownloadsWindow._tree_key(state, None, event)
        self.assertEqual(state._trash_selected.call_count, 2)

    def test_shift_delete_does_not_invoke_permanent_deletion(self):
        state = SimpleNamespace(delete_key_down=False, _trash_selected=Mock())
        event = SimpleNamespace(keyval=Gdk.KEY_Delete, state=Gdk.ModifierType.SHIFT_MASK)
        self.assertFalse(DownloadsWindow._tree_key(state, None, event))
        state._trash_selected.assert_not_called()

    def test_search_and_window_delete_events_do_not_trash(self):
        state = SimpleNamespace(_trash_selected=Mock())
        event = SimpleNamespace(keyval=Gdk.KEY_Delete, state=0)
        self.assertFalse(DownloadsWindow._search_key(state, None, event))
        self.assertFalse(DownloadsWindow._key_press(state, None, event))
        state._trash_selected.assert_not_called()

    def test_worker_exception_is_reported_on_ui_thread(self):
        state = self.state()
        DownloadsWindow._trash_selected(state)
        callback = state.executor.submit.return_value.add_done_callback.call_args.args[0]
        result = Mock()
        result.result.side_effect = RuntimeError("I/O error")
        with patch("main.GLib.idle_add") as idle:
            callback(result)
        self.assertIs(idle.call_args.args[0], state._trash_finished)
        outcome = idle.call_args.args[1]
        self.assertIn("I/O error", outcome.problems[0])

    def test_completion_reenables_controls_refreshes_and_shows_partial_failure(self):
        state = self.state(trashing=True, refresh=Mock(), _show_error=Mock(), _show_message=Mock())
        DownloadsWindow._trash_finished(state, TrashResult(("one-file",), ("Kept changed item",)))
        self.assertFalse(state.trashing)
        state.tree.set_sensitive.assert_called_once_with(True)
        state.search.set_sensitive.assert_called_once_with(True)
        state.refresh.assert_called_once()
        self.assertIn("Moved 1 item to Trash", state._show_error.call_args.args[0])
        self.assertIn("Kept changed item", state._show_error.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
