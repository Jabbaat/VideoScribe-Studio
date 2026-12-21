# VideoScribe Studio & Eddiecool App-Studio Agent Team

**Wat dit project oplost:**
1. **VideoScribe Studio v3 (`apps/videoscribe/`):** Laad een videobestand (`.mp4`, `.webm`, `.mov`, `.m4v`, `.mkv`) in en laat AI direct tijdgestempelde ondertitels en een bewerkbaar transcript maken — **100% gratis en lokaal in je browser** via Whisper AI (`onnx-community/whisper-base_timestamped`, WebGPU/WASM, geen API-key nodig), óf via de server met **Gemini 4 Neon** (`gemini-4-neon`). Met een rustige **Paper & E-Ink Bento Grid UI**, **Paper / Dark Ink / Auto** schakelaar, zoekbalk, bulk *Vervang overal*, live `<track>`-ondertitels en 1-klik export naar `.srt`, `.vtt`, `.txt` en YouTube-hoofdstukken.
2. **Eddiecool App-Studio Agent Team (`.agents/skills/` + `team_adk/` + `run_team.py`):** Een echt 5-agent ontwikkel- en leerteam (**Lead, Ideator, Builder, Coach, Checker**) gebouwd als Antigravity-skills én als standalone **Google ADK 2.x Graph Workflow** (`Workflow`, `START`, `JoinNode`, conditionele kwaliteitslus van max. 2 rondes, `RequestInput` goedkeuringspauzes en gelogde runs in `logs/runs.jsonl`).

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

### Stap 3 — Start VideoScribe Studio v3 (of draai het ADK-team)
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

## Het AI-agentteam met één commando draaien

```powershell
# Draai een nieuw app-idee door de volledige ADK 2.x-grafiek:
.\.venv\Scripts\python.exe run_team.py "Jouw nieuwe app-idee"

# Draai de wekelijkse verbeterlus op logs/runs.jsonl:
.\.venv\Scripts\python.exe run_team.py --weekly-review

# Draai alle geautomatiseerde tests (5/5):
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Projectstructuur

```text
├── .agents/skills/          # 5 Antigravity-skills (Lead, Ideator, Builder, Coach, Checker)
├── apps/videoscribe/        # VideoScribe Studio v3 (Paper & E-Ink Dark Mode Bento UI)
│   ├── design.md            # Technisch ontwerp (Ideator)
│   ├── uitleg.md            # Heldere Nederlandse uitleg & leerlijn (Coach)
│   ├── server.py            # Lokale Python-server (stdlib + .env ondersteuning)
│   ├── transcriber.py       # Gemini 4 Neon Files API + SRT/VTT/TXT formatters
│   └── static/              # index.html, styles.css, app.js, whisper-worker.js
├── team_adk/                # Google ADK 2.x Graph Workflow (Workflow + JoinNode + HITL)
├── tests/                   # Geautomatiseerde unittest-suite
├── logs/runs.jsonl          # Run-logs en Checker-scores voor de wekelijkse verbeterlus
├── team-memory.md           # Stack, stijlregels en persoonlijke leerlijn
├── team-graph.svg           # Visueel overzicht van de agent-grafiek
└── run_team.py              # 1-commando entrypoint voor het agentteam
```
