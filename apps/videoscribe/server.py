"""Lokale webserver voor VideoScribe Studio v4.

Ondersteunt:
- Gestreamde video-uploads tot 2 GB (2048 MB) zonder RAM-piek
- Tijdelijke sessie-cache (/api/upload) zodat grote video's maar één keer geüpload worden
- Snelle 16 kHz mono audio-extractie (/api/extract-audio) voor lokale Whisper op grote bestanden
- Multi-formaat video-export met ingebrande of schakelbare ondertitels (/api/export-video + jobs)
- Bestaande /api/health en /api/transcribe endpoints (volledig backwards-compatible)
"""

from __future__ import annotations

import argparse
import atexit
import json
import mimetypes
import shutil
import tempfile
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")
    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

from exporter import (
    ASS_STYLE_PRESETS,
    EXPORT_VIDEO_FORMATS,
    export_video_with_subtitles,
    extract_audio_16k_wav,
    get_ffmpeg_exe,
)
from transcriber import (
    ALLOWED_EXTENSIONS,
    DEFAULT_MODEL,
    TranscriptSegment,
    has_gemini_api_key,
    transcribe_video,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
MAX_UPLOAD_BYTES = 2048 * 1024 * 1024  # 2 GB (2048 MB) voor grote video's > 100 MB
STREAM_CHUNK_BYTES = 1024 * 1024  # 1 MB per chunk
MAX_JSON_BODY_BYTES = 10 * 1024 * 1024  # 10 MB voor transcript-JSON payloads

_STATE_LOCK = threading.Lock()
_SESSION_DIR = Path(tempfile.mkdtemp(prefix="videoscribe_v4_"))
_UPLOADED_MEDIA: dict[str, dict[str, object]] = {}
_EXPORT_JOBS: dict[str, dict[str, object]] = {}


def _safe_unlink(path: Path | None) -> None:
    if path and path.exists():
        try:
            path.unlink()
        except OSError:
            pass


def _cleanup_all_temp_files() -> None:
    with _STATE_LOCK:
        _UPLOADED_MEDIA.clear()
        _EXPORT_JOBS.clear()
    shutil.rmtree(_SESSION_DIR, ignore_errors=True)


atexit.register(_cleanup_all_temp_files)


def _prune_old_uploads(keep_latest: int = 3) -> None:
    """Beperk het aantal gecachete bronvideo's op schijf zodat de temp-map schoon blijft."""
    if len(_UPLOADED_MEDIA) <= keep_latest:
        return
    ordered = sorted(_UPLOADED_MEDIA.items(), key=lambda kv: float(kv[1].get("created_at", 0.0)))
    for old_id, meta in ordered[:-keep_latest]:
        _safe_unlink(meta.get("path"))  # type: ignore[arg-type]
        _UPLOADED_MEDIA.pop(old_id, None)


def _prune_old_exports(keep_latest: int = 5) -> None:
    """Ruim oudere afgeronde exportbestanden op."""
    done_jobs = [
        (jid, job)
        for jid, job in _EXPORT_JOBS.items()
        if job.get("status") in {"done", "error"}
    ]
    if len(done_jobs) <= keep_latest:
        return
    ordered = sorted(done_jobs, key=lambda kv: float(kv[1].get("created_at", 0.0)))
    for old_id, job in ordered[:-keep_latest]:
        _safe_unlink(job.get("output_path"))  # type: ignore[arg-type]
        _EXPORT_JOBS.pop(old_id, None)


def _register_upload(path: Path, filename: str, size_bytes: int) -> str:
    upload_id = uuid.uuid4().hex
    with _STATE_LOCK:
        _UPLOADED_MEDIA[upload_id] = {
            "path": path,
            "filename": filename,
            "size_bytes": size_bytes,
            "created_at": time.time(),
        }
        _prune_old_uploads()
    return upload_id


def _get_upload(upload_id: str) -> dict[str, object] | None:
    with _STATE_LOCK:
        meta = _UPLOADED_MEDIA.get(upload_id)
        if not meta:
            return None
        path = meta.get("path")
        if not isinstance(path, Path) or not path.is_file():
            _UPLOADED_MEDIA.pop(upload_id, None)
            return None
        return dict(meta)


def _delete_upload(upload_id: str) -> bool:
    with _STATE_LOCK:
        meta = _UPLOADED_MEDIA.pop(upload_id, None)
    if meta:
        _safe_unlink(meta.get("path"))  # type: ignore[arg-type]
        return True
    return False


def _parse_segments_payload(raw_segments: object) -> list[TranscriptSegment]:
    if not isinstance(raw_segments, list):
        raise ValueError("Ongeldige segmentenlijst ontvangen.")
    segments: list[TranscriptSegment] = []
    for item in raw_segments:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        start = max(0.0, float(item.get("start", 0.0)))
        end = max(start + 0.3, float(item.get("end", start + 2.0)))
        segments.append(TranscriptSegment(start=start, end=end, text=text))
    if not segments:
        raise ValueError("Minimaal één niet-lege ondertitelregel is vereist voor export.")
    return segments


class StudioHTTPServer(ThreadingHTTPServer):
    """Multi-threaded HTTP-server met directe thread-cleanup bij afsluiten."""

    allow_reuse_address = True
    daemon_threads = True


class VideoScribeHandler(BaseHTTPRequestHandler):
    """Verwerkt statische bestanden én de gestreamde media/JSON API-endpoints."""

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

    def _stream_file_response(
        self,
        file_path: Path,
        content_type: str,
        *,
        download_name: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        size = file_path.stat().st_size
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        if download_name:
            ascii_fallback = "".join(c if 32 <= ord(c) < 127 and c not in '"\\' else "_" for c in download_name)
            encoded = quote(download_name)
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded}',
            )
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        with file_path.open("rb") as fh:
            while True:
                chunk = fh.read(STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def _read_content_length(self, max_bytes: int) -> int | None:
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Ongeldige Content-Length header."})
            return None

        if content_length <= 0:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "Geen videobestand ontvangen. Kies eerst een geldig filmpje."},
            )
            return None

        if content_length > max_bytes:
            max_mb = max_bytes // (1024 * 1024)
            self._send_json(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                {"error": f"Videobestand is te groot (maximaal {max_mb} MB)."},
            )
            return None
        return content_length

    def _stream_request_to_temp_file(self, content_length: int, suffix: str) -> Path:
        """Schrijf een (potentieel >100 MB) HTTP-body in 1 MB chunks direct naar schijf."""
        _SESSION_DIR.mkdir(parents=True, exist_ok=True)
        target = _SESSION_DIR / f"upload_{uuid.uuid4().hex}{suffix}"
        remaining = content_length
        try:
            with target.open("wb") as out:
                while remaining > 0:
                    to_read = min(STREAM_CHUNK_BYTES, remaining)
                    chunk = self.rfile.read(to_read)
                    if not chunk:
                        break
                    out.write(chunk)
                    remaining -= len(chunk)
        except Exception:
            _safe_unlink(target)
            raise
        if remaining > 0:
            _safe_unlink(target)
            raise ValueError("Upload werd afgebroken voordat het volledige bestand ontvangen was.")
        return target

    def _resolve_upload_filename(self, query: dict[str, list[str]]) -> tuple[str, str] | None:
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
            return None
        return safe_filename, ext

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
            ffmpeg_exe = get_ffmpeg_exe()
            self._send_json(
                HTTPStatus.OK,
                {
                    "status": "ok",
                    "app": "VideoScribe Studio",
                    "version": "v4",
                    "model": DEFAULT_MODEL,
                    "has_api_key": has_gemini_api_key(),
                    "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
                    "allowed_extensions": sorted(ALLOWED_EXTENSIONS),
                    "engines": ["whisper-local", "gemini", "demo"],
                    "ffmpeg_available": bool(ffmpeg_exe),
                    "video_export_formats": {
                        k: {"label": v["label"], "ext": v["ext"], "mime": v["mime"]}
                        for k, v in EXPORT_VIDEO_FORMATS.items()
                    },
                    "subtitle_styles": sorted(ASS_STYLE_PRESETS.keys()),
                },
            )
            return

        if parsed.path.startswith("/api/export-jobs/"):
            parts = [p for p in parsed.path.split("/") if p]
            if len(parts) == 3:
                job_id = parts[2]
                with _STATE_LOCK:
                    job = _EXPORT_JOBS.get(job_id)
                    snapshot = dict(job) if job else None
                if not snapshot:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Export-taak niet gevonden."})
                    return
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "job_id": job_id,
                        "status": snapshot["status"],
                        "progress": snapshot["progress"],
                        "message": snapshot["message"],
                        "error": snapshot.get("error"),
                        "download_name": snapshot.get("download_name"),
                        "size_bytes": snapshot.get("size_bytes", 0),
                    },
                )
                return

            if len(parts) == 4 and parts[3] == "download":
                job_id = parts[2]
                with _STATE_LOCK:
                    job = _EXPORT_JOBS.get(job_id)
                    snapshot = dict(job) if job else None
                if not snapshot or snapshot.get("status") != "done":
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Exportbestand nog niet gereed of verlopen."})
                    return
                out_path = snapshot.get("output_path")
                if not isinstance(out_path, Path) or not out_path.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Exportbestand niet meer aanwezig."})
                    return
                self._stream_file_response(
                    out_path,
                    str(snapshot.get("mime", "application/octet-stream")),
                    download_name=str(snapshot.get("download_name", out_path.name)),
                )
                return

        self._serve_static(parsed.path)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/upload":
            query = parse_qs(parsed.query)
            upload_id = (query.get("upload_id", [""])[0]).strip()
            deleted = _delete_upload(upload_id) if upload_id else False
            self._send_json(HTTPStatus.OK, {"deleted": deleted})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Onbekend API-endpoint."})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        if parsed.path == "/api/upload":
            self._handle_upload(query)
            return

        if parsed.path == "/api/extract-audio":
            self._handle_extract_audio(query)
            return

        if parsed.path == "/api/transcribe":
            self._handle_transcribe(query)
            return

        if parsed.path == "/api/export-video":
            self._handle_export_video()
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Onbekend API-endpoint."})

    def _handle_upload(self, query: dict[str, list[str]]) -> None:
        content_length = self._read_content_length(MAX_UPLOAD_BYTES)
        if content_length is None:
            return
        resolved = self._resolve_upload_filename(query)
        if resolved is None:
            return
        safe_filename, ext = resolved
        try:
            saved_path = self._stream_request_to_temp_file(content_length, ext)
            upload_id = _register_upload(saved_path, safe_filename, content_length)
            self._send_json(
                HTTPStatus.OK,
                {
                    "upload_id": upload_id,
                    "filename": safe_filename,
                    "size_bytes": content_length,
                },
            )
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Uploaden van het videobestand mislukt: {exc}"},
            )

    def _handle_extract_audio(self, query: dict[str, list[str]]) -> None:
        upload_id = (query.get("upload_id", [""])[0]).strip()
        tmp_input: Path | None = None
        wav_path: Path | None = None
        try:
            if upload_id:
                meta = _get_upload(upload_id)
                if not meta:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Upload-sessie niet gevonden. Laad de video opnieuw in."})
                    return
                source_path = meta["path"]  # type: ignore[assignment]
            else:
                content_length = self._read_content_length(MAX_UPLOAD_BYTES)
                if content_length is None:
                    return
                resolved = self._resolve_upload_filename(query)
                if resolved is None:
                    return
                _, ext = resolved
                tmp_input = self._stream_request_to_temp_file(content_length, ext)
                source_path = tmp_input

            _SESSION_DIR.mkdir(parents=True, exist_ok=True)
            wav_path = _SESSION_DIR / f"audio_{uuid.uuid4().hex}.wav"
            duration = extract_audio_16k_wav(source_path, wav_path)  # type: ignore[arg-type]
            headers = {"X-Audio-Duration": f"{duration:.3f}"} if duration else {}
            self._stream_file_response(wav_path, "audio/wav", extra_headers=headers)
        except RuntimeError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Audio-extractie mislukt: {exc}"},
            )
        finally:
            _safe_unlink(tmp_input)
            _safe_unlink(wav_path)

    def _handle_transcribe(self, query: dict[str, list[str]]) -> None:
        upload_id = (query.get("upload_id", [""])[0]).strip()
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

        tmp_path: Path | None = None
        try:
            if upload_id:
                meta = _get_upload(upload_id)
                if not meta:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Upload-sessie niet gevonden. Laad de video opnieuw in."})
                    return
                source_path: Path = meta["path"]  # type: ignore[assignment]
                safe_filename = str(meta["filename"])
            else:
                content_length = self._read_content_length(MAX_UPLOAD_BYTES)
                if content_length is None:
                    return
                resolved = self._resolve_upload_filename(query)
                if resolved is None:
                    return
                safe_filename, ext = resolved
                tmp_path = self._stream_request_to_temp_file(content_length, ext)
                source_path = tmp_path

            result = transcribe_video(
                source_path,
                safe_filename,
                mode=mode,
                language=language,
                duration_seconds=duration_seconds,
            )
            self._send_json(HTTPStatus.OK, result)
        except (ValueError, RuntimeError) as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"Er ging iets mis tijdens het transcriberen: {exc}"},
            )
        finally:
            _safe_unlink(tmp_path)

    def _handle_export_video(self) -> None:
        if not get_ffmpeg_exe():
            self._send_json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"error": "FFmpeg is niet beschikbaar op de server. Gebruik de browser-export."},
            )
            return

        content_length = self._read_content_length(MAX_JSON_BODY_BYTES)
        if content_length is None:
            return
        try:
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
        except Exception:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Ongeldige JSON-aanvraag voor video-export."})
            return

        upload_id = str(payload.get("upload_id", "")).strip()
        meta = _get_upload(upload_id) if upload_id else None
        if not meta:
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {"error": "De bronvideo staat nog niet op de server. Probeer opnieuw te exporteren."},
            )
            return

        video_format = str(payload.get("format", "mp4")).lower().strip()
        if video_format not in EXPORT_VIDEO_FORMATS:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Niet-ondersteund exportformaat: {video_format}"})
            return

        subtitle_mode = str(payload.get("subtitle_mode", "burn")).lower().strip()
        if subtitle_mode not in {"burn", "soft"}:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Kies 'burn' (ingebrand) of 'soft' (spoor)."})
            return

        style_preset = str(payload.get("style_preset", "classic")).lower().strip()
        position = "top" if str(payload.get("position", "bottom")).lower().strip() == "top" else "bottom"
        language = str(payload.get("language", "nl")).lower().strip()
        try:
            font_size = int(payload.get("font_size", 22))
        except (TypeError, ValueError):
            font_size = 22

        try:
            segments = _parse_segments_payload(payload.get("segments"))
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        source_path: Path = meta["path"]  # type: ignore[assignment]
        orig_stem = Path(str(meta["filename"])).stem or "video"
        fmt_spec = EXPORT_VIDEO_FORMATS[video_format]
        suffix_tag = "ingebrand" if subtitle_mode == "burn" else "ondertiteld"
        download_name = f"{orig_stem}_{suffix_tag}{fmt_spec['ext']}"

        job_id = uuid.uuid4().hex
        _SESSION_DIR.mkdir(parents=True, exist_ok=True)
        output_path = _SESSION_DIR / f"export_{job_id}{fmt_spec['ext']}"

        with _STATE_LOCK:
            _EXPORT_JOBS[job_id] = {
                "status": "running",
                "progress": 2,
                "message": "Export gestart…",
                "error": None,
                "output_path": output_path,
                "download_name": download_name,
                "mime": fmt_spec["mime"],
                "size_bytes": 0,
                "created_at": time.time(),
            }
            _prune_old_exports()

        def _worker() -> None:
            def _update(pct: int, msg: str) -> None:
                with _STATE_LOCK:
                    if job_id in _EXPORT_JOBS:
                        _EXPORT_JOBS[job_id]["progress"] = pct
                        _EXPORT_JOBS[job_id]["message"] = msg

            try:
                export_video_with_subtitles(
                    source_path,
                    segments,
                    output_path,
                    video_format=video_format,
                    subtitle_mode=subtitle_mode,
                    style_preset=style_preset,
                    font_size=font_size,
                    position=position,
                    language=language,
                    on_progress=_update,
                )
                size_bytes = output_path.stat().st_size if output_path.is_file() else 0
                with _STATE_LOCK:
                    if job_id in _EXPORT_JOBS:
                        _EXPORT_JOBS[job_id]["status"] = "done"
                        _EXPORT_JOBS[job_id]["progress"] = 100
                        _EXPORT_JOBS[job_id]["message"] = "Klaar voor download!"
                        _EXPORT_JOBS[job_id]["size_bytes"] = size_bytes
            except Exception as exc:
                _safe_unlink(output_path)
                with _STATE_LOCK:
                    if job_id in _EXPORT_JOBS:
                        _EXPORT_JOBS[job_id]["status"] = "error"
                        _EXPORT_JOBS[job_id]["message"] = "Export mislukt."
                        _EXPORT_JOBS[job_id]["error"] = str(exc)

        threading.Thread(target=_worker, daemon=True).start()
        self._send_json(
            HTTPStatus.ACCEPTED,
            {
                "job_id": job_id,
                "status": "running",
                "download_name": download_name,
            },
        )


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    server = StudioHTTPServer((host, port), VideoScribeHandler)
    ffmpeg_status = "KLAAR" if get_ffmpeg_exe() else "NIET GEVONDEN (browser-fallback)"
    print(f"VideoScribe Studio v4 draait op http://{host}:{port}")
    print(
        f"Max upload: {MAX_UPLOAD_BYTES // (1024 * 1024)} MB | "
        f"FFmpeg video-export: {ffmpeg_status} | "
        f"Gemini ({DEFAULT_MODEL}) key: {has_gemini_api_key()}"
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer netjes gestopt.")
    finally:
        server.server_close()
        _cleanup_all_temp_files()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Start VideoScribe Studio v4 lokaal.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)
