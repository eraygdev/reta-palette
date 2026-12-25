from __future__ import annotations

import os
from pathlib import Path
from typing import Any

APP_ID = "reta-palette"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8766
MAX_BODY_BYTES = 2 * 1024 * 1024

BROWSER_LAUNCH_DELAY_SEC = 0.25
HEALTH_TIMEOUT_SEC = 0.5
AUTO_SHUTDOWN_GRACE_SEC = 3.0
CLIENT_STALE_TIMEOUT_SEC = 90.0
VISIBLE_CLIENT_STALE_TIMEOUT_SEC = 15.0
NO_CLIENT_STARTUP_TIMEOUT_SEC = 45.0
WATCHDOG_POLL_SEC = 0.5
REQUEST_SOCKET_TIMEOUT_SEC = 10.0
LAUNCH_READY_TIMEOUT_SEC = 8.0
LAUNCH_POLL_INTERVAL_SEC = 0.1
STUDIO_WAIT_TIMEOUT_SEC = 10.0
STUDIO_WAIT_POLL_SEC = 0.15

CHROME_LINUX_BINS = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
)
CHROME_MAC_APP = "Google Chrome"
CHROME_MAC_APP_PATH = Path("/Applications/Google Chrome.app")

ENV_PALETTES_FILE = "RETA_PALETTES_FILE"
ENV_EDITOR_URL = "RETA_EDITOR_URL"
ENV_CODEX_URL = "RETA_CODEX_URL"
ENV_THEME_FILE = "RETA_THEME_FILE"
ENV_WORKSPACE_FILE = "RETA_WORKSPACE_FILE"

STORE_VERSION = 1
DEFAULT_CATEGORY = "General"
MAX_CATEGORY_LEN = 48
PALETTE_NAME_MAX_LEN = 64
MATERIAL_NATURAL = "natural"
MATERIAL_VIBRANT = "vibrant"
DEFAULT_MATERIAL_HINT = "auto"
DEFAULT_SAMPLE_HEX = "#3BB143"

DEFAULT_PALETTES_FILE = Path("palettes.json")
LEGACY_CSS_FILE = Path("my-colors.css")
THEME_FILENAME = "reta-ui-theme.css"

TONE_DEFS: tuple[dict[str, str], ...] = (
    {"key": "highlight", "label": "HL", "cssSuffix": "highlight"},
    {"key": "base", "label": "BASE", "cssSuffix": "base"},
    {"key": "dark1", "label": "D1", "cssSuffix": "dark-1"},
    {"key": "dark2", "label": "D2", "cssSuffix": "dark-2"},
    {"key": "dark3", "label": "D3", "cssSuffix": "dark-3"},
)

GPL_HEADER = "GIMP Palette"
GPL_COLUMNS = len(TONE_DEFS)
DEFAULT_GPL_NAME = "palettes"
EMPTY_CSS_OUTPUT = ":root {}\n"
EXPORT_CSS_FILENAME = "palette.css"
EXPORT_GPL_FILENAME = "palettes.gpl"

CATALOG_HTML_ROUTES = ("/", "/palette", "/palette.html")
STATIC_URL_PREFIX = "/static/"
ROUTE_THEME_CSS = "/static/css/theme.css"
ROUTE_HEALTH = "/api/health"
ROUTE_CONFIG = "/api/config"
ROUTE_PALETTES = "/api/palettes"
ROUTE_PALETTES_ITEM = "/api/palettes/"
ROUTE_CATEGORIES = "/api/categories"
ROUTE_CATEGORIES_ITEM = "/api/categories/"
ROUTE_CATEGORIES_RENAME = "/api/categories/rename"
ROUTE_EXPORT_CSS = "/api/export/css"
ROUTE_EXPORT_GPL = "/api/export/gpl"
ROUTE_HEARTBEAT = "/api/heartbeat"
ROUTE_BYE = "/api/bye"
ROUTE_STUDIO_LAUNCH = "/api/studio/launch"

HEARTBEAT_INTERVAL_MS = 2000
TOAST_DURATION_MS = 1800
SYNC_CHANNEL_NAME = f"{APP_ID}-sync"
SYNC_STORAGE_KEY = f"{APP_ID}-last-sync"


def resolve_theme_file(explicit_path: str | Path | None = None) -> Path | None:
    """Resolve external UI theme CSS path, or None to use bundled defaults."""
    if explicit_path:
        return Path(explicit_path)

    env_path = os.environ.get(ENV_THEME_FILE, "").strip()
    if env_path:
        return Path(env_path)

    resolved_self = Path(__file__).resolve()
    candidates = [
        Path.cwd() / THEME_FILENAME,
        Path.cwd().parent / THEME_FILENAME,
    ]
    if len(resolved_self.parents) > 3:
        candidates.append(resolved_self.parents[3] / THEME_FILENAME)

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def get_client_config(editor_url: str = "", codex_url: str = "") -> dict[str, Any]:
    """Return shared frontend configuration."""
    return {
        "appId": APP_ID,
        "defaultCategory": DEFAULT_CATEGORY,
        "maxCategoryLen": MAX_CATEGORY_LEN,
        "defaultMaterialHint": DEFAULT_MATERIAL_HINT,
        "defaultSampleHex": DEFAULT_SAMPLE_HEX,
        "defaultGplName": DEFAULT_GPL_NAME,
        "gplHeader": GPL_HEADER,
        "gplColumns": GPL_COLUMNS,
        "syncChannelName": SYNC_CHANNEL_NAME,
        "syncStorageKey": SYNC_STORAGE_KEY,
        "heartbeatMs": HEARTBEAT_INTERVAL_MS,
        "toastMs": TOAST_DURATION_MS,
        "tones": [dict(tone) for tone in TONE_DEFS],
        "editorUrl": editor_url,
        "codexUrl": codex_url,
        "studioLaunchUrl": ROUTE_STUDIO_LAUNCH,
    }
