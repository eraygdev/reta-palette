from __future__ import annotations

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
WATCHDOG_POLL_SEC = 0.5

STORE_VERSION = 1
DEFAULT_CATEGORY = "General"
MAX_CATEGORY_LEN = 48
MATERIAL_NATURAL = "natural"
MATERIAL_VIBRANT = "vibrant"

DEFAULT_PALETTES_FILE = Path("palettes.json")
LEGACY_CSS_FILE = Path("my-colors.css")

TONE_DEFS: tuple[dict[str, str], ...] = (
    {"key": "highlight", "label": "HL", "cssSuffix": "highlight"},
    {"key": "base", "label": "BASE", "cssSuffix": "base"},
    {"key": "dark1", "label": "D1", "cssSuffix": "dark-1"},
    {"key": "dark2", "label": "D2", "cssSuffix": "dark-2"},
    {"key": "dark3", "label": "D3", "cssSuffix": "dark-3"},
)


def get_client_config(editor_url: str = "") -> dict[str, Any]:
    """Return shared frontend configuration."""
    return {
        "appId": APP_ID,
        "defaultCategory": DEFAULT_CATEGORY,
        "maxCategoryLen": MAX_CATEGORY_LEN,
        "tones": [dict(tone) for tone in TONE_DEFS],
        "editorUrl": editor_url,
    }