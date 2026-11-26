"""Compatibility checks and install/package integration using temporary directories."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import install
from scripts.build import build
from gi.repository import Gio, GLib


class CompatibilityTest(unittest.TestCase):
    def test_running_shell_takes_precedence_over_upgraded_binary(self):
        with patch.object(install, "running_shell_version", return_value="42.9"), \
                patch.object(install.subprocess, "run") as run:
            self.assertEqual(install.detect_shell_version(), "42")
            run.assert_not_called()

    def test_packaging_falls_back_to_installed_shell_without_session(self):
        with patch.object(install, "running_shell_version", return_value=None), \
                patch.object(install.subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], 0, "GNOME Shell 46.0\n", "")):
            self.assertEqual(install.detect_shell_version(), "46")

    def test_unsupported_running_shell_is_not_silently_replaced(self):
        with patch.object(install, "running_shell_version", return_value="47.0"), \
                patch.object(install.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "47 is not supported"):
                install.detect_shell_version()
            run.assert_not_called()

    def test_no_shell_explains_offline_packaging(self):
        with patch.object(install, "running_shell_version", return_value=None), \
                patch.object(install.subprocess, "run", side_effect=FileNotFoundError):
            with self.assertRaisesRegex(RuntimeError, "--shell-version"):
                install.detect_shell_version()

    def test_malformed_version_does_not_guess(self):
        with self.assertRaisesRegex(RuntimeError, "determine GNOME Shell version"):
            install.shell_major("GNOME Shell unknown")

    def test_non_linux_rejected_before_install(self):
        with patch.object(install.platform, "system", return_value="Darwin"):
            with self.assertRaisesRegex(RuntimeError, "requires Linux"):
                install.check_environment()

    def test_wayland_rejected_even_with_xwayland_display(self):
        with patch.object(install.platform, "system", return_value="Linux"), \
                patch.object(install, "read_os_release", return_value={}), \
                patch.dict(install.os.environ, {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":1"}), \
                redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "not supported"):
                install.check_environment()

    def test_wayland_detected_when_session_type_missing(self):
        with patch.object(install.platform, "system", return_value="Linux"), \
                patch.object(install, "read_os_release", return_value={}), \
                patch.dict(install.os.environ, {"WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":1"}, clear=True), \
                redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "wayland"):
                install.check_environment()

    def test_check_only_does_not_install_or_enable(self):
        with patch.object(install, "check_environment", return_value="46"), \
                patch.object(install, "install") as copy, \
                patch.object(install, "enable_extension") as enable, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(install.main(["--check"]), 0)
            copy.assert_not_called()
            enable.assert_not_called()

    def test_failed_preflight_does_not_touch_existing_install(self):
        with patch.object(install, "check_environment", side_effect=RuntimeError("unsupported")), \
                patch.object(install, "install") as copy, \
                patch.object(install, "enable_extension") as enable, \
                redirect_stderr(io.StringIO()):
            self.assertEqual(install.main([]), 1)
            copy.assert_not_called()
            enable.assert_not_called()

    def test_live_install_cannot_force_incompatible_version(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            install.main(["--shell-version", "42"])
        self.assertEqual(error.exception.code, 2)


class ActivationTest(unittest.TestCase):
    def setUp(self):
        # A private in-memory backend prevents writes to the desktop's settings.
        self.settings = Gio.Settings.new_with_backend("org.gnome.shell", Gio.memory_settings_backend_new())
        self.settings.set_strv("enabled-extensions", ["keep-enabled@example.org"])
        self.settings.set_strv("disabled-extensions", [install.UUID, "keep-disabled@example.org"])
        self.output = io.StringIO()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(Gio.Settings, "new", return_value=self.settings))
        stack.enter_context(patch.object(Gio.Settings, "sync"))
        stack.enter_context(patch.object(install.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")))
        stack.enter_context(redirect_stdout(self.output))

    def test_first_install_registers_only_this_extension_and_explains_restart(self):
        with patch.object(install, "shell_call", return_value=({},)):
            install.enable_extension()
        self.assertEqual(list(self.settings.get_strv("enabled-extensions")), ["keep-enabled@example.org", install.UUID])
        self.assertEqual(list(self.settings.get_strv("disabled-extensions")), ["keep-disabled@example.org"])
        self.assertFalse(self.settings.get_boolean("disable-extension-version-validation"))
        self.assertIn("Restart GNOME Shell", self.output.getvalue())
        self.assertNotIn("is active", self.output.getvalue())

    def test_cached_active_extension_still_needs_restart_after_update(self):
        with patch.object(install, "shell_call", return_value=({"state": 1},)):
            install.enable_extension(updated=True)
        self.assertIn("Restart GNOME Shell", self.output.getvalue())

    def test_actual_load_error_is_reported(self):
        with patch.object(install, "shell_call", return_value=({"state": 3, "error": "Cannot import module"},)):
            with self.assertRaisesRegex(RuntimeError, "Cannot import module"):
                install.enable_extension()

    def test_session_disappearing_is_a_readable_install_error(self):
        with patch.object(install, "shell_call", side_effect=GLib.Error("Connection closed")):
            with self.assertRaisesRegex(RuntimeError, "Could not verify extension activation"):
                install.enable_extension()

    def test_global_extensions_switch_is_preserved(self):
        self.settings.set_boolean("disable-user-extensions", True)
        with patch.object(install, "shell_call") as call:
            install.enable_extension()
        self.assertTrue(self.settings.get_boolean("disable-user-extensions"))
        self.assertIn("user extensions are disabled", self.output.getvalue())
        call.assert_not_called()


class InstallAndPackageTest(unittest.TestCase):
    def test_both_packages_have_matching_metadata_code_and_app(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archives = []
            for version in ("42", "46"):
                with self.subTest(version=version):
                    destination = install.install(root / version, version)
                    archive_path = build(version, root / "packages")
                    archives.append(archive_path)
                    metadata = json.loads((destination / "metadata.json").read_text())
                    self.assertEqual(metadata["uuid"], install.UUID)
                    self.assertEqual(metadata["shell-version"], [version])
                    code = (destination / "extension.js").read_text()
                    if version == "46":
                        self.assertIn("export default class", code)
                        self.assertNotIn("imports.ui", code)
                    else:
                        self.assertIn("imports.ui.main", code)
                        self.assertNotIn("export default", code)
                    with zipfile.ZipFile(archive_path) as archive:
                        installed_files = {str(path.relative_to(destination)) for path in destination.rglob("*")
                                           if path.is_file()}
                        self.assertEqual(set(archive.namelist()), installed_files)
                        self.assertIn("app/main.py", installed_files)
                        for name in archive.namelist():
                            self.assertEqual(archive.read(name), (destination / name).read_bytes())
            self.assertNotEqual(*archives)
            self.assertTrue(all(path.is_file() for path in archives))

    def test_upgrade_to_46_backs_up_42_and_preserves_other_extensions(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            destination = install.install(data, "42")
            original = (destination / "extension.js").read_bytes()
            other = destination.parent / "other@example.org"
            other.mkdir()
            (other / "keep.txt").write_text("unrelated extension")
            install.install(data, "46")
            self.assertEqual(json.loads((destination / "metadata.json").read_text())["shell-version"], ["46"])
            backups = list((data / "upperbar-downloads/backups").glob(f"*/{install.UUID}/extension.js"))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), original)
            self.assertEqual((other / "keep.txt").read_text(), "unrelated extension")

    def test_unsupported_version_does_not_create_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(RuntimeError, "not supported"):
                install.install(root / "data", "99")
            with self.assertRaisesRegex(RuntimeError, "not supported"):
                build("99", root / "packages")
            self.assertEqual(list(root.iterdir()), [])

    def test_stage_with_explicit_version_needs_no_desktop_and_changes_no_settings(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(install, "check_environment", side_effect=AssertionError("live check")), \
                patch.object(install, "detect_shell_version", side_effect=AssertionError("auto-detection")), \
                patch.object(install, "enable_extension") as enable, \
                patch.object(install, "stop_running_helper") as stop, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(install.main(["--stage", directory, "--shell-version", "46"]), 0)
            self.assertTrue((Path(directory) / "gnome-shell/extensions" / install.UUID / "extension.js").is_file())
            enable.assert_not_called()
            stop.assert_not_called()

    def test_existing_symlink_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            destination = data / "gnome-shell/extensions" / install.UUID
            destination.parent.mkdir(parents=True)
            target = data / "keep"
            target.mkdir()
            destination.symlink_to(target)
            with self.assertRaisesRegex(RuntimeError, "symlink"):
                install.install(data, "46")
            self.assertTrue(destination.is_symlink())


if __name__ == "__main__":
    unittest.main()
