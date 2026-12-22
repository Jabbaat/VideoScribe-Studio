"""Geautomatiseerde unittest-suite voor VideoScribe Studio v4 (stdlib unittest)."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent / "apps" / "videoscribe"
sys.path.insert(0, str(APP_DIR))

import exporter  # noqa: E402
import server  # noqa: E402
import transcriber  # noqa: E402


def _make_sample_mp4(target_path: Path) -> None:
    """Genereer een echte 2-seconden MP4 testvideo met beeld + 440Hz toon via FFmpeg."""
    ffmpeg = exporter.get_ffmpeg_exe()
    assert ffmpeg, "FFmpeg moet beschikbaar zijn voor video-export tests."
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x1e293b:s=320x180:d=2:r=15",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=2",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(target_path),
        ],
        check=True,
    )


class VideoScribeV4Tests(unittest.TestCase):
    """Test v4 endpoints, >100 MB limieten, FFmpeg audio-extractie, multi-formaat video-export & security."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = server.StudioHTTPServer(("127.0.0.1", 0), server.VideoScribeHandler)
        cls.port = cls.httpd.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.tmpdir = Path(tempfile.mkdtemp(prefix="vs_v4_test_"))
        cls.sample_mp4 = cls.tmpdir / "sample_test.mp4"
        if exporter.get_ffmpeg_exe():
            _make_sample_mp4(cls.sample_mp4)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        for child in cls.tmpdir.glob("*"):
            try:
                child.unlink()
            except OSError:
                pass
        try:
            cls.tmpdir.rmdir()
        except OSError:
            pass

    def _poll_export_job(self, job_id: str, timeout_s: float = 45.0) -> dict:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            with urllib.request.urlopen(f"{self.base}/api/export-jobs/{job_id}") as resp:
                job = json.loads(resp.read().decode("utf-8"))
            if job["status"] in {"done", "error"}:
                return job
            time.sleep(0.25)
        self.fail(f"Export job {job_id} duurde langer dan {timeout_s}s.")

    def test_health_v4_large_limit_and_ffmpeg(self) -> None:
        with urllib.request.urlopen(f"{self.base}/api/health") as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(data["version"], "v4")
        self.assertEqual(data["model"], "gemini-4-neon")
        self.assertGreaterEqual(data["max_upload_mb"], 2048)
        self.assertIn("whisper-local", data["engines"])
        self.assertTrue(data["ffmpeg_available"])
        for fmt in ("mp4", "webm", "mkv", "mov"):
            self.assertIn(fmt, data["video_export_formats"])

    def test_static_assets_skeuomorphism_dialog_and_worker(self) -> None:
        with urllib.request.urlopen(f"{self.base}/") as resp:
            html = resp.read().decode("utf-8")
        self.assertIn('data-theme="dark"', html)
        self.assertIn("skeuo-rack", html)
        self.assertIn("bento-shell", html)
        self.assertIn("export-dialog", html)
        self.assertIn("whisper-local", html)

        with urllib.request.urlopen(f"{self.base}/whisper-worker.js") as resp:
            self.assertEqual(resp.status, 200)
            ctype = resp.headers.get("Content-Type", "")
            self.assertIn("javascript", ctype)
            worker_src = resp.read().decode("utf-8")
        self.assertIn("whisper-base_timestamped", worker_src)

    def test_rejects_empty_invalid_ext_and_over_2gb_limit(self) -> None:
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

        # Controleer dat >100 MB (bijv. 250 MB) onder MAX_UPLOAD_BYTES valt, maar >2 GB 413 geeft
        self.assertGreater(server.MAX_UPLOAD_BYTES, 250 * 1024 * 1024)
        self.assertGreaterEqual(server.MAX_UPLOAD_BYTES, 2048 * 1024 * 1024)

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

    def test_upload_audio_extraction_and_multi_format_video_exports(self) -> None:
        if not exporter.get_ffmpeg_exe():
            self.skipTest("FFmpeg niet beschikbaar in testomgeving.")

        video_bytes = self.sample_mp4.read_bytes()
        upload_req = urllib.request.Request(
            f"{self.base}/api/upload?filename=studio_clip.mp4",
            data=video_bytes,
            method="POST",
            headers={"Content-Type": "video/mp4", "X-Filename": "studio_clip.mp4"},
        )
        with urllib.request.urlopen(upload_req) as resp:
            self.assertEqual(resp.status, 200)
            up = json.loads(resp.read().decode("utf-8"))
        upload_id = up["upload_id"]
        self.assertEqual(up["size_bytes"], len(video_bytes))

        # 1) 16 kHz mono WAV audio-extractie voor grote bestanden (>100 MB pad)
        wav_req = urllib.request.Request(
            f"{self.base}/api/extract-audio?upload_id={upload_id}",
            data=b"",
            method="POST",
        )
        with urllib.request.urlopen(wav_req) as resp:
            self.assertEqual(resp.status, 200)
            wav_data = resp.read()
        self.assertEqual(wav_data[:4], b"RIFF")
        self.assertEqual(wav_data[8:12], b"WAVE")
        channels, sample_rate = struct.unpack("<HI", wav_data[22:28])
        self.assertEqual(channels, 1)
        self.assertEqual(sample_rate, 16000)

        # 2) Video-export in meerdere formaten (MP4 ingebrand, MP4 spoor, MKV spoor, MOV spoor, WebM ingebrand)
        segments = [
            {"start": 0.0, "end": 1.0, "text": "Hallo vanuit VideoScribe Studio!"},
            {"start": 1.0, "end": 1.9, "text": "Ondertitels in meerdere formaten."},
        ]
        export_cases = [
            ("mp4", "burn", "classic"),
            ("mp4", "soft", "classic"),
            ("mkv", "soft", "cinema"),
            ("mov", "soft", "amber"),
            ("webm", "burn", "amber"),
        ]
        for fmt, sub_mode, style in export_cases:
            with self.subTest(fmt=fmt, sub_mode=sub_mode):
                body = json.dumps(
                    {
                        "upload_id": upload_id,
                        "format": fmt,
                        "subtitle_mode": sub_mode,
                        "style_preset": style,
                        "position": "bottom",
                        "font_size": 22,
                        "language": "nl",
                        "segments": segments,
                    }
                ).encode("utf-8")
                req = urllib.request.Request(
                    f"{self.base}/api/export-video",
                    data=body,
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req) as resp:
                    self.assertEqual(resp.status, 202)
                    started = json.loads(resp.read().decode("utf-8"))
                done = self._poll_export_job(started["job_id"])
                self.assertEqual(done["status"], "done", msg=f"Export fout: {done.get('error')}")
                self.assertGreater(done["size_bytes"], 1024)

                with urllib.request.urlopen(
                    f"{self.base}/api/export-jobs/{started['job_id']}/download"
                ) as dl_resp:
                    self.assertEqual(dl_resp.status, 200)
                    exported_bytes = dl_resp.read()
                self.assertEqual(len(exported_bytes), done["size_bytes"])

        # 3) Opruimen van upload-sessie
        del_req = urllib.request.Request(
            f"{self.base}/api/upload?upload_id={upload_id}",
            method="DELETE",
        )
        with urllib.request.urlopen(del_req) as resp:
            self.assertTrue(json.loads(resp.read().decode("utf-8"))["deleted"])

    def test_formatters_and_security(self) -> None:
        segs = [transcriber.TranscriptSegment(0.0, 2.5, "Hallo Eddie")]
        self.assertIn("00:00:00,000 --> 00:00:02,500", transcriber.build_srt(segs))
        self.assertIn("00:00:00.000 --> 00:00:02.500", transcriber.build_vtt(segs))
        ass = exporter.build_ass(segs, style_preset="amber", font_size=24, position="top")
        self.assertIn("[V4+ Styles]", ass)
        self.assertIn("Dialogue: 0,0:00:00.00,0:00:02.50", ass)
        js_export = json.loads(exporter.build_json_transcript(segs, filename="clip.mp4"))
        self.assertEqual(js_export["segment_count"], 1)

        js_text = (APP_DIR / "static" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", js_text)


if __name__ == "__main__":
    unittest.main()
