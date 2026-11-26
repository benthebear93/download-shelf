import os
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from files import filter_entries, finish_move, popup_geometry, scan_directory, trash_entries


class FileOperationsTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.downloads = self.root / "Downloads"
        self.downloads.mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def create(self, name, text="pdf", modified=None):
        path = self.downloads / name
        path.write_text(text)
        if modified is not None:
            os.utime(path, ns=(modified, modified))
        return path

    def test_recent_first_excludes_partial_hidden_and_special_files(self):
        self.create("old.pdf", modified=1_000_000_000)
        self.create("new.pdf", modified=3_000_000_000)
        self.create("middle.pdf", modified=2_000_000_000)
        for name in (".hidden", "ongoing.PART", "file.crdownload", "file.tmp"):
            self.create(name)
        os.mkfifo(self.downloads / "fifo")
        self.assertEqual([e.name for e in scan_directory(self.downloads)],
                         ["new.pdf", "middle.pdf", "old.pdf"])

    def test_unicode_uri_roundtrip_and_query(self):
        path = self.create("논문 #1 100% final.PDF")
        self.create("unrelated.txt")
        entries = filter_entries(scan_directory(self.downloads), "논문 FINAL.pdf")
        self.assertEqual(len(entries), 1)
        uri = entries[0].uri
        self.assertNotIn(" ", uri)
        self.assertIn("%23", uri)
        self.assertIn("%25", uri)
        self.assertEqual(Path(unquote(urlparse(uri).path)), path)

    def test_symlink_keeps_selected_path_instead_of_target(self):
        target = self.root / "outside.pdf"
        target.write_text("data")
        link = self.downloads / "link.pdf"
        link.symlink_to(target)
        entry = scan_directory(self.downloads)[0]
        self.assertEqual(entry.uri, link.as_uri())
        self.assertTrue(entry.still_matches())

    def test_directory_and_missing_directory(self):
        (self.downloads / "folder").mkdir()
        self.assertTrue(scan_directory(self.downloads)[0].is_directory)
        self.assertEqual(scan_directory(self.downloads / "folder"), [])
        with self.assertRaises(FileNotFoundError):
            scan_directory(self.root / "missing")

    def test_completed_download_appears_after_rename(self):
        partial = self.create("paper.pdf.crdownload")
        self.assertEqual(scan_directory(self.downloads), [])
        partial.rename(self.downloads / "paper.pdf")
        self.assertEqual([e.name for e in scan_directory(self.downloads)], ["paper.pdf"])

    def test_move_already_done_by_file_manager_is_noop(self):
        source = self.create("paper.pdf")
        entries = tuple(scan_directory(self.downloads))
        destination = self.root / "paper.pdf"
        source.rename(destination)
        called = []
        self.assertEqual(finish_move(entries, called.append), [])
        self.assertEqual(called, [])
        self.assertEqual(destination.read_text(), "pdf")

    def test_receiver_delete_request_is_recoverable(self):
        source = self.create("paper.pdf")
        entries = tuple(scan_directory(self.downloads))
        trash = self.root / "Trash"
        trash.mkdir()
        problems = finish_move(entries, lambda path: path.rename(trash / path.name))
        self.assertEqual(problems, [])
        self.assertFalse(source.exists())
        self.assertEqual((trash / source.name).read_text(), "pdf")

    def test_changed_source_is_not_trashed(self):
        source = self.create("paper.pdf")
        entries = tuple(scan_directory(self.downloads))
        source.write_text("new content after drag started")
        called = []
        self.assertEqual(len(finish_move(entries, called.append)), 1)
        self.assertEqual(called, [])
        self.assertTrue(source.exists())

    def test_replaced_inode_is_not_trashed_even_with_same_size_and_time(self):
        source = self.create("paper.pdf", modified=1_000_000_000)
        entries = tuple(scan_directory(self.downloads))
        replacement = self.root / "replacement.pdf"
        replacement.write_text("pdf")
        os.utime(replacement, ns=(1_000_000_000, 1_000_000_000))
        replacement.replace(source)
        called = []
        self.assertEqual(len(finish_move(entries, called.append)), 1)
        self.assertEqual(called, [])

    def test_directory_never_recursively_deleted(self):
        folder = self.downloads / "folder"
        folder.mkdir()
        (folder / "keep.txt").write_text("keep")
        called = []
        self.assertEqual(len(finish_move(tuple(scan_directory(self.downloads)), called.append)), 1)
        self.assertEqual(called, [])
        self.assertTrue((folder / "keep.txt").exists())

    def test_trash_error_reported_and_original_preserved(self):
        source = self.create("paper.pdf")
        def unavailable(_path):
            raise OSError("Trash is unavailable")
        problems = finish_move(tuple(scan_directory(self.downloads)), unavailable)
        self.assertIn("Trash is unavailable", problems[0])
        self.assertTrue(source.exists())

    def test_explicit_trash_multiple_files_and_folder_are_recoverable(self):
        self.create("notes.txt")
        self.create("파일 #1.pdf")
        folder = self.downloads / "folder"
        folder.mkdir()
        (folder / "keep.txt").write_text("inside folder")
        trash = self.root / "Trash"
        trash.mkdir()
        result = trash_entries(tuple(scan_directory(self.downloads)), lambda path: path.rename(trash / path.name))
        self.assertEqual(len(result.trashed), 3)
        self.assertEqual(result.problems, ())
        self.assertEqual(list(self.downloads.iterdir()), [])
        self.assertEqual((trash / "folder" / "keep.txt").read_text(), "inside folder")
        self.assertEqual((trash / "파일 #1.pdf").read_text(), "pdf")

    def test_explicit_trash_keeps_symlink_target(self):
        target = self.root / "outside.pdf"
        target.write_text("keep target")
        link = self.downloads / "link.pdf"
        link.symlink_to(target)
        trash = self.root / "Trash"
        trash.mkdir()
        result = trash_entries(tuple(scan_directory(self.downloads)), lambda path: path.rename(trash / path.name))
        self.assertEqual(len(result.trashed), 1)
        self.assertEqual(target.read_text(), "keep target")
        self.assertTrue((trash / "link.pdf").is_symlink())

    def test_explicit_trash_continues_after_individual_failure(self):
        failed = self.create("failed.txt")
        self.create("ok.txt")
        trash = self.root / "Trash"
        trash.mkdir()
        def move(path):
            if path == failed:
                raise PermissionError("Trash unavailable")
            path.rename(trash / path.name)
        result = trash_entries(tuple(scan_directory(self.downloads)), move)
        self.assertEqual([e.name for e in result.trashed], ["ok.txt"])
        self.assertEqual(len(result.problems), 1)
        self.assertIn("Trash unavailable", result.problems[0])
        self.assertEqual(failed.read_text(), "pdf")

    def test_explicit_trash_preserves_changed_entries(self):
        changed = self.create("changed.txt")
        replaced = self.create("replaced.txt")
        entries = tuple(scan_directory(self.downloads))
        changed.write_text("new content")
        replacement = self.root / "replacement.txt"
        replacement.write_text("replacement")
        replacement.replace(replaced)
        called = []
        result = trash_entries(entries, called.append)
        self.assertEqual(called, [])
        self.assertEqual(len(result.problems), 2)
        self.assertEqual(replaced.read_text(), "replacement")

    def test_explicit_trash_already_missing_entry_is_noop(self):
        source = self.create("paper.pdf")
        entries = tuple(scan_directory(self.downloads))
        source.rename(self.root / "already-moved.pdf")
        called = []
        result = trash_entries(entries, called.append)
        self.assertEqual(called, [])
        self.assertEqual(result.trashed, ())
        self.assertEqual(result.problems, ())


class GeometryTest(unittest.TestCase):
    def test_panel_on_negative_origin_monitor(self):
        x, y, width, height = popup_geometry([-1900, 0, 24, 28], [-1920, 28, 1920, 1052])
        self.assertGreaterEqual(x, -1912)
        self.assertGreaterEqual(y, 36)
        self.assertLessEqual(x + width, -8)
        self.assertLessEqual(y + height, 1072)

    def test_small_monitor_stays_inside_workarea(self):
        self.assertEqual(popup_geometry([400, 0, 24, 28], [0, 28, 420, 360]), (8, 36, 404, 344))


if __name__ == "__main__":
    unittest.main()
