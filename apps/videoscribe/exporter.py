"""Video- & ondertitelexportmodule voor VideoScribe Studio v4.

Verzorgt:
- FFmpeg-detectie (systeem-PATH of gebundelde imageio-ffmpeg)
- Snelle 16 kHz mono WAV audio-extractie voor grote videobestanden (>100 MB tot 2 GB)
- Gestileerde .ass (SubStation Alpha) & .json transcript-formatters
- Multi-formaat video-export met ingebrande (hardcoded) of schakelbare (soft) ondertitels
  in MP4, WebM, MKV en MOV met realtime voortgangsrapportage.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

from transcriber import TranscriptSegment, build_srt, build_vtt

EXPORT_VIDEO_FORMATS: dict[str, dict[str, str]] = {
    "mp4": {
        "label": "MP4 (H.264 + AAC)",
        "mime": "video/mp4",
        "ext": ".mp4",
        "soft_codec": "mov_text",
        "soft_sub_ext": ".srt",
    },
    "webm": {
        "label": "WebM (VP9 + Opus)",
        "mime": "video/webm",
        "ext": ".webm",
        "soft_codec": "webvtt",
        "soft_sub_ext": ".vtt",
    },
    "mkv": {
        "label": "MKV (Matroska)",
        "mime": "video/x-matroska",
        "ext": ".mkv",
        "soft_codec": "srt",
        "soft_sub_ext": ".srt",
    },
    "mov": {
        "label": "MOV (QuickTime)",
        "mime": "video/quicktime",
        "ext": ".mov",
        "soft_codec": "mov_text",
        "soft_sub_ext": ".srt",
    },
}

ASS_STYLE_PRESETS: dict[str, dict[str, Any]] = {
    "classic": {
        "primary": "&H00FFFFFF",
        "outline": "&H00121212",
        "back": "&H80000000",
        "border_style": 1,
        "outline_width": 2.2,
        "shadow": 1.2,
    },
    "cinema": {
        "primary": "&H00F8FAFC",
        "outline": "&HBF0A0C10",
        "back": "&HBF0A0C10",
        "border_style": 3,
        "outline_width": 6,
        "shadow": 0,
    },
    "amber": {
        "primary": "&H003BD6FF",  # ASS gebruikt &HAABBGGRR (warm studio-geel/amber)
        "outline": "&H000D0D0D",
        "back": "&H88000000",
        "border_style": 1,
        "outline_width": 2.4,
        "shadow": 1.5,
    },
}


def get_ffmpeg_exe() -> str | None:
    """Zoek een werkende ffmpeg-binary (eerst PATH, daarna imageio-ffmpeg)."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:
        pass
    return None


def _format_ass_time(seconds: float) -> str:
    """Formatteer seconden naar ASS tijdcode: H:MM:SS.cc (honderdsten)."""
    safe = max(0.0, float(seconds))
    total_cs = int(round(safe * 100))
    hours, rem = divmod(total_cs, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    cleaned = text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")
    cleaned = re.sub(r"\r?\n+", r"\\N", cleaned.strip())
    return cleaned


def build_ass(
    segments: list[TranscriptSegment],
    *,
    style_preset: str = "classic",
    font_size: int = 22,
    position: str = "bottom",
) -> str:
    """Bouw een gestileerd Advanced SubStation Alpha (.ass) ondertitelbestand."""
    preset = ASS_STYLE_PRESETS.get(style_preset, ASS_STYLE_PRESETS["classic"])
    safe_size = max(14, min(42, int(font_size)))
    alignment = 8 if position == "top" else 2  # ASS numpad alignment: 2=bottom-center, 8=top-center
    margin_v = 26

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1280",
        "PlayResY: 720",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        (
            f"Style: Default,Segoe UI,{safe_size},{preset['primary']},&H000000FF,"
            f"{preset['outline']},{preset['back']},-1,0,0,0,100,100,0,0,"
            f"{preset['border_style']},{preset['outline_width']},{preset['shadow']},"
            f"{alignment},48,48,{margin_v},1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for seg in segments:
        start_ts = _format_ass_time(seg.start)
        end_ts = _format_ass_time(max(seg.end, seg.start + 0.3))
        header.append(f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{_escape_ass_text(seg.text)}")
    return "\n".join(header) + "\n"


def build_json_transcript(
    segments: list[TranscriptSegment],
    *,
    filename: str = "",
    language: str = "nl",
) -> str:
    """Bouw een net JSON-exportbestand met metadata en tijdgestempelde segmenten."""
    payload = {
        "app": "VideoScribe Studio v4",
        "source_file": filename,
        "language": language,
        "segment_count": len(segments),
        "segments": [seg.to_dict() for seg in segments],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def probe_video_duration(video_path: Path) -> float | None:
    """Lees de videoduur in seconden via ffmpeg stderr (geen losse ffprobe nodig)."""
    ffmpeg = get_ffmpeg_exe()
    if not ffmpeg:
        return None
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(video_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
    if not match:
        return None
    hours, mins, secs = int(match.group(1)), int(match.group(2)), float(match.group(3))
    total = hours * 3600 + mins * 60 + secs
    return total if total > 0 else None


def extract_audio_16k_wav(video_path: Path, out_wav_path: Path) -> float | None:
    """Extraheer lichtgewicht 16 kHz mono 16-bit PCM WAV voor grote video's (>100 MB)."""
    ffmpeg = get_ffmpeg_exe()
    if not ffmpeg:
        raise RuntimeError("FFmpeg is niet beschikbaar op de server voor audio-extractie.")

    duration = probe_video_duration(video_path)
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(out_wav_path),
    ]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0 or not out_wav_path.is_file() or out_wav_path.stat().st_size <= 44:
        err = (proc.stderr or "").strip() or "Geen audiospoor gevonden in deze video."
        raise RuntimeError(f"Audio-extractie mislukt: {err}")
    return duration


def _run_ffmpeg_with_progress(
    cmd: list[str],
    *,
    cwd: Path,
    duration_seconds: float | None,
    on_progress: Callable[[int, str], None] | None = None,
    stage_label: str = "Video renderen…",
) -> tuple[int, str]:
    """Draai FFmpeg met -progress pipe:1 en geef voortgang (0..99%) door."""
    with subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    ) as proc:
        last_pct = 5
        if proc.stdout:
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if line.startswith("out_time_us=") and duration_seconds and duration_seconds > 0:
                    val_str = line.split("=", 1)[1]
                    if val_str.isdigit():
                        sec = int(val_str) / 1_000_000.0
                        pct = min(98, max(last_pct, int(round((sec / duration_seconds) * 95)) + 3))
                        if pct != last_pct:
                            last_pct = pct
                            if on_progress:
                                on_progress(pct, f"{stage_label} ({pct}%)")
                elif line == "progress=end" and on_progress:
                    on_progress(99, "Bestand afronden…")

        stderr_text = proc.stderr.read() if proc.stderr else ""
        returncode = proc.wait()
        return returncode, stderr_text.strip()


def export_video_with_subtitles(
    input_video: Path,
    segments: list[TranscriptSegment],
    output_video: Path,
    *,
    video_format: str = "mp4",
    subtitle_mode: str = "burn",
    style_preset: str = "classic",
    font_size: int = 22,
    position: str = "bottom",
    language: str = "nl",
    on_progress: Callable[[int, str], None] | None = None,
) -> Path:
    """Exporteer een video met ingebrande of schakelbare ondertitels in MP4, WebM, MKV of MOV."""
    ffmpeg = get_ffmpeg_exe()
    if not ffmpeg:
        raise RuntimeError(
            "FFmpeg is niet gevonden op de server. Installeer imageio-ffmpeg of gebruik de browser-export."
        )

    fmt_key = video_format.lower().strip()
    if fmt_key not in EXPORT_VIDEO_FORMATS:
        allowed = ", ".join(sorted(EXPORT_VIDEO_FORMATS))
        raise ValueError(f"Onbekend videoformaat '{video_format}'. Kies uit: {allowed}.")

    mode_key = subtitle_mode.lower().strip()
    if mode_key not in {"burn", "soft"}:
        raise ValueError("Ongeldige ondertitel-modus. Kies 'burn' (ingebrand) of 'soft' (spoor).")

    if not segments:
        raise ValueError("Geen transcript-segmenten aanwezig om te exporteren.")

    if not input_video.is_file():
        raise ValueError("Bronvideo niet gevonden op de server. Laad de video opnieuw in.")

    fmt_spec = EXPORT_VIDEO_FORMATS[fmt_key]
    lang_iso = "eng" if language == "en" else "nld"
    duration = probe_video_duration(input_video)

    if on_progress:
        on_progress(5, "Ondertitelbestand voorbereiden…")

    with tempfile.TemporaryDirectory(prefix="videoscribe_exp_") as work_str:
        work_dir = Path(work_str)
        ass_path = work_dir / "subs.ass"
        srt_path = work_dir / "subs.srt"
        vtt_path = work_dir / "subs.vtt"

        ass_path.write_text(
            build_ass(segments, style_preset=style_preset, font_size=font_size, position=position),
            encoding="utf-8",
        )
        srt_path.write_text(build_srt(segments), encoding="utf-8")
        vtt_path.write_text(build_vtt(segments), encoding="utf-8")

        base_flags = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-progress", "pipe:1", "-nostats"]

        if mode_key == "burn":
            if fmt_key == "webm":
                cmd = [
                    *base_flags,
                    "-i",
                    str(input_video.resolve()),
                    "-vf",
                    "ass=subs.ass",
                    "-c:v",
                    "libvpx-vp9",
                    "-crf",
                    "32",
                    "-b:v",
                    "0",
                    "-deadline",
                    "realtime",
                    "-cpu-used",
                    "5",
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "128k",
                    str(output_video.resolve()),
                ]
            else:
                extra_mp4 = ["-movflags", "+faststart"] if fmt_key in {"mp4", "mov"} else []
                cmd = [
                    *base_flags,
                    "-i",
                    str(input_video.resolve()),
                    "-vf",
                    "ass=subs.ass",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "21",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    *extra_mp4,
                    str(output_video.resolve()),
                ]

            rc, err = _run_ffmpeg_with_progress(
                cmd,
                cwd=work_dir,
                duration_seconds=duration,
                on_progress=on_progress,
                stage_label=f"{fmt_key.upper()} met ingebrande ondertitels renderen",
            )
            if rc != 0 or not output_video.is_file():
                raise RuntimeError(f"Video-export ({fmt_key.upper()}) mislukt: {err}")
        else:
            # Soft subtitle track: probeer eerst razendsnelle verliesvrije stream-copy
            sub_file = vtt_path if fmt_spec["soft_sub_ext"] == ".vtt" else srt_path
            sub_codec = fmt_spec["soft_codec"]
            extra_flags = ["-movflags", "+faststart"] if fmt_key in {"mp4", "mov"} else []
            can_try_copy = (fmt_key != "webm") or (input_video.suffix.lower() == ".webm")

            rc = 1
            err = ""
            if can_try_copy:
                copy_cmd = [
                    *base_flags,
                    "-i",
                    str(input_video.resolve()),
                    "-i",
                    sub_file.name,
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a?",
                    "-map",
                    "1:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "copy",
                    "-c:s",
                    sub_codec,
                    "-metadata:s:s:0",
                    f"language={lang_iso}",
                    "-disposition:s:0",
                    "default",
                    *extra_flags,
                    str(output_video.resolve()),
                ]
                rc, err = _run_ffmpeg_with_progress(
                    copy_cmd,
                    cwd=work_dir,
                    duration_seconds=duration,
                    on_progress=on_progress,
                    stage_label=f"{fmt_key.upper()} ondertitelspoor koppelen",
                )

            if rc != 0 or not output_video.is_file():
                # Automatische transcode-fallback als broncodec niet direct in doelcontainer past
                if on_progress:
                    on_progress(12, f"Bronvideo omzetten naar {fmt_key.upper()} + ondertitelspoor…")
                if fmt_key == "webm":
                    transcode_av = [
                        "-c:v",
                        "libvpx-vp9",
                        "-crf",
                        "32",
                        "-b:v",
                        "0",
                        "-deadline",
                        "realtime",
                        "-cpu-used",
                        "5",
                        "-c:a",
                        "libopus",
                        "-b:a",
                        "128k",
                    ]
                else:
                    transcode_av = [
                        "-c:v",
                        "libx264",
                        "-preset",
                        "veryfast",
                        "-crf",
                        "21",
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "192k",
                    ]
                fallback_cmd = [
                    *base_flags,
                    "-i",
                    str(input_video.resolve()),
                    "-i",
                    sub_file.name,
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a?",
                    "-map",
                    "1:0",
                    *transcode_av,
                    "-c:s",
                    sub_codec,
                    "-metadata:s:s:0",
                    f"language={lang_iso}",
                    "-disposition:s:0",
                    "default",
                    *extra_flags,
                    str(output_video.resolve()),
                ]
                rc, err = _run_ffmpeg_with_progress(
                    fallback_cmd,
                    cwd=work_dir,
                    duration_seconds=duration,
                    on_progress=on_progress,
                    stage_label=f"{fmt_key.upper()} met ondertitelspoor renderen",
                )
                if rc != 0 or not output_video.is_file():
                    raise RuntimeError(f"Video-export ({fmt_key.upper()}) mislukt: {err}")

    if on_progress:
        on_progress(100, "Export gereed!")
    return output_video
