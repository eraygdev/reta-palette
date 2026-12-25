# System Architecture — `reta-palette`

## 1. System Overview & Tech Stack

`reta-palette` is a standalone perceptual pixel-art color ramp generator, JSON persistence store, CLI tool, and local web catalog. Given base hex colors, it computes 5-tone foreground and background ramps (`highlight`, `base`, `dark1`, `dark2`, `dark3`) in Oklab/Oklch perceptual color space with sRGB gamut clamping.

| Component | Technology / Mechanism | Notes |
| --- | --- | --- |
| Language & Runtime | Python 3.10+ (stdlib only) | Zero third-party runtime dependencies |
| Web Backend | `http.server.ThreadingHTTPServer` | Multi-threaded REST + static asset server |
| Web Frontend | Vanilla HTML5, CSS3, ES Modules | `64x64` Canvas preview, `BroadcastChannel` + `localStorage` |
| Persistence | Atomic JSON file (`palettes.json`) | Seeded optionally from legacy `my-colors.css` |
| Packaging & Tasks | `setuptools` (`pyproject.toml`), `Makefile` | Console script `reta-palette = reta_palette.cli:main` |
| Quality & Tests | `unittest`, `py_compile`, `ruff`, `mypy` | `tests/run.sh`, `tests/runner.py`, `make check` |

### Entry Points & External Boundaries (Black-Box)

* **CLI Entry Point:** `reta-palette` (`src/reta_palette/cli.py:main`) — subcommands `serve` (default), `generate`, and `export`.
* **Library API:** `src/reta_palette/__init__.py` — exports generator functions, dataclasses, `PaletteStore`, exceptions, and core constants.
* **Web UI Entry Point:** `GET /` (aliases: `/palette`, `/palette.html`) serving `templates/catalog.html`.
* **External Sibling Theme (`reta-ui-theme.css`):** Optional external CSS file resolved via `--theme`, `RETA_THEME_FILE`, or `../reta-ui-theme.css`; treated as an external token source (`--PALETTE_*`). Falls back to bundled `static/css/theme.css` when unresolved.
* **External Pixel Editor (`RETA_EDITOR_URL` / `--editor-url`):** Optional URL used only to render `Open Editor ↗` and `Draw ↗` links (`<editor_url>?palette=<name>`).
* **Shared Store Path (`RETA_PALETTES_FILE` / `--palettes`) & External Data Sync (`make sync-data`):** Optional path allowing sibling tools to share a store file, plus `export --json -o ../data/palette.json` to write `fg.base` and `bg.base` strictly to external sibling data files without polluting the internal `palettes.json`.
* **Task Runner (`~/.reta/lib/base.mk`):** External Makefile include providing base targets (`help`, `check`, `test`, `clean`).

---

## 2. Directory Structure & Naming Conventions

```text
reta-palette/
├── pyproject.toml                  # Package metadata, script entrypoint, ruff/mypy config
├── Makefile                        # Install, theme sync, serve/export, test/check targets
├── README.md                       # Setup, CLI, shared store, and library usage
├── palettes.json                   # Default runtime store (gitignored; auto-created)
├── docs/
│   └── ROADMAP.md                  # Feature roadmap
├── src/reta_palette/
│   ├── __init__.py                 # Public package API surface
│   ├── constants.py                # SSOT constants, routes, limits, config & theme resolvers
│   ├── generator.py                # Pure Oklab/Oklch math, CSS parser, CSS/GPL/dict formatters
│   ├── store.py                    # Thread-safe atomic JSON store, CRUD, legacy CSS seeding
│   ├── server.py                   # HTTP catalog server, REST router, security & watchdog
│   ├── cli.py                      # argparse CLI dispatcher
│   ├── templates/
│   │   └── catalog.html            # Catalog SPA HTML/CSS/ES module controller
│   └── static/
│       ├── css/
│       │   ├── theme.css           # Bundled fallback --PALETTE_* theme tokens
│       │   └── common.css          # Shared layout, button, modal, toast styles
│       └── js/
│           └── core.js             # Hex helpers, apiJson, toaster, tab lifecycle & sync
└── tests/
    ├── run.sh                      # Syntax check (py_compile) + test runner wrapper
    ├── runner.py                   # Colored unittest discovery runner
    ├── test_generator.py           # Hex validation, CSS parsing, ramp math & export tests
    ├── test_store.py               # Store CRUD, merge, seeding, validation & error tests
    └── test_server.py              # HTTP routes, CRUD, security guards & watchdog tests
```

### Naming & Token Conventions

* **Palette Names:** `^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$` (case-insensitive uniqueness).
* **Generated CSS Variables:** `--<name>-<suffix>` (foreground) and `--<name>-bg-<suffix>` (background), where `<suffix>` is `highlight`, `base`, `dark-1`, `dark-2`, or `dark-3`.
* **Categories:** 1–48 characters; forbids `/`, `\`, `[`, `]`, `..`, `.`, and control characters (case-insensitive uniqueness).
* **UI Theme Tokens:** `--PALETTE_*` CSS custom properties consumed by `common.css` and `catalog.html`.

---

## 3. Layers, Design Patterns & Module Responsibilities

The codebase follows a strict layered architecture separating pure domain logic, persistence, HTTP transport, and UI/CLI presentation.

```text
+-------------------------------------------------------------------+
| Presentation Layer                                                |
|  - cli.py (CLI args & env vars)                                   |
|  - catalog.html + static/js/core.js (Browser SPA & Canvas UI)     |
+---------------------------------+---------------------------------+
                                  | Direct Call / HTTP REST (JSON)
+---------------------------------v---------------------------------+
| Transport & Lifecycle Layer (server.py)                           |
|  - PaletteCatalogServer (ThreadingHTTPServer + client watchdog)   |
|  - CatalogRequestHandler (routing, Host/Origin/size guards)       |
+---------------------------------+---------------------------------+
                                  | Parameter Objects & Domain Errors
+---------------------------------v---------------------------------+
| Persistence Layer (store.py)                                      |
|  - PaletteStore (Repository, RLock, atomic temp+replace I/O)      |
+---------------------------------+---------------------------------+
                                  | Pure Value Objects
+---------------------------------v---------------------------------+
| Pure Domain Layer (generator.py) & SSOT (constants.py)            |
|  - Oklab/Oklch ramp engine, CSS parser, CSS/GPL/JSON formatters   |
+-------------------------------------------------------------------+
```

| Module | Responsibilities | Design Patterns & Communication |
| --- | --- | --- |
| `constants.py` | Centralizes limits, URL routes, tone definitions, timeouts, env keys, `resolve_theme_file()`, `get_client_config()`. | **Single Source of Truth (SSOT)** shared between backend and frontend (`/api/config`). |
| `generator.py` | Validates hex, parses annotated CSS, builds foreground/background `PaletteRamp` via Oklab/Oklch math and binary-search gamut clamping, formats CSS/GPL/dicts. | **Pure Functions & Value Objects** (`OklchColor`, `ColorEntry`, `PaletteRamp`, `GeneratedPalette`); **Strategy-like branching** for `natural` / `vibrant` / achromatic modes. Zero I/O. |
| `store.py` | Thread-safe CRUD for palettes and categories, legacy `my-colors.css` seeding, store-wide CSS/GPL export. | **Repository (`PaletteStore`)**, **Parameter Objects** (`PaletteStoragePaths`, `PaletteMutation`, `CategoryRename`), **Typed Error Hierarchy** (`StorageError` -> `ValidationError`, `NotFoundError`, `ConflictError`), atomic write (`tmp` + `os.replace`). |
| `server.py` | Single-instance detection, browser launch, REST & static serving, security validation, idle tab watchdog shutdown. | **Front Controller / Router** (`CatalogRequestHandler`), **Dependency Injection** (`clock` callable for deterministic testing), **Observer/Watchdog Thread** (`_start_watchdog`). |
| `cli.py` | Parses `serve`, `generate`, `export` commands and env fallbacks (`RETA_PALETTES_FILE`, `RETA_THEME_FILE`, `RETA_EDITOR_URL`). | **Command Dispatcher** delegating directly to `generator`, `store`, or `server`. |
| `core.js` & `catalog.html` | Fetches config/data, renders grouped palette cards and `64x64` pixel previews, manages modals, client-side `.gpl` downloads, and tab sync. | **Client-Side State + Pub/Sub Sync** (`BroadcastChannel` + `localStorage` `storage` event) and `sendBeacon` lifecycle heartbeats. |

---

## 4. Data Flow & Lifecycle

### Palette Mutation & Rendering Flow

```text
User Action (Web UI / CLI)
   │
   ├─► CLI `generate` ──► parse_css_colors() ──► generate_palette() ──► CSS / .gpl / JSON
   │
   └─► Web UI Modal Submit ──► apiJson(POST/PUT/DELETE /api/palettes*)
                                   │
                                   ▼
                        CatalogRequestHandler
                        1. _require_same_origin() (Host, Origin/Referer)
                        2. _read_json_body() (JSON MIME, <= 2 MB)
                                   │
                                   ▼
                        PaletteStore (RLock)
                        1. Validate inputs & check conflicts
                        2. _load_store() (or seed from legacy CSS)
                        3. _write_json_atomic() -> palettes.json
                        4. Recompute all ramps via generator.py
                                   │
                                   ▼
                        HTTP 200 {categories, palettes[]}
                                   │
                                   ▼
                        Browser applyServerData()
                        1. Re-render category chips, cards, 64x64 Canvas
                        2. lifecycle.notifySync() -> BroadcastChannel / localStorage
                           (other open tabs reload via GET /api/palettes)
```

### Server & Browser Tab Lifecycle

```text
`reta-palette serve`
   │
   ├─► is_server_running(host, port) via GET /api/health
   │      ├─► HTTP 200 (app == "reta-palette") ──► Open browser tab & exit(0)
   │      └─► Not running ──► Bind PaletteCatalogServer + start watchdog + open browser
   │
   ▼
Browser Tab Bootstraps
   ├── GET /api/config + GET /api/palettes
   ├── POST /api/heartbeat {clientId} every 2000ms (resumes on pageshow/focus/visible)
   └── On tab close (pagehide) ──► navigator.sendBeacon("/api/bye?id=...")
                                       │
                                       ▼
                           Watchdog (polls every 0.5s)
                           If !keep_alive and has_seen_client:
                             Drop clients stale > 90s
                             If 0 active clients for >= 3.0s:
                               server.shutdown() -> release port
```

---

## 5. Data Models & Single Source of Truth

| Category | Artifact / Source | What It Holds | Lifecycle / Ownership |
| --- | --- | --- | --- |
| **Static Config (SSOT)** | `constants.py` + `GET /api/config` | `TONE_DEFS`, `DEFAULT_CATEGORY`, `MAX_CATEGORY_LEN`, `PALETTE_NAME_MAX_LEN`, timeouts, route paths, `editorUrl`. | Owned by backend `constants.py`; fetched once at UI startup so JS never duplicates rules or tone metadata. |
| **Persistent Store** | `palettes.json` (`RETA_PALETTES_FILE`) | `version` (`1`), ordered `categories: string[]`, `entries: [{name, hex, material, category, fg: {base}, bg: {base}}]`. | Mutated atomically only via `PaletteStore` under `RLock`. Seeded once from `my-colors.css` if missing and `seed_if_missing=True`. |
| **Derived Data (Ephemeral)** | `GeneratedPalette` (`generator.py`) | 10 computed hex tones (`foreground` + `background` 5-tone ramps) and resolved `material` (`natural` / `vibrant`). | Full 5-tone ramps are never persisted; recomputed deterministically from `entries[]` on read and export (only `fg.base` and `bg.base` are synced on write). |
| **Server Runtime State** | `PaletteCatalogServer` (`server.py`) | `_active_clients` map (`clientId -> monotonic timestamp`), `_has_seen_client`, `_empty_since`, resolved `theme_file`. | In-memory only; guarded by `_clients_lock`. |
| **Client Runtime State** | `catalog.html` `state` + `BroadcastChannel` | Loaded `palettes`, `categories`, active search/mode/category filters, stage backdrop (`cave`/`sky`/`checker`), modal targets. | In-memory per tab; cross-tab invalidation via `reta-palette-sync` channel and `reta-palette-last-sync` `localStorage` key. |
| **UI Theme Tokens** | External `reta-ui-theme.css` or bundled `static/css/theme.css` | `--PALETTE_*` CSS variables for surfaces, text, accents, and stage backdrops. | Decoupled from palette data; resolved at server startup via `resolve_theme_file()`. |

---

## 6. Architectural Rules & Invariants

1. **Zero Runtime Dependencies:** Production code (`src/reta_palette/`) must remain pure Python 3.10+ stdlib and dependency-free vanilla JS/CSS/HTML.
2. **Full Derived Ramps Are Never Stored:** `palettes.json` stores raw inputs (`name`, `hex`, `material` hint, `category`) plus synced `fg.base` and `bg.base` objects (preserving any extra tone keys). All 5-tone foreground/background ramps must be computed deterministically by `generator.py`.
3. **Atomic & Synchronized Persistence:** All reads/writes in `PaletteStore` must hold `self._lock` (`RLock`), and every disk write must go through `_write_json_atomic` (`temp file` + `os.replace`) to prevent partial JSON corruption.
4. **Case-Insensitive Uniqueness & Referential Integrity:** Palette names and category names are unique case-insensitively. Non-empty categories cannot be deleted (`ConflictError` / HTTP 409) until colors are moved, deleted, or explicitly merged via `CategoryRename(merge=True)`.
5. **Localhost Security & Static Isolation:**
   * All requests validate `Host` against loopback (`127.0.0.1:<port>`, `localhost:<port>`) or explicit bind host.
   * Mutating endpoints (`POST`, `PUT`, `DELETE`) enforce same-origin `Origin`/`Referer`, `Content-Type: application/json`, and `1 <= Content-Length <= 2 MB`.
   * Static serving rejects `..`, `\`, and non-allowlisted extensions (only `.js`, `.css`, `.png`, `.svg` permitted).
6. **Clean Port Release & Single-Instance Behavior:** `serve_catalog` must probe `/api/health` before binding so a second launch opens a tab instead of failing; when running, `SIGTERM`/`SIGTSTP` and the tab-tracking watchdog (unless `--keep-alive`) must shut down `ThreadingHTTPServer` to free the port.
7. **Frontend-Backend Config Parity:** UI tone definitions, defaults, and lifecycle intervals must originate from `/api/config` rather than hardcoded copies in `catalog.html` or `core.js`.