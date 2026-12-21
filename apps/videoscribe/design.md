# VideoScribe Studio — Technisch Ontwerp (v1)

> Opgesteld door **Ideator (Fase B)** op basis van Eddie's keuze (Optie 1) en de 3 leerdoelen van **Coach**.

## 1. Doel & Scope (v1)
Een schone, lokale web-app waarmee Eddie een videobestand (`.mp4`, `.webm`, `.mov`) kan inladen, direct kan afspelen en via AI een tijdgestempelde transcriptie kan laten genereren — inclusief live ondertitels op de video, klikbare transcriptregels en export naar `.srt`, `.vtt` en `.txt`.

**Bewust buiten v1-scope (voor v2/v3):**
- Meerdere talen tegelijk vertalen of live tekst-bewerking met her-synchronisatie
- Automatische YouTube/Instagram-beschrijving en hoofdstukken uit het transcript
- Persistentie/geschiedenis van eerdere video's

## 2. Bestandsstructuur (scheiding UI & logica)

```text
apps/videoscribe/
├── design.md            # Dit ontwerp
├── uitleg.md            # Coach-uitleg voor Eddie (na bouw)
├── server.py            # Lokale HTTP-server (Python stdlib, 0 extra web-frameworks)
├── transcriber.py       # AI-logica: Gemini Files API (gemini-4-neon) + demo-modus + SRT/VTT-formatter
└── static/
    ├── index.html       # Semantische HTML5-structuur
    ├── styles.css       # Schone responsieve opmaak (light/dark via color-scheme)
    └── app.js           # Client-side UI-state, video-sync, upload via fetch(), veilige DOM-rendering
```

## 3. Architectuurkeuzes ("Waarom")
- **Python `http.server` + losse `transcriber.py`:** Geen zware web-frameworks nodig; Eddie ziet direct hoe een HTTP-endpoint (`POST /api/transcribe`) werkt en hoe je AI-logica loskoppelt van de webserver.
- **Model `gemini-4-neon` via `google-genai` Files API:** Officieel geverifieerd model-ID. Ondersteunt video-uploads >20 MB, verwerkt beeld + audio en geeft via `response_mime_type="application/json"` een strakke lijst terug met `{ "start": float, "end": float, "text": str }`.
- **Ingebouwde Demo-modus (`mode=demo` of automatisch wanneer `GEMINI_API_KEY` ontbreekt):** Zorgt ervoor dat Eddie én Checker de volledige upload-, speler-, ondertitel-, klik-en-export-flow altijd kunnen testen zonder kosten of API-key, terwijl er glashelder een melding staat dat het om een demo-transcript gaat.
- **WebVTT `<track>` + veilige DOM (`textContent`):** Ondertitels worden dynamisch als Blob-URL aan een `<track>`-element gekoppeld; AI-tekst wordt nooit met `innerHTML` ingevoegd om XSS te voorkomen.

## 4. Datastroom
1. Gebruiker kiest of sleept een videobestand → `app.js` valideert extensie/MIME-type en bestandsgrootte (max. 100 MB in v1) en laadt de video lokaal via `URL.createObjectURL(file)`.
2. Gebruiker klikt **Transcribeer met AI** (met optionele taal-hint, bijv. Nederlands) → `app.js` verstuurt `FormData` via `POST /api/transcribe`.
3. `server.py` controleert bestandsgrootte en extensie, schrijft tijdelijk naar een tempfile, roept `transcriber.transcribe_video(...)` aan en ruimt de tempfile in een `finally`-blok altijd op.
4. `transcriber.py`:
   - Als `mode == "gemini"` en `GEMINI_API_KEY` is gezet: upload via `client.files.upload()`, wacht tot status `ACTIVE` (polling), vraagt gestructureerde JSON-segmenten op bij `gemini-4-neon`, en verwijdert het remote bestand in `finally`.
   - Als `mode == "demo"` (of bij ontbrekende key wanneer gebruiker demo kiest): retourneert realistische Nederlandstalige demo-segmenten afgestemd op de duur van de video.
5. `app.js` rendert de segmenten, genereert een WebVTT-track voor live ondertitels op de `<video>`, markeert tijdens afspelen automatisch het actieve segment, springt bij klikken op een regel naar `segment.start`, en biedt directe downloads voor `.srt`, `.vtt` en `.txt`.

## 5. Randgevallen & Veiligheid
- **Geen hardcoded secrets:** `GEMINI_API_KEY` wordt uitsluitend uit `os.environ` gelezen. Nooit terugsturen naar de browser.
- **Geen API-key gezet:** Server meldt eerlijk `has_api_key: false` via `GET /api/health` zodat de UI direct de Demo-modus aanbiedt én uitlegt hoe Eddie zelf `$env:GEMINI_API_KEY` zet.
- **Verkeerd bestand / lege invoer / te groot bestand:** Zowel in `app.js` als in `server.py` afgekeurd met een duidelijke Nederlandse foutmelding (`400` / `413`).
- **Mobiel & smalle schermen:** 2-koloms layout op desktop schakelt onder `860px` netjes over naar 1 kolom.

## 6. Testcriteria (voor Checker)
1. `GET /api/health` antwoordt met status `200` en JSON `{ "status": "ok", "model": "gemini-4-neon", "has_api_key": bool }`.
2. `POST /api/transcribe` met leeg verzoek of verkeerde extensie (`.txt`) geeft netjes HTTP `400` met Nederlandse foutmelding.
3. `POST /api/transcribe` met een geldige `.mp4`/`.webm` in demo-modus geeft HTTP `200` met geldige JSON-segmenten + correcte `.srt` en `.vtt` tekst.
4. Browser-test (desktop + mobiel): pagina laadt zonder console-errors, video-upload werkt, transcriptregels verschijnen, klikken op een regel verplaatst de video-tijd, exportknoppen werken.
5. Security-check: geen API-keys in code, geen `innerHTML` met AI-output, tempfiles worden opgeruimd.
