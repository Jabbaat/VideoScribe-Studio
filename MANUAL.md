# VideoScribe Studio v4 — Technische & Gebruikershandleiding

Deze handleiding legt uit hoe **VideoScribe Studio v4** (Skeuomorfische studio-interface, ondersteuning voor grote video's >100 MB tot 2 GB, en multi-formaat video-export met ondertitels) technisch is opgebouwd én hoe je de app stap voor stap gebruikt.

---

## Deel 1: Hoe de app gebouwd is (Architectuur & Techniek)

VideoScribe Studio v3 is opgezet met één helder principe: **scheiding tussen interface, webserver en AI-verwerking**. De app combineert lokale browser-AI (**Whisper**) met een optionele server-side AI-koppeling (**Gemini 4 Neon**), waarbij beide motoren exact hetzelfde transcriptformaat opleveren.

### 1.1 Mappenstructuur

```text
VideoScribe-Studio/
├── apps/videoscribe/
│   ├── design.md                 # Technisch ontwerp
│   ├── uitleg.md                 # Beknopte leeruitleg
│   ├── server.py                 # Lokale Python HTTP-webserver (gestreamde uploads tot 2 GB)
│   ├── exporter.py               # FFmpeg 16 kHz audio-extractie & MP4/WebM/MKV/MOV video-export
│   ├── transcriber.py            # Gemini Files API, demo-modus & SRT/VTT/TXT-formatters
│   └── static/
│       ├── index.html            # Semantische HTML5-structuur + <dialog> Export Console
│       ├── styles.css            # Skeuomorfische studio-thema's (Zilver & Studio Dark)
│       ├── app.js                # Client-side state, gestreamde upload, editor & export
│       └── whisper-worker.js     # Web Worker voor lokale Whisper AI (WebGPU/WASM)
├── tests/test_videoscribe.py     # Geautomatiseerde unittest-suite
├── MANUAL.md                     # Deze handleiding
├── README.md                     # Korte startgids
├── requirements.txt              # Python-dependencies (google-genai, python-dotenv, imageio-ffmpeg)
└── .env.example                  # Voorbeeld voor optionele GEMINI_API_KEY
```

> Het herbruikbare 5-agent ontwikkelteam (**Eddiecool App-Studio**) dat v1 → v2 → v3 heeft gebouwd, staat in de aparte repository `eddiecool-app-studio`.

---

### 1.2 De Frontend (`apps/videoscribe/static/`)

De gebruikersinterface is gebouwd met standaard **HTML5, CSS3 en vanilla JavaScript**, zonder zware frontend-frameworks.

#### `index.html` — Structuur & Bento Grid
- **Thema zonder flits (FOUC-preventie):** Een klein inline script in `<head>` leest direct `localStorage.getItem("videoscribe-theme")` en zet `<meta name="color-scheme">` nog vóórdat de CSS wordt getekend.
- **Bento Grid layout:**
  - **Rij 1 (`.bento-kpis`):** 4 KPI-tegels met actuele status van *Video*, *AI-Motor*, *Transcript* (aantal regels/woorden) en *Bewerkingen*.
  - **Rij 2 (`.bento-main`):** Links de videospeler (`<video>`) met het upload- en instellingenformulier; rechts de live transcript-editor met zoekbalk, bulk-vervangfunctie en exportknoppen.

#### `styles.css` — Paper & E-Ink Design Tokens
- **Eén set semantische variabelen:** Tokens zoals `--bg`, `--surface`, `--inset`, `--text`, `--muted`, `--border` en `--marker-bg` schakelen automatisch tussen **Paper** (licht) en **Dark Ink** (donker) via CSS `light-dark()` en `:has(> head > meta[name="color-scheme"][content="dark"])`.
- **Responsief gedrag:**
  - Boven `1020px`: 4 KPI-tegels naast elkaar en 2 hoofd-kolommen.
  - Onder `1020px`: 2×2 KPI-tegels en 1 hoofd-kolom onder elkaar.
  - Onder `640px`: alles in 1 kolom, inclusief gestapelde tijdstempel- en tekstvakrijen.

#### `app.js` — Client-side logica & State
- **Bestandsvalidatie & preview:** Controleert extensie (`.mp4`, `.webm`, `.mov`, `.m4v`, `.mkv`), bestandsgrootte (max. `200 MB`) en niet-lege inhoud. Laadt de video direct lokaal via `URL.createObjectURL(file)` zonder eerst te hoeven uploaden.
- **Audio-extractie (`extractAudio16kHz`):** Voor lokale Whisper-transcriptie leest de browser het videobestand in als `ArrayBuffer`, decodeert het geluidspoor met `AudioContext.decodeAudioData()` en schaalt het via `OfflineAudioContext` terug naar **16 kHz mono** — het exacte invoerformaat dat Whisper verwacht.
- **Web Worker-koppeling (`runWhisperInWorker`):** Stuurt de audio-samples naar `whisper-worker.js` via `postMessage()`, zodat het AI-model op een aparte achtergrond-thread draait en de interface tijdens het transcriberen soepel blijft reageren.
- **Live `<track>`-ondertitels:** Zet de segmenten om in WebVTT, maakt een tijdelijke Blob-URL en koppelt die als `<track kind="captions" default>` aan het `<video>`-element. Tijdens afspelen luistert `app.js` naar `timeupdate` om de actieve transcriptregel visueel te markeren.
- **Live inline editor & bulk-acties:**
  - Elke regel bestaat uit een springknop (`MM:SS–MM:SS`) en een `<textarea>`.
  - Aanpassingen worden met een korte debounce (250 ms) direct doorvertaald naar de live WebVTT-ondertitels en alle exportformaten (`.srt`, `.vtt`, `.txt`).
  - Bevat live zoeken (`#search-input`), case-insensitive *Vervang woord overal* (`#replace-all-btn`) en *Herstel origineel* (`#revert-edits-btn`).
- **Veilige DOM-rendering:** AI- en gebruikerstekst wordt uitsluitend via `textContent` en `.value` in de DOM gezet (nooit via `innerHTML`), waardoor XSS-injectie uitgesloten is.

#### `whisper-worker.js` — Lokale AI in de browser
- Laadt als ES-module Web Worker `@huggingface/transformers@3` vanaf jsDelivr CDN (`env.useBrowserCache = true`, `env.allowLocalModels = false`).
- Gebruikt het model **`onnx-community/whisper-base_timestamped`**.
- **Hardware-keuze met fallback:** Probeert eerst **WebGPU** (`fp32` encoder + `q4` decoder) voor GPU-versnelling; als WebGPU niet beschikbaar is of faalt, schakelt de worker automatisch terug naar **WASM** (`q8` op de CPU).
- Verwerkt audio in blokken van 30 seconden met 5 seconden overlap (`chunk_length_s: 30`, `stride_length_s: 5`, `return_timestamps: true`) en stuurt genormaliseerde `{ start, end, text }`-segmenten terug.

---

### 1.3 De Backend (`apps/videoscribe/server.py` & `transcriber.py`)

De backend is bewust licht gehouden met alleen Python's standaardbibliotheek (`http.server.ThreadingHTTPServer`).

#### `server.py` — HTTP-server & API
- **Omgevingsvariabelen:** Laadt optioneel `.env` via `python-dotenv` (zowel uit de projectroot als uit `apps/videoscribe/`).
- **Endpoints:**
  - `GET /api/health` — Geeft status, versie (`v3`), Gemini-model (`gemini-4-neon`), of een API-key aanwezig is (`has_api_key`), uploadlimiet (`200 MB`), toegestane extensies en beschikbare motoren (`whisper-local`, `gemini`, `demo`).
  - `GET /*` — Serveert statische bestanden uit `apps/videoscribe/static/` met bescherming tegen pad-traversal en expliciete `text/javascript; charset=utf-8` MIME-header voor `.js`-bestanden (vereist voor module Web Workers).
  - `POST /api/transcribe` — Controleert `Content-Length` (> 0 en ≤ 200 MB) en extensie, decodeert UTF-8 bestandsnamen (`unquote`), schrijft de upload naar een tijdelijk bestand en ruimt dat bestand in een `finally`-blok altijd op.

#### `transcriber.py` — Gemini Files API & Formatters
- **Datamodel:** `TranscriptSegment(start, end, text)`.
- **Gemini-modus (`transcribe_with_gemini`):**
  1. Leest `GEMINI_API_KEY` (of `GOOGLE_API_KEY`) uitsluitend uit `os.environ` — nooit uit client-invoer of hardcoded strings.
  2. Uploadt de tijdelijke video via `google-genai` (`client.files.upload`).
  3. Wacht met polling (max. 60 pogingen van 2 seconden) tot de status niet meer `PROCESSING` is.
  4. Vraagt `gemini-4-neon` om gestructureerde JSON (`response_mime_type="application/json"`, `temperature=0.1`).
  5. Verwijdert het remote bestand altijd in `finally` (`client.files.delete`).
- **Demo-modus (`generate_demo_segments`):** Genereert 4 realistische Nederlandstalige voorbeeldregels verdeeld over de videoduur zodat alle speler-, editor- en exportfuncties direct zonder kosten of API-key testbaar zijn.
- **Formatters:** `build_srt()`, `build_vtt()` en `build_plain_text()` zetten segmenten om naar geldige `.srt`, `WEBVTT` en `[MM:SS]` platte tekst.

---

### 1.4 Hoe het project ontwikkeld & getest is (`team_adk/` & `tests/`)

- **Iteratieve bouw (v1 → v2 → v3):**
  - **v1:** Basis videospeler + upload-endpoint + Gemini/demo-transcriptie + `.srt`/`.vtt`/`.txt` export.
  - **v2:** Inline transcript-editor, zoekfunctie, bulk *Vervang overal*, YouTube-hoofdstukken en live ondertitelsync.
  - **v3:** Lokale Whisper AI in een Web Worker + Paper & E-Ink Bento Grid UI met Dark Ink Mode.
- **Agent-orkestratie (`team_adk/graph.py`):** Een Google ADK 2.x `Workflow`-grafiek stuurt 5 rollen aan (**Lead**, **Ideator**, **Coach**, **Builder**, **Checker**) met een parallelle start (`JoinNode`), twee menselijke goedkeuringspauzes (`RequestInput`: `EddieScope` en `EddieApprove`) en een automatische kwaliteitslus van maximaal 2 rondes (`logs/runs.jsonl`).
- **Tests (`tests/test_videoscribe.py`):** Controleert geautomatiseerd `/api/health`, de statische assets en worker-MIME-headers, foutmeldingen bij lege/verkeerde bestanden, UTF-8 bestandsnamen (zoals accenten), ondertitelformatters en de afwezigheid van `innerHTML` in `app.js`.

---

## Deel 2: Hoe de app te gebruiken

### 2.1 Installatie & starten

Open een PowerShell-terminal in de hoofdmap `VideoScribe-Studio`:

1. **Maak een Python virtual environment aan (eenmalig):**
   ```powershell
   python -m venv .venv
   ```
2. **Installeer de benodigde Python-pakketten (eenmalig):**
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. **Start de server:**
   ```powershell
   .\.venv\Scripts\python.exe apps\videoscribe\server.py
   ```
   *(Optioneel kun je een andere poort kiezen met `--port 8080` of binden met `--host 127.0.0.1`.)*
4. **Open de app in je browser:**
   Ga naar **`http://127.0.0.1:8000`**.

#### Optioneel: Gemini 4 Neon activeren
Voor **Lokaal AI (Whisper)** heb je géén API-key nodig. Wil je ook de server-side **Gemini 4 Neon**-motor gebruiken:
- Zet je sleutel tijdelijk in PowerShell vóór het starten van `server.py`:
  ```powershell
  $env:GEMINI_API_KEY = "jouw-eigen-gemini-api-key"
  ```
- **Of** kopieer `.env.example` naar `.env` in de projectmap en vul daar `GEMINI_API_KEY=...` in (`.env` staat in `.gitignore` en wordt niet gecommit).

---

### 2.2 Video transcriberen in 5 stappen

1. **Thema kiezen (optioneel):** Klik rechtsboven op **Zilver** (geborsteld aluminium), **Studio Dark** (donkere anodized rack) of **Auto**. Je keuze blijft bewaard.
2. **Video laden (ook >100 MB, tot 2 GB):** Sleep een videobestand (`.mp4`, `.webm`, `.mov`, `.m4v` of `.mkv`, max. 2 GB) in het uploadvak of klik om een bestand te kiezen. De video verschijnt direct in de broadcast-monitor linksboven. Bij bestanden boven de 45 MB gebruikt Whisper automatisch snelle FFmpeg audio-extractie op de lokale server zodat je browsergeheugen niet volloopt.
3. **AI-motor kiezen:**
   - **Lokaal AI (Whisper)** *(aanrader, standaard)*: 100% gratis en privé op je eigen computer. De allereerste keer wordt het model (~75 MB) gedownload naar de cache van je browser; daarna start het direct lokaal.
   - **Gemini 4 Neon:** Uploadt de video naar jouw geconfigureerde Gemini API-omgeving. Handig voor zeer nauwkeurige Nederlandse transcripties of wanneer beeldcontext helpt.
   - **Snelle demo:** Maakt direct 4 voorbeeldregels aan zonder AI-wachttijd om de speler en export te testen.
4. **Taal instellen:** Kies **Nederlands**, **Engels** of **Automatisch**.
5. **Starten:** Klik op **Start AI-transcriptie**. De voortgangsbalk toont het decoderen van de audio, eventueel het laden van het model en het transcriberen.

---

### 2.3 Transcript bekijken, aanpassen & exporteren

Zodra de transcriptie klaar is:
- **Meekijken & verspringen:** Tijdens het afspelen verschijnen de ondertitels direct over de video en licht de huidige regel rechts op. Klik op een tijdstempelknop (bijv. `00:12–00:16`) om de video direct naar dat moment te spoelen.
- **Inline bewerken:** Klik in een willekeurig tekstvak en verbeter een woord of zin. Na een kwart seconde worden de live video-ondertitels én alle exportbestanden automatisch bijgewerkt. De teller bovenaan en in de toolbar laat zien hoeveel regels zijn aangepast.
- **Zoeken:** Typ in **Zoek op woord in transcript…** om alleen bijpassende regels te tonen (`hits` wordt naast het zoekveld getoond). Maak het zoekveld leeg om alle regels weer te zien.
- **Woord overal vervangen & herstellen:** Klap **Vervang woord overal & herstel** open:
  - Vul bij *Fout woord* het te vervangen woord in en bij *Juist woord* de verbetering, en klik op **Vervang** (hoofdletterongevoelig over alle regels).
  - Klik op **Herstel origineel** als je alle handmatige bewerkingen ongedaan wilt maken.
- **Exporteren (rechtsboven in de Live Transcript-Console):**
  - **Exporteer Video… (groene console-knop)** — Opent de **Mastering & Export Console** waarmee je de volledige video inclusief je (bewerkte) ondertitels exporteert in **MP4 (H.264 + AAC)**, **WebM (VP9 + Opus)**, **MKV (Matroska)** of **MOV (QuickTime)**, met keuze uit:
    - **Ingebrand (vast in beeld):** keuze uit 3 stijlen (*Studio Klassiek*, *Bioscoop Balk*, *Amber Accent*), positie (*Onder* / *Boven*) en tekstgrootte (`18px` / `22px` / `28px`).
    - **Ondertitelspoor (soft subs):** aan/uit te zetten in mediaspelers en razendsnel verliesvrij gekoppeld.
  - **Losse bestanden:** `.srt`, `.vtt`, `.ass`, `.txt`, `.json` (in het exportvenster), **Kopieer** en **YT-hoofdstukken**.
- **Opnieuw beginnen:** Klik op **Wis** naast *Inladen & AI-instellingen* om de huidige video en het transcript te verwijderen.

---

### 2.4 Extra terminal-commando's (Tests)

- **Geautomatiseerde tests draaien:**
  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -s tests -v
  ```

---

### 2.5 Veelvoorkomende meldingen & oplossingen

| Situatie | Oorzaak | Oplossing |
| --- | --- | --- |
| Eerste Whisper-run duurt langer | Het ONNX-model (~75 MB) en Transformers.js worden eenmalig via internet opgehaald | Wacht tot 100%; daarna staat het model in de browser-cache. |
| "WebGPU niet beschikbaar" | Browser of GPU ondersteunt geen WebGPU | Geen actie nodig: de worker schakelt vanzelf over naar CPU (`WASM`). |
| Fout bij **Gemini 4 Neon** over ontbrekende key | `GEMINI_API_KEY` is niet gezet | Stel `$env:GEMINI_API_KEY` of `.env` in, of kies **Lokaal AI (Whisper)**. |
| "Bestandstype wordt niet ondersteund" of > 200 MB | Ander formaat of te groot bestand | Gebruik `.mp4`, `.webm`, `.mov`, `.m4v` of `.mkv` onder 200 MB. |
| "Geen verstaanbare spraak gevonden" | Video bevat alleen stilte, muziek of heeft geen audiospoor | Controleer of er spraak in het geluidsspoor zit of test met **Snelle demo**. |
| "Kopiëren naar klembord werd geblokkeerd" | Browser blokkeert clipboard-toegang | Gebruik de downloadknop `.txt` of geef klembordtoestemming in de browserbalk. |

---

## Deel 3: De gebouwde agent (`eddiecool-app-studio`)

Naast VideoScribe Studio is er een los **5-agent ontwikkel- en leerteam** gebouwd waarmee deze app in drie iteraties (`v1` → `v2` → `v3`) is ontworpen, gebouwd en gekeurd. Dit systeem staat in de aparte studio-map **`..\eddiecool-app-studio`** (`Jabbaat/eddiecool-app-studio`) en bestaat in **twee vormen**:

1. **Antigravity-skills (`.agents/skills/` in `eddiecool-app-studio`):** 5 losse skill-instructies (`app-studio-lead`, `app-studio-ideator`, `app-studio-coach`, `app-studio-builder`, `app-studio-checker`) die je vanuit de Antigravity IDE kunt inzetten voor willekeurige nieuwe app-projecten.
2. **Standalone Google ADK 2.x Graph Workflow (`team_adk/` + `run_team.py` in `eddiecool-app-studio`):** Een uitvoerbaar Python-workflowprogramma op basis van `google-adk` (`>= 2.17.0`).

---

### 3.1 De 5 rollen in het team

Gedefinieerd in `team_adk/agents.py` (met model-ID `gemini-4-neon`) en in `.agents/skills/*/SKILL.md`:

| Rol | Verantwoordelijkheid | Belangrijke regel / grens |
| --- | --- | --- |
| **Lead** (`lead`) | Regisseur en enig aanspreekpunt. Leest `team-memory.md`, stuurt de workflow aan, bewaakt max. 2 herstelrondes en logt elke run in `logs/runs.jsonl`. | Bouwt nooit zelf; start nooit vóór jouw scope-keuze. |
| **Ideator** (`ideator`) | **Fase A:** bedenkt 3 app-opties + 1 aanrader. **Fase B:** schrijft `design.md` (structuur, datastroom, security, testcriteria). | Schrijft geen eindcode en verzint geen niet-bestaande API's. |
| **Coach** (`coach`) | **Fase A:** kiest 2–3 haalbare leerdoelen uit `team-memory.md`. **Fase B:** schrijft `uitleg.md` met 1 oefening. | Past geen code aan; gebruikt nuchter Nederlands zonder marketingtaal. |
| **Builder** (`builder`) | Bouwt de werkende app volgens `design.md` en voert gerichte fixes uit na feedback van Checker. | Geen nep-code, geen hardcoded secrets, geen zelfstandige `git push` of installaties. |
| **Checker** (`checker`) | Onafhankelijke tester en reviewer. Controleert zowel de gebouwde app (**B1–B4**) als `uitleg.md` (**C1–C4**) op een scorekaart van `8/8`. | Past zelf nooit code of uitleg aan; geeft geen `PASS` zonder echte check. |

---

### 3.2 Hoe de ADK 2.x Workflow-grafiek werkt (`team_adk/graph.py`)

De grafiek in `build_app_studio_workflow()` gebruikt uitsluitend de moderne ADK 2.x Graph API (`Workflow`, `START`, `JoinNode`, conditionele routing via `Event(route=...)` en Human-in-the-Loop pauzes via `RequestInput`), en is ook visueel getekend in `team-graph.svg`:

```text
START
  └─▶ lead_start (leest team-memory.md)
        ├─▶ ideator_brainstorm ─┐
        └─▶ coach_goals        ─┴─▶ join_plan (JoinNode)
                                      └─▶ eddie_scope_gate [PAUZE 1: EddieScope]
                                            └─▶ ideator_plan ─▶ builder ─▶ coach_explain ─▶ checker
                                                                   ▲            ▲              │
                                                   "fix_code" ─────┘            │              │
                                                   "fix_uitleg" ────────────────┘              │
                                                   "pass" of "escalate" (max 2 rondes) ────────▼
                                                                                          lead_final (logt in logs/runs.jsonl)
                                                                                               └─▶ eddie_approve_gate [PAUZE 2: EddieApprove]
```

#### De 8 kwaliteits-checks van Checker (`_inspect_videoscribe_app`)
Bij elke ronde voert Checker echte bestands- en code-inspecties uit op `apps/videoscribe/`:
- **Builder-checks:**
  - **B1:** Alle 7 verplichte bestanden (`design.md`, `uitleg.md`, `server.py`, `transcriber.py`, `static/index.html`, `styles.css`, `app.js`) bestaan.
  - **B2:** Schone modulaire scheiding tussen `server.py`, `transcriber.py` en `static/app.js`.
  - **B3:** Responsieve `@media (max-width:` CSS aanwezig én geen rauwe `"X-Filename": file.name` header (moet UTF-8 veilig ge-encodeerd zijn).
  - **B4:** Geen hardcoded Google API-key (`AIza...`), leest `GEMINI_API_KEY` uit env en gebruikt geen `innerHTML` in `app.js`.
- **Coach-checks:**
  - **C1:** `uitleg.md` is nuchter Nederlands zonder marketingclichés.
  - **C2:** Verwijst concreet naar `server.py`, `transcriber.py` en `app.js`.
  - **C3:** Koppelt aan `team-memory.md` en bevat een concrete oefening.
  - **C4:** Scanbaar en beknopt (tussen 100 en 500 woorden).

> **Goed om te weten over live vs. lokale modus:**
> In `team_adk/graph.py` gebruiken `ideator_brainstorm` en `coach_goals` de echte Gemini API (`gemini-4-neon`) zodra `GEMINI_API_KEY` is gezet (en `--local` niet actief is). Zonder API-key — of met `--local` — draait de volledige ADK-grafiek lokaal zonder externe API-kosten. De bouw- en keuringsstappen (`builder`, `checker`) in `graph.py` voeren deterministische Python-checks en gerichte fixes uit op `apps/videoscribe/`; voor compleet nieuwe apps buiten VideoScribe stuur je het team aan via de Antigravity-skills in `.agents/skills/`.

---

### 3.3 Geheugen, logging & wekelijkse verbeterlus

- **Teamgeheugen (`team-memory.md`):** Bevat jouw profiel, voorkeurstaal, harde veiligheidsregels en leerlijn. Wordt vóór elke run gelezen en alleen aangepast na jouw akkoord.
- **Run-logging (`logs/runs.jsonl`):** Elke afgeronde run schrijft één JSON-regel weg met datum, taak, versie, modus, eindscore, aantal rondes, `first_pass` en `weakest_agent`:
  - `v1`: `PASS` (`8/8`) in **2 rondes** (`weakest_agent: "Builder"` door de UTF-8 `X-Filename`-fix in ronde 1 → 2).
  - `v2`: `PASS` (`8/8`) in **1 ronde** (`first_pass: true`).
  - `v3`: `PASS` (`8/8`) in **1 ronde** (`first_pass: true`).
- **Wekelijkse verbeterlus (`summarize_weekly_metrics` in `team_adk/memory.py`):** Analyseert `logs/runs.jsonl`, berekent het *First-Pass PASS %* en wijst eventueel een zwakste agent aan met een concreet prompt-voorstel — zonder zelf iets te wijzigen totdat jij `"ja"` geeft.

---

### 3.4 Hoe je de agent gebruikt (`run_team.py` vanuit `eddiecool-app-studio`)

`run_team.py` draait de grafiek met `ResumabilityConfig(is_resumable=True)` en `InMemoryRunner`, zodat de uitvoering netjes kan pauzeren bij de twee menselijke keuzemomenten (`EddieScope` en `EddieApprove`) en daarna met jouw antwoord verdergaat. Met `--project-dir` richt je het team op elk willekeurig projectpad:

```powershell
cd ..\eddiecool-app-studio

# 1. Start een run voor een nieuw project (live Gemini als GEMINI_API_KEY gezet is):
.\.venv\Scripts\python.exe run_team.py --project-dir ..\mijn-nieuwe-app "Bouw een nieuwe app"

# 2. Forceer lokale ADK-grafiekmodus op VideoScribe (0 API-calls):
.\.venv\Scripts\python.exe run_team.py --local --project-dir ..\VideoScribe-Studio\apps\videoscribe "Check VideoScribe"

# 3. Geef beide goedkeuringsstappen direct mee via CLI (handig voor testen zonder pauze):
.\.venv\Scripts\python.exe run_team.py --local --project-dir ..\VideoScribe-Studio\apps\videoscribe --scope "Optie 1" --approve "ja" "Test run"

# 4. Draai de wekelijkse kwaliteitsanalyse over logs/runs.jsonl:
.\.venv\Scripts\python.exe run_team.py --weekly-review
```
