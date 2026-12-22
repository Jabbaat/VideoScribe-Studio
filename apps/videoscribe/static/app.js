(() => {
  "use strict";

  const ALLOWED_EXTENSIONS = [".mp4", ".webm", ".mov", ".m4v", ".mkv"];
  const SERVER_AUDIO_THRESHOLD_BYTES = 45 * 1024 * 1024; // >45 MB -> snelle server FFmpeg audio-extractie
  const THEME_STORAGE_KEY = "videoscribe-theme";

  let maxUploadMb = 2048;
  let ffmpegAvailable = false;

  const form = document.getElementById("transcribe-form");
  const videoInput = document.getElementById("video-input");
  const dropzone = document.getElementById("dropzone");
  const fileSummary = document.getElementById("file-summary");
  const submitBtn = document.getElementById("submit-btn");
  const resetBtn = document.getElementById("reset-btn");
  const errorBox = document.getElementById("error-box");
  const statusBox = document.getElementById("status-box");
  const apiBadge = document.getElementById("api-badge");
  const apiBadgeText = document.getElementById("api-badge-text");
  const stageLed = document.getElementById("stage-led");
  const videoPlayer = document.getElementById("video-player");
  const playerEmpty = document.getElementById("player-empty");
  const stageDuration = document.getElementById("stage-duration");

  const progressWrap = document.getElementById("progress-wrap");
  const progressBar = document.getElementById("progress-bar");
  const progressLabel = document.getElementById("progress-label");
  const progressPct = document.getElementById("progress-pct");

  const kpiFile = document.getElementById("kpi-file");
  const kpiFileSub = document.getElementById("kpi-file-sub");
  const kpiEngine = document.getElementById("kpi-engine");
  const kpiEngineSub = document.getElementById("kpi-engine-sub");
  const kpiSegments = document.getElementById("kpi-segments");
  const kpiWords = document.getElementById("kpi-words");
  const kpiEdits = document.getElementById("kpi-edits");

  const transcriptList = document.getElementById("transcript-list");
  const transcriptEmpty = document.getElementById("transcript-empty");
  const transcriptMeta = document.getElementById("transcript-meta");
  const transcriptNote = document.getElementById("transcript-note");

  const editorToolbar = document.getElementById("editor-toolbar");
  const searchInput = document.getElementById("search-input");
  const searchCount = document.getElementById("search-count");
  const findInput = document.getElementById("find-input");
  const replaceInput = document.getElementById("replace-input");
  const replaceAllBtn = document.getElementById("replace-all-btn");
  const editCounter = document.getElementById("edit-counter");
  const revertEditsBtn = document.getElementById("revert-edits-btn");

  const openExportBtn = document.getElementById("open-export-btn");
  const downloadSrtBtn = document.getElementById("download-srt");
  const downloadVttBtn = document.getElementById("download-vtt");
  const downloadAssBtn = document.getElementById("download-ass");
  const downloadTxtBtn = document.getElementById("download-txt");
  const copyTxtBtn = document.getElementById("copy-txt");
  const copyChaptersBtn = document.getElementById("copy-chapters");

  const exportDialog = document.getElementById("export-dialog");
  const videoExportForm = document.getElementById("video-export-form");
  const exportEngineChip = document.getElementById("export-engine-chip");
  const burnStyleGroup = document.getElementById("burn-style-group");
  const exportStylePreset = document.getElementById("export-style-preset");
  const exportPosition = document.getElementById("export-position");
  const exportFontSize = document.getElementById("export-font-size");
  const exportProgressWrap = document.getElementById("export-progress-wrap");
  const exportProgressBar = document.getElementById("export-progress-bar");
  const exportProgressLabel = document.getElementById("export-progress-label");
  const exportProgressPct = document.getElementById("export-progress-pct");
  const exportError = document.getElementById("export-error");
  const exportStatus = document.getElementById("export-status");
  const startVideoExportBtn = document.getElementById("start-video-export-btn");
  const exportDownloadLink = document.getElementById("export-download-link");

  const themeButtons = Array.from(document.querySelectorAll(".theme-btn"));

  let selectedFile = null;
  let uploadedMediaId = null;
  let uploadedForFile = null;
  let videoObjectUrl = null;
  let trackObjectUrl = null;
  let browserExportUrl = null;
  let currentResult = null;
  let originalSegments = [];
  let workingSegments = [];
  let segmentRows = [];
  let syncTimer = null;
  let whisperWorker = null;

  /* -------------------- Theme (Zilver / Studio Dark / Auto) -------------------- */
  function applyTheme(value, { persist = true } = {}) {
    const valid = value === "light" || value === "dark" ? value : "light dark";
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.content = valid;
    themeButtons.forEach((btn) => {
      btn.setAttribute("aria-pressed", String(btn.dataset.theme === valid));
    });
    if (persist) {
      try {
        if (valid === "light dark") {
          localStorage.removeItem(THEME_STORAGE_KEY);
        } else {
          localStorage.setItem(THEME_STORAGE_KEY, valid);
        }
      } catch {}
    }
  }

  themeButtons.forEach((btn) => {
    btn.addEventListener("click", () => applyTheme(btn.dataset.theme));
  });

  window.addEventListener("storage", (e) => {
    if (e.key === THEME_STORAGE_KEY) {
      applyTheme(e.newValue || "light dark", { persist: false });
    }
  });

  try {
    applyTheme(localStorage.getItem(THEME_STORAGE_KEY) || "light dark", { persist: false });
  } catch {
    applyTheme("light dark", { persist: false });
  }

  /* -------------------- Dialog light-dismiss fallback -------------------- */
  if (!("closedBy" in HTMLDialogElement.prototype) && exportDialog) {
    const isOutside = (e, dialog) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    let pressedOutside = false;
    exportDialog.addEventListener("pointerdown", (e) => {
      pressedOutside = isOutside(e, exportDialog);
    });
    exportDialog.addEventListener("pointerup", (e) => {
      if (pressedOutside && isOutside(e, exportDialog)) {
        exportDialog.close();
      }
    });
  }

  if (exportDialog) {
    exportDialog.addEventListener("close", () => {
      exportDialog.returnValue = "";
    });
  }

  /* -------------------- Formatting & Subtitle Builders -------------------- */
  function formatFileSize(bytes) {
    const mb = bytes / (1024 * 1024);
    if (mb >= 1024) {
      return `${(mb / 1024).toFixed(2)} GB`;
    }
    return `${mb.toFixed(1)} MB`;
  }

  function formatMMSS(seconds) {
    const safe = Math.max(0, Math.floor(Number(seconds) || 0));
    const mins = String(Math.floor(safe / 60)).padStart(2, "0");
    const secs = String(safe % 60).padStart(2, "0");
    return `${mins}:${secs}`;
  }

  function formatTimestamp(seconds, isVtt) {
    const safe = Math.max(0, Number(seconds) || 0);
    const totalMs = Math.round(safe * 1000);
    const hours = String(Math.floor(totalMs / 3600000)).padStart(2, "0");
    const mins = String(Math.floor((totalMs % 3600000) / 60000)).padStart(2, "0");
    const secs = String(Math.floor((totalMs % 60000) / 1000)).padStart(2, "0");
    const ms = String(totalMs % 1000).padStart(3, "0");
    return `${hours}:${mins}:${secs}${isVtt ? "." : ","}${ms}`;
  }

  function formatAssTime(seconds) {
    const safe = Math.max(0, Number(seconds) || 0);
    const totalCs = Math.round(safe * 100);
    const hours = Math.floor(totalCs / 360000);
    const mins = String(Math.floor((totalCs % 360000) / 6000)).padStart(2, "0");
    const secs = String(Math.floor((totalCs % 6000) / 100)).padStart(2, "0");
    const cs = String(totalCs % 100).padStart(2, "0");
    return `${hours}:${mins}:${secs}.${cs}`;
  }

  function buildSrtFromSegments(segments) {
    return (
      segments
        .map(
          (seg, idx) =>
            `${idx + 1}\n${formatTimestamp(seg.start, false)} --> ${formatTimestamp(seg.end, false)}\n${seg.text}`
        )
        .join("\n\n") + (segments.length ? "\n" : "")
    );
  }

  function buildVttFromSegments(segments) {
    const lines = ["WEBVTT", ""];
    segments.forEach((seg) => {
      lines.push(`${formatTimestamp(seg.start, true)} --> ${formatTimestamp(seg.end, true)}`);
      lines.push(seg.text);
      lines.push("");
    });
    return lines.join("\n");
  }

  function buildAssFromSegments(segments, presetKey = "classic", fontSize = 22, position = "bottom") {
    const presets = {
      classic: { primary: "&H00FFFFFF", outline: "&H00121212", back: "&H80000000", borderStyle: 1, outlineW: 2.2, shadow: 1.2 },
      cinema: { primary: "&H00F8FAFC", outline: "&HBF0A0C10", back: "&HBF0A0C10", borderStyle: 3, outlineW: 6, shadow: 0 },
      amber: { primary: "&H003BD6FF", outline: "&H000D0D0D", back: "&H88000000", borderStyle: 1, outlineW: 2.4, shadow: 1.5 },
    };
    const p = presets[presetKey] || presets.classic;
    const align = position === "top" ? 8 : 2;
    const lines = [
      "[Script Info]",
      "ScriptType: v4.00+",
      "PlayResX: 1280",
      "PlayResY: 720",
      "WrapStyle: 0",
      "ScaledBorderAndShadow: yes",
      "",
      "[V4+ Styles]",
      "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
      `Style: Default,Segoe UI,${fontSize},${p.primary},&H000000FF,${p.outline},${p.back},-1,0,0,0,100,100,0,0,${p.borderStyle},${p.outlineW},${p.shadow},${align},48,48,26,1`,
      "",
      "[Events]",
      "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ];
    segments.forEach((seg) => {
      const escaped = String(seg.text || "")
        .replace(/\\/g, "\\\\")
        .replace(/\{/g, "\\{")
        .replace(/\}/g, "\\}")
        .replace(/\r?\n+/g, "\\N")
        .trim();
      lines.push(
        `Dialogue: 0,${formatAssTime(seg.start)},${formatAssTime(Math.max(seg.end, seg.start + 0.3))},Default,,0,0,0,,${escaped}`
      );
    });
    return lines.join("\n") + "\n";
  }

  function buildPlainTextFromSegments(segments) {
    return segments.map((seg) => `[${formatMMSS(seg.start)}] ${seg.text}`).join("\n") + (segments.length ? "\n" : "");
  }

  function buildJsonFromSegments(segments) {
    return (
      JSON.stringify(
        {
          app: "VideoScribe Studio v4",
          source_file: selectedFile ? selectedFile.name : "",
          language: (currentResult && currentResult.language) || "nl",
          segment_count: segments.length,
          segments,
        },
        null,
        2
      ) + "\n"
    );
  }

  function buildYouTubeChapters(segments) {
    if (!segments.length) return "";
    const step = Math.max(1, Math.ceil(segments.length / 6));
    const chapters = [];
    for (let i = 0; i < segments.length; i += step) {
      const seg = segments[i];
      const snippet = seg.text.replace(/[.!?]+$/, "").slice(0, 62).trim();
      chapters.push(`${formatMMSS(i === 0 ? 0 : seg.start)} ${snippet}`);
    }
    return chapters.join("\n");
  }

  /* -------------------- UI Helpers -------------------- */
  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = false;
    videoInput.setAttribute("aria-invalid", "true");
  }

  function clearError() {
    errorBox.textContent = "";
    errorBox.hidden = true;
    videoInput.removeAttribute("aria-invalid");
  }

  function showStatus(message) {
    statusBox.textContent = message;
    statusBox.hidden = !message;
  }

  function setProgress(pct, label) {
    if (pct === null) {
      progressWrap.hidden = true;
      return;
    }
    progressWrap.hidden = false;
    const clamped = Math.max(0, Math.min(100, Math.round(pct)));
    progressBar.value = clamped;
    progressPct.textContent = `${clamped}%`;
    if (label) progressLabel.textContent = label;
  }

  function setExportProgress(pct, label) {
    if (pct === null) {
      exportProgressWrap.hidden = true;
      return;
    }
    exportProgressWrap.hidden = false;
    const clamped = Math.max(0, Math.min(100, Math.round(pct)));
    exportProgressBar.value = clamped;
    exportProgressPct.textContent = `${clamped}%`;
    if (label) exportProgressLabel.textContent = label;
  }

  function setExportEnabled(enabled) {
    openExportBtn.disabled = !(enabled && selectedFile);
    downloadSrtBtn.disabled = !enabled;
    downloadVttBtn.disabled = !enabled;
    downloadAssBtn.disabled = !enabled;
    downloadTxtBtn.disabled = !enabled;
    copyTxtBtn.disabled = !enabled;
    copyChaptersBtn.disabled = !enabled;
  }

  function validateFile(file) {
    if (!file) return "Kies eerst een videobestand.";
    const lowerName = file.name.toLowerCase();
    const hasValidExt = ALLOWED_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    if (!hasValidExt) {
      return `Bestandstype van '${file.name}' wordt niet ondersteund. Gebruik: ${ALLOWED_EXTENSIONS.join(", ")}.`;
    }
    if (file.size === 0) return "Dit videobestand is leeg (0 bytes).";
    if (file.size > maxUploadMb * 1024 * 1024) {
      return `Bestand is te groot (${formatFileSize(file.size)}). Maximaal ${maxUploadMb} MB.`;
    }
    return null;
  }

  function updateEngineKpi() {
    const checked = form.querySelector('input[name="mode"]:checked');
    const val = checked ? checked.value : "whisper-local";
    if (val === "whisper-local") {
      kpiEngine.textContent = "WHISPER LOKAAL";
      kpiEngineSub.textContent = "Gratis · geschikt voor video's >100 MB";
    } else if (val === "gemini") {
      kpiEngine.textContent = "GEMINI 4 NEON";
      kpiEngineSub.textContent = "Cloud Files API (tot 2 GB)";
    } else {
      kpiEngine.textContent = "SNELLE DEMO";
      kpiEngineSub.textContent = "Testsegmenten zonder wachttijd";
    }
  }

  form.querySelectorAll('input[name="mode"]').forEach((radio) => {
    radio.addEventListener("change", updateEngineKpi);
  });

  /* -------------------- Chunked Upload Cache (>100 MB tot 2 GB) -------------------- */
  function releaseServerUpload() {
    if (!uploadedMediaId) return;
    const oldId = uploadedMediaId;
    uploadedMediaId = null;
    uploadedForFile = null;
    fetch(`/api/upload?upload_id=${encodeURIComponent(oldId)}`, {
      method: "DELETE",
      keepalive: true,
    }).catch(() => {});
  }

  window.addEventListener("pagehide", releaseServerUpload);

  function ensureUploadedToServer(file, onUploadProgress) {
    if (uploadedMediaId && uploadedForFile === file) {
      if (onUploadProgress) onUploadProgress(100);
      return Promise.resolve(uploadedMediaId);
    }

    releaseServerUpload();
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const params = new URLSearchParams({ filename: file.name });
      xhr.open("POST", `/api/upload?${params.toString()}`);
      xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
      xhr.setRequestHeader("X-Filename", encodeURIComponent(file.name));

      xhr.upload.addEventListener("progress", (evt) => {
        if (evt.lengthComputable && onUploadProgress) {
          const pct = Math.min(99, Math.round((evt.loaded / evt.total) * 100));
          onUploadProgress(pct, evt.loaded, evt.total);
        }
      });

      xhr.addEventListener("load", () => {
        let payload = {};
        try {
          payload = JSON.parse(xhr.responseText || "{}");
        } catch {}
        if (xhr.status >= 200 && xhr.status < 300 && payload.upload_id) {
          uploadedMediaId = payload.upload_id;
          uploadedForFile = file;
          if (onUploadProgress) onUploadProgress(100, file.size, file.size);
          resolve(uploadedMediaId);
        } else {
          reject(new Error(payload.error || `Upload naar lokale server mislukt (HTTP ${xhr.status}).`));
        }
      });

      xhr.addEventListener("error", () => {
        reject(new Error("Netwerkfout bij het streamen van de video naar de lokale server."));
      });

      xhr.send(file);
    });
  }

  /* -------------------- Video Preview & 16 kHz Audio Extraction -------------------- */
  function attachVideoPreview(file) {
    if (videoObjectUrl) URL.revokeObjectURL(videoObjectUrl);
    videoObjectUrl = URL.createObjectURL(file);
    videoPlayer.src = videoObjectUrl;
    videoPlayer.classList.add("has-video");
    playerEmpty.hidden = true;
    stageLed.classList.add("is-ready");
    stageLed.classList.remove("is-active");

    const sizeLabel = formatFileSize(file.size);
    const largeTag = file.size > 100 * 1024 * 1024 ? " · groot bestand (>100 MB)" : "";
    fileSummary.textContent = `${file.name} (${sizeLabel}${largeTag})`;
    kpiFile.textContent = file.name;
    kpiFileSub.textContent = `${sizeLabel}${largeTag}`;
  }

  videoPlayer.addEventListener("loadedmetadata", () => {
    if (Number.isFinite(videoPlayer.duration) && videoPlayer.duration > 0) {
      stageDuration.textContent = formatMMSS(videoPlayer.duration);
      if (selectedFile) {
        kpiFileSub.textContent = `${formatFileSize(selectedFile.size)} · duur ${formatMMSS(videoPlayer.duration)}`;
      }
    }
  });

  videoPlayer.addEventListener("play", () => {
    stageLed.classList.add("is-active");
  });

  videoPlayer.addEventListener("pause", () => {
    stageLed.classList.remove("is-active");
  });

  videoPlayer.addEventListener("ended", () => {
    stageLed.classList.remove("is-active");
  });

  function parsePcm16Wav(arrayBuffer) {
    const view = new DataView(arrayBuffer);
    if (arrayBuffer.byteLength < 44) {
      throw new Error("Ontvangen WAV-bestand is te klein of ongeldig.");
    }
    let offset = 12;
    let sampleRate = 16000;
    let dataOffset = 44;
    let dataSize = arrayBuffer.byteLength - 44;

    while (offset + 8 <= arrayBuffer.byteLength) {
      const chunkId =
        String.fromCharCode(
          view.getUint8(offset),
          view.getUint8(offset + 1),
          view.getUint8(offset + 2),
          view.getUint8(offset + 3)
        );
      const chunkSize = view.getUint32(offset + 4, true);
      if (chunkId === "fmt " && offset + 16 <= arrayBuffer.byteLength) {
        sampleRate = view.getUint32(offset + 12, true) || 16000;
      } else if (chunkId === "data") {
        dataOffset = offset + 8;
        dataSize = Math.min(chunkSize, arrayBuffer.byteLength - dataOffset);
        break;
      }
      offset += 8 + chunkSize + (chunkSize % 2);
    }

    const sampleCount = Math.floor(dataSize / 2);
    const floatSamples = new Float32Array(sampleCount);
    for (let i = 0; i < sampleCount; i += 1) {
      floatSamples[i] = view.getInt16(dataOffset + i * 2, true) / 32768;
    }
    return {
      samples: floatSamples,
      duration: sampleCount / sampleRate,
    };
  }

  async function extractAudioViaServer(file) {
    setProgress(4, `Video streamen naar lokale server (${formatFileSize(file.size)})…`);
    const uploadId = await ensureUploadedToServer(file, (pct) => {
      setProgress(Math.max(5, Math.round(pct * 0.25)), `Video inladen op server: ${pct}%`);
    });

    setProgress(28, "FFmpeg extraheert 16 kHz spraakspoor (laag geheugengebruik)…");
    const resp = await fetch(`/api/extract-audio?upload_id=${encodeURIComponent(uploadId)}`, {
      method: "POST",
    });
    if (!resp.ok) {
      let errMsg = "Server audio-extractie mislukt.";
      try {
        const errJson = await resp.json();
        if (errJson.error) errMsg = errJson.error;
      } catch {}
      throw new Error(errMsg);
    }
    const wavBuffer = await resp.arrayBuffer();
    const parsed = parsePcm16Wav(wavBuffer);
    const headerDur = Number(resp.headers.get("X-Audio-Duration"));
    return {
      samples: parsed.samples,
      duration: Number.isFinite(headerDur) && headerDur > 0 ? headerDur : parsed.duration,
    };
  }

  async function extractAudioInBrowser(file) {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      throw new Error("Je browser ondersteunt geen Web Audio API voor audio-extractie.");
    }
    const arrayBuffer = await file.arrayBuffer();
    const audioCtx = new AudioCtx();
    let decoded;
    try {
      decoded = await audioCtx.decodeAudioData(arrayBuffer);
    } finally {
      await audioCtx.close().catch(() => {});
    }

    const targetRate = 16000;
    const targetLength = Math.max(1, Math.ceil(decoded.duration * targetRate));
    const offlineCtx = new OfflineAudioContext(1, targetLength, targetRate);
    const source = offlineCtx.createBufferSource();
    source.buffer = decoded;
    source.connect(offlineCtx.destination);
    source.start(0);
    const rendered = await offlineCtx.startRendering();
    return {
      samples: rendered.getChannelData(0),
      duration: decoded.duration,
    };
  }

  async function extractAudio16kHz(file) {
    if (ffmpegAvailable && file.size > SERVER_AUDIO_THRESHOLD_BYTES) {
      return extractAudioViaServer(file);
    }
    try {
      return await extractAudioInBrowser(file);
    } catch (browserErr) {
      if (ffmpegAvailable) {
        showStatus("Browser-audio decodering niet mogelijk voor dit formaat — schakelt over op FFmpeg audio-extractie…");
        return extractAudioViaServer(file);
      }
      throw browserErr;
    }
  }

  function runWhisperInWorker(samples, language, duration) {
    return new Promise((resolve, reject) => {
      if (!whisperWorker) {
        whisperWorker = new Worker("/whisper-worker.js", { type: "module" });
      }
      const handleMessage = (event) => {
        const msg = event.data || {};
        if (msg.status === "loading" || msg.status === "progress" || msg.status === "transcribing") {
          setProgress(msg.progress ?? 50, msg.message || "Bezig…");
        } else if (msg.status === "info") {
          showStatus(msg.message);
        } else if (msg.status === "complete") {
          cleanup();
          resolve(msg);
        } else if (msg.status === "error") {
          cleanup();
          reject(new Error(msg.error || "Whisper transcriptie mislukt."));
        }
      };
      const handleError = (err) => {
        cleanup();
        reject(new Error(err.message || "Web Worker fout tijdens laden van Whisper."));
      };
      const cleanup = () => {
        whisperWorker.removeEventListener("message", handleMessage);
        whisperWorker.removeEventListener("error", handleError);
      };

      whisperWorker.addEventListener("message", handleMessage);
      whisperWorker.addEventListener("error", handleError);
      whisperWorker.postMessage({ audio: samples, language, duration });
    });
  }

  /* -------------------- Live Subtitles & Editor Sync -------------------- */
  function clearTrack() {
    videoPlayer.querySelectorAll("track").forEach((node) => node.remove());
    if (trackObjectUrl) {
      URL.revokeObjectURL(trackObjectUrl);
      trackObjectUrl = null;
    }
  }

  function attachSubtitles(vttContent, langCode) {
    clearTrack();
    const blob = new Blob([vttContent], { type: "text/vtt;charset=utf-8" });
    trackObjectUrl = URL.createObjectURL(blob);
    const track = document.createElement("track");
    track.kind = "captions";
    track.label = langCode === "en" ? "English" : "Nederlands";
    track.srclang = langCode === "auto" ? "nl" : langCode;
    track.src = trackObjectUrl;
    track.default = true;
    videoPlayer.appendChild(track);
    if (videoPlayer.textTracks && videoPlayer.textTracks[0]) {
      videoPlayer.textTracks[0].mode = "showing";
    }
  }

  function updateMetricsUI() {
    let editedCount = 0;
    segmentRows.forEach(({ row, idx }) => {
      const changed =
        workingSegments[idx] &&
        originalSegments[idx] &&
        workingSegments[idx].text !== originalSegments[idx].text;
      row.classList.toggle("is-edited", Boolean(changed));
      if (changed) editedCount += 1;
    });

    const totalWords = workingSegments
      .map((s) => s.text)
      .join(" ")
      .trim()
      .split(/\s+/)
      .filter(Boolean).length;

    kpiSegments.textContent = `${workingSegments.length} REGELS`;
    kpiWords.textContent = `${totalWords} woorden`;
    editCounter.textContent = editedCount === 1 ? "1 regel aangepast" : `${editedCount} regels aangepast`;
    kpiEdits.textContent = editedCount === 0 ? "ORIGINEEL" : `${editedCount} AANGEPAST`;
    revertEditsBtn.disabled = editedCount === 0;
  }

  function rebuildOutputs({ immediateTrack = false } = {}) {
    if (!currentResult) return;
    currentResult.segments = workingSegments.map((seg) => ({ ...seg }));
    currentResult.srt = buildSrtFromSegments(workingSegments);
    currentResult.vtt = buildVttFromSegments(workingSegments);
    currentResult.txt = buildPlainTextFromSegments(workingSegments);
    updateMetricsUI();

    const syncTrack = () => {
      attachSubtitles(currentResult.vtt, currentResult.language || "nl");
    };
    if (syncTimer) {
      clearTimeout(syncTimer);
      syncTimer = null;
    }
    if (immediateTrack) {
      syncTrack();
    } else {
      syncTimer = setTimeout(syncTrack, 250);
    }
  }

  function applySearchFilter() {
    const q = searchInput.value.trim().toLowerCase();
    if (!q) {
      segmentRows.forEach(({ row }) => {
        row.hidden = false;
      });
      searchCount.hidden = true;
      return;
    }
    let matches = 0;
    segmentRows.forEach(({ row, idx }) => {
      const hit = workingSegments[idx].text.toLowerCase().includes(q);
      row.hidden = !hit;
      if (hit) matches += 1;
    });
    searchCount.textContent = `${matches} / ${segmentRows.length}`;
    searchCount.hidden = false;
  }

  function renderTranscript(result) {
    currentResult = { ...result };
    originalSegments = result.segments.map((seg) => ({ ...seg }));
    workingSegments = result.segments.map((seg) => ({ ...seg }));
    transcriptList.replaceChildren();
    segmentRows = [];
    searchInput.value = "";
    searchCount.hidden = true;

    transcriptNote.textContent = result.note || "";
    transcriptNote.hidden = !result.note;
    transcriptMeta.textContent = `${workingSegments.length} regels · motor: ${result.mode} · model: ${result.model}`;

    workingSegments.forEach((seg, idx) => {
      const li = document.createElement("li");
      li.className = "segment-row";

      const jumpBtn = document.createElement("button");
      jumpBtn.type = "button";
      jumpBtn.className = "segment-jump-btn";
      jumpBtn.textContent = `${formatMMSS(seg.start)}–${formatMMSS(seg.end)}`;
      jumpBtn.setAttribute("aria-label", `Spring naar ${formatMMSS(seg.start)}`);
      jumpBtn.addEventListener("click", () => {
        if (videoPlayer.classList.contains("has-video")) {
          videoPlayer.currentTime = seg.start;
          videoPlayer.play().catch(() => {});
        }
        highlightSegment(seg.start);
      });

      const editor = document.createElement("textarea");
      editor.className = "segment-editor";
      editor.rows = 2;
      editor.value = seg.text;
      editor.setAttribute(
        "aria-label",
        `Bewerk ondertitelregel ${idx + 1} (${formatMMSS(seg.start)} tot ${formatMMSS(seg.end)})`
      );
      editor.addEventListener("input", () => {
        workingSegments[idx].text = editor.value.replace(/\s*\n+\s*/g, " ").trim();
        rebuildOutputs({ immediateTrack: false });
      });

      li.append(jumpBtn, editor);
      transcriptList.appendChild(li);
      segmentRows.push({ row: li, editor, idx, start: seg.start, end: seg.end });
    });

    const hasSegments = workingSegments.length > 0;
    transcriptEmpty.hidden = hasSegments;
    editorToolbar.hidden = !hasSegments;
    setExportEnabled(hasSegments);
    if (hasSegments) {
      rebuildOutputs({ immediateTrack: true });
    }
  }

  function highlightSegment(currentTime) {
    segmentRows.forEach(({ row, start, end }) => {
      const active = currentTime >= start && currentTime <= end;
      row.classList.toggle("is-active", active);
      if (active) {
        row.setAttribute("aria-current", "true");
      } else {
        row.removeAttribute("aria-current");
      }
    });
  }

  function downloadFile(content, extension, mimeType) {
    const baseName = selectedFile ? selectedFile.name.replace(/\.[^.]+$/, "") : "transcriptie";
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${baseName}.${extension}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  function triggerUrlDownload(url, downloadName) {
    const link = document.createElement("a");
    link.href = url;
    if (downloadName) link.download = downloadName;
    document.body.appendChild(link);
    link.click();
    link.remove();
  }

  /* -------------------- Multi-format Video Export (FFmpeg + Browser Fallback) -------------------- */
  function updateSubtitleStyleVisibility() {
    const selectedMode = videoExportForm.querySelector('input[name="subtitleMode"]:checked');
    const isBurn = !selectedMode || selectedMode.value === "burn";
    burnStyleGroup.hidden = !isBurn;
  }

  videoExportForm.querySelectorAll('input[name="subtitleMode"]').forEach((radio) => {
    radio.addEventListener("change", updateSubtitleStyleVisibility);
  });
  updateSubtitleStyleVisibility();

  async function pollExportJob(jobId) {
    while (true) {
      const resp = await fetch(`/api/export-jobs/${encodeURIComponent(jobId)}`);
      const job = await resp.json();
      if (!resp.ok) {
        throw new Error(job.error || "Kon exportstatus niet opvragen.");
      }
      setExportProgress(job.progress ?? 50, job.message || "Bezig met renderen…");
      if (job.status === "done") {
        return job;
      }
      if (job.status === "error") {
        throw new Error(job.error || "Video-export is mislukt.");
      }
      await new Promise((r) => setTimeout(r, 450));
    }
  }

  async function exportVideoInBrowserFallback(format, stylePreset, position, fontSize) {
    if (!selectedFile || !workingSegments.length) {
      throw new Error("Geen video of transcript geladen.");
    }
    if (typeof MediaRecorder === "undefined") {
      throw new Error("MediaRecorder wordt niet ondersteund door deze browser.");
    }
    const candidates =
      format === "mp4"
        ? ["video/mp4;codecs=avc1,mp4a.40.2", "video/mp4", "video/webm;codecs=vp9,opus", "video/webm"]
        : ["video/webm;codecs=vp9,opus", "video/webm;codecs=vp8,opus", "video/webm"];
    const mimeType = candidates.find((m) => MediaRecorder.isTypeSupported(m)) || "video/webm";
    const ext = mimeType.includes("mp4") ? "mp4" : "webm";

    const offVideo = document.createElement("video");
    offVideo.src = videoObjectUrl;
    offVideo.muted = false;
    offVideo.playsInline = true;
    await new Promise((res, rej) => {
      offVideo.onloadedmetadata = res;
      offVideo.onerror = () => rej(new Error("Kon video niet laden voor browser-export."));
    });

    const canvas = document.createElement("canvas");
    canvas.width = offVideo.videoWidth || 1280;
    canvas.height = offVideo.videoHeight || 720;
    const ctx = canvas.getContext("2d");

    const canvasStream = canvas.captureStream(30);
    const captureAudio =
      typeof offVideo.captureStream === "function"
        ? offVideo.captureStream().getAudioTracks()
        : typeof offVideo.mozCaptureStream === "function"
        ? offVideo.mozCaptureStream().getAudioTracks()
        : [];
    const combined = new MediaStream([...canvasStream.getVideoTracks(), ...captureAudio]);

    const chunks = [];
    const recorder = new MediaRecorder(combined, { mimeType });
    recorder.ondataavailable = (e) => {
      if (e.data && e.data.size > 0) chunks.push(e.data);
    };

    const drawFrame = () => {
      ctx.drawImage(offVideo, 0, 0, canvas.width, canvas.height);
      const t = offVideo.currentTime;
      const seg = workingSegments.find((s) => t >= s.start && t <= s.end);
      if (seg && seg.text) {
        const px = Math.round((fontSize / 720) * canvas.height * 1.45);
        ctx.font = `700 ${px}px "Segoe UI", sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        const y = position === "top" ? canvas.height * 0.12 : canvas.height * 0.88;
        const maxW = canvas.width * 0.86;
        if (stylePreset === "cinema") {
          const metrics = ctx.measureText(seg.text);
          const boxW = Math.min(maxW, metrics.width + px * 1.2);
          ctx.fillStyle = "rgba(10, 12, 16, 0.78)";
          ctx.fillRect((canvas.width - boxW) / 2, y - px * 0.8, boxW, px * 1.6);
        }
        ctx.lineWidth = Math.max(3, px * 0.14);
        ctx.strokeStyle = "#0d0d0d";
        ctx.fillStyle = stylePreset === "amber" ? "#ffd63b" : "#ffffff";
        ctx.strokeText(seg.text, canvas.width / 2, y, maxW);
        ctx.fillText(seg.text, canvas.width / 2, y, maxW);
      }
      if (offVideo.duration > 0) {
        setExportProgress(Math.min(98, Math.round((t / offVideo.duration) * 100)), "Realtime browser-export…");
      }
      if (!offVideo.ended && !offVideo.paused) {
        requestAnimationFrame(drawFrame);
      }
    };

    const donePromise = new Promise((resolve) => {
      recorder.onstop = () => {
        const blob = new Blob(chunks, { type: mimeType });
        if (browserExportUrl) URL.revokeObjectURL(browserExportUrl);
        browserExportUrl = URL.createObjectURL(blob);
        resolve({ url: browserExportUrl, ext, size: blob.size });
      };
    });

    recorder.start(250);
    offVideo.currentTime = 0;
    await offVideo.play();
    drawFrame();
    await new Promise((resolve) => {
      offVideo.onended = resolve;
    });
    recorder.stop();
    const out = await donePromise;
    const baseName = selectedFile.name.replace(/\.[^.]+$/, "");
    return {
      downloadUrl: out.url,
      downloadName: `${baseName}_ingebrand.${out.ext}`,
      sizeBytes: out.size,
    };
  }

  videoExportForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    exportError.hidden = true;
    exportStatus.hidden = true;
    exportDownloadLink.hidden = true;

    if (!selectedFile || !workingSegments.length) {
      exportError.textContent = "Laad eerst een video en genereer een transcript voordat je exporteert.";
      exportError.hidden = false;
      return;
    }

    const fd = new FormData(videoExportForm);
    const videoFormat = String(fd.get("videoFormat") || "mp4");
    const subtitleMode = String(fd.get("subtitleMode") || "burn");
    const stylePreset = String(exportStylePreset.value || "classic");
    const position = String(exportPosition.value || "bottom");
    const fontSize = Number(exportFontSize.value || 22);

    startVideoExportBtn.disabled = true;
    try {
      if (ffmpegAvailable) {
        setExportProgress(3, `Bronvideo voorbereiden (${formatFileSize(selectedFile.size)})…`);
        const uploadId = await ensureUploadedToServer(selectedFile, (pct) => {
          setExportProgress(Math.max(4, Math.round(pct * 0.25)), `Bronvideo streamen naar server: ${pct}%`);
        });

        setExportProgress(28, "Export-taak starten op FFmpeg…");
        const startResp = await fetch("/api/export-video", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            upload_id: uploadId,
            format: videoFormat,
            subtitle_mode: subtitleMode,
            style_preset: stylePreset,
            position,
            font_size: fontSize,
            language: (currentResult && currentResult.language) || "nl",
            segments: workingSegments,
          }),
        });
        const startPayload = await startResp.json();
        if (!startResp.ok || !startPayload.job_id) {
          throw new Error(startPayload.error || "Kon video-export niet starten.");
        }

        const finished = await pollExportJob(startPayload.job_id);
        const downloadUrl = `/api/export-jobs/${encodeURIComponent(startPayload.job_id)}/download`;
        const downloadName = finished.download_name || `export.${videoFormat}`;
        exportDownloadLink.href = downloadUrl;
        exportDownloadLink.download = downloadName;
        exportDownloadLink.hidden = false;
        triggerUrlDownload(downloadUrl, downloadName);

        const sizeText = finished.size_bytes ? ` (${formatFileSize(finished.size_bytes)})` : "";
        exportStatus.textContent = `Gelukt! '${downloadName}'${sizeText} is gereed en gestart met downloaden.`;
        exportStatus.hidden = false;
      } else {
        setExportProgress(5, "FFmpeg ontbreekt — start realtime browser-export…");
        const out = await exportVideoInBrowserFallback(videoFormat, stylePreset, position, fontSize);
        exportDownloadLink.href = out.downloadUrl;
        exportDownloadLink.download = out.downloadName;
        exportDownloadLink.hidden = false;
        triggerUrlDownload(out.downloadUrl, out.downloadName);
        exportStatus.textContent = `Browser-export klaar: '${out.downloadName}' (${formatFileSize(out.sizeBytes)}).`;
        exportStatus.hidden = false;
      }
    } catch (err) {
      exportError.textContent = err.message || "Exporteren van de video is mislukt.";
      exportError.hidden = false;
    } finally {
      startVideoExportBtn.disabled = false;
      setTimeout(() => setExportProgress(null), 1200);
    }
  });

  openExportBtn.addEventListener("click", () => {
    if (!exportDialog) return;
    exportError.hidden = true;
    exportStatus.hidden = true;
    exportDialog.showModal();
  });

  document.querySelectorAll("[data-quick-export]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (!currentResult || !workingSegments.length) return;
      const kind = btn.dataset.quickExport;
      if (kind === "srt") {
        downloadFile(currentResult.srt, "srt", "text/plain;charset=utf-8");
      } else if (kind === "vtt") {
        downloadFile(currentResult.vtt, "vtt", "text/vtt;charset=utf-8");
      } else if (kind === "ass") {
        const ass = buildAssFromSegments(
          workingSegments,
          exportStylePreset.value,
          Number(exportFontSize.value || 22),
          exportPosition.value
        );
        downloadFile(ass, "ass", "text/plain;charset=utf-8");
      } else if (kind === "txt") {
        downloadFile(currentResult.txt, "txt", "text/plain;charset=utf-8");
      } else if (kind === "json") {
        downloadFile(buildJsonFromSegments(workingSegments), "json", "application/json;charset=utf-8");
      } else if (kind === "chapters") {
        try {
          await navigator.clipboard.writeText(buildYouTubeChapters(workingSegments));
          exportStatus.textContent = "YouTube-hoofdstukken gekopieerd naar je klembord.";
          exportStatus.hidden = false;
        } catch {
          exportError.textContent = "Kopiëren naar klembord werd geblokkeerd door de browser.";
          exportError.hidden = false;
        }
      }
    });
  });

  /* -------------------- Health & Events -------------------- */
  async function loadHealth() {
    try {
      const resp = await fetch("/api/health");
      if (!resp.ok) throw new Error("Healthcheck mislukt");
      const data = await resp.json();
      if (typeof data.max_upload_mb === "number" && data.max_upload_mb > 0) {
        maxUploadMb = data.max_upload_mb;
      }
      ffmpegAvailable = Boolean(data.ffmpeg_available);
      apiBadge.classList.add("is-ready");
      const maxLabel = maxUploadMb >= 1024 ? `${(maxUploadMb / 1024).toFixed(0)} GB` : `${maxUploadMb} MB`;
      if (data.has_api_key) {
        apiBadgeText.textContent = `Whisper + Gemini (${data.model}) · max ${maxLabel}`;
      } else {
        apiBadgeText.textContent = `Whisper lokaal · FFmpeg ${ffmpegAvailable ? "aan" : "uit"} · max ${maxLabel}`;
      }
      exportEngineChip.textContent = ffmpegAvailable
        ? "FFmpeg: MP4 · WebM · MKV · MOV"
        : "Browser-fallback (WebM/MP4)";
    } catch {
      apiBadge.classList.remove("is-ready");
      apiBadgeText.textContent = "Server niet bereikbaar";
    }
  }

  function handleSelectedFile(file) {
    clearError();
    const error = validateFile(file);
    if (error) {
      selectedFile = null;
      showError(error);
      return;
    }
    releaseServerUpload();
    selectedFile = file;
    attachVideoPreview(file);
    setExportEnabled(workingSegments.length > 0);
    if (file.size > 100 * 1024 * 1024) {
      showStatus(
        `Grote video geladen (${formatFileSize(file.size)}). Gestreamde server-verwerking is actief — klaar voor AI-transcriptie en video-export.`
      );
    } else {
      showStatus("Video geladen. Druk op 'Start AI-transcriptie' — Whisper werkt direct zonder API-key.");
    }
  }

  videoInput.addEventListener("change", () => {
    const file = videoInput.files && videoInput.files[0];
    if (file) handleSelectedFile(file);
  });

  ["dragenter", "dragover"].forEach((evt) => {
    dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      dropzone.classList.add("is-dragover");
    });
  });

  ["dragleave", "drop"].forEach((evt) => {
    dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      dropzone.classList.remove("is-dragover");
    });
  });

  dropzone.addEventListener("drop", (e) => {
    const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) handleSelectedFile(file);
  });

  videoPlayer.addEventListener("timeupdate", () => {
    if (segmentRows.length > 0) highlightSegment(videoPlayer.currentTime);
  });

  searchInput.addEventListener("input", applySearchFilter);

  replaceAllBtn.addEventListener("click", () => {
    const query = findInput.value;
    const replacement = replaceInput.value;
    if (!query) {
      showError("Vul eerst een woord in bij 'Fout woord' om te vervangen.");
      findInput.focus();
      return;
    }
    clearError();
    let changedRows = 0;
    const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const pattern = new RegExp(escaped, "gi");

    workingSegments.forEach((seg, idx) => {
      const updated = seg.text.replace(pattern, replacement);
      if (updated !== seg.text) {
        seg.text = updated;
        segmentRows[idx].editor.value = updated;
        changedRows += 1;
      }
    });

    if (changedRows === 0) {
      showStatus(`'${query}' niet gevonden in het transcript.`);
      return;
    }
    rebuildOutputs({ immediateTrack: true });
    showStatus(`'${query}' vervangen door '${replacement}' in ${changedRows} regel(s).`);
  });

  revertEditsBtn.addEventListener("click", () => {
    workingSegments = originalSegments.map((seg) => ({ ...seg }));
    segmentRows.forEach(({ editor, idx }) => {
      editor.value = workingSegments[idx].text;
    });
    rebuildOutputs({ immediateTrack: true });
    showStatus("Alle handmatige aanpassingen teruggezet naar het originele AI-transcript.");
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearError();

    const file = selectedFile || (videoInput.files && videoInput.files[0]);
    const validationError = validateFile(file);
    if (validationError) {
      showError(validationError);
      videoInput.focus();
      return;
    }

    const formData = new FormData(form);
    const lang = String(formData.get("language") || "nl");
    const mode = String(formData.get("mode") || "whisper-local");

    submitBtn.disabled = true;

    try {
      if (mode === "whisper-local") {
        const useServerAudio = ffmpegAvailable && file.size > SERVER_AUDIO_THRESHOLD_BYTES;
        showStatus(
          useServerAudio
            ? `Stap 1/3: Groot bestand (${formatFileSize(file.size)}) — FFmpeg extraheert compact 16 kHz spraakspoor…`
            : "Stap 1/3: Audio wordt uit het filmpje gehaald…"
        );
        setProgress(12, "Audio-spoor voorbereiden (16 kHz)…");
        const { samples, duration } = await extractAudio16kHz(file);

        showStatus("Stap 2/3: Lokale Whisper AI verwerkt de spraak (100% privé op jouw pc)…");
        const whisperResult = await runWhisperInWorker(samples, lang, duration);
        setProgress(100, "Klaar!");

        renderTranscript({
          mode: `whisper-${whisperResult.device}`,
          model: whisperResult.model,
          language: lang,
          note: `Echt getranscribeerd met lokale Whisper AI (${whisperResult.device.toUpperCase()}) — klaar om als video met ondertitels te exporteren.`,
          segment_count: whisperResult.segments.length,
          segments: whisperResult.segments,
        });
        showStatus(`Gelukt! ${whisperResult.segments.length} ondertitelregels gemaakt met Whisper AI.`);
      } else {
        setProgress(8, `Video uploaden (${formatFileSize(file.size)})…`);
        const uploadId = await ensureUploadedToServer(file, (pct) => {
          setProgress(Math.max(8, Math.round(pct * 0.5)), `Uploaden naar lokale server: ${pct}%`);
        });

        setProgress(65, mode === "gemini" ? "Verwerken via Gemini 4 Neon…" : "Demo-transcript ophalen…");
        const duration =
          Number.isFinite(videoPlayer.duration) && videoPlayer.duration > 0
            ? videoPlayer.duration.toFixed(2)
            : "";
        const params = new URLSearchParams({ upload_id: uploadId, lang, mode });
        if (duration) params.set("duration", duration);

        const resp = await fetch(`/api/transcribe?${params.toString()}`, {
          method: "POST",
        });
        const payload = await resp.json();
        if (!resp.ok) {
          throw new Error(payload.error || "Onbekende fout bij het transcriberen.");
        }
        setProgress(100, "Klaar!");
        renderTranscript(payload);
        showStatus(`Klaar! ${payload.segment_count} regels geladen (${payload.mode}).`);
      }
    } catch (err) {
      showStatus("");
      showError(err.message || "Verwerken van de video is mislukt.");
    } finally {
      submitBtn.disabled = false;
      setTimeout(() => setProgress(null), 900);
    }
  });

  resetBtn.addEventListener("click", () => {
    releaseServerUpload();
    selectedFile = null;
    currentResult = null;
    originalSegments = [];
    workingSegments = [];
    videoInput.value = "";
    searchInput.value = "";
    searchCount.hidden = true;
    findInput.value = "";
    replaceInput.value = "";
    clearError();
    showStatus("");
    setProgress(null);
    clearTrack();
    if (videoObjectUrl) {
      URL.revokeObjectURL(videoObjectUrl);
      videoObjectUrl = null;
    }
    if (browserExportUrl) {
      URL.revokeObjectURL(browserExportUrl);
      browserExportUrl = null;
    }
    videoPlayer.removeAttribute("src");
    videoPlayer.load();
    videoPlayer.classList.remove("has-video");
    playerEmpty.hidden = false;
    stageLed.classList.remove("is-ready", "is-active");
    stageDuration.textContent = "00:00";
    fileSummary.textContent = "Kies of sleep een video (.mp4, .webm, .mov, .m4v, .mkv · max. 2 GB)";
    kpiFile.textContent = "GEEN TAPE";
    kpiFileSub.textContent = "MP4, WebM, MOV, MKV (tot 2 GB)";
    kpiSegments.textContent = "0 REGELS";
    kpiWords.textContent = "0 woorden";
    kpiEdits.textContent = "ORIGINEEL";
    transcriptList.replaceChildren();
    segmentRows = [];
    transcriptEmpty.hidden = false;
    editorToolbar.hidden = true;
    transcriptNote.hidden = true;
    transcriptMeta.textContent = "Klik op een tijdcode-toets om te springen, of bewerk regels direct inline.";
    exportDownloadLink.hidden = true;
    setExportEnabled(false);
  });

  downloadSrtBtn.addEventListener("click", () => {
    if (currentResult) downloadFile(currentResult.srt, "srt", "text/plain;charset=utf-8");
  });

  downloadVttBtn.addEventListener("click", () => {
    if (currentResult) downloadFile(currentResult.vtt, "vtt", "text/vtt;charset=utf-8");
  });

  downloadAssBtn.addEventListener("click", () => {
    if (workingSegments.length) {
      const ass = buildAssFromSegments(
        workingSegments,
        exportStylePreset.value,
        Number(exportFontSize.value || 22),
        exportPosition.value
      );
      downloadFile(ass, "ass", "text/plain;charset=utf-8");
    }
  });

  downloadTxtBtn.addEventListener("click", () => {
    if (currentResult) downloadFile(currentResult.txt, "txt", "text/plain;charset=utf-8");
  });

  copyTxtBtn.addEventListener("click", async () => {
    if (!currentResult) return;
    try {
      await navigator.clipboard.writeText(currentResult.txt);
      showStatus("Bewerkte transcriptie gekopieerd naar je klembord.");
    } catch {
      showError("Kopiëren naar klembord werd geblokkeerd door de browser.");
    }
  });

  copyChaptersBtn.addEventListener("click", async () => {
    if (!workingSegments.length) return;
    const chapters = buildYouTubeChapters(workingSegments);
    try {
      await navigator.clipboard.writeText(chapters);
      showStatus("YouTube-hoofdstukken gekopieerd naar je klembord.");
    } catch {
      showError("Kopiëren naar klembord werd geblokkeerd door de browser.");
    }
  });

  updateEngineKpi();
  loadHealth();
})();
