const state = {
  sessionId: null,
  liveGnaniApi: false,
  recording: false,
  audioCtx: null,
  mediaStream: null,
  processor: null,
  pcmChunks: [],
  ws: null,
  latestWsTranscript: "",
  sampleRate: 16000,
};

const el = {
  apiStatusPill: document.getElementById("apiStatusPill"),
  farmerSelect: document.getElementById("farmerSelect"),
  languageSelect: document.getElementById("languageSelect"),
  voiceSelect: document.getElementById("voiceSelect"),
  newSessionBtn: document.getElementById("newSessionBtn"),
  escalationBanner: document.getElementById("escalationBanner"),
  escalationActionText: document.getElementById("escalationActionText"),
  escalationSignsList: document.getElementById("escalationSignsList"),
  escalationGuidelineRef: document.getElementById("escalationGuidelineRef"),
  pttButton: document.getElementById("pttButton"),
  pttLabel: document.getElementById("pttLabel"),
  tapModeToggle: document.getElementById("tapModeToggle"),
  micLevelBar: document.getElementById("micLevelBar"),
  liveTranscriptBox: document.getElementById("liveTranscriptBox"),
  textFallbackForm: document.getElementById("textFallbackForm"),
  textInput: document.getElementById("textInput"),
  chatLog: document.getElementById("chatLog"),
  sessionMeta: document.getElementById("sessionMeta"),
  reportStatusBadge: document.getElementById("reportStatusBadge"),
  progressBar: document.getElementById("progressBar"),
  progressText: document.getElementById("progressText"),
  readbackBtn: document.getElementById("readbackBtn"),
  confirmBtn: document.getElementById("confirmBtn"),
  reportsList: document.getElementById("reportsList"),
  refreshReportsBtn: document.getElementById("refreshReportsBtn"),
  ttsAudioPlayer: document.getElementById("ttsAudioPlayer"),
};

async function init() {
  const healthRes = await fetch("/api/health");
  const health = await healthRes.json();
  state.liveGnaniApi = Boolean(health.live_gnani_api);

  if (state.liveGnaniApi) {
    el.apiStatusPill.textContent = `Gnani Live (${health.models.stt} · ${health.models.llm} · ${health.models.tts})`;
    el.apiStatusPill.className = "status-pill status-live";
  } else {
    el.apiStatusPill.textContent = "Demo Mode (Add GNANI_API_KEY in .env for Live Speech)";
    el.apiStatusPill.className = "status-pill status-demo";
  }

  el.farmerSelect.innerHTML = "";
  for (const f of health.synthetic_farmers) {
    const opt = document.createElement("option");
    opt.value = f.farmer_id;
    opt.textContent = `${f.name} · ${f.village}`;
    el.farmerSelect.appendChild(opt);
  }

  await startNewSession();
  await loadReports();
  wireEvents();
}

async function startNewSession() {
  const res = await fetch("/api/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      farmer_id: el.farmerSelect.value,
      preferred_language: el.languageSelect.value,
    }),
  });
  const data = await res.json();
  renderSession(data.session);
  el.liveTranscriptBox.textContent =
    "Ready. Hold Push-to-Talk (or tap a Judge Scenario below) to describe the crop problem.";
}

function renderSession(session) {
  state.sessionId = session.session_id;
  el.sessionMeta.textContent = `Session ${session.session_id} · ${session.farmer_id} (${session.village})`;

  const status = session.status || "collecting";
  el.reportStatusBadge.textContent = status.toUpperCase();
  el.reportStatusBadge.className = `badge badge-${status}`;

  const pct = session.completeness_pct || 0;
  const filledCount = 6 - (session.missing_fields ? session.missing_fields.length : 6);
  el.progressBar.style.width = `${pct}%`;
  el.progressText.textContent = `${filledCount} of 6 fields captured (${pct}%)`;

  const fields = ["crop", "sowing_date", "growth_stage", "symptom", "area_affected", "since_when"];
  for (const key of fields) {
    const dd = document.getElementById(`val-${key}`);
    const card = dd.closest(".field-item");
    const val = session.report[key];
    if (val) {
      dd.textContent = val;
      dd.classList.remove("empty");
      card.classList.add("filled");
    } else {
      dd.textContent = "Waiting for voice input...";
      dd.classList.add("empty");
      card.classList.remove("filled");
    }
  }

  const esc = session.escalation || {};
  if (esc.triggered) {
    el.escalationBanner.classList.remove("hidden");
    el.escalationActionText.textContent = esc.farmer_action;
    el.escalationSignsList.innerHTML = "";
    for (const sign of esc.matched_signs || []) {
      const li = document.createElement("li");
      li.textContent = sign;
      el.escalationSignsList.appendChild(li);
    }
    el.escalationGuidelineRef.textContent = `Guideline Source: ${esc.guideline_ref}`;
  } else {
    el.escalationBanner.classList.add("hidden");
  }

  el.chatLog.innerHTML = "";
  for (const turn of session.turns || []) {
    const div = document.createElement("div");
    div.className = `msg ${turn.role === "farmer" ? "msg-farmer" : "msg-agent"}`;
    const meta = document.createElement("div");
    meta.className = "msg-meta";
    meta.textContent =
      turn.role === "farmer"
        ? "Farmer"
        : `KrishiVaani${turn.sanitized ? " · Guardrail Enforced" : ""}`;
    const body = document.createElement("div");
    body.textContent = turn.text;
    div.appendChild(meta);
    div.appendChild(body);
    el.chatLog.appendChild(div);
  }
  el.chatLog.scrollTop = el.chatLog.scrollHeight;
}

function playAgentAudio(base64Wav, fallbackText, langCode) {
  if (base64Wav) {
    el.ttsAudioPlayer.src = `data:audio/wav;base64,${base64Wav}`;
    el.ttsAudioPlayer.play().catch(() => {});
    return;
  }
  // Browser speech synthesis fallback only when running offline without Timbre v3.0
  if (!state.liveGnaniApi && "speechSynthesis" in window && fallbackText) {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(fallbackText);
    utter.lang = langCode && langCode !== "indic-auto" ? langCode : "en-IN";
    window.speechSynthesis.speak(utter);
  }
}

async function sendTextTurn(transcript) {
  if (!transcript.trim() || !state.sessionId) return;
  el.liveTranscriptBox.textContent = `Heard: "${transcript}"`;
  const res = await fetch("/api/turn/text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: state.sessionId,
      transcript,
      language_code: el.languageSelect.value,
      include_tts: true,
      tts_voice: el.voiceSelect.value,
    }),
  });
  const data = await res.json();
  if (data.session) {
    renderSession(data.session);
    playAgentAudio(data.audio_base64, data.reply_text, data.detected_language);
    if (data.saved_record) {
      await loadReports();
    }
  }
}

function float32ToInt16(float32Array) {
  const int16 = new Int16Array(float32Array.length);
  for (let i = 0; i < float32Array.length; i++) {
    const s = Math.max(-1, Math.min(1, float32Array[i]));
    int16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  return int16;
}

function downsampleBuffer(buffer, inputRate, outputRate) {
  if (inputRate === outputRate) return buffer;
  const ratio = inputRate / outputRate;
  const newLength = Math.round(buffer.length / ratio);
  const result = new Float32Array(newLength);
  let offsetResult = 0;
  let offsetBuffer = 0;
  while (offsetResult < result.length) {
    const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio);
    let accum = 0;
    let count = 0;
    for (let i = offsetBuffer; i < nextOffsetBuffer && i < buffer.length; i++) {
      accum += buffer[i];
      count++;
    }
    result[offsetResult] = count > 0 ? accum / count : 0;
    offsetResult++;
    offsetBuffer = nextOffsetBuffer;
  }
  return result;
}

function encodeWavFromPcmChunks(chunks, sampleRate) {
  let totalLen = 0;
  for (const c of chunks) totalLen += c.byteLength;
  const buffer = new ArrayBuffer(44 + totalLen);
  const view = new DataView(buffer);

  const writeStr = (offset, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + totalLen, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, totalLen, true);

  let offset = 44;
  for (const chunk of chunks) {
    new Uint8Array(buffer, offset, chunk.byteLength).set(new Uint8Array(chunk.buffer));
    offset += chunk.byteLength;
  }
  return new Blob([buffer], { type: "audio/wav" });
}

async function startRecording() {
  if (state.recording) return;
  try {
    state.mediaStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
  } catch (err) {
    el.liveTranscriptBox.textContent = "Microphone access denied. You can still type or use the Judge Scenario buttons.";
    return;
  }

  state.recording = true;
  state.pcmChunks = [];
  state.latestWsTranscript = "";
  el.pttButton.classList.add("recording");
  el.pttLabel.textContent = el.tapModeToggle.checked ? "LISTENING... TAP TO STOP" : "LISTENING... RELEASE TO SEND";
  el.liveTranscriptBox.textContent = "Listening (noise suppression active)...";

  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  state.audioCtx = new AudioCtx();
  const source = state.audioCtx.createMediaStreamSource(state.mediaStream);
  state.processor = state.audioCtx.createScriptProcessor(2048, 1, 1);

  if (state.liveGnaniApi) {
    const proto = window.location.protocol === "https:" ? "wss" : "ws";
    const lang = encodeURIComponent(el.languageSelect.value);
    state.ws = new WebSocket(`${proto}://${window.location.host}/ws/stt?session_id=${state.sessionId}&language_code=${lang}&sample_rate=${state.sampleRate}`);
    state.ws.onmessage = (evt) => {
      const msg = JSON.parse(evt.data);
      if (msg.event === "transcript" && msg.text) {
        state.latestWsTranscript = msg.text;
        el.liveTranscriptBox.textContent = msg.text;
      }
    };
  }

  state.processor.onaudioprocess = (e) => {
    if (!state.recording) return;
    const input = e.inputBuffer.getChannelData(0);
    let sumSq = 0;
    for (let i = 0; i < input.length; i++) sumSq += input[i] * input[i];
    const rms = Math.sqrt(sumSq / input.length);
    el.micLevelBar.style.width = `${Math.min(100, Math.round(rms * 450))}%`;

    const downsampled = downsampleBuffer(input, state.audioCtx.sampleRate, state.sampleRate);
    const pcm16 = float32ToInt16(downsampled);
    state.pcmChunks.push(pcm16);

    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(pcm16.buffer);
    }
  };

  source.connect(state.processor);
  state.processor.connect(state.audioCtx.destination);
}

async function stopRecording() {
  if (!state.recording) return;
  state.recording = false;
  el.pttButton.classList.remove("recording");
  el.pttLabel.textContent = el.tapModeToggle.checked ? "TAP TO SPEAK" : "HOLD TO SPEAK";
  el.micLevelBar.style.width = "0%";

  if (state.processor) state.processor.disconnect();
  if (state.audioCtx) await state.audioCtx.close().catch(() => {});
  if (state.mediaStream) state.mediaStream.getTracks().forEach((t) => t.stop());

  if (!state.liveGnaniApi) {
    if (state.ws) state.ws.close();
    el.liveTranscriptBox.textContent =
      "Mic captured! Add GNANI_API_KEY in .env for live Prisma v3.0 transcription, or click a Judge Scenario below.";
    return;
  }

  let finalTranscript = state.latestWsTranscript;
  if (state.ws && state.ws.readyState === WebSocket.OPEN) {
    el.liveTranscriptBox.textContent = "Finalizing speech with Prisma v3.0...";
    finalTranscript = await new Promise((resolve) => {
      const timeout = setTimeout(() => resolve(state.latestWsTranscript), 4000);
      state.ws.onmessage = (evt) => {
        const msg = JSON.parse(evt.data);
        if (msg.event === "completed" || msg.event === "error") {
          clearTimeout(timeout);
          resolve(msg.transcript || state.latestWsTranscript);
        } else if (msg.event === "transcript" && msg.text) {
          state.latestWsTranscript = msg.text;
          el.liveTranscriptBox.textContent = msg.text;
        }
      };
      state.ws.send(JSON.stringify({ event: "stop" }));
    });
    state.ws.close();
  }

  if (finalTranscript && finalTranscript.trim()) {
    await sendTextTurn(finalTranscript.trim());
    return;
  }

  // Automatic WAV REST fallback if WebSocket produced empty text
  if (state.pcmChunks.length > 0) {
    const wavBlob = encodeWavFromPcmChunks(state.pcmChunks, state.sampleRate);
    const form = new FormData();
    form.append("session_id", state.sessionId);
    form.append("language_code", el.languageSelect.value);
    form.append("include_tts", "true");
    form.append("tts_voice", el.voiceSelect.value);
    form.append("audio_file", wavBlob, "ptt.wav");
    const res = await fetch("/api/turn/audio", { method: "POST", body: form });
    const data = await res.json();
    if (data.transcript) {
      el.liveTranscriptBox.textContent = `Heard: "${data.transcript}"`;
      renderSession(data.session);
      playAgentAudio(data.audio_base64, data.reply_text, data.detected_language);
      if (data.saved_record) await loadReports();
    } else {
      el.liveTranscriptBox.textContent = data.reply_text || "No speech detected. Try again.";
    }
  }
}

async function loadReports() {
  const res = await fetch("/api/reports");
  const data = await res.json();
  const reports = data.reports || [];
  if (!reports.length) {
    el.reportsList.replaceChildren();
    const emptyMsg = document.createElement("p");
    emptyMsg.className = "hint";
    emptyMsg.textContent = "No saved reports yet. Complete or trigger an escalation to save automatically.";
    el.reportsList.appendChild(emptyMsg);
    return;
  }

  el.reportsList.replaceChildren();
  for (const r of reports) {
    const row = document.createElement("div");
    const escalated = r.escalation && r.escalation.triggered;
    row.className = `report-row ${escalated ? "is-escalated" : ""}`;

    const left = document.createElement("div");
    const rep = r.report || {};

    const title = document.createElement("strong");
    title.textContent = `${r.report_id || ""} · ${r.farmer_name || ""}`;

    const metaLine = document.createElement("span");
    metaLine.className = "hint";
    metaLine.textContent = `Crop: ${rep.crop || "—"} | Stage: ${rep.growth_stage || "—"} | Area: ${rep.area_affected || "—"} | Since: ${rep.since_when || "—"}`;

    const symptomLine = document.createElement("span");
    symptomLine.className = "hint";
    symptomLine.textContent = `Symptom: ${rep.symptom || "—"}`;

    left.appendChild(title);
    left.appendChild(document.createElement("br"));
    left.appendChild(metaLine);
    left.appendChild(document.createElement("br"));
    left.appendChild(symptomLine);

    const right = document.createElement("span");
    right.className = `badge ${escalated ? "badge-escalated" : "badge-confirmed"}`;
    right.textContent = escalated ? "FLAGGED: OUTBREAK" : String(r.status || "saved").toUpperCase();

    row.appendChild(left);
    row.appendChild(right);
    el.reportsList.appendChild(row);
  }
}

function wireEvents() {
  el.newSessionBtn.addEventListener("click", startNewSession);
  el.refreshReportsBtn.addEventListener("click", loadReports);

  el.tapModeToggle.addEventListener("change", () => {
    if (!state.recording) {
      el.pttLabel.textContent = el.tapModeToggle.checked ? "TAP TO SPEAK" : "HOLD TO SPEAK";
    }
  });

  el.pttButton.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (el.tapModeToggle.checked) {
      if (state.recording) stopRecording();
      else startRecording();
    } else {
      startRecording();
    }
  });

  window.addEventListener("pointerup", () => {
    if (!el.tapModeToggle.checked && state.recording) {
      stopRecording();
    }
  });

  el.textFallbackForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const val = el.textInput.value.trim();
    if (!val) return;
    el.textInput.value = "";
    await sendTextTurn(val);
  });

  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      sendTextTurn(chip.dataset.phrase);
    });
  });

  el.readbackBtn.addEventListener("click", async () => {
    if (!state.sessionId) return;
    const res = await fetch(`/api/session/${state.sessionId}/readback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ include_tts: true, tts_voice: el.voiceSelect.value }),
    });
    const data = await res.json();
    renderSession(data.session);
    playAgentAudio(data.audio_base64, data.reply_text, data.detected_language);
  });

  el.confirmBtn.addEventListener("click", async () => {
    if (!state.sessionId) return;
    const res = await fetch(`/api/session/${state.sessionId}/confirm`, { method: "POST" });
    const data = await res.json();
    renderSession(data.session);
    await loadReports();
  });
}

init();
