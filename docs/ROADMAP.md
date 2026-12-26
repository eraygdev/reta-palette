# Project Roadmap

## Color & Palette Generator
- [x] Hex color validation and 3-digit to 6-digit `#RRGGBB` normalization (`src/reta_palette/generator.py`)
- [x] Perceptual sRGB / Oklab / Oklch conversions with binary-search sRGB gamut clamping (`src/reta_palette/generator.py`)
- [x] Automatic and explicit material mode classification (`natural`, `vibrant`, and achromatic handling) (`src/reta_palette/generator.py`, `src/reta_palette/constants.py`)
- [x] 5-tone foreground and background ramp generation (`highlight`, `base`, `dark1`, `dark2`, `dark3`) with perceptual hue shifting (`src/reta_palette/generator.py`, `src/reta_palette/constants.py`)
- [x] CSS custom property parser supporting `[Category]` section headers and `natural`/`vibrant` inline tags (`src/reta_palette/generator.py`)
- [x] Palette formatters and serializers for CSS variables, GIMP Palette (`.gpl`), and JSON dictionaries (`src/reta_palette/generator.py`)
- [x] Public Python package API exports (`src/reta_palette/__init__.py`)

## Palette & Category Persistence Store
- [x] **Thread-Safe JSON Store & Base Tone Persistence**: Atomic JSON writes storing raw color inputs with derived `fg.base` and `bg.base` (`src/reta_palette/store.py`)
- [x] Automatic seeding from legacy `my-colors.css` when `palettes.json` is missing (`src/reta_palette/store.py`, `src/reta_palette/constants.py`)
- [x] Palette CRUD operations (`list`, `create`, `update`, `delete`) with name, hex, material, and category validation (`src/reta_palette/store.py`)
- [x] Category management (`create`, `rename` with merge and case-only support, `delete` with non-empty guard) (`src/reta_palette/store.py`)
- [x] **Store Export Methods**: Store-level CSS, `.gpl`, and external JSON export with derived `fg.base` / `bg.base` (`src/reta_palette/store.py`)

## HTTP Server & REST API
- [x] Local multi-threaded HTTP catalog server with single-instance detection and `--new-window` browser / multi-URL studio auto-launch (`src/reta_palette/server.py`, `src/reta_palette/constants.py`)
- [x] Tab heartbeat/bye tracking with grace-period watchdog auto-shutdown, `--keep-alive` opt-out, and `SIGTERM`/`SIGTSTP` handling (`src/reta_palette/server.py`, `src/reta_palette/constants.py`)
- [x] REST endpoints for health, client configuration, palette CRUD, category management, and CSS/GPL downloads (`src/reta_palette/server.py`)
- [x] Static asset, shared external theme CSS (`reta-ui-theme.css` / `RETA_THEME_FILE`) with bundled build-synced fallback, and catalog HTML serving with MIME allowlist and path traversal guards (`src/reta_palette/server.py`, `src/reta_palette/constants.py`, `setup.py`)
- [x] Request security guards enforcing allowed `Host`, same-origin `Origin`/`Referer`, JSON `Content-Type`, and 2 MB body limit (`src/reta_palette/server.py`, `src/reta_palette/constants.py`)

## Web Catalog UI
- [x] Compact responsive catalog interface with split-view category sidebar (collapsing to horizontal strip on narrow/short screens), live search, segmented mode/backdrop controls (`Cave`, `Sky`, `Grid`), high-density palette cards, and 2-column add/edit form modal (`src/reta_palette/templates/catalog.html`, `src/reta_palette/static/css/common.css`)
- [x] 64x64 pixel-art FG/BG preview canvas renderer and interactive swatches with click-to-copy HEX and Shift+Click-to-copy CSS variable (`src/reta_palette/templates/catalog.html`, `src/reta_palette/static/js/core.js`)
- [x] Modals for adding/editing palettes, confirming deletions, and managing/renaming/merging categories (`src/reta_palette/templates/catalog.html`, `src/reta_palette/static/css/common.css`)
- [x] Client-side `.gpl` downloads, CSS snippet copy, server export links, and optional external pixel editor links (`src/reta_palette/templates/catalog.html`, `src/reta_palette/static/js/core.js`)
- [x] Cross-tab state sync via `BroadcastChannel` and `localStorage`, server-driven client config (`/api/config`), tab lifecycle beacons, and toast notifications (`src/reta_palette/static/js/core.js`, `src/reta_palette/templates/catalog.html`)
- [x] External shared UI theme CSS tokens (`--PALETTE_*`) decoupled from palette data (`~/Masaüstü/reta-studio/reta-ui-theme.css`, `src/reta_palette/static/css/common.css`)

## CLI, Packaging & Test Suite
- [x] **CLI & External Sync Targets**: `reta-palette` CLI with `serve`, `generate`, and `export` (`--palettes`, `--gpl`, `--json`, `-o`/`--out`), plus `make export-json`, `make sync-data`, and additive `make import-data` (`PaletteStore.import_missing_from`) syncing between `palettes.json` and `../data/palette.json` (`src/reta_palette/cli.py`, `src/reta_palette/store.py`, `Makefile`, `pyproject.toml`)
- [x] Package configuration and developer task targets for install, serve, export, and cleanup (`pyproject.toml`, `Makefile`)
- [x] Unit test suite, `py_compile` syntax check, colored test runner, and `ruff`/`mypy` (`make check`) targets covering generator math/formatting, store CRUD/seeding/validation, and server routes/lifecycle/security (`tests/run.sh`, `tests/runner.py`, `tests/test_generator.py`, `tests/test_store.py`, `tests/test_server.py`, `Makefile`)