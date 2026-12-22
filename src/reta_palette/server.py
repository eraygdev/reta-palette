from __future__ import annotations

import json
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import Any

from reta_palette.constants import (
    APP_ID,
    AUTO_SHUTDOWN_GRACE_SEC,
    BROWSER_LAUNCH_DELAY_SEC,
    CATALOG_HTML_ROUTES,
    CLIENT_STALE_TIMEOUT_SEC,
    DEFAULT_HOST,
    DEFAULT_PORT,
    EXPORT_CSS_FILENAME,
    EXPORT_GPL_FILENAME,
    HEALTH_TIMEOUT_SEC,
    MAX_BODY_BYTES,
    ROUTE_BYE,
    ROUTE_CATEGORIES,
    ROUTE_CATEGORIES_ITEM,
    ROUTE_CATEGORIES_RENAME,
    ROUTE_CONFIG,
    ROUTE_EXPORT_CSS,
    ROUTE_EXPORT_GPL,
    ROUTE_HEALTH,
    ROUTE_HEARTBEAT,
    ROUTE_PALETTES,
    ROUTE_PALETTES_ITEM,
    ROUTE_THEME_CSS,
    STATIC_URL_PREFIX,
    WATCHDOG_POLL_SEC,
    get_client_config,
    resolve_theme_file,
)
from reta_palette.store import (
    CategoryRename,
    ConflictError,
    NotFoundError,
    PaletteMutation,
    PaletteStore,
    StorageError,
    ValidationError,
)

STATIC_MIME_TYPES = {
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}

LOOPBACK_HOSTS = ("127.0.0.1", "localhost")
WILDCARD_BIND_HOSTS = ("0.0.0.0", "::", "")

BROWSER_CANDIDATES = (
    "chromium",
    "chromium-browser",
    "google-chrome",
    "google-chrome-stable",
)


def _open_in_browser(url: str) -> None:
    for binary in BROWSER_CANDIDATES:
        resolved = shutil.which(binary)
        if resolved:
            subprocess.Popen(
                [resolved, url],
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
    webbrowser.open(url, new=2)


def is_server_running(host: str, port: int) -> bool:
    """Check if a reta-palette server is listening on host:port."""
    health_url = f"http://{host}:{port}{ROUTE_HEALTH}"
    try:
        with urllib.request.urlopen(health_url, timeout=HEALTH_TIMEOUT_SEC) as resp:
            if resp.status != HTTPStatus.OK:
                return False
            data = json.loads(resp.read().decode("utf-8"))
            return isinstance(data, dict) and data.get("app") == APP_ID
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return False


class PaletteCatalogServer(ThreadingHTTPServer):
    """HTTP server holding shared PaletteStore instance."""

    allow_reuse_address = True
    daemon_threads = True
    block_on_close = False

    def __init__(
        self,
        server_address: tuple[str, int],
        store: PaletteStore,
        clock: Callable[[], float] = time.monotonic,
        editor_url: str = "",
        keep_alive: bool = False,
        theme_file: Path | None = None,
    ) -> None:
        self.store = store
        self.editor_url = editor_url
        self.theme_file = resolve_theme_file(theme_file)
        self._keep_alive = keep_alive
        self._clock = clock
        self._clients_lock = threading.Lock()
        self._active_clients: dict[str, float] = {}
        self._has_seen_client = False
        self._empty_since: float | None = None
        super().__init__(server_address, CatalogRequestHandler)

    def record_heartbeat(self, client_id: str) -> None:
        """Register active browser tab heartbeat."""
        if not client_id:
            return
        with self._clients_lock:
            self._active_clients[client_id] = self._clock()
            self._has_seen_client = True
            self._empty_since = None

    def record_bye(self, client_id: str) -> None:
        """Remove closing browser tab."""
        if not client_id:
            return
        with self._clients_lock:
            self._active_clients.pop(client_id, None)
            if self._has_seen_client and not self._active_clients and self._empty_since is None:
                self._empty_since = self._clock()

    def should_auto_shutdown(self, now: float | None = None) -> bool:
        """Check whether all browser tabs closed past grace period."""
        if self._keep_alive:
            return False
        current = self._clock() if now is None else now
        with self._clients_lock:
            if not self._has_seen_client:
                return False

            stale = [
                cid
                for cid, seen_at in self._active_clients.items()
                if current - seen_at > CLIENT_STALE_TIMEOUT_SEC
            ]
            for cid in stale:
                self._active_clients.pop(cid, None)

            if self._active_clients:
                self._empty_since = None
                return False

            if self._empty_since is None:
                self._empty_since = current
                return False

            return (current - self._empty_since) >= AUTO_SHUTDOWN_GRACE_SEC


class CatalogRequestHandler(BaseHTTPRequestHandler):
    """REST and static router for palette catalog."""

    server: PaletteCatalogServer

    def log_message(self, format: str, *args: Any) -> None:
        return

    def handle(self) -> None:
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True

    def _send_bytes(
        self,
        status: int,
        content_type: str,
        body: bytes,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        self._send_bytes(
            status,
            "application/json; charset=utf-8",
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        )

    def _send_error_json(self, status: int, message: str) -> None:
        self._send_json(status, {"error": message})

    def _send_catalog_html(self) -> None:
        try:
            html_bytes = (
                resources.files("reta_palette").joinpath("templates", "catalog.html").read_bytes()
            )
        except OSError as err:
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"Template missing: {err}")
            return
        self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html_bytes)

    def _send_theme_css(self) -> None:
        theme_path = self.server.theme_file
        if not theme_path.is_file():
            self._send_error_json(HTTPStatus.NOT_FOUND, f"Theme file not found: {theme_path}")
            return
        try:
            self._send_bytes(HTTPStatus.OK, STATIC_MIME_TYPES[".css"], theme_path.read_bytes())
        except OSError as err:
            self._send_error_json(
                HTTPStatus.INTERNAL_SERVER_ERROR, f"Failed reading theme file: {err}"
            )

    def _send_theme_css(self) -> None:
        theme_path = self.server.theme_file
        if theme_path is None:
            self._send_static(ROUTE_THEME_CSS)
            return
        if not theme_path.is_file():
            self._send_error_json(HTTPStatus.NOT_FOUND, f"Theme file not found: {theme_path}")
            return
        try:
            self._send_bytes(HTTPStatus.OK, STATIC_MIME_TYPES[".css"], theme_path.read_bytes())
        except OSError as err:
            self._send_error_json(
                HTTPStatus.INTERNAL_SERVER_ERROR, f"Failed reading theme file: {err}"
            )

    def _send_static(self, url_path: str) -> None:
        raw_rel = urllib.parse.unquote(url_path.removeprefix(STATIC_URL_PREFIX)).lstrip("/")
        if not raw_rel or "\\" in raw_rel:
            self._send_error_json(HTTPStatus.NOT_FOUND, "Static file not found.")
            return

        rel_parts = [p for p in PurePosixPath(raw_rel).parts if p not in ("", ".")]
        if not rel_parts or any(p == ".." for p in rel_parts):
            self._send_error_json(HTTPStatus.NOT_FOUND, "Static file not found.")
            return

        target = resources.files("reta_palette").joinpath("static", *rel_parts)
        if not target.is_file():
            self._send_error_json(HTTPStatus.NOT_FOUND, "Static file not found.")
            return

        suffix = PurePosixPath(rel_parts[-1]).suffix.lower()
        mime = STATIC_MIME_TYPES.get(suffix)
        if not mime:
            self._send_error_json(HTTPStatus.FORBIDDEN, "Unsupported static file type.")
            return

        try:
            self._send_bytes(HTTPStatus.OK, mime, target.read_bytes())
        except OSError as err:
            self._send_error_json(
                HTTPStatus.INTERNAL_SERVER_ERROR, f"Failed reading static file: {err}"
            )

    def _is_allowed_netloc(self, netloc: str) -> bool:
        port = self.server.server_port
        allowed_hosts = {f"{host}:{port}" for host in LOOPBACK_HOSTS}
        bind_host = self.server.server_address[0]
        if bind_host and bind_host not in WILDCARD_BIND_HOSTS:
            allowed_hosts.add(f"{bind_host}:{port}")
        return netloc.lower() in allowed_hosts

    def _require_same_origin(self) -> bool:
        host = self.headers.get("Host", "").strip()
        if host and not self._is_allowed_netloc(host):
            self._send_error_json(HTTPStatus.FORBIDDEN, "Forbidden Host header.")
            return False

        origin = self.headers.get("Origin")
        if origin is not None:
            clean_origin = origin.strip()
            if not clean_origin or clean_origin.lower() == "null":
                self._send_error_json(HTTPStatus.FORBIDDEN, "Forbidden Origin header.")
                return False
            parsed = urllib.parse.urlparse(clean_origin)
            if parsed.scheme not in ("http", "https") or not self._is_allowed_netloc(parsed.netloc):
                self._send_error_json(HTTPStatus.FORBIDDEN, "Cross-origin request rejected.")
                return False
            return True

        referer = self.headers.get("Referer")
        if referer is not None:
            parsed_ref = urllib.parse.urlparse(referer.strip())
            if not self._is_allowed_netloc(parsed_ref.netloc):
                self._send_error_json(HTTPStatus.FORBIDDEN, "Cross-origin referer rejected.")
                return False

        return True

    def _read_json_body(self) -> dict[str, Any]:
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise ValidationError("Content-Type must be 'application/json'.")

        raw_len = self.headers.get("Content-Length", "0")
        try:
            content_len = int(raw_len)
        except ValueError as err:
            raise ValidationError("Invalid Content-Length header.") from err

        if content_len <= 0 or content_len > MAX_BODY_BYTES:
            max_mb = MAX_BODY_BYTES // (1024 * 1024)
            raise ValidationError(f"Request body empty or exceeds {max_mb} MB limit.")

        raw_bytes = self.rfile.read(content_len)
        try:
            decoded = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            raise ValidationError("Malformed JSON request body.") from err

        if not isinstance(decoded, dict):
            raise ValidationError("JSON body must be an object.")
        return decoded

    def _send_mapped_error(self, err: Exception) -> None:
        error_map: tuple[tuple[type[Exception], HTTPStatus], ...] = (
            (ValidationError, HTTPStatus.BAD_REQUEST),
            (NotFoundError, HTTPStatus.NOT_FOUND),
            (ConflictError, HTTPStatus.CONFLICT),
            (StorageError, HTTPStatus.INTERNAL_SERVER_ERROR),
        )
        for exc_type, status in error_map:
            if isinstance(err, exc_type):
                self._send_error_json(status, str(err))
                return
        self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, str(err))

    def _extract_path_target(self, path: str, prefix: str, label: str) -> str | None:
        target = urllib.parse.unquote(path.removeprefix(prefix))
        if not target or "/" in target:
            self._send_error_json(HTTPStatus.BAD_REQUEST, f"Invalid {label} target.")
            return None
        return target

    def _handle_store_call(self, fn: Callable[[], dict[str, Any]]) -> None:
        try:
            result = fn()
        except StorageError as err:
            self._send_mapped_error(err)
        else:
            self._send_json(HTTPStatus.OK, result)

    def _parse_palette_mutation(self) -> PaletteMutation:
        body = self._read_json_body()
        return PaletteMutation(
            name=str(body.get("name", "")),
            hex_code=str(body.get("hex", "")),
            material=body.get("material"),
            category=str(body.get("category", "")),
        )

    def _handle_export_css(self) -> None:
        try:
            css_text = self.server.store.export_css()
        except StorageError as err:
            self._send_mapped_error(err)
            return
        self._send_bytes(
            HTTPStatus.OK,
            STATIC_MIME_TYPES[".css"],
            css_text.encode("utf-8"),
            {"Content-Disposition": f'attachment; filename="{EXPORT_CSS_FILENAME}"'},
        )

    def _handle_export_gpl(self) -> None:
        try:
            gpl_text = self.server.store.export_gpl()
        except StorageError as err:
            self._send_mapped_error(err)
            return
        self._send_bytes(
            HTTPStatus.OK,
            "text/plain; charset=utf-8",
            gpl_text.encode("utf-8"),
            {"Content-Disposition": f'attachment; filename="{EXPORT_GPL_FILENAME}"'},
        )

    def do_GET(self) -> None:
        host = self.headers.get("Host", "").strip()
        if host and not self._is_allowed_netloc(host):
            self._send_error_json(HTTPStatus.FORBIDDEN, "Forbidden Host header.")
            return

        path = urllib.parse.urlparse(self.path).path
        if path in CATALOG_HTML_ROUTES:
            self._send_catalog_html()
            return
        if path == ROUTE_THEME_CSS:
            self._send_theme_css()
            return
        if path.startswith(STATIC_URL_PREFIX):
            self._send_static(path)
            return
        if path == ROUTE_HEALTH:
            self._send_json(HTTPStatus.OK, {"ok": True, "app": APP_ID})
            return
        if path == ROUTE_CONFIG:
            self._send_json(HTTPStatus.OK, get_client_config(self.server.editor_url))
            return
        if path == ROUTE_PALETTES:
            self._handle_store_call(self.server.store.list_palettes)
            return
        if path == ROUTE_EXPORT_CSS:
            self._handle_export_css()
            return
        if path == ROUTE_EXPORT_GPL:
            self._handle_export_gpl()
            return

        self._send_error_json(HTTPStatus.NOT_FOUND, "Route not found.")

    def do_POST(self) -> None:
        if not self._require_same_origin():
            return

        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == ROUTE_HEARTBEAT:

            def _hb() -> dict[str, Any]:
                body = self._read_json_body()
                self.server.record_heartbeat(str(body.get("clientId", "")).strip())
                return {"ok": True}

            self._handle_store_call(_hb)
            return
        if path == ROUTE_BYE:
            params = urllib.parse.parse_qs(parsed.query)
            self.server.record_bye(params.get("id", [""])[0].strip())
            self._send_json(HTTPStatus.OK, {"ok": True})
            return
        if path == ROUTE_PALETTES:
            self._handle_store_call(
                lambda: self.server.store.create_palette(self._parse_palette_mutation())
            )
            return
        if path == ROUTE_CATEGORIES:
            self._handle_store_call(
                lambda: self.server.store.create_category(
                    str(self._read_json_body().get("name", ""))
                )
            )
            return

        self._send_error_json(HTTPStatus.NOT_FOUND, "Route not found.")

    def do_PUT(self) -> None:
        if not self._require_same_origin():
            return

        path = urllib.parse.urlparse(self.path).path
        if path == ROUTE_CATEGORIES_RENAME:

            def _rename() -> dict[str, Any]:
                body = self._read_json_body()
                return self.server.store.rename_category(
                    CategoryRename(
                        old_name=str(body.get("oldName", "")),
                        new_name=str(body.get("newName", "")),
                        merge=bool(body.get("merge", False)),
                    )
                )

            self._handle_store_call(_rename)
            return

        if path.startswith(ROUTE_PALETTES_ITEM):
            target_name = self._extract_path_target(path, ROUTE_PALETTES_ITEM, "palette")
            if not target_name:
                return
            self._handle_store_call(
                lambda: self.server.store.update_palette(
                    target_name, self._parse_palette_mutation()
                )
            )
            return

        self._send_error_json(HTTPStatus.NOT_FOUND, "Route not found.")

    def do_DELETE(self) -> None:
        if not self._require_same_origin():
            return

        path = urllib.parse.urlparse(self.path).path
        if path.startswith(ROUTE_PALETTES_ITEM):
            target_name = self._extract_path_target(path, ROUTE_PALETTES_ITEM, "palette")
            if not target_name:
                return
            self._handle_store_call(lambda: self.server.store.delete_palette(target_name))
            return

        if path.startswith(ROUTE_CATEGORIES_ITEM):
            cat_name = self._extract_path_target(path, ROUTE_CATEGORIES_ITEM, "category")
            if not cat_name:
                return
            self._handle_store_call(lambda: self.server.store.delete_category(cat_name))
            return

        self._send_error_json(HTTPStatus.NOT_FOUND, "Route not found.")


def _start_watchdog(
    server: PaletteCatalogServer,
    stop_event: threading.Event,
    poll_sec: float = WATCHDOG_POLL_SEC,
) -> threading.Thread:
    def _watch() -> None:
        while not stop_event.wait(poll_sec):
            if server.should_auto_shutdown():
                print("\nAll browser tabs closed. Shutting down server.")
                server.shutdown()
                return

    thread = threading.Thread(target=_watch, daemon=True)
    thread.start()
    return thread


def _register_shutdown_signals(server: PaletteCatalogServer) -> None:
    def _handle_signal(signum: int, _frame: Any) -> None:
        if hasattr(signal, "SIGTSTP") and signum == signal.SIGTSTP:
            print("\nCtrl+Z detected; shutting down to free port.")
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _handle_signal)
    if hasattr(signal, "SIGTSTP"):
        signal.signal(signal.SIGTSTP, _handle_signal)


def serve_catalog(
    store: PaletteStore,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    no_browser: bool = False,
    editor_url: str = "",
    keep_alive: bool = False,
    theme_file: Path | None = None,
) -> int:
    """Start local palette catalog server or open tab on existing instance."""
    target_url = f"http://{host}:{port}/"
    if is_server_running(host, port):
        print(f"Palette catalog already running at http://{host}:{port}")
        if not no_browser:
            _open_in_browser(target_url)
            print(f"Opened {target_url}")
        return 0

    try:
        server = PaletteCatalogServer(
            (host, port),
            store,
            editor_url=editor_url,
            keep_alive=keep_alive,
            theme_file=theme_file,
        )
    except OSError as err:
        print(f"Error: Cannot bind to {host}:{port}: {err}", file=sys.stderr)
        return 1

    stop_event = threading.Event()
    _register_shutdown_signals(server)
    _start_watchdog(server, stop_event)

    print(f"Reta Palette Catalog listening at {target_url} (Ctrl+C to stop)")
    if not no_browser:
        timer = threading.Timer(BROWSER_LAUNCH_DELAY_SEC, _open_in_browser, args=(target_url,))
        timer.daemon = True
        timer.start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server.")
    finally:
        stop_event.set()
        server.server_close()
    return 0
