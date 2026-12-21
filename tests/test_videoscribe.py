"""Geautomatiseerde unittest-suite voor VideoScribe Studio v3 (stdlib unittest)."""

from __future__ import annotations

import json
import sys
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "apps" / "videoscribe"
sys.path.insert(0, str(APP_DIR))

import server  # noqa: E402
import transcriber  # noqa: E402


class VideoScribeV3Tests(unittest.TestCase):
    """Test backend-endpoints, formatters, UTF-8, v3 assets en security."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.VideoScribeHandler)
        cls.port = cls.httpd.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_health_v3_and_model(self) -> None:
        with urllib.request.urlopen(f"{self.base}/api/health") as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(data["version"], "v3")
        self.assertEqual(data["model"], "gemini-4-neon")
        self.assertIn("whisper-local", data["engines"])

    def test_static_assets_and_worker_mime(self) -> None:
        with urllib.request.urlopen(f"{self.base}/") as resp:
            html = resp.read().decode("utf-8")
        self.assertIn('data-theme="dark"', html)
        self.assertIn("bento-shell", html)
        self.assertIn("whisper-local", html)

        with urllib.request.urlopen(f"{self.base}/whisper-worker.js") as resp:
            self.assertEqual(resp.status, 200)
            ctype = resp.headers.get("Content-Type", "")
            self.assertIn("javascript", ctype)
            worker_src = resp.read().decode("utf-8")
        self.assertIn("whisper-base_timestamped", worker_src)

    def test_rejects_empty_and_invalid_extension(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx_ext:
            req = urllib.request.Request(
                f"{self.base}/api/transcribe?filename=notes.txt",
                data=b"hello",
                method="POST",
            )
            urllib.request.urlopen(req)
        self.assertEqual(ctx_ext.exception.code, 400)

        with self.assertRaises(urllib.error.HTTPError) as ctx_empty:
            req = urllib.request.Request(
                f"{self.base}/api/transcribe?filename=empty.mp4",
                data=b"",
                method="POST",
            )
            urllib.request.urlopen(req)
        self.assertEqual(ctx_empty.exception.code, 400)

    def test_demo_and_utf8_filename(self) -> None:
        fname = "Modern timé.mp4"
        encoded = urllib.parse.quote(fname)
        req = urllib.request.Request(
            f"{self.base}/api/transcribe?filename={encoded}&mode=demo&lang=nl&duration=24",
            data=b"FAKE_MP4",
            method="POST",
            headers={"Content-Type": "video/mp4", "X-Filename": encoded},
        )
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(payload["mode"], "demo")
        self.assertEqual(payload["segment_count"], 4)
        self.assertIn("Modern timé", payload["segments"][0]["text"])
        self.assertTrue(payload["vtt"].startswith("WEBVTT"))
        self.assertIn("00:00:00,000 -->", payload["srt"])

    def test_formatters_and_security(self) -> None:
        segs = [transcriber.TranscriptSegment(0.0, 2.5, "Hallo Eddie")]
        self.assertIn("00:00:00,000 --> 00:00:02,500", transcriber.build_srt(segs))
        self.assertIn("00:00:00.000 --> 00:00:02.500", transcriber.build_vtt(segs))
        js_text = (APP_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js_text)


if __name__ == "__main__":
    unittest.main()
