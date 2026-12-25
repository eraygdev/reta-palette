from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from reta_palette.cli import main as cli_main
from reta_palette.store import (
    CategoryRename,
    ConflictError,
    NotFoundError,
    PaletteMutation,
    PaletteStoragePaths,
    PaletteStore,
    StorageError,
    ValidationError,
)


class PaletteStoreTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        root = Path(self._tmp_dir.name)
        self.paths = PaletteStoragePaths(
            palettes_file=root / "palettes.json",
            legacy_css_file=root / "my-colors.css",
        )
        self.store = PaletteStore(self.paths)

    def tearDown(self) -> None:
        self._tmp_dir.cleanup()

    def _assert_persisted_bases(
        self, response: dict[str, Any], index: int = 0
    ) -> dict[str, Any]:
        persisted = json.loads(self.paths.palettes_file.read_text(encoding="utf-8"))
        entry: dict[str, Any] = persisted["entries"][index]
        palette = response["palettes"][index]
        self.assertEqual(entry["fg"]["base"], palette["foreground"]["base"])
        self.assertEqual(entry["bg"]["base"], palette["background"]["base"])
        return entry

    def test_palette_crud_and_category_merge(self) -> None:
        initial = self.store.list_palettes()
        self.assertEqual(initial["categories"], ["General"])
        self.assertEqual(initial["palettes"], [])

        created = self.store.create_palette(
            PaletteMutation("grass", "#3BB143", "vibrant", "Terrain")
        )
        self.assertEqual([p["name"] for p in created["palettes"]], ["grass"])
        self.assertIn("Terrain", created["categories"])
        self._assert_persisted_bases(created)

        with self.assertRaises(ConflictError):
            self.store.create_palette(PaletteMutation("GRASS", "#3BB143", None, "Terrain"))

        updated = self.store.update_palette(
            "grass", PaletteMutation("emerald", "#2ECC71", "auto", "Gems")
        )
        self.assertEqual(updated["palettes"][0]["name"], "emerald")
        self.assertEqual(updated["palettes"][0]["category"], "Gems")
        self._assert_persisted_bases(updated)

        self.store.create_category("Blocks")
        with self.assertRaises(ConflictError):
            self.store.rename_category(CategoryRename("Gems", "Blocks", merge=False))

        merged = self.store.rename_category(CategoryRename("Gems", "Blocks", merge=True))
        self.assertEqual(merged["palettes"][0]["category"], "Blocks")
        self.assertNotIn("Gems", merged["categories"])

        with self.assertRaises(ConflictError):
            self.store.delete_category("Blocks")

        self.store.delete_palette("emerald")
        after_cat_del = self.store.delete_category("Blocks")
        self.assertNotIn("Blocks", after_cat_del["categories"])

    def test_legacy_css_seeding_export_and_guards(self) -> None:
        self.assertEqual(self.store.export_css(), ":root {}\n")
        self.assertIn("GIMP Palette", self.store.export_gpl())

        self.paths.palettes_file.unlink(missing_ok=True)
        assert self.paths.legacy_css_file is not None
        self.paths.legacy_css_file.write_text(
            "/* [Terrain] */\n--mud: #6B4423; /* natural */\n",
            encoding="utf-8",
        )
        seeded = self.store.list_palettes()
        self.assertEqual(seeded["categories"], ["Terrain"])
        self.assertEqual(seeded["palettes"][0]["name"], "mud")
        self.assertTrue(self.paths.palettes_file.is_file())
        self._assert_persisted_bases(seeded)

        self.assertIn("--mud-highlight:", self.store.export_css())
        self.assertIn("mud-bg-dark-3", self.store.export_gpl())

        renamed_case = self.store.rename_category(CategoryRename("Terrain", "terrain"))
        self.assertEqual(renamed_case["categories"], ["terrain"])

        with self.assertRaises(ValidationError):
            self.store.create_palette(PaletteMutation("../bad", "#112233", None, "terrain"))

        for op in (
            lambda: self.store.update_palette(
                "missing", PaletteMutation("n", "#112233", None, "terrain")
            ),
            lambda: self.store.delete_palette("missing"),
            lambda: self.store.rename_category(CategoryRename("Ghost", "New")),
            lambda: self.store.delete_category("Ghost"),
        ):
            with self.subTest(op=op):
                with self.assertRaises(NotFoundError):
                    op()

        self.paths.palettes_file.write_text(
            json.dumps({"version": 1, "entries": [{"name": "x", "hex": "not-hex"}]}),
            encoding="utf-8",
        )
        with self.assertRaises(StorageError):
            self.store.list_palettes()

    def test_legacy_entries_compatibility_and_base_backfill(self) -> None:
        self.paths.palettes_file.write_text(
            json.dumps(
                {
                    "version": 1,
                    "categories": ["Terrain"],
                    "entries": [
                        {
                            "name": "dirt",
                            "hex": "#4A2B0E",
                            "material": "natural",
                            "category": "Terrain",
                        },
                        {
                            "name": "stone",
                            "hex": "#808080",
                            "material": "natural",
                            "category": "Terrain",
                            "fg": {"highlight": "#AAAAAA", "base": "#000000"},
                        },
                    ],
                }
            ),
            encoding="utf-8",
        )

        listed = self.store.list_palettes()
        self.assertEqual([p["name"] for p in listed["palettes"]], ["dirt", "stone"])

        self.store.create_category("Props")
        for idx in range(2):
            with self.subTest(index=idx):
                entry = self._assert_persisted_bases(listed, index=idx)
                if idx == 1:
                    self.assertEqual(entry["fg"]["highlight"], "#AAAAAA")


if __name__ == "__main__":
    unittest.main()
