import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re
import unittest

from app.ui import theme


class TestThemeSystem(unittest.TestCase):
    def test_all_built_in_modes_and_accents_build_clean_qss(self) -> None:
        expected_accents = ("mono", "cobalt", "emerald", "amber", "violet", "coral")
        for acc in expected_accents:
            self.assertIn(acc, theme.ACCENT_PRESETS)

        seen_qss: set[str] = set()
        for polarity in ("light", "dark"):
            for acc in expected_accents:
                spec, qss = theme.build_theme(polarity, acc, system_polarity=polarity)
                self.assertEqual(spec.polarity, polarity)
                self.assertEqual(spec.accent_key, acc)
                self.assertIn(spec.bg_app, qss)
                self.assertIn(spec.accent, qss)
                self.assertIsNone(re.search(r"[$%]\{?[a-z_]+\}?", qss))
                seen_qss.add(qss)

        # Every polarity x accent combination must produce a distinct QSS theme
        self.assertEqual(len(seen_qss), len(expected_accents) * 2)

    def test_mono_light_and_dark_invert_cleanly_without_chromatic_accent(self) -> None:
        light_spec, _ = theme.build_theme("light", "mono")
        dark_spec, _ = theme.build_theme("dark", "mono")
        self.assertEqual(light_spec.bg_app, "#F2F2F4")
        self.assertEqual(dark_spec.bg_app, "#121215")
        self.assertNotEqual(light_spec.accent, dark_spec.accent)
        self.assertEqual(light_spec.accent_fg, "#FFFFFF")
        self.assertEqual(dark_spec.accent_fg, "#121215")

    def test_auto_mode_follows_system_polarity(self) -> None:
        self.assertEqual(theme.resolve_polarity("auto", system_polarity="dark"), "dark")
        self.assertEqual(theme.resolve_polarity("auto", system_polarity="light"), "light")
        self.assertEqual(theme.resolve_polarity("light", system_polarity="dark"), "light")
        self.assertEqual(theme.resolve_polarity("dark", system_polarity="light"), "dark")


if __name__ == "__main__":
    unittest.main()
