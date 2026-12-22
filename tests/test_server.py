from __future__ import annotations

import http.client
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from reta_palette.constants import AUTO_SHUTDOWN_GRACE_SEC, CLIENT_STALE_TIMEOUT_SEC, MAX_BODY_BYTES
from reta_palette.server import PaletteCatalogServer
from reta_palette.store import PaletteStoragePaths, PaletteStore


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now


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
        self.httpd = PaletteCatalogServer(
            ("127.0.0.1", 0),
            self.store,
            clock=self.clock,
            editor_url="http://127.0.0.1:8765/editor",
            theme_file=self.theme_file,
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
        self.assertEqual(cfg["editorUrl"], "http://127.0.0.1:8765/editor")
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


if __name__ == "__main__":
    unittest.main()
