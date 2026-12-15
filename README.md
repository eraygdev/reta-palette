<!--
═══════════════════════════════════════════════════════════════════════════
AI INSTRUCTIONS — read before filling this template:

1. Replace every [BRACKETED_PLACEHOLDER] with real content verified from the codebase.
2. Delete sections, table rows, and badges that do not apply:
   - No Docker Hub image → remove Docker Pulls badge.
   - No GitHub Releases binaries → remove Total / Linux / macOS / Windows download badges.
   - No screenshots, GIFs, or demo images found in the repo (e.g. docs/screenshots/, assets/) → remove the Screenshots section. Do NOT invent image paths.
   - Simple script/library → remove Architecture section if redundant.
   - CLI, C app, algorithm benchmark, or dataset repo → delete API/Port/Database lines and adapt Quick Start / Usage / Development commands (e.g., gcc, go build, pytest, npm) instead of forcing `make`.
3. Keep ONLY the Usage subsection(s) that match the project (API, CLI, or Library).
4. Never leave empty `]()` links on static badges; use `![Alt](url)` for non-clickable badges.
5. Do NOT leave "TBD" in the final public README. Either ask/verify the missing detail or remove the unfinished line/section.
6. Verify that a `LICENSE` file actually exists in the repo before linking to `(LICENSE)`.
7. Remove all <!-- HTML comments -->, including this block, from the final output.
8. Keep the tone factual, concise, and engineering-focused. No marketing fluff.
9. Preserve markdown structure cleanly (headings, tables, fenced code blocks).
═══════════════════════════════════════════════════════════════════════════
-->

# reta-palette

> [TAGLINE — one sentence, max 120 characters. What does it do and for whom?]

[![License](https://img.shields.io/badge/License-[LICENSE_TYPE]-blue.svg)](LICENSE)
![Language](https://img.shields.io/badge/[PRIMARY_LANGUAGE]-[VERSION]-informational)
![Status](https://img.shields.io/badge/status-[STATUS]-brightgreen)
[![CI](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/actions/workflows/[WORKFLOW_FILE]/badge.svg)](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/actions/workflows/[WORKFLOW_FILE])
[![Release](https://img.shields.io/github/v/release/[GITHUB_USERNAME]/[REPO_NAME])](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/releases)

[![Stars](https://img.shields.io/github/stars/[GITHUB_USERNAME]/[REPO_NAME]?style=flat)](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/stargazers)
[![Forks](https://img.shields.io/github/forks/[GITHUB_USERNAME]/[REPO_NAME]?style=flat)](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/network/members)
[![Pull Requests](https://img.shields.io/github/issues-pr/[GITHUB_USERNAME]/[REPO_NAME]?label=PRs%20open)](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/pulls)
[![Closed PRs](https://img.shields.io/github/issues-pr-closed/[GITHUB_USERNAME]/[REPO_NAME]?label=PRs%20closed)](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/pulls?q=is%3Apr+is%3Aclosed)
[![Docker Pulls](https://img.shields.io/docker/pulls/[DOCKER_USERNAME]/[IMAGE_NAME])](https://hub.docker.com/r/[DOCKER_USERNAME]/[IMAGE_NAME])

[![Total Downloads](https://img.shields.io/github/downloads/[GITHUB_USERNAME]/[REPO_NAME]/total?label=total%20downloads)](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/releases)
[![Linux Downloads](https://img.shields.io/github/downloads/[GITHUB_USERNAME]/[REPO_NAME]/latest/[LINUX_ASSET_NAME]?label=linux%20downloads)](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/releases)
[![macOS Downloads](https://img.shields.io/github/downloads/[GITHUB_USERNAME]/[REPO_NAME]/latest/[MACOS_ASSET_NAME]?label=macos%20downloads)](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/releases)
[![Windows Downloads](https://img.shields.io/github/downloads/[GITHUB_USERNAME]/[REPO_NAME]/latest/[WINDOWS_ASSET_NAME]?label=windows%20downloads)](https://github.com/[GITHUB_USERNAME]/[REPO_NAME]/releases)

---

Perceptual Oklab/Oklch pixel-art palette ramp generator, JSON store, CLI, and standalone web catalog.

## Installation

Requires Python 3.10+ (zero external runtime dependencies).

```bash
# Install from GitHub or local directory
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

# Export an existing palettes.json store
make export-css
make export-gpl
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

## Syncing with `reta-pixel-editor`

To enable `Draw ↗` and `Open Editor ↗` buttons in the catalog, pass `--editor-url`:

```bash
make catalog EDITOR_URL=http://127.0.0.1:8765/editor
```