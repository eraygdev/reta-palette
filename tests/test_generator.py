from __future__ import annotations

import unittest

from reta_palette.constants import DEFAULT_CATEGORY, MATERIAL_NATURAL, MATERIAL_VIBRANT, TONE_DEFS
from reta_palette.generator import (
    ColorEntry,
    format_palette_css,
    format_palette_gpl,
    generate_palette,
    palette_to_dict,
    parse_css_colors,
    validate_hex_color,
)


class PaletteGenerationTestCase(unittest.TestCase):
    def test_validate_hex_color(self) -> None:
        for raw, expected in (("#abc", "#AABBCC"), ("3bb143", "#3BB143"), (" #0f8 ", "#00FF88")):
            with self.subTest(raw=raw):
                self.assertEqual(validate_hex_color(raw), expected)

        for invalid in ("", "#12", "#GGGGGG", "not-hex"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    validate_hex_color(invalid)

    def test_parse_css_colors_comments_categories_and_errors(self) -> None:
        for invalid_css in ("", "   \n  ", "/* [Empty] */\n/* just a comment */"):
            with self.subTest(css=invalid_css):
                with self.assertRaises(ValueError):
                    parse_css_colors(invalid_css)

        css_text = """
        /* decorative header ignored */
        --wood: #6b4423;
        /* [FX] */
        /* ignored note */
        --spark: #ffd700; /* vibrant */
        --ash: #707070; /* natural */
        """
        entries = parse_css_colors(css_text)
        self.assertEqual(
            entries,
            [
                ColorEntry("wood", "#6B4423", None, DEFAULT_CATEGORY),
                ColorEntry("spark", "#FFD700", MATERIAL_VIBRANT, "FX"),
                ColorEntry("ash", "#707070", MATERIAL_NATURAL, "FX"),
            ],
        )

    def test_generate_palette_modes_achromatic_and_gamut_bounds(self) -> None:
        cases = [
            ("black", "#000000", None, MATERIAL_NATURAL),
            ("gray", "#808080", None, MATERIAL_NATURAL),
            ("white", "#FFFFFF", None, MATERIAL_NATURAL),
            ("amber_natural", "#C48A2A", MATERIAL_NATURAL, MATERIAL_NATURAL),
            ("neon_green", "#00FF00", MATERIAL_VIBRANT, MATERIAL_VIBRANT),
            ("neon_magenta", "#FF00FF", MATERIAL_VIBRANT, MATERIAL_VIBRANT),
            ("muted_forced_vibrant", "#7A6A58", MATERIAL_VIBRANT, MATERIAL_VIBRANT),
            ("vivid_forced_natural", "#E0115F", MATERIAL_NATURAL, MATERIAL_NATURAL),
        ]
        for name, hex_code, hint, expected_mode in cases:
            with self.subTest(name=name):
                entry = ColorEntry(name, hex_code, hint, "Test")
                palette = generate_palette(entry)
                self.assertEqual(palette.material, expected_mode)
                self.assertGreater(
                    palette.foreground.highlight.lightness, palette.foreground.base.lightness
                )
                self.assertLess(
                    palette.foreground.dark3.lightness, palette.foreground.base.lightness
                )
                serialized = palette_to_dict(palette, hint)
                self.assertEqual(serialized["materialHint"], hint or "auto")
                for ramp_name in ("foreground", "background"):
                    ramp = serialized[ramp_name]
                    self.assertEqual(set(ramp.keys()), {tone["key"] for tone in TONE_DEFS})
                    for val in ramp.values():
                        self.assertRegex(val, r"^#[0-9A-F]{6}$")

    def test_format_css_and_gpl(self) -> None:
        with self.assertRaises(ValueError) as err_ctx:
            generate_palette(ColorEntry("broken", "#12345", None, "Test"))
        self.assertIn("--broken", str(err_ctx.exception))

        with self.assertRaises(ValueError):
            format_palette_css([])
        with self.assertRaises(ValueError):
            format_palette_gpl([])

        palette = generate_palette(ColorEntry("leaf", "#3BB143", None, "Nature"))
        css_text = format_palette_css([palette])
        self.assertTrue(css_text.startswith(":root {\n"))
        self.assertTrue(css_text.endswith("}\n"))
        for tone in TONE_DEFS:
            self.assertIn(f"--leaf-{tone['cssSuffix']}:", css_text)
            self.assertIn(f"--leaf-bg-{tone['cssSuffix']}:", css_text)

        gpl_text = format_palette_gpl([palette], "nature")
        self.assertTrue(gpl_text.startswith("GIMP Palette\nName: nature\nColumns: 5\n#\n"))
        self.assertIn("\tleaf-highlight", gpl_text)
        self.assertIn("\tleaf-bg-dark-3", gpl_text)


if __name__ == "__main__":
    unittest.main()
