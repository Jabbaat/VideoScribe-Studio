# Uitleg: Hoe VideoScribe Studio v3 werkt

> Geschreven door **Coach** voor Eddie — afgestemd op jouw leerlijn in `team-memory.md` (3 minuten leestijd).

## 1. Wat er in v3 fundamenteel verbeterd is

In v1 en v2 werkte echte AI alleen als je eerst een `GEMINI_API_KEY` had ingesteld. In **v3** draait de app **direct uit de doos** met echte AI-transcriptie én heeft de interface een professionele **Paper & E-Ink Bento Grid**-stijl met Dark Mode-schakelaar:

1. **Gratis lokale Whisper AI in een Web Worker ([whisper-worker.js](./static/whisper-worker.js) + [app.js](./static/app.js)):**
   - `extractAudio16kHz()` in `app.js` haalt via de Web Audio API (`OfflineAudioContext`) het geluidspoor uit jouw `.mp4`/`.webm` en schaalt het terug naar 16 kHz mono — dat is precies wat Whisper verwacht.
   - `whisper-worker.js` laadt `onnx-community/whisper-base_timestamped` via WebGPU (of valt automatisch terug op WASM) op een aparte achtergrond-thread, zodat de knop en videospeler nooit vastlopen.
2. **Optionele Gemini 4 Neon backend ([server.py](./server.py) + [transcriber.py](./transcriber.py)):**
   - Wil je nog scherpere Nederlandse transcripties met `gemini-4-neon`? Zet één keer `GEMINI_API_KEY=...` in een lokaal `.env`-bestand (of env-var) en `server.py` laadt hem automatisch.
3. **Paper & E-Ink Bento UI + Dark Ink Mode ([index.html](./static/index.html) + [styles.css](./static/styles.css)):**
   - Een 12-koloms Bento-grid zet je videospeler, 4 studio-KPI's en je live transcript-editor direct overzichtelijk in beeld.
   - De **Paper / Dark Ink / Auto**-schakelaar past `<meta name="color-scheme">` aan, bewaart je keuze in `localStorage` en gebruikt moderne CSS `light-dark()` tokens zonder flits bij laden.

---

## 2. Drie professionele bouwprincipes in v3

- **Web Workers voor zwaar AI-werk:** Een AI-model direct op de hoofd-thread draaien bevriest de hele browser. Door Whisper in `whisper-worker.js` te zetten en voortgang via `postMessage()` terug te sturen, blijft de UI soepel en zie je een echte `<progress>`-balk.
- **Hybride architectuur (Edge AI + Cloud AI):** Beide motoren (lokale Whisper én server-side Gemini) leveren exact hetzelfde segment-formaat `{ start, end, text }`. Daardoor werken de live editor, zoekbalk, YouTube-hoofdstukken en `.srt`/`.vtt`-exports voor allebei zonder dubbele code.
- **Design tokens + `<meta name="color-scheme">`:** Eén set semantische CSS-variabelen (`--bg`, `--surface`, `--inset`, `--text`, `--marker-bg`) stuurt zowel Paper Light als Dark Ink Mode aan — nul dubbele component-CSS.

---

## 3. Kleine zelf-doen vervolgoefening (10 minuten)

Open [whisper-worker.js](./static/whisper-worker.js) op regel 6 (`const MODEL_ID = ...`).
**Oefening:** Voeg in `index.html` een keuze toe tussen `whisper-tiny` (supersnel, kleiner bestand) en `whisper-base_timestamped` (nauwkeuriger) en geef die keuze mee in `worker.postMessage(...)`. Zo leer je zelf AI-kwaliteit vs. snelheid stuurbaar te maken!

---

## Voorstel voor `team-memory.md` (pas na jouw "ja")
- **Afgerond (v3):** Browser-side AI in Web Workers (`Transformers.js` Whisper + 16 kHz `OfflineAudioContext`), hybride Edge/Cloud-architectuur met één segment-contract, en Paper & E-Ink Bento UI met FOUC-vrije Dark Mode toggle.
