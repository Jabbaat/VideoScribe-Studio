"""AI-transcriptielogica voor VideoScribe Studio.

Scheidt de Gemini Files API-aanroep, demo-modus en ondertitel-formatters (SRT/VTT/TXT)
netjes van de HTTP-server en de frontend.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_MODEL = "gemini-4-neon"
ALLOWED_EXTENSIONS = {".mp4", ".webm", ".mov", ".m4v", ".mkv"}
MIME_BY_EXT = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".m4v": "video/mp4",
    ".mkv": "video/x-matroska",
}


@dataclass(frozen=True)
class TranscriptSegment:
    """Eén tijdgestempelde regel van het transcript."""

    start: float
    end: float
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "start": round(self.start, 2),
            "end": round(self.end, 2),
            "text": self.text,
        }


def has_gemini_api_key() -> bool:
    """Controleer of er een Gemini API-key in de omgevingsvariabelen staat."""
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


def format_timestamp(seconds: float, *, vtt: bool = False) -> str:
    """Formatteer seconden naar SRT (00:01:02,500) of WebVTT (00:01:02.500)."""
    safe_seconds = max(0.0, float(seconds))
    total_ms = int(round(safe_seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    sep = "." if vtt else ","
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{sep}{ms:03d}"


def build_srt(segments: list[TranscriptSegment]) -> str:
    """Zet segmenten om in een geldig .srt ondertitelbestand."""
    blocks: list[str] = []
    for idx, seg in enumerate(segments, start=1):
        start_ts = format_timestamp(seg.start, vtt=False)
        end_ts = format_timestamp(seg.end, vtt=False)
        blocks.append(f"{idx}\n{start_ts} --> {end_ts}\n{seg.text}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def build_vtt(segments: list[TranscriptSegment]) -> str:
    """Zet segmenten om in een geldig WebVTT-bestand voor HTML5 <track>."""
    lines = ["WEBVTT", ""]
    for seg in segments:
        start_ts = format_timestamp(seg.start, vtt=True)
        end_ts = format_timestamp(seg.end, vtt=True)
        lines.append(f"{start_ts} --> {end_ts}")
        lines.append(seg.text)
        lines.append("")
    return "\n".join(lines)


def build_plain_text(segments: list[TranscriptSegment]) -> str:
    """Zet segmenten om in leesbare platte tekst met [MM:SS] tijdstempels."""
    lines: list[str] = []
    for seg in segments:
        mins, secs = divmod(int(max(0.0, seg.start)), 60)
        lines.append(f"[{mins:02d}:{secs:02d}] {seg.text}")
    return "\n".join(lines) + ("\n" if lines else "")


def _parse_json_segments(raw_text: str) -> list[TranscriptSegment]:
    """Parseer en valideer de JSON-output van Gemini naar TranscriptSegment-objecten."""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    data = json.loads(cleaned)
    raw_segments = data.get("segments", data) if isinstance(data, dict) else data
    if not isinstance(raw_segments, list):
        raise ValueError("AI gaf geen lijst met transcript-segmenten terug.")

    segments: list[TranscriptSegment] = []
    for item in raw_segments:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        start = max(0.0, float(item.get("start", 0.0)))
        end = max(start + 0.5, float(item.get("end", start + 2.5)))
        segments.append(TranscriptSegment(start=start, end=end, text=text))

    if not segments:
        raise ValueError("AI vond geen gesproken tekst in deze video.")
    return segments


def generate_demo_segments(filename: str, duration_seconds: float | None = None) -> list[TranscriptSegment]:
    """Maak realistische Nederlandse demo-segmenten zodat alles zonder API-key testbaar is."""
    total = max(6.0, float(duration_seconds or 18.0))
    step = total / 4.0
    stem = Path(filename).stem or "video"
    templates = [
        f"Welkom bij de demo-transcriptie van {stem}.",
        "De frontend stuurt dit videobestand veilig naar de lokale Python-server.",
        "Klik op een regel hiernaast om direct naar dat moment in de video te springen.",
        "Stel GEMINI_API_KEY in om echte AI-transcriptie met gemini-4-neon te draaien.",
    ]
    segments: list[TranscriptSegment] = []
    for i, line in enumerate(templates):
        start = round(i * step, 2)
        end = round(min(total, (i + 1) * step - 0.15), 2)
        if end <= start:
            end = round(start + 1.0, 2)
        segments.append(TranscriptSegment(start=start, end=end, text=line))
    return segments


def transcribe_with_gemini(
    video_path: Path,
    *,
    language: str = "nl",
    model: str = DEFAULT_MODEL,
) -> list[TranscriptSegment]:
    """Upload de video via Gemini Files API, wacht op verwerking en vraag JSON-transcript op."""
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Geen GEMINI_API_KEY gevonden. Stel in PowerShell eerst "
            '$env:GEMINI_API_KEY = "jouw-key" in of gebruik de Demo-modus.'
        )

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    uploaded = client.files.upload(file=str(video_path))
    try:
        poll_attempts = 0
        while getattr(uploaded.state, "name", str(uploaded.state)) == "PROCESSING":
            poll_attempts += 1
            if poll_attempts > 60:
                raise TimeoutError("Gemini deed te lang over het verwerken van dit videobestand.")
            time.sleep(2)
            uploaded = client.files.get(name=uploaded.name)

        state_name = getattr(uploaded.state, "name", str(uploaded.state))
        if state_name == "FAILED":
            err = getattr(uploaded, "error", None)
            raise RuntimeError(f"Gemini kon het videobestand niet verwerken: {err}")

        lang_label = "Nederlands" if language == "nl" else (
            "Engels" if language == "en" else "de oorspronkelijke gesproken taal"
        )
        prompt = (
            f"Transcribeer alle gesproken tekst in deze video nauwkeurig in {lang_label}. "
            "Verdeel de tekst in korte, natuurlijke ondertitelregels van max. 2 zinnen. "
            "Geef UITSLUITEND geldige JSON terug in dit exacte formaat:\n"
            '{"segments": [{"start": 0.0, "end": 3.4, "text": "Eerste zin."}]}\n'
            "Gebruik seconden als getallen (floats) voor start en end. "
            "Verzin geen tekst als er alleen stilte of muziek is."
        )

        response = client.models.generate_content(
            model=model,
            contents=[uploaded, prompt],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        return _parse_json_segments(response.text or "")
    finally:
        try:
            client.files.delete(name=uploaded.name)
        except Exception:
            pass


def transcribe_video(
    video_path: Path,
    original_filename: str,
    *,
    mode: str = "auto",
    language: str = "nl",
    duration_seconds: float | None = None,
    model: str = DEFAULT_MODEL,
) -> dict[str, Any]:
    """Hoofdfunctie: voert Gemini- of demo-transcriptie uit en levert segmenten + exports."""
    ext = Path(original_filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise ValueError(f"Bestandstype '{ext or 'onbekend'}' wordt niet ondersteund. Gebruik: {allowed}.")

    if not video_path.exists() or video_path.stat().st_size == 0:
        raise ValueError("Het geüploade videobestand is leeg.")

    use_demo = mode == "demo" or (mode == "auto" and not has_gemini_api_key())
    if use_demo:
        segments = generate_demo_segments(original_filename, duration_seconds=duration_seconds)
        actual_mode = "demo"
        note = (
            "Demo-modus actief: voorbeeldtranscript gegenereerd om de speler, ondertitels en export "
            "zonder kosten te testen. Stel GEMINI_API_KEY in voor echte AI-transcriptie."
        )
    else:
        segments = transcribe_with_gemini(video_path, language=language, model=model)
        actual_mode = "gemini"
        note = f"Live getranscribeerd met Gemini ({model})."

    return {
        "mode": actual_mode,
        "model": model,
        "language": language,
        "note": note,
        "segment_count": len(segments),
        "segments": [s.to_dict() for s in segments],
        "srt": build_srt(segments),
        "vtt": build_vtt(segments),
        "txt": build_plain_text(segments),
    }
