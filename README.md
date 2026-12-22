# reta-palette

Perceptual Oklab/Oklch pixel-art palette ramp generator, JSON store, CLI, and standalone web catalog.

## Installation

Requires Python 3.10+ (zero external runtime dependencies).

```bash
pip install -e .
```

## Quick Start

```bash
# Launch the interactive Web Catalog (http://127.0.0.1:8766)
make catalog
# or via installed CLI:
reta-palette serve

# Generate CSS / .gpl / JSON directly from a source CSS file
reta-palette generate input.css --css palette.css --gpl palette.gpl

# Export an existing palette store
make export-css
make export-gpl
```

## Shared Store & UI Theme

Set `RETA_PALETTES_FILE` to share one JSON file across `reta-palette` and `reta-pixel-editor` (auto-created if missing). The UI theme resolves `../reta-ui-theme.css` automatically (or via `RETA_THEME_FILE` / `--theme`), falls back to the bundled `static/css/theme.css` when absent, and syncs bundled defaults during `make install` / package builds:

```bash
RETA_PALETTES_FILE=../data/palette.json RETA_THEME_FILE=../reta-ui-theme.css make catalog EDITOR_URL=http://127.0.0.1:8765/editor
```

## Python Library Usage

```python
from reta_palette import (
    ColorEntry,
    PaletteStoragePaths,
    PaletteStore,
    format_palette_css,
    format_palette_gpl,
    generate_palette,
)

palette = generate_palette(ColorEntry(name="grass", hex_code="#3BB143"))
print(format_palette_css([palette]))
print(format_palette_gpl([palette]))

store = PaletteStore(PaletteStoragePaths())
data = store.list_palettes()
```