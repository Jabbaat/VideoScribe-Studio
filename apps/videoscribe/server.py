"""Lokale webserver voor VideoScribe Studio v3 (Python stdlib + optionele .env voor Gemini)."""

from __future__ import annotations

import argparse
import json
import mimetypes
import tempfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")
    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

from transcriber import (
    ALLOWED_EXTENSIONS,
    DEFAULT_MODEL,
    has_gemini_api_key,
    transcribe_video,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
MAX_UPLOAD_BYTES = 200 * 1024 * 1024  # 200 MB in v3


class VideoScribeHandler(BaseHTTPRequestHandler):
    """Verwerkt statische bestanden én de JSON API-endpoints."""

    def log_message(self, format: str, *args: object) -> None:
        print(f"[VideoScribe] {self.address_string()} - {format % args}")

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, rel_path: str) -> None:
        clean = "index.html" if rel_path in ("", "/") else rel_path.lstrip("/")
        target = (STATIC_DIR / clean).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Bestand niet gevonden."})
            return

        content_type, _ = mimetypes.guess_type(str(target))
        if target.suffix.lower() == ".js":
            content_type = "text/javascript"
        elif not content_type:
            content_type = "application/octet-stream"
        if content_type.startswith("text/") or "javascript" in content_type:
            content_type = f"{content_type}; charset=utf-8"

        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "app": "VideoScribe Studio",
                    "version": "v3",
                    "model": DEFAULT_MODEL,
                    "has_api_key": has_gemini_api_key(),
                    "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
                    "allowed_extensions": sorted(ALLOWED_EXTENSIONS),
                    "engines": ["whisper-local", "gemini", "demo"],
                },
            )
            return

        self._serve_static(parsed.path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/transcribe":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Onbekend API-endpoint."})
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Ongeldige Content-Length header."})
            return

        if content_length <= 0:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "Geen videobestand ontvangen. Kies eerst een geldig filmpje."},
            )
            return

        if content_length > MAX_UPLOAD_BYTES:
            max_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": f"Videobestand is te groot (maximaal {max_mb} MB)."},
            )
            return

        query = parse_qs(parsed.query)
        raw_filename = unquote(
            self.headers.get("X-Filename")
            or (query.get("filename", [""])[0])
            or "video.mp4"
        )
        safe_filename = Path(raw_filename).name
        ext = Path(safe_filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"Bestandstype '{ext or 'onbekend'}' wordt niet ondersteund. Gebruik: {allowed}."},
            )
            return

        mode = (query.get("mode", ["auto"])[0] or "auto").lower()
        if mode not in {"auto", "demo", "gemini"}:
            mode = "auto"
        language = (query.get("lang", ["nl"])[0] or "nl").lower()
        duration_raw = query.get("duration", [""])[0]
        duration_seconds: float | None = None
        if duration_raw:
            try:
                duration_seconds = float(duration_raw)
            except ValueError:
                duration_seconds = None

        body = self.rfile.read(content_length)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
                tmp.write(body)
                tmp_path = Path(tmp.name)

            result = transcribe_video(
                tmp_path,
                safe_filename,
                mode=mode,
                language=language,
                duration_seconds=duration_seconds,
            )
            self._send_json(HTTPStatus.OK, result)
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except RuntimeError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Er ging iets mis tijdens het transcriberen: {exc}"},
            )
        finally:
            if tmp_path and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = ThreadingHTTPServer((host, port), VideoScribeHandler)
    print(f"VideoScribe Studio v3 draait op http://{host}:{port}")
    print(f"Lokale Whisper AI in browser: KLAAR | Gemini ({DEFAULT_MODEL}) key aanwezig: {has_gemini_api_key()}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer netjes gestopt.")
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start VideoScribe Studio v3 lokaal.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)
