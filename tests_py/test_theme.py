import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re
import unittest

from PySide6.QtWidgets import QApplication

from app.ui import theme


class TestThemeSystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if QApplication.instance() is None:
            cls._qapp = QApplication([])
    def test_all_unified_themes_build_distinct_clean_qss(self) -> None:
        expected = ("auto", "daylight", "darkroom", "mono_light", "mono_dark", "fuji", "kodak")
        self.assertEqual(theme.THEME_IDS, expected)

        concrete = ("daylight", "darkroom", "mono_light", "mono_dark", "fuji", "kodak")
        seen_qss: set[str] = set()
        for tid in concrete:
            spec, qss = theme.build_theme(tid)
            self.assertEqual(spec.theme_id, tid)
            self.assertIn(spec.bg_canvas, qss)
            self.assertIn(spec.bg_sidebar, qss)
            self.assertIn(spec.accent, qss)
            self.assertIsNone(re.search(r"[$%]\{?[a-z_]+\}?", qss))
            seen_qss.add(qss)

        self.assertEqual(len(seen_qss), len(concrete))

    def test_mono_light_and_dark_invert_cleanly(self) -> None:
        light_spec, _ = theme.build_theme("mono_light")
        dark_spec, _ = theme.build_theme("mono_dark")
        self.assertEqual(light_spec.polarity, "light")
        self.assertEqual(dark_spec.polarity, "dark")
        self.assertNotEqual(light_spec.bg_canvas, dark_spec.bg_canvas)
        self.assertEqual(light_spec.accent_fg, "#FFFFFF")
        self.assertEqual(dark_spec.accent_fg, "#111113")

    def test_auto_theme_resolves_to_daylight_or_darkroom(self) -> None:
        d_spec, _ = theme.build_theme("auto", system_polarity="dark")
        l_spec, _ = theme.build_theme("auto", system_polarity="light")
        self.assertEqual(d_spec.polarity, "dark")
        self.assertEqual(d_spec.resolved_id, "darkroom")
        self.assertEqual(l_spec.polarity, "light")
        self.assertEqual(l_spec.resolved_id, "daylight")

    def test_theme_swatch_icon_non_null(self) -> None:
        for tid in theme.THEME_IDS:
            icon = theme.make_theme_swatch_icon(tid, system_polarity="light")
            self.assertFalse(icon.isNull())


if __name__ == "__main__":
    unittest.main()
