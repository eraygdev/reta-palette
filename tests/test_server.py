from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from reta_palette.constants import (
    AUTO_SHUTDOWN_GRACE_SEC,
    CLIENT_STALE_TIMEOUT_SEC,
    MAX_BODY_BYTES,
    NO_CLIENT_STARTUP_TIMEOUT_SEC,
    VISIBLE_CLIENT_STALE_TIMEOUT_SEC,
)
from reta_palette.server import (
    PaletteCatalogServer,
    open_browser_urls,
    open_browser_window,
    wait_and_open_studio_urls,
)
from reta_palette.store import PaletteStoragePaths, PaletteStore


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now


class FakeProcess:
    def poll(self) -> int | None:
        return None


class CatalogServerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        root = Path(self._tmp_dir.name)
        self.store = PaletteStore(
            PaletteStoragePaths(
                palettes_file=root / "palettes.json",
                legacy_css_file=root / "my-colors.css",
            )
        )
        self.theme_file = root / "reta-ui-theme.css"
        self.theme_file.write_text(":root {\n  --PALETTE_BG: #111318;\n}\n", encoding="utf-8")
        self.clock = FakeClock()
        self.spawn_calls: list[tuple[list[str], Path, dict[str, str]]] = []
        self.healthy: set[tuple[str, int, str]] = set()

        def _fake_spawn(cmd: list[str], cwd: Path, env: dict[str, str]) -> FakeProcess:
            self.spawn_calls.append((cmd, cwd, env))
            if "reta_codex.cli" in cmd:
                self.healthy.add(("127.0.0.1", 18767, "reta-codex"))
            else:
                self.healthy.add(("127.0.0.1", 18765, "reta-pixel-editor"))
            return FakeProcess()

        def _fake_probe(host: str, port: int, app_id: str) -> bool:
            return (host, port, app_id) in self.healthy

        self.httpd = PaletteCatalogServer(
            ("127.0.0.1", 0),
            self.store,
            clock=self.clock,
            editor_url="http://127.0.0.1:18765/editor",
            codex_url="http://127.0.0.1:18767/codex",
            theme_file=self.theme_file,
            process_spawner=_fake_spawn,
            health_probe=_fake_probe,
        )
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_port}"

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._tmp_dir.cleanup()

    def _request_json(
        self,
        method: str,
        path: str,
        payload: object | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, object]]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req_headers = {"Content-Type": "application/json"}
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers=req_headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=2) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            try:
                body = json.loads(err.read().decode("utf-8"))
            finally:
                err.close()
            return err.code, body

    def test_auto_shutdown_lifecycle(self) -> None:
        self.assertFalse(self.httpd.should_auto_shutdown())
        self.httpd.record_heartbeat("tab-1")
        self.httpd.record_bye("tab-1")
        self.clock.now += AUTO_SHUTDOWN_GRACE_SEC - 0.1
        self.assertFalse(self.httpd.should_auto_shutdown())
        self.clock.now += 0.2
        self.assertTrue(self.httpd.should_auto_shutdown())

        self.httpd.record_heartbeat("tab-2")
        self.clock.now += CLIENT_STALE_TIMEOUT_SEC + 1.0
        self.assertFalse(self.httpd.should_auto_shutdown())
        self.clock.now += AUTO_SHUTDOWN_GRACE_SEC
        self.assertTrue(self.httpd.should_auto_shutdown())

        self.httpd.record_heartbeat("tab-vis", hidden=False)
        self.clock.now += VISIBLE_CLIENT_STALE_TIMEOUT_SEC + 0.5
        self.assertFalse(self.httpd.should_auto_shutdown())
        self.clock.now += AUTO_SHUTDOWN_GRACE_SEC
        self.assertTrue(self.httpd.should_auto_shutdown())

        no_client = PaletteCatalogServer(
            ("127.0.0.1", 0),
            self.store,
            clock=self.clock,
            startup_timeout_sec=NO_CLIENT_STARTUP_TIMEOUT_SEC,
            theme_file=self.theme_file,
        )
        try:
            self.assertFalse(no_client.should_auto_shutdown())
            self.clock.now += NO_CLIENT_STARTUP_TIMEOUT_SEC
            self.assertTrue(no_client.should_auto_shutdown())
        finally:
            no_client.server_close()

    def test_studio_launch_endpoint_and_guards(self) -> None:
        status, body = self._request_json(
            "POST",
            "/api/studio/launch",
            {"target": "editor", "query": "?palette=moss"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(body["launched"])
        self.assertEqual(body["url"], "http://127.0.0.1:18765/editor?palette=moss")
        self.assertEqual(len(self.spawn_calls), 1)
        self.assertIn("--exit-if-no-client", self.spawn_calls[0][0])

        status2, body2 = self._request_json("POST", "/api/studio/launch", {"target": "editor"})
        self.assertEqual(status2, 200)
        self.assertTrue(body2["alreadyRunning"])
        self.assertEqual(len(self.spawn_calls), 1)

        self.assertEqual(
            self._request_json("POST", "/api/studio/launch", {"target": "shell"})[0],
            400,
        )
        codex_status, codex_body = self._request_json(
            "POST", "/api/studio/launch", {"target": "codex"}
        )
        self.assertEqual(codex_status, 200)
        self.assertTrue(codex_body["launched"])
        self.assertEqual(codex_body["url"], "http://127.0.0.1:18767/codex")
        self.assertEqual(len(self.spawn_calls), 2)
        codex_cmd = self.spawn_calls[1][0]
        self.assertNotIn("--exit-if-no-client", codex_cmd)
        self.assertIn("--workspace", codex_cmd)
        self.assertIn("--editor-url", codex_cmd)
        self.assertIn("--palette-url", codex_cmd)

        codex_status2, codex_body2 = self._request_json(
            "POST", "/api/studio/launch", {"target": "codex"}
        )
        self.assertEqual(codex_status2, 200)
        self.assertTrue(codex_body2["alreadyRunning"])
        self.assertEqual(len(self.spawn_calls), 2)

        self.assertEqual(
            self._request_json(
                "POST",
                "/api/studio/launch",
                {"target": "editor"},
                headers={"Sec-Fetch-Site": "cross-site"},
            )[0],
            403,
        )

    def test_routes_and_palette_crud_http(self) -> None:
        for route, expected_mime in (
            ("/", "text/html"),
            ("/palette", "text/html"),
            ("/static/js/core.js", "application/javascript"),
            ("/static/css/common.css", "text/css"),
            ("/static/css/theme.css", "text/css"),
        ):
            with self.subTest(route=route):
                with urllib.request.urlopen(f"{self.base_url}{route}", timeout=2) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn(expected_mime, resp.headers.get("Content-Type", ""))

        self.theme_file.unlink()
        self.assertEqual(self._request_json("GET", "/static/css/theme.css")[0], 404)

        status, cfg = self._request_json("GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertEqual(cfg["editorUrl"], "http://127.0.0.1:18765/editor")
        self.assertEqual(cfg["codexUrl"], "http://127.0.0.1:18767/codex")
        self.assertEqual(cfg["studioLaunchUrl"], "/api/studio/launch")
        self.assertEqual(cfg["gplColumns"], 5)
        self.assertEqual(len(cfg["tones"]), 5)  # type: ignore[arg-type]

        for missing in ("/static/", "/static/../cli.py", "/editor", "/api/assets"):
            with self.subTest(missing=missing):
                self.assertEqual(self._request_json("GET", missing)[0], 404)

        status, body = self._request_json(
            "POST",
            "/api/palettes",
            {"name": "moss", "hex": "#4A7C59", "material": "natural", "category": "Forest"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["palettes"][0]["name"], "moss")

        self.assertEqual(
            self._request_json(
                "PUT",
                "/api/palettes/moss",
                {"name": "fern", "hex": "#3BB143", "material": "auto", "category": "Woods"},
            )[0],
            200,
        )

        with urllib.request.urlopen(f"{self.base_url}/api/export/css", timeout=2) as resp:
            self.assertIn("--fern-base:", resp.read().decode("utf-8"))

        with urllib.request.urlopen(f"{self.base_url}/api/export/gpl", timeout=2) as resp:
            self.assertIn("fern-base", resp.read().decode("utf-8"))

        self.assertEqual(
            self._request_json("POST", "/api/categories", {"name": "EmptyCat"})[0], 200
        )
        self.assertEqual(
            self._request_json(
                "PUT",
                "/api/categories/rename",
                {"oldName": "EmptyCat", "newName": "RenamedCat", "merge": False},
            )[0],
            200,
        )
        self.assertEqual(self._request_json("DELETE", "/api/categories/RenamedCat")[0], 200)
        self.assertEqual(self._request_json("DELETE", "/api/palettes/fern")[0], 200)

    def test_security_guards(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=2)
        try:
            conn.request("GET", "/api/health", headers={"Host": "evil.example:8766"})
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 403)
        finally:
            conn.close()

        self.assertEqual(
            self._request_json(
                "POST", "/api/categories", {"name": "Blocked"}, headers={"Origin": "null"}
            )[0],
            403,
        )
        self.assertEqual(
            self._request_json("POST", "/api/categories", ["not-obj"])[0],
            400,
        )

        raw_conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=2)
        try:
            raw_conn.request(
                "POST",
                "/api/categories",
                body=b"",
                headers={
                    "Content-Type": "application/json",
                    "Content-Length": str(MAX_BODY_BYTES + 1),
                },
            )
            oversized = raw_conn.getresponse()
            oversized.read()
            self.assertEqual(oversized.status, 400)
        finally:
            raw_conn.close()


class BrowserWindowLauncherTestCase(unittest.TestCase):
    def test_launches_chrome_new_window_and_falls_back(self) -> None:
        url = "http://127.0.0.1:8766/"
        cases: list[tuple[str, dict[str, str], bool, bool, list[str] | None, bool]] = [
            (
                "linux",
                {"google-chrome": "/usr/bin/google-chrome"},
                False,
                False,
                ["/usr/bin/google-chrome", "--new-window", url],
                False,
            ),
            (
                "linux",
                {"chromium": "/usr/bin/chromium"},
                False,
                False,
                ["/usr/bin/chromium", "--new-window", url],
                False,
            ),
            (
                "darwin",
                {"open": "/usr/bin/open"},
                True,
                False,
                ["/usr/bin/open", "-na", "Google Chrome", "--args", "--new-window", url],
                False,
            ),
            ("linux", {}, False, False, None, True),
            ("linux", {"google-chrome": "/usr/bin/google-chrome"}, False, True, None, True),
        ]
        for platform_name, bins, mac_has_app, raise_spawn, expected_cmd, expect_fb in cases:
            with self.subTest(platform=platform_name, bins=bins, raise_spawn=raise_spawn):
                spawned: list[list[str]] = []
                fallbacks: list[tuple[str, int]] = []

                def fake_spawn(cmd: list[str]) -> None:
                    if raise_spawn:
                        raise OSError("spawn failed")
                    spawned.append(cmd)

                def fake_fallback(target: str, new: int = 0) -> bool:
                    fallbacks.append((target, new))
                    return True

                opened = open_browser_window(
                    url,
                    which_fn=bins.get,
                    spawn_fn=fake_spawn,
                    fallback_open=fake_fallback,
                    platform_name=platform_name,
                    mac_app_exists=lambda: mac_has_app,
                )
                self.assertTrue(opened)
                self.assertEqual(spawned, [] if expected_cmd is None else [expected_cmd])
                self.assertEqual(fallbacks, [(url, 1)] if expect_fb else [])

    def test_studio_urls_open_together_after_health_wait(self) -> None:
        urls = [
            "http://127.0.0.1:8766/",
            "http://127.0.0.1:8767/codex",
            "http://127.0.0.1:8765/editor",
        ]
        health_urls = [
            "http://127.0.0.1:8766/api/health",
            "http://127.0.0.1:8767/api/health",
            "http://127.0.0.1:8765/api/health",
        ]
        spawned: list[list[str]] = []
        opened = open_browser_urls(
            urls,
            which_fn={"google-chrome": "/usr/bin/google-chrome"}.get,
            spawn_fn=spawned.append,
            platform_name="linux",
        )
        self.assertTrue(opened)
        self.assertEqual(spawned, [["/usr/bin/google-chrome", "--new-window", *urls]])

        polls = {"count": 0}
        now = {"t": 0.0}
        opened_batch: list[list[str]] = []

        def fake_probe(_health_url: str) -> bool:
            return polls["count"] >= 2

        def fake_sleep(dt: float) -> None:
            polls["count"] += 1
            now["t"] += dt

        result = wait_and_open_studio_urls(
            health_urls,
            urls,
            probe_fn=fake_probe,
            opener_fn=lambda batch: (opened_batch.append(list(batch)) or True),
            timeout_sec=2.0,
            poll_sec=0.1,
            clock=lambda: now["t"],
            sleep_fn=fake_sleep,
        )
        self.assertTrue(result)
        self.assertEqual(polls["count"], 2)
        self.assertEqual(opened_batch, [urls])


if __name__ == "__main__":
    unittest.main()
