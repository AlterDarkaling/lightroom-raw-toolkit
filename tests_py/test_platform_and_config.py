import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app.core import config, i18n, logger, platform_paths, trash


class TestPlatformAndConfig(unittest.TestCase):
    def test_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            photo_dir = root / "照片目录" / "2026"
            cfg_path = config.save_local_config(root, str(photo_dir), "zh")
            self.assertEqual(cfg_path, root / "config.local.json")
            loaded = config.load_local_config(root)
            self.assertEqual(loaded["LastRoot"], str(photo_dir))
            self.assertEqual(loaded["Lang"], "zh")
            self.assertEqual(loaded["Theme"], "auto")

    def test_config_theme_roundtrip_and_invalid_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config.save_local_config(root, None, "en", theme="darkroom")
            loaded = config.load_local_config(root)
            self.assertEqual(loaded["Lang"], "en")
            self.assertEqual(loaded["Theme"], "darkroom")

            # Legacy ThemeMode + ThemeAccent migration
            (root / "config.local.json").write_text(
                '{"LastRoot": "", "Lang": "zh", "ThemeMode": "dark", "ThemeAccent": "mono"}',
                encoding="utf-8",
            )
            migrated = config.load_local_config(root)
            self.assertEqual(migrated["Theme"], "mono_dark")

            (root / "config.local.json").write_text(
                '{"LastRoot": "", "Lang": "zh", "Theme": "bogus_theme"}',
                encoding="utf-8",
            )
            fallback = config.load_local_config(root)
            self.assertEqual(fallback["Theme"], "auto")

    def test_i18n_key_parity(self) -> None:
        self.assertEqual(set(i18n.MESSAGES["en"].keys()), set(i18n.MESSAGES["zh"].keys()))
        msg = i18n.t("CleanTargetCount", "zh", 5, "10 MB", 2, 1, 0)
        self.assertIn("5", msg)
        self.assertIn("10 MB", msg)
        self.assertNotIn("{0}", msg)

    def test_windows_drive_maps_fast_no_stall(self) -> None:
        if sys.platform != "win32":
            self.skipTest("Windows-only drive map check")
        t0 = time.monotonic()
        guid_map, serial_map = platform_paths.get_windows_drive_maps()
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 1.0)
        self.assertGreater(len(guid_map), 0)
        self.assertGreater(len(serial_map), 0)

    def test_move_to_trash_uses_injected_or_send2trash_never_unlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ok_file = Path(tmp) / "ok.arw"
            fail_file = Path(tmp) / "fail.arw"
            ok_file.write_bytes(b"a")
            fail_file.write_bytes(b"b")
            trashed: list[str] = []

            def fake_trash(path_str: str) -> None:
                if path_str.endswith("fail.arw"):
                    raise OSError("locked")
                trashed.append(path_str)

            with mock.patch("os.unlink", side_effect=AssertionError("os.unlink must not be called")):
                moved, failed = trash.move_to_trash([ok_file, fail_file], trash_fn=fake_trash)

            self.assertEqual(moved, [ok_file])
            self.assertEqual(len(failed), 1)
            self.assertEqual(failed[0][0], fail_file)
            self.assertEqual(trashed, [str(ok_file)])

    def test_create_operation_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log_path = logger.create_operation_log(root, "raw_cleanup", ["line1", "中文日志"])
            self.assertTrue(log_path.exists())
            text = log_path.read_text(encoding="utf-8")
            self.assertIn("中文日志", text)

    def test_resolve_project_root_frozen_portable_and_macos_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "PortableApp"
            app_dir.mkdir(parents=True)
            fake_exe = app_dir / "LightroomRawToolkit.exe"
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "executable", str(fake_exe)), \
                 mock.patch.object(sys, "platform", "win32"):
                self.assertEqual(config.resolve_project_root(), app_dir.resolve())

            mac_bundle_exe = Path(tmp) / "LightroomRawToolkit.app" / "Contents" / "MacOS" / "LightroomRawToolkit"
            mac_home = Path(tmp) / "MacHome"
            mac_home.mkdir(parents=True)
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "executable", str(mac_bundle_exe)), \
                 mock.patch.object(sys, "platform", "darwin"), \
                 mock.patch("pathlib.Path.home", return_value=mac_home):
                resolved = config.resolve_project_root()
                self.assertEqual(resolved, mac_home / "Library" / "Application Support" / "LightroomRawToolkit")
                self.assertTrue(resolved.is_dir())


if __name__ == "__main__":
    unittest.main()
