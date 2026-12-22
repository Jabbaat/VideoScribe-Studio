# VideoScribe Studio v4

Laad een videobestand (`.mp4`, `.webm`, `.mov`, `.m4v`, `.mkv` — **ook grote bestanden >100 MB, tot 2 GB**) in en laat AI direct tijdgestempelde ondertitels en een bewerkbaar transcript maken — **100% gratis en lokaal in je browser** via Whisper AI (`onnx-community/whisper-base_timestamped`, WebGPU/WASM + snelle server FFmpeg audio-extractie bij grote bestanden), óf via de server met **Gemini 4 Neon** (`gemini-4-neon`). Met een tactiele **Skeuomorfische Broadcast Studio UI** (**Zilver / Studio Dark / Auto**), zoekbalk, bulk *Vervang overal*, live `<track>`-ondertitels en **multi-formaat video-export met ondertitels** (`.mp4`, `.webm`, `.mkv`, `.mov` — ingebrand of als schakelbaar ondertitelspoor) plus `.srt`, `.vtt`, `.ass`, `.txt`, `.json` en YouTube-hoofdstukken.

---

## Installeren & starten in 3 stappen

### Stap 1 — Clone & maak een Python virtual environment
```powershell
git clone https://github.com/Jabbaat/VideoScribe-Studio.git
cd VideoScribe-Studio
python -m venv .venv
```

### Stap 2 — Installeer de dependencies
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Stap 3 — Start VideoScribe Studio v4
```powershell
.\.venv\Scripts\python.exe apps\videoscribe\server.py
```
Open daarna **`http://127.0.0.1:8000`** in je browser.
- **Direct klaar zonder API-key:** kies een filmpje en laat de AI-motor op **Lokaal AI (Whisper)** staan.
- **Optioneel voor Gemini 4 Neon (`gemini-4-neon`):** stel je eigen key in via een omgevingsvariabele (of kopieer `.env.example` naar `.env`, die staat in `.gitignore`):
  ```powershell
  $env:GEMINI_API_KEY = "jouw-eigen-gemini-api-key"
  ```

---

## Tests draaien

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Projectstructuur

```text
├── apps/videoscribe/        # VideoScribe Studio v4 (Skeuomorphic Broadcast Studio UI)
│   ├── design.md            # Technisch ontwerp
│   ├── uitleg.md            # Heldere Nederlandse uitleg & leerlijn
│   ├── server.py            # Lokale Python-server (gestreamde uploads tot 2 GB + export-jobs)
│   ├── exporter.py          # FFmpeg audio-extractie & multi-formaat video-export (MP4/WebM/MKV/MOV)
│   ├── transcriber.py       # Gemini 4 Neon Files API + SRT/VTT/TXT formatters
│   └── static/              # index.html, styles.css, app.js, whisper-worker.js
├── tests/                   # Geautomatiseerde unittest-suite
├── MANUAL.md                # Technische & gebruikershandleiding
├── requirements.txt         # google-genai, python-dotenv, imageio-ffmpeg
└── .env.example             # Voorbeeld voor optionele GEMINI_API_KEY
```

> Het 5-agent ontwikkelteam dat deze app heeft gebouwd woont nu in de losse studio-repository `eddiecool-app-studio`.
