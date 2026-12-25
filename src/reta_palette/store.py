from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from reta_palette.constants import (
    DEFAULT_CATEGORY,
    DEFAULT_GPL_NAME,
    DEFAULT_MATERIAL_HINT,
    DEFAULT_PALETTES_FILE,
    EMPTY_CSS_OUTPUT,
    GPL_COLUMNS,
    GPL_HEADER,
    LEGACY_CSS_FILE,
    MATERIAL_NATURAL,
    MATERIAL_VIBRANT,
    MAX_CATEGORY_LEN,
    PALETTE_NAME_MAX_LEN,
    STORE_VERSION,
)
from reta_palette.generator import (
    ColorEntry,
    GeneratedPalette,
    format_palette_css,
    format_palette_gpl,
    generate_palette,
    palette_to_dict,
    parse_css_colors,
    validate_hex_color,
)

PALETTE_NAME_PATTERN = re.compile(rf"^[a-zA-Z0-9][a-zA-Z0-9_-]{{0,{PALETTE_NAME_MAX_LEN - 1}}}$")
INVALID_CATEGORY_CHARS = set("/\\[]\r\n\t\0")
ENTRY_FG_KEY = "fg"
ENTRY_BG_KEY = "bg"
ENTRY_BASE_TONE_KEY = "base"
SERIALIZED_FG_KEY = "foreground"
SERIALIZED_BG_KEY = "background"


class StorageError(Exception):
    """Base error for palette persistence."""


class ValidationError(StorageError):
    """Input data validation failed."""


class NotFoundError(StorageError):
    """Requested resource does not exist."""


class ConflictError(StorageError):
    """Target resource already exists."""


@dataclass(frozen=True)
class PaletteStoragePaths:
    palettes_file: Path = DEFAULT_PALETTES_FILE
    legacy_css_file: Path | None = LEGACY_CSS_FILE
    seed_if_missing: bool = True
    include_base_tones: bool = False


@dataclass(frozen=True)
class PaletteMutation:
    name: str
    hex_code: str
    material: str | None
    category: str


@dataclass(frozen=True)
class CategoryRename:
    old_name: str
    new_name: str
    merge: bool = False


def validate_palette_name(name: str) -> str:
    """Validate and trim palette token name."""
    clean = name.strip()
    if not PALETTE_NAME_PATTERN.match(clean):
        raise ValidationError(
            "Palette name must start with a letter or digit and use only letters, digits, '-' or '_'."
        )
    return clean


def validate_category_name(category: str) -> str:
    """Validate and trim category folder/group name."""
    clean = category.strip()
    if not clean or len(clean) > MAX_CATEGORY_LEN:
        raise ValidationError(f"Category name must be 1-{MAX_CATEGORY_LEN} characters.")
    if ".." in clean or any(ch in INVALID_CATEGORY_CHARS for ch in clean):
        raise ValidationError("Category name contains invalid characters.")
    if clean == ".":
        raise ValidationError("Category name is not allowed.")
    return clean


def _validate_material_hint(material: str | None) -> str | None:
    if material is None:
        return None
    clean = material.strip().lower()
    if not clean or clean == DEFAULT_MATERIAL_HINT:
        return None
    if clean in (MATERIAL_NATURAL, MATERIAL_VIBRANT):
        return clean
    raise ValidationError(f"Unsupported material mode: '{material}'")


def _validate_palette_mutation(
    mutation: PaletteMutation,
) -> tuple[str, str, str | None, str]:
    name = validate_palette_name(mutation.name)
    try:
        hex_code = validate_hex_color(mutation.hex_code)
    except ValueError as err:
        raise ValidationError(str(err)) from err
    material = _validate_material_hint(mutation.material)
    category = validate_category_name(mutation.category)
    return name, hex_code, material, category


def _build_stored_entry(
    entry: ColorEntry,
    previous: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_hex = validate_hex_color(entry.hex_code)
    normalized_entry = ColorEntry(
        name=entry.name,
        hex_code=normalized_hex,
        material=entry.material,
        category=entry.category,
    )
    generated = generate_palette(normalized_entry)
    serialized = palette_to_dict(generated, entry.material)

    # Preserve extra future tone keys when syncing existing entries
    prev_fg = previous.get(ENTRY_FG_KEY) if previous else None
    prev_bg = previous.get(ENTRY_BG_KEY) if previous else None
    fg_tones = dict(prev_fg) if isinstance(prev_fg, dict) else {}
    bg_tones = dict(prev_bg) if isinstance(prev_bg, dict) else {}
    fg_tones[ENTRY_BASE_TONE_KEY] = str(serialized[SERIALIZED_FG_KEY][ENTRY_BASE_TONE_KEY])
    bg_tones[ENTRY_BASE_TONE_KEY] = str(serialized[SERIALIZED_BG_KEY][ENTRY_BASE_TONE_KEY])

    return {
        "name": entry.name,
        "hex": normalized_hex,
        "material": entry.material,
        "category": entry.category,
        ENTRY_FG_KEY: fg_tones,
        ENTRY_BG_KEY: bg_tones,
    }


def _sync_entry_bases(raw_entry: dict[str, Any]) -> dict[str, Any]:
    raw_material = raw_entry.get("material")
    material = str(raw_material) if isinstance(raw_material, str) else None
    entry = ColorEntry(
        name=str(raw_entry["name"]),
        hex_code=str(raw_entry["hex"]),
        material=material,
        category=str(raw_entry.get("category") or DEFAULT_CATEGORY),
    )
    return _build_stored_entry(entry, previous=raw_entry)


def _write_json_atomic(target: Path, payload: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    encoded = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        tmp_path.write_bytes(encoded)
        os.replace(tmp_path, target)
    except OSError as err:
        tmp_path.unlink(missing_ok=True)
        raise StorageError(f"Failed writing '{target}': {err}") from err


def _deduplicate_categories(categories: list[str], entries: list[dict[str, Any]]) -> list[str]:
    ordered: list[str] = []
    seen_lower: set[str] = set()
    entry_categories = [str(entry.get("category") or DEFAULT_CATEGORY) for entry in entries]
    for cat in categories + entry_categories:
        clean = cat.strip()
        if not clean:
            continue
        lower = clean.lower()
        if lower not in seen_lower:
            seen_lower.add(lower)
            ordered.append(clean)
    return ordered


class PaletteStore:
    """Thread-safe JSON persistence and ramp builder for palettes."""

    def __init__(self, paths: PaletteStoragePaths | None = None) -> None:
        self._paths = paths or PaletteStoragePaths()
        self._lock = threading.RLock()

    @property
    def palettes_file(self) -> Path:
        return self._paths.palettes_file

    def _seed_from_legacy_css(self) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []
        categories: list[str] = []

        legacy = self._paths.legacy_css_file
        if legacy is not None and legacy.is_file():
            try:
                parsed = parse_css_colors(legacy.read_text(encoding="utf-8"))
            except (OSError, ValueError) as err:
                raise StorageError(f"Failed seeding from '{legacy}': {err}") from err

            for item in parsed:
                entries.append(_build_stored_entry(item))
        else:
            categories.append(DEFAULT_CATEGORY)

        store = {
            "version": STORE_VERSION,
            "categories": _deduplicate_categories(categories, entries),
            "entries": entries,
        }
        if self._paths.seed_if_missing:
            _write_json_atomic(self._paths.palettes_file, store)
        return store

    def _load_store(self) -> dict[str, Any]:
        if not self._paths.palettes_file.is_file():
            return self._seed_from_legacy_css()

        try:
            data = json.loads(self._paths.palettes_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as err:
            raise StorageError(f"Failed reading '{self._paths.palettes_file}': {err}") from err

        if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
            raise StorageError(f"Corrupt palette store '{self._paths.palettes_file}'.")

        raw_categories = data.get("categories", [])
        categories = (
            [str(cat) for cat in raw_categories] if isinstance(raw_categories, list) else []
        )
        entries: list[dict[str, Any]] = []
        for raw_entry in data["entries"]:
            if (
                not isinstance(raw_entry, dict)
                or not isinstance(raw_entry.get("name"), str)
                or not isinstance(raw_entry.get("hex"), str)
            ):
                raise StorageError(f"Corrupt palette entry in '{self._paths.palettes_file}'.")
            entries.append(raw_entry)

        return {
            "version": STORE_VERSION,
            "categories": _deduplicate_categories(categories, entries),
            "entries": entries,
        }

    def _save_store(self, store: dict[str, Any]) -> None:
        synced_entries: list[dict[str, Any]] = []
        for raw_entry in store["entries"]:
            try:
                synced_entries.append(_sync_entry_bases(raw_entry))
            except ValueError as err:
                raise StorageError(f"Invalid palette entry in store: {err}") from err
        store["entries"] = synced_entries
        store["categories"] = _deduplicate_categories(store["categories"], store["entries"])
        _write_json_atomic(self._paths.palettes_file, store)

    def _append_category_if_missing(self, store: dict[str, Any], category: str) -> None:
        if category.lower() not in {c.lower() for c in store["categories"]}:
            store["categories"].append(category)

    def _generate_all(self, store: dict[str, Any]) -> list[tuple[GeneratedPalette, str | None]]:
        generated: list[tuple[GeneratedPalette, str | None]] = []
        for raw in store["entries"]:
            entry = ColorEntry(
                name=str(raw["name"]),
                hex_code=str(raw["hex"]),
                material=raw.get("material"),
                category=str(raw.get("category") or DEFAULT_CATEGORY),
            )
            try:
                generated.append((generate_palette(entry), entry.material))
            except ValueError as err:
                raise StorageError(f"Invalid palette entry in store: {err}") from err
        return generated

    def _build_palette_response(self, store: dict[str, Any]) -> dict[str, Any]:
        palettes = [palette_to_dict(palette, hint) for palette, hint in self._generate_all(store)]
        return {
            "categories": list(store["categories"]),
            "palettes": palettes,
        }

    def list_palettes(self) -> dict[str, Any]:
        """Return generated palettes and ordered categories."""
        with self._lock:
            return self._build_palette_response(self._load_store())

    def create_palette(self, mutation: PaletteMutation) -> dict[str, Any]:
        """Add new color entry and persist."""
        name, hex_code, material, category = _validate_palette_mutation(mutation)
        with self._lock:
            store = self._load_store()
            if any(entry["name"].lower() == name.lower() for entry in store["entries"]):
                raise ConflictError(f"Palette '--{name}' already exists.")
            store["entries"].append(
                _build_stored_entry(
                    ColorEntry(
                        name=name,
                        hex_code=hex_code,
                        material=material,
                        category=category,
                    )
                )
            )
            self._append_category_if_missing(store, category)
            self._save_store(store)
            return self._build_palette_response(store)

    def update_palette(self, target_name: str, mutation: PaletteMutation) -> dict[str, Any]:
        """Update color properties, rename, or move category."""
        clean_target = validate_palette_name(target_name)
        new_name, hex_code, material, category = _validate_palette_mutation(mutation)
        with self._lock:
            store = self._load_store()
            entries = store["entries"]
            target_idx = next(
                (
                    i
                    for i, item in enumerate(entries)
                    if item["name"].lower() == clean_target.lower()
                ),
                None,
            )
            if target_idx is None:
                raise NotFoundError(f"Palette '--{clean_target}' not found.")

            duplicate = any(
                i != target_idx and item["name"].lower() == new_name.lower()
                for i, item in enumerate(entries)
            )
            if duplicate:
                raise ConflictError(f"Palette '--{new_name}' already exists.")

            entries[target_idx] = _build_stored_entry(
                ColorEntry(
                    name=new_name,
                    hex_code=hex_code,
                    material=material,
                    category=category,
                )
            )
            self._append_category_if_missing(store, category)
            self._save_store(store)
            return self._build_palette_response(store)

    def delete_palette(self, target_name: str) -> dict[str, Any]:
        """Remove color entry by name."""
        clean_target = validate_palette_name(target_name)
        with self._lock:
            store = self._load_store()
            remaining = [
                item for item in store["entries"] if item["name"].lower() != clean_target.lower()
            ]
            if len(remaining) == len(store["entries"]):
                raise NotFoundError(f"Palette '--{clean_target}' not found.")
            store["entries"] = remaining
            self._save_store(store)
            return self._build_palette_response(store)

    def create_category(self, category_name: str) -> dict[str, Any]:
        """Create an empty category."""
        clean_name = validate_category_name(category_name)
        with self._lock:
            store = self._load_store()
            if any(cat.lower() == clean_name.lower() for cat in store["categories"]):
                raise ConflictError(f"Category '{clean_name}' already exists.")
            store["categories"].append(clean_name)
            self._save_store(store)
            return self._build_palette_response(store)

    def rename_category(self, rename: CategoryRename) -> dict[str, Any]:
        """Rename a category or merge into target."""
        old_name = validate_category_name(rename.old_name)
        new_name = validate_category_name(rename.new_name)
        with self._lock:
            store = self._load_store()
            if old_name not in store["categories"]:
                raise NotFoundError(f"Category '{old_name}' not found.")

            existing_target = next(
                (cat for cat in store["categories"] if cat.lower() == new_name.lower()),
                None,
            )
            is_case_only = old_name.lower() == new_name.lower()
            if existing_target and not is_case_only and not rename.merge:
                raise ConflictError(
                    f"Category '{existing_target}' already exists. Confirm merge to move colors."
                )

            final_name = existing_target if (existing_target and not is_case_only) else new_name
            for entry in store["entries"]:
                if (entry.get("category") or DEFAULT_CATEGORY) == old_name:
                    entry["category"] = final_name

            if existing_target and not is_case_only:
                store["categories"] = [c for c in store["categories"] if c != old_name]
            else:
                store["categories"] = [
                    final_name if c == old_name else c for c in store["categories"]
                ]
            self._save_store(store)
            return self._build_palette_response(store)

    def delete_category(self, category_name: str) -> dict[str, Any]:
        """Delete an empty category."""
        clean_name = validate_category_name(category_name)
        with self._lock:
            store = self._load_store()
            if clean_name not in store["categories"]:
                raise NotFoundError(f"Category '{clean_name}' not found.")

            in_use = any(
                (entry.get("category") or DEFAULT_CATEGORY) == clean_name
                for entry in store["entries"]
            )
            if in_use:
                raise ConflictError(
                    f"Category '{clean_name}' still has colors. Move or delete them first."
                )

            store["categories"] = [c for c in store["categories"] if c != clean_name]
            self._save_store(store)
            return self._build_palette_response(store)

    def export_css(self) -> str:
        """Render CSS custom properties for all palettes."""
        with self._lock:
            store = self._load_store()
            if not store["entries"]:
                return EMPTY_CSS_OUTPUT
            palettes = [palette for palette, _ in self._generate_all(store)]
            return format_palette_css(palettes)

    def export_gpl(self, palette_name: str = DEFAULT_GPL_NAME) -> str:
        """Render GIMP Palette (.gpl) for all palettes."""
        with self._lock:
            store = self._load_store()
            if not store["entries"]:
                return f"{GPL_HEADER}\nName: {palette_name}\nColumns: {GPL_COLUMNS}\n#\n"
            palettes = [palette for palette, _ in self._generate_all(store)]
            return format_palette_gpl(palettes, palette_name)

    def export_json_dict(self) -> dict[str, Any]:
        """Build JSON store payload with derived fg.base and bg.base tones."""
        with self._lock:
            store = self._load_store()
            entries: list[dict[str, Any]] = []
            for raw_entry in store["entries"]:
                try:
                    entries.append(_sync_entry_bases(raw_entry))
                except ValueError as err:
                    raise StorageError(f"Invalid palette entry in store: {err}") from err
            return {
                "version": STORE_VERSION,
                "categories": list(store["categories"]),
                "entries": entries,
            }

    def import_missing_from(self, source_path: Path) -> dict[str, Any]:
        """Import palettes and categories missing from this store."""
        try:
            raw_data = json.loads(source_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as err:
            raise StorageError(f"Failed reading '{source_path}': {err}") from err

        if not isinstance(raw_data, dict) or not isinstance(raw_data.get("entries"), list):
            raise ValidationError(f"Invalid palette source file '{source_path}'.")

        raw_categories = raw_data.get("categories", [])
        src_categories = raw_categories if isinstance(raw_categories, list) else []

        with self._lock:
            store = self._load_store()
            existing_cats = {cat.lower() for cat in store["categories"]}
            existing_names = {entry["name"].lower() for entry in store["entries"]}
            added_categories: list[str] = []
            added_palettes: list[str] = []

            for raw_cat in src_categories:
                if not isinstance(raw_cat, str):
                    continue
                clean_cat = validate_category_name(raw_cat)
                if clean_cat.lower() not in existing_cats:
                    store["categories"].append(clean_cat)
                    existing_cats.add(clean_cat.lower())
                    added_categories.append(clean_cat)

            for raw_entry in raw_data["entries"]:
                if not isinstance(raw_entry, dict):
                    continue
                mutation = PaletteMutation(
                    name=str(raw_entry.get("name", "")),
                    hex_code=str(raw_entry.get("hex", "")),
                    material=(
                        str(raw_entry["material"])
                        if isinstance(raw_entry.get("material"), str)
                        else None
                    ),
                    category=str(raw_entry.get("category") or DEFAULT_CATEGORY),
                )
                name, hex_code, material, category = _validate_palette_mutation(mutation)
                if name.lower() in existing_names:
                    continue
                store["entries"].append(
                    _build_stored_entry(
                        ColorEntry(
                            name=name,
                            hex_code=hex_code,
                            material=material,
                            category=category,
                        )
                    )
                )
                existing_names.add(name.lower())
                added_palettes.append(name)
                if category.lower() not in existing_cats:
                    store["categories"].append(category)
                    existing_cats.add(category.lower())
                    added_categories.append(category)

            if added_categories or added_palettes:
                self._save_store(store)

            return {
                "addedCategories": added_categories,
                "addedPalettes": added_palettes,
                "total": len(store["entries"]),
            }

    def export_json_file(self, target: Path) -> dict[str, Any]:
        """Atomically write JSON store with derived fg.base and bg.base tones."""
        with self._lock:
            payload = self.export_json_dict()
            _write_json_atomic(target, payload)
            return payload
