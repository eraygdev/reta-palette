from __future__ import annotations

import ipaddress
import json
import os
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
from collections.abc import Callable, Sequence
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
    CHROME_LINUX_BINS,
    CHROME_MAC_APP,
    CHROME_MAC_APP_PATH,
    CLIENT_STALE_TIMEOUT_SEC,
    DEFAULT_HOST,
    DEFAULT_PORT,
    ENV_CODEX_URL,
    ENV_EDITOR_URL,
    ENV_PALETTES_FILE,
    ENV_THEME_FILE,
    ENV_WORKSPACE_FILE,
    EXPORT_CSS_FILENAME,
    EXPORT_GPL_FILENAME,
    HEALTH_TIMEOUT_SEC,
    LAUNCH_POLL_INTERVAL_SEC,
    LAUNCH_READY_TIMEOUT_SEC,
    MAX_BODY_BYTES,
    NO_CLIENT_STARTUP_TIMEOUT_SEC,
    REQUEST_SOCKET_TIMEOUT_SEC,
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
    ROUTE_STUDIO_LAUNCH,
    ROUTE_THEME_CSS,
    STATIC_URL_PREFIX,
    STUDIO_WAIT_POLL_SEC,
    STUDIO_WAIT_TIMEOUT_SEC,
    VISIBLE_CLIENT_STALE_TIMEOUT_SEC,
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

EDITOR_APP_ID = "reta-pixel-editor"
CODEX_APP_ID = "reta-codex"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost")
WILDCARD_BIND_HOSTS = ("0.0.0.0", "::", "")
MAX_LAUNCH_QUERY_LEN = 256

ProcessSpawner = Callable[[list[str], Path, dict[str, str]], Any]
HealthProbe = Callable[[str, int, str], bool]


def _resolve_studio_root() -> Path:
    resolved_self = Path(__file__).resolve()
    if len(resolved_self.parents) > 3:
        return resolved_self.parents[3]
    return Path.cwd().parent


def _is_loopback_host(raw_host: str) -> bool:
    candidate = raw_host.strip().lower()
    if not candidate:
        return False
    if candidate == "localhost":
        return True
    unbracketed = (
        candidate[1:-1] if candidate.startswith("[") and candidate.endswith("]") else candidate
    )
    host_only = unbracketed.split("%", 1)[0]
    try:
        parsed = ipaddress.ip_address(host_only)
    except ValueError:
        return False
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped
    return parsed.is_loopback


def _spawn_detached(cmd: list[str]) -> None:
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "posix":
        # Isolate browser process from terminal SIGINT.
        kwargs["start_new_session"] = True
        kwargs["close_fds"] = True
    subprocess.Popen(cmd, **kwargs)


def open_browser_urls(
    urls: Sequence[str],
    *,
    which_fn: Callable[[str], str | None] = shutil.which,
    spawn_fn: Callable[[list[str]], None] = _spawn_detached,
    fallback_open: Callable[..., bool] = webbrowser.open,
    platform_name: str | None = None,
    mac_app_exists: Callable[[], bool] | None = None,
) -> bool:
    """Open URLs in a single new browser window."""
    target_urls = [url for url in urls if url]
    if not target_urls:
        return False

    active_platform = (platform_name or sys.platform).lower()
    cmd: list[str] | None = None

    if active_platform.startswith("linux"):
        for binary in CHROME_LINUX_BINS:
            resolved = which_fn(binary)
            if resolved:
                cmd = [resolved, "--new-window", *target_urls]
                break
    elif active_platform == "darwin":
        open_bin = which_fn("open")
        has_chrome = (
            mac_app_exists()
            if mac_app_exists is not None
            else CHROME_MAC_APP_PATH.exists()
        )
        if open_bin and has_chrome:
            cmd = [open_bin, "-na", CHROME_MAC_APP, "--args", "--new-window", *target_urls]
    elif active_platform.startswith("win"):
        for binary in ("chrome", "chrome.exe"):
            resolved = which_fn(binary)
            if resolved:
                cmd = [resolved, "--new-window", *target_urls]
                break

    if cmd is not None:
        try:
            spawn_fn(cmd)
            return True
        except OSError:
            pass

    opened = bool(fallback_open(target_urls[0], new=1))
    for extra_url in target_urls[1:]:
        fallback_open(extra_url, new=2)
    return opened


def open_browser_window(
    url: str,
    *,
    which_fn: Callable[[str], str | None] = shutil.which,
    spawn_fn: Callable[[list[str]], None] = _spawn_detached,
    fallback_open: Callable[..., bool] = webbrowser.open,
    platform_name: str | None = None,
    mac_app_exists: Callable[[], bool] | None = None,
) -> bool:
    """Open URL in new browser window."""
    return open_browser_urls(
        [url],
        which_fn=which_fn,
        spawn_fn=spawn_fn,
        fallback_open=fallback_open,
        platform_name=platform_name,
        mac_app_exists=mac_app_exists,
    )


def _is_health_url_ready(health_url: str) -> bool:
    try:
        with urllib.request.urlopen(health_url, timeout=HEALTH_TIMEOUT_SEC) as resp:
            return bool(resp.status == HTTPStatus.OK)
    except (OSError, urllib.error.URLError, ValueError):
        return False


def wait_and_open_studio_urls(
    health_urls: Sequence[str],
    open_urls: Sequence[str],
    *,
    probe_fn: Callable[[str], bool] = _is_health_url_ready,
    opener_fn: Callable[[Sequence[str]], bool] = open_browser_urls,
    timeout_sec: float = STUDIO_WAIT_TIMEOUT_SEC,
    poll_sec: float = STUDIO_WAIT_POLL_SEC,
    clock: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bool:
    """Wait for studio servers, then open URLs in one window."""
    deadline = clock() + timeout_sec
    while clock() < deadline:
        if all(probe_fn(url) for url in health_urls):
            break
        sleep_fn(poll_sec)
    return opener_fn(open_urls)


def _check_app_health(host: str, port: int, expected_app: str) -> bool:
    probe_host = "127.0.0.1" if host in WILDCARD_BIND_HOSTS else host
    health_url = f"http://{probe_host}:{port}{ROUTE_HEALTH}"
    try:
        with urllib.request.urlopen(health_url, timeout=HEALTH_TIMEOUT_SEC) as resp:
            if resp.status != HTTPStatus.OK:
                return False
            data = json.loads(resp.read().decode("utf-8"))
            return isinstance(data, dict) and data.get("app") == expected_app
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return False


def is_server_running(host: str, port: int) -> bool:
    """Check if a reta-palette server is listening on host:port."""
    return _check_app_health(host, port, APP_ID)


def _default_process_spawner(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def _merge_query_string(base_url: str, extra_query: str) -> str:
    cleaned = extra_query.strip()
    if not cleaned:
        return base_url
    if len(cleaned) > MAX_LAUNCH_QUERY_LEN or any(ord(ch) < 32 for ch in cleaned):
        raise ValidationError("Invalid query string.")
    raw_query = cleaned.removeprefix("?")
    parsed = urllib.parse.urlsplit(base_url)
    merged_pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
    extra_pairs = urllib.parse.parse_qsl(raw_query, keep_blank_values=False)
    extra_keys = {key for key, _ in extra_pairs}
    kept_pairs = [(k, v) for k, v in merged_pairs if k not in extra_keys]
    final_query = urllib.parse.urlencode(kept_pairs + extra_pairs)
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, final_query, parsed.fragment)
    )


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
        codex_url: str = "",
        keep_alive: bool = False,
        startup_timeout_sec: float | None = None,
        theme_file: Path | None = None,
        process_spawner: ProcessSpawner | None = None,
        health_probe: HealthProbe | None = None,
    ) -> None:
        self.store = store
        self.editor_url = editor_url
        self.codex_url = codex_url
        self.theme_file = resolve_theme_file(theme_file)
        self._keep_alive = keep_alive
        self._startup_timeout_sec = startup_timeout_sec
        self._clock = clock
        self._started_at = clock()
        self._clients_lock = threading.Lock()
        self._active_clients: dict[str, tuple[float, bool | None]] = {}
        self._has_seen_client = False
        self._empty_since: float | None = None
        self._launch_lock = threading.Lock()
        self.process_spawner = process_spawner or _default_process_spawner
        self.health_probe = health_probe or _check_app_health
        super().__init__(server_address, CatalogRequestHandler)

    def record_heartbeat(self, client_id: str, hidden: bool | None = None) -> None:
        """Register active browser tab heartbeat."""
        if not client_id:
            return
        with self._clients_lock:
            self._active_clients[client_id] = (self._clock(), hidden)
            self._has_seen_client = True
            self._empty_since = None

    def record_bye(self, client_id: str) -> None:
        """Remove closing browser tab."""
        if not client_id:
            return
        with self._clients_lock:
            self._active_clients.pop(client_id, None)
            if (
                self._has_seen_client
                and not self._active_clients
                and self._empty_since is None
            ):
                self._empty_since = self._clock()

    def should_auto_shutdown(self, now: float | None = None) -> bool:
        """Check whether all browser tabs closed past grace period or startup timed out."""
        if self._keep_alive:
            return False
        current = self._clock() if now is None else now
        with self._clients_lock:
            if not self._has_seen_client:
                if self._startup_timeout_sec is None:
                    return False
                return (current - self._started_at) >= self._startup_timeout_sec

            stale = [
                cid
                for cid, (seen_at, is_hidden) in self._active_clients.items()
                if current - seen_at
                > (
                    VISIBLE_CLIENT_STALE_TIMEOUT_SEC
                    if is_hidden is False
                    else CLIENT_STALE_TIMEOUT_SEC
                )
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

    def _build_launch_spec(
        self,
        target: str,
        target_host: str,
        target_port: int,
    ) -> tuple[str, Path, list[str], dict[str, str]]:
        studio_root = _resolve_studio_root()
        bind_host = self.server_address[0]
        self_host = "127.0.0.1" if bind_host in WILDCARD_BIND_HOSTS else bind_host
        self_palette_url = f"http://{self_host}:{self.server_port}/"
        palettes_path = str(self.store.palettes_file.resolve())

        child_env = dict(os.environ)
        python_paths: list[str] = []
        palette_src = studio_root / "reta-palette" / "src"
        if palette_src.is_dir():
            python_paths.append(str(palette_src))
        child_env[ENV_PALETTES_FILE] = palettes_path
        if self.theme_file is not None and self.theme_file.is_file():
            child_env[ENV_THEME_FILE] = str(self.theme_file.resolve())
            child_env["RETA_UI_THEME_FILE"] = str(self.theme_file.resolve())

        if target == "editor":
            cwd = studio_root / "reta-pixel-editor"
            if not cwd.is_dir():
                raise StorageError(f"Sibling directory not found: {cwd}")
            cmd = [
                sys.executable,
                "server.py",
                "--host",
                target_host,
                "--port",
                str(target_port),
                "--palettes",
                palettes_path,
                "--palette-url",
                self_palette_url,
                "--no-browser",
                "--exit-if-no-client",
            ]
            if self.codex_url:
                cmd.extend(["--codex-url", self.codex_url])
                child_env[ENV_CODEX_URL] = self.codex_url
            app_id = EDITOR_APP_ID
        else:
            cwd = studio_root / "reta-codex"
            if not cwd.is_dir():
                raise StorageError(f"Sibling directory not found: {cwd}")
            codex_src = cwd / "src"
            if codex_src.is_dir():
                python_paths.insert(0, str(codex_src))
            workspace_path = (
                os.environ.get(ENV_WORKSPACE_FILE, "").strip()
                or str((cwd / ".runtime" / "workspace.json").resolve())
            )
            cmd = [
                sys.executable,
                "-m",
                "reta_codex.cli",
                "serve",
                "--host",
                target_host,
                "--port",
                str(target_port),
                "--workspace",
                workspace_path,
                "--palettes",
                palettes_path,
                "--palette-url",
                self_palette_url,
                "--no-browser",
            ]
            if self.editor_url:
                cmd.extend(["--editor-url", self.editor_url])
                child_env[ENV_EDITOR_URL] = self.editor_url
            if self.theme_file is not None and self.theme_file.is_file():
                cmd.extend(["--theme", str(self.theme_file.resolve())])
            app_id = CODEX_APP_ID

        if python_paths:
            existing_py = child_env.get("PYTHONPATH", "")
            joined = os.pathsep.join(python_paths)
            child_env["PYTHONPATH"] = (
                f"{joined}{os.pathsep}{existing_py}" if existing_py else joined
            )
        return app_id, cwd, cmd, child_env

    def launch_studio_tool(self, target: str, query: str = "") -> dict[str, Any]:
        """Ensure linked sibling studio tool is running and return target URL."""
        cleaned = target.strip().lower()
        if cleaned == "editor":
            base_url = self.editor_url
            label = "Editor"
            expected_app = EDITOR_APP_ID
        elif cleaned == "codex":
            base_url = self.codex_url
            label = "Codex"
            expected_app = CODEX_APP_ID
        else:
            raise ValidationError(f"Unsupported launch target: {target!r}")

        if not base_url:
            raise ValidationError(f"{label} URL is not configured.")

        full_url = _merge_query_string(base_url, query)
        parsed = urllib.parse.urlsplit(full_url)
        if (
            parsed.scheme.lower() != "http"
            or not parsed.hostname
            or not _is_loopback_host(parsed.hostname)
        ):
            return {
                "ok": True,
                "target": cleaned,
                "url": full_url,
                "launched": False,
                "external": True,
            }

        target_host = parsed.hostname
        target_port = parsed.port if parsed.port is not None else 80
        if self.health_probe(target_host, target_port, expected_app):
            return {
                "ok": True,
                "target": cleaned,
                "url": full_url,
                "launched": False,
                "alreadyRunning": True,
            }

        with self._launch_lock:
            if self.health_probe(target_host, target_port, expected_app):
                return {
                    "ok": True,
                    "target": cleaned,
                    "url": full_url,
                    "launched": False,
                    "alreadyRunning": True,
                }

            app_id, cwd, cmd, child_env = self._build_launch_spec(
                cleaned, target_host, target_port
            )
            try:
                proc = self.process_spawner(cmd, cwd, child_env)
            except OSError as err:
                raise StorageError(f"Failed starting {cleaned}: {err}") from err

            deadline = time.monotonic() + LAUNCH_READY_TIMEOUT_SEC
            while time.monotonic() < deadline:
                if self.health_probe(target_host, target_port, app_id):
                    return {
                        "ok": True,
                        "target": cleaned,
                        "url": full_url,
                        "launched": True,
                        "alreadyRunning": False,
                    }
                exit_code = proc.poll() if hasattr(proc, "poll") else None
                if exit_code is not None:
                    raise StorageError(
                        f"{label} exited immediately with code {exit_code}."
                    )
                time.sleep(LAUNCH_POLL_INTERVAL_SEC)

        raise StorageError(
            f"Timed out waiting for {cleaned} on {target_host}:{target_port}."
        )


class CatalogRequestHandler(BaseHTTPRequestHandler):
    """REST and static router for palette catalog."""

    server: PaletteCatalogServer
    timeout = REQUEST_SOCKET_TIMEOUT_SEC

    def log_message(self, format: str, *args: Any) -> None:
        return

    def handle(self) -> None:
        try:
            super().handle()
        except (
            BrokenPipeError,
            ConnectionResetError,
            ConnectionAbortedError,
            TimeoutError,
        ):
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

    def _require_loopback_and_same_origin(self) -> bool:
        client_ip = self.client_address[0] if self.client_address else ""
        if not _is_loopback_host(client_ip):
            self._send_error_json(
                HTTPStatus.FORBIDDEN, "Studio launch endpoint requires loopback access."
            )
            return False

        sec_fetch_site = self.headers.get("Sec-Fetch-Site")
        if sec_fetch_site is not None:
            clean_site = sec_fetch_site.strip().lower()
            if clean_site not in ("same-origin", "none"):
                self._send_error_json(
                    HTTPStatus.FORBIDDEN, "Cross-site Sec-Fetch-Site rejected."
                )
                return False

        return self._require_same_origin()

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

    def _handle_studio_launch(self) -> dict[str, Any]:
        body = self._read_json_body()
        target = str(body.get("target", ""))
        query = body.get("query", "")
        if not isinstance(query, str):
            raise ValidationError("query must be a string.")
        return self.server.launch_studio_tool(target, query=query)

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
            self._send_json(
                HTTPStatus.OK,
                get_client_config(self.server.editor_url, self.server.codex_url),
            )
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
                raw_hidden = body.get("hidden")
                hidden = raw_hidden if isinstance(raw_hidden, bool) else None
                self.server.record_heartbeat(
                    str(body.get("clientId", "")).strip(), hidden=hidden
                )
                return {"ok": True}

            self._handle_store_call(_hb)
            return
        if path == ROUTE_BYE:
            params = urllib.parse.parse_qs(parsed.query)
            self.server.record_bye(params.get("id", [""])[0].strip())
            self._send_json(HTTPStatus.OK, {"ok": True})
            return
        if path == ROUTE_STUDIO_LAUNCH:
            if not self._require_loopback_and_same_origin():
                return
            self._handle_store_call(self._handle_studio_launch)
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
    codex_url: str = "",
    keep_alive: bool = False,
    exit_if_no_client: bool = False,
    theme_file: Path | None = None,
    opener_fn: Callable[[str], bool] = open_browser_window,
) -> int:
    """Start local palette catalog server or open window on existing instance."""
    target_url = f"http://{host}:{port}/"
    if is_server_running(host, port):
        print(f"Palette catalog already running at http://{host}:{port}")
        if not no_browser:
            opener_fn(target_url)
            print(f"Opened {target_url}")
        return 0

    startup_timeout: float | None = None
    if not keep_alive and (not no_browser or exit_if_no_client):
        startup_timeout = NO_CLIENT_STARTUP_TIMEOUT_SEC

    try:
        server = PaletteCatalogServer(
            (host, port),
            store,
            editor_url=editor_url,
            codex_url=codex_url,
            keep_alive=keep_alive,
            startup_timeout_sec=startup_timeout,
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
        timer = threading.Timer(BROWSER_LAUNCH_DELAY_SEC, opener_fn, args=(target_url,))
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
