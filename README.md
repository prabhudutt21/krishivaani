# KrishiVaani — Voice Crop-Health Log for Farmers (Hack Odisha 6.0 · PS1)

KrishiVaani is a low-bandwidth, mobile-first voice agent built on the **Gnani API Platform** (`https://api.vachana.ai`) that lets farmers standing outdoors in noisy fields log a complete structured crop-health report by voice, hear it read back, correct mistakes by voice, and get immediate outbreak escalation alerts telling them when to contact their local Agriculture Officer.

> **Track Compliance:** Built directly on Gnani API Platform (`prisma-v3.0`, `evon-v3.5`, `timbre-v3.0`). **Does NOT use Agent Builder.** Uses synthetic farmers only, and enforces a strict guardrail against pesticide names, dosages, and treatment advice.

---

## Architecture & Gnani Models Used

1. **Voice Capture (`prisma-v3.0`)**
   - Streams 16 kHz mono 16-bit PCM audio from a Push-to-Talk browser button to our FastAPI WebSocket proxy (`/ws/stt` -> `wss://api.vachana.ai/stt/v3/stream`) with an automatic REST WAV fallback (`POST /stt/v3`).
   - Configured with `language_code=indic-auto`, `format=codemix`, `denoise=true`, and **agricultural `keyterms`** (Indian crops, growth stages, pest/symptom vocabulary, and units like `acre`, `bigha`, `hafte`) to boost accuracy over wind noise.
2. **Structured Extraction, Voice Corrections & Dialogue (`evon-v3.5`)**
   - Calls `POST https://api.vachana.ai/v1/chat/completions` (`model="evon-v3.5"`, `reasoning_effort="none"`).
   - Extracts and updates the **6 required report fields**: `crop`, `sowing_date`, `growth_stage`, `symptom`, `area_affected`, `since_when`.
   - Handles natural code-mixed voice corrections (`"nahi, paanch acre"`) without overwriting unrelated fields.
3. **Spoken Read-Back & Alerts (`timbre-v3.0`)**
   - Calls `POST https://api.vachana.ai/api/v1/tts/inference` (`model="timbre-v3.0"`) to read back the structured report and speak urgent outbreak alerts aloud.
4. **Hybrid Outbreak Escalation Engine + Guardrails**
   - Combines deterministic multilingual keyword/pattern matching with `evon-v3.5` semantic flagging so **zero escalations are missed**.
   - Hard output sanitizer blocks any pesticide names, chemical brands, dosages (`ml/l`, `gm/acre`), or treatment advice before reaching the UI or TTS.

---

## Outbreak Escalation List & Public Agri-Extension Citation

Our escalation matrix in [`app/escalation.py`](app/escalation.py) is derived from:
- **ICAR-NRIIPM & Directorate of Plant Protection, Quarantine & Storage (DPPQS) — National Pest Surveillance System (NPSS)** surveillance & early-warning criteria ([https://ppqs.gov.in/](https://ppqs.gov.in/), [https://nriipm.res.in/](https://nriipm.res.in/))
- **TNAU Agritech Portal — Crop Protection & Pest Outbreak Threshold Guidelines**

### Escalation Triggers (Immediate Agriculture Officer Alert + Flagged Report)
1. **Widespread Leaf Yellowing / Chlorosis Across Plot** (e.g., `"leaves yellowing across the whole plot"`, `"poora khet peela"`, `yellow mosaic`, `tungro`, `yellow rust`) -> Viral/vector or severe nutrient/rust alert.
2. **Sudden Wilting / Vascular Collapse** (e.g., `"sudden wilting"`, `"achanak murjha"`, `"ekdum sookh gaya"`, `fusarium`/`bacterial wilt`) -> Root/vascular epidemic alert.
3. **Pest Swarm / Mass Infestation** (e.g., `"pest swarm"`, `"tiddi"`, `"locust"`, `"keedo ka jhund"`, `fall armyworm`, `brown plant hopper / hopper burn`) -> Migratory/rapid pest alert.
4. **Rapid Whole-Field Spread / Defoliation / Severe Blight & Stem Rot** (e.g., `"spread overnight"`, `"tezi se fail"`, `late blight`, `panicle blast`, `stem rot`).

---

## Quick Start (Beginner-Friendly)

### 1. Get your Gnani API Key
1. Sign in at [https://app.gnani.ai/voice](https://app.gnani.ai/voice) and generate an API key (`X-API-Key-ID`).
2. Copy `.env.example` to `.env` and paste your key:
   ```ini
   GNANI_API_KEY=your_actual_key_here
   ```

### 2. Run the App
From this folder in PowerShell:
```powershell
.\run.ps1
```
Then open **[http://localhost:8000](http://localhost:8000)** on your laptop or Android browser (use your laptop's local IP on the same Wi-Fi/hotspot to test on an Android phone).

> **No key yet?** The app starts in **Demo Simulation Mode** automatically so you can test the Push-to-Talk UI, Judge Scenario chips, voice corrections, outbreak escalation banner, and report logs right away.

### 3. Run Automated Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
