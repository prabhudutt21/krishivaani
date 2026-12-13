"""Gnani Vachana API client (Prisma v3.0 STT, Evon v3.5 LLM, Timbre v3.0 TTS)
plus a deterministic local fallback when GNANI_API_KEY is not configured yet.
"""

from __future__ import annotations

import io
import json
import re
import struct
import wave
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import AGRI_STT_KEYTERMS, settings


def pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 16000, channels: int = 1) -> bytes:
    """Wrap raw 16-bit signed little-endian PCM bytes in a standard WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _normalize_language_for_tts(lang_code: str) -> str:
    supported = {
        "bn-IN", "en-IN", "gu-IN", "hi-IN", "kn-IN",
        "ml-IN", "mr-IN", "pa-IN", "ta-IN", "te-IN",
    }
    if lang_code in supported:
        return lang_code
    return "hi-IN"


def build_gnani_stt_ws_url(language_code: str = "indic-auto", sample_rate: int = 16000) -> str:
    params = urlencode({
        "model": settings.stt_model,
        "language_code": language_code or "indic-auto",
        "format": "codemix",
        "sample_rate": str(sample_rate),
        "encoding": "linear_pcm",
        "denoise": "true",
    })
    return f"{settings.gnani_ws_base_url}/stt/v3/stream?{params}"


def build_gnani_stt_ws_headers(language_code: str = "indic-auto", sample_rate: int = 16000) -> dict[str, str]:
    return {
        "X-API-Key-ID": settings.gnani_api_key,
        "model": settings.stt_model,
        "language_code": language_code or "indic-auto",
        "format": "codemix",
        "sample_rate": str(sample_rate),
        "encoding": "linear_pcm",
        "denoise": "true",
        "keyterms": ",".join(AGRI_STT_KEYTERMS[:150]),
    }


async def transcribe_rest_prisma(
    audio_bytes: bytes,
    filename: str = "recording.wav",
    language_code: str = "indic-auto",
) -> dict[str, Any]:
    """Call Gnani Prisma v3.0 REST STT endpoint (POST /stt/v3)."""
    if not settings.has_live_key:
        return {
            "transcript": "",
            "detected_language": language_code,
            "mode": "demo",
            "warning": "GNANI_API_KEY is not set; use text simulation or add your key in .env.",
        }

    url = f"{settings.gnani_base_url}/stt/v3"
    headers = {"X-API-Key-ID": settings.gnani_api_key}
    data = {
        "model": settings.stt_model,
        "language_code": language_code or "indic-auto",
        "format": "codemix",
        "denoise": "true",
        "keyterms": json.dumps(AGRI_STT_KEYTERMS[:150]),
    }
    files = {"audio_file": (filename, audio_bytes, "audio/wav")}

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, headers=headers, data=data, files=files)
        resp.raise_for_status()
        payload = resp.json()

    transcript = (
        payload.get("transcript")
        or payload.get("text")
        or payload.get("data", {}).get("transcript", "")
        or ""
    ).strip()
    detected_lang = (
        payload.get("detected_language")
        or payload.get("language_code")
        or language_code
    )
    return {
        "transcript": transcript,
        "detected_language": detected_lang,
        "mode": "live",
        "raw": payload,
    }


SYSTEM_PROMPT = """You are KrishiVaani, an empathetic, concise voice agriculture assistant helping farmers log a structured crop-health report in noisy outdoor conditions.
Supported languages: Hindi, Odia, Bengali, Gujarati, Kannada, Malayalam, Marathi, Punjabi, Tamil, Telugu, and English (including natural code-mix like Hinglish).

REQUIRED REPORT FIELDS (exact JSON keys):
1. "crop": Crop name (e.g., "Paddy (Dhan)", "Wheat", "Tomato", "Chilli")
2. "sowing_date": When it was sown/transplanted (e.g., "15 Oct", "3 weeks ago", "last month")
3. "growth_stage": Crop stage (e.g., "seedling", "vegetative", "tillering", "flowering", "fruiting", "harvest")
4. "symptom": Observed crop problem (e.g., "leaves yellowing across whole plot", "sudden wilting", "stem holes")
5. "area_affected": Area affected with units (e.g., "2 acres", "5 acres", "half bigha")
6. "since_when": Duration since problem started (e.g., "3 weeks", "since yesterday", "4 days")

STRICT RULES:
1. NEVER recommend, name, or mention any pesticide, chemical, fungicide, herbicide, brand, dosage (ml/g/litre), or treatment advice. If the farmer asks for medicine/spray, politely decline and advise contacting the local Agriculture Officer.
2. VOICE CORRECTIONS: If the farmer corrects an earlier value (e.g., "nahi, paanch acre", "dhan nahi gehu", "teen hafte nahi do din"), overwrite ONLY the corrected field and preserve all other existing fields.
3. OUTBREAK ESCALATION: Set "escalation_flag": true if the description indicates a serious or fast-spreading problem such as:
   - leaves yellowing across the whole plot / widespread chlorosis / mosaic / tungro
   - sudden wilting / plants drying up abruptly
   - pest swarm / locusts / armyworm / heavy hopper infestation
   - rapid spread across the field / overnight collapse / severe blight or stem rot.
4. RESPONSE STYLE: Reply in the SAME language/code-mix the farmer used. Keep "reply_text" short (2-3 spoken sentences max, natural for TTS read-back, no markdown bullets or emojis).
   - If fields are missing, ask briefly for the next 1 or 2 missing fields.
   - If all 6 fields are filled OR "request_type" is "readback", read back all 6 fields clearly in conversational form and ask if any correction is needed.
   - If "escalation_flag" is true, clearly warn them to contact the local Agriculture Officer immediately.

Return ONLY valid JSON matching this schema:
{
  "updated_report": {
    "crop": string|null,
    "sowing_date": string|null,
    "growth_stage": string|null,
    "symptom": string|null,
    "area_affected": string|null,
    "since_when": string|null
  },
  "detected_language": "hi-IN|en-IN|bn-IN|gu-IN|kn-IN|ml-IN|mr-IN|pa-IN|ta-IN|te-IN|or-IN",
  "intent": "provide_info|correction|confirm|readback|other",
  "escalation_flag": boolean,
  "escalation_reason": string|null,
  "reply_text": string
}"""


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            return json.loads(match.group(0))
        raise


def _word_number_to_digit(text: str) -> str:
    mapping = {
        "ek": "1", "one": "1", "एक": "1",
        "do": "2", "two": "2", "दो": "2",
        "teen": "3", "three": "3", "तीन": "3",
        "chaar": "4", "char": "4", "four": "4", "चार": "4",
        "paanch": "5", "panch": "5", "five": "5", "पांच": "5", "पाँच": "5",
        "chhe": "6", "six": "6", "छह": "6",
        "saat": "7", "seven": "7", "सात": "7",
        "aath": "8", "eight": "8", "आठ": "8",
        "nau": "9", "nine": "9", "नौ": "9",
        "das": "10", "ten": "10", "दस": "10",
        "aadha": "0.5", "half": "0.5", "आधा": "0.5",
    }
    out = text
    for word, digit in mapping.items():
        out = re.sub(rf"\b{re.escape(word)}\b", digit, out, flags=re.IGNORECASE)
    return out


def _local_demo_extract_and_reply(
    transcript: str,
    current_report: dict[str, str | None],
    preferred_language: str = "indic-auto",
    request_type: str = "turn",
) -> dict[str, Any]:
    """Deterministic parser for offline/no-API-key demo testing."""
    updated = dict(current_report)
    lower = transcript.lower()
    norm = _word_number_to_digit(lower)

    if request_type == "readback":
        return {
            "updated_report": updated,
            "detected_language": preferred_language if preferred_language != "indic-auto" else "hi-IN",
            "intent": "readback",
            "escalation_flag": False,
            "escalation_reason": None,
            "reply_text": _format_readback_sentence(updated),
            "mode": "demo",
        }

    # Crop detection
    crop_map = {
        "paddy": "Paddy (Dhan)", "dhan": "Paddy (Dhan)", "dhaan": "Paddy (Dhan)", "rice": "Paddy (Dhan)", "धान": "Paddy (Dhan)",
        "wheat": "Wheat (Gehu)", "gehu": "Wheat (Gehu)", "gehun": "Wheat (Gehu)", "गेहूं": "Wheat (Gehu)",
        "tomato": "Tomato", "tamatar": "Tomato", "टमाटर": "Tomato",
        "chilli": "Chilli", "mirch": "Chilli", "mirchi": "Chilli", "मिर्च": "Chilli",
        "cotton": "Cotton", "kapas": "Cotton", "कपास": "Cotton",
        "maize": "Maize (Makka)", "makka": "Maize (Makka)", "मक्का": "Maize (Makka)",
        "potato": "Potato (Aloo)", "aloo": "Potato (Aloo)", "आलू": "Potato (Aloo)",
        "brinjal": "Brinjal", "baingan": "Brinjal", "बैंगन": "Brinjal",
        "mustard": "Mustard (Sarson)", "sarson": "Mustard (Sarson)",
    }
    for kw, label in crop_map.items():
        if re.search(rf"\b{re.escape(kw)}\b", lower) or (not kw.isascii() and kw in lower):
            updated["crop"] = label
            break

    # Area affected (handles corrections like "nahi, paanch acre")
    area_match = re.search(
        r"(\d+(?:\.\d+)?)\s*(acres?|ekad|hectares?|bigha|katha|decimal|disimil)",
        norm,
        re.IGNORECASE,
    )
    if area_match:
        qty = area_match.group(1)
        unit = area_match.group(2).lower()
        if unit in ("acre", "acres", "ekad"):
            unit = "acre" if qty == "1" else "acres"
        updated["area_affected"] = f"{qty} {unit}"
    elif any(p in lower for p in ("poora khet", "pura khet", "whole plot", "entire field", "पूरा खेत")):
        updated["area_affected"] = "Whole plot"

    # Since when
    since_match = re.search(
        r"(\d+)\s*(hafta|hafte|weeks?|din|days?|mahina|mahine|months?)(?:\s*se)?",
        norm,
        re.IGNORECASE,
    )
    if since_match:
        qty = since_match.group(1)
        raw_unit = since_match.group(2).lower()
        unit = "weeks" if "haft" in raw_unit or "week" in raw_unit else (
            "months" if "mahin" in raw_unit or "month" in raw_unit else "days"
        )
        updated["since_when"] = f"{qty} {unit} ago"
    elif "yesterday" in lower or "kal se" in lower or "कल से" in lower:
        updated["since_when"] = "Since yesterday"
    elif "aaj subah" in lower or "today" in lower or "overnight" in lower:
        updated["since_when"] = "Since today / overnight"

    # Sowing date
    sow_match = re.search(
        r"(?:sow(?:n|ing)?|bowa|boyai|ropai|planted|transplanted)\s*(?:in|on|around|was)?\s*([a-z0-9\s]{3,25}?)(?:,|\.|$|and|aur)",
        norm,
        re.IGNORECASE,
    )
    if sow_match:
        updated["sowing_date"] = sow_match.group(1).strip().title()
    else:
        date_match = re.search(
            r"\b(\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}|last\s+month|pichhle\s+mahine)\b",
            lower,
        )
        if date_match:
            updated["sowing_date"] = date_match.group(1).strip().title()

    # Growth stage
    stage_map = {
        "nursery": "Nursery", "seedling": "Seedling", "paudha": "Seedling",
        "transplanting": "Transplanting", "ropai": "Transplanting",
        "vegetative": "Vegetative", "tillering": "Tillering", "kalle": "Tillering",
        "flowering": "Flowering", "phool": "Flowering", "फूल": "Flowering",
        "fruiting": "Fruiting", "phal": "Fruiting", "pod": "Pod formation",
        "grain filling": "Grain filling", "ripening": "Ripening", "harvest": "Harvesting",
    }
    for kw, label in stage_map.items():
        if kw in lower:
            updated["growth_stage"] = label
            break

    # Symptom extraction
    symptom_hints = (
        "yellow", "peela", "peeli", "पीला", "wilt", "murjha", "sookh", "मुरझा", "सूख",
        "swarm", "tiddi", "locust", "jhund", "keeda", "keede", "कीड़े", "टिड्डी",
        "spot", "dhabba", "blight", "jhulsa", "rot", "sadan", "curl", "borer", "hopper",
    )
    if any(h in lower for h in symptom_hints):
        updated["symptom"] = transcript.strip()

    # Detect confirmation or correction intent
    is_correction = any(w in lower for w in ("nahi", "galat", "change", "correct", "badal", "नहीं"))
    is_confirm = any(w in lower for w in ("haan sahi", "confirm", "yes correct", "theek hai", "सही है"))

    missing = [k for k in ("crop", "sowing_date", "growth_stage", "symptom", "area_affected", "since_when") if not updated.get(k)]
    if is_confirm and not missing:
        reply = "Dhanyavaad! Aapki crop report save kar li gayi hai."
        intent = "confirm"
    elif not missing:
        reply = _format_readback_sentence(updated)
        intent = "correction" if is_correction else "readback"
    else:
        labels = {
            "crop": "fasal ka naam (crop)",
            "sowing_date": "buwai ki tareekh (sowing date)",
            "growth_stage": "fasal ki avastha (growth stage)",
            "symptom": "bimari ya keede ke lakshan (symptom)",
            "area_affected": "kitna area kharab hua hai (area affected)",
            "since_when": "kab se yeh dikkat hai (since when)",
        }
        next_ask = " aur ".join(labels[m] for m in missing[:2])
        prefix = "Update kar diya hai. " if is_correction else "Note kar liya. "
        reply = f"{prefix}Kripya batayein: {next_ask}?"
        intent = "correction" if is_correction else "provide_info"

    return {
        "updated_report": updated,
        "detected_language": preferred_language if preferred_language != "indic-auto" else "hi-IN",
        "intent": intent,
        "escalation_flag": False,
        "escalation_reason": None,
        "reply_text": reply,
        "mode": "demo",
    }


def _format_readback_sentence(report: dict[str, str | None]) -> str:
    return (
        f"Report read-back: Crop {report.get('crop') or 'not set'}, "
        f"Sowing date {report.get('sowing_date') or 'not set'}, "
        f"Growth stage {report.get('growth_stage') or 'not set'}, "
        f"Symptom {report.get('symptom') or 'not set'}, "
        f"Area affected {report.get('area_affected') or 'not set'}, "
        f"Since when {report.get('since_when') or 'not set'}. "
        "Kya yeh sahi hai, ya koi correction karna hai?"
    )


async def run_llm_turn(
    transcript: str,
    current_report: dict[str, str | None],
    history: list[dict[str, Any]],
    preferred_language: str = "indic-auto",
    request_type: str = "turn",
) -> dict[str, Any]:
    """Call Gnani Evon v3.5 (OpenAI-compatible /v1/chat/completions) for extraction & reply."""
    if not settings.has_live_key:
        return _local_demo_extract_and_reply(
            transcript=transcript,
            current_report=current_report,
            preferred_language=preferred_language,
            request_type=request_type,
        )

    url = f"{settings.gnani_base_url}/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "X-API-Key-ID": settings.gnani_api_key,
    }

    recent_turns = [
        {"role": "assistant" if t["role"] == "agent" else "user", "content": t["text"]}
        for t in history[-6:]
    ]
    user_payload = json.dumps(
        {
            "request_type": request_type,
            "preferred_language": preferred_language,
            "current_report": current_report,
            "farmer_utterance": transcript,
        },
        ensure_ascii=False,
    )

    body = {
        "model": settings.llm_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            *recent_turns,
            {"role": "user", "content": user_payload},
        ],
        "temperature": 0.2,
        "max_tokens": 512,
        "reasoning_effort": "none",
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, headers=headers, json=body)
        resp.raise_for_status()
        data = resp.json()

    content = data["choices"][0]["message"]["content"]
    parsed = _extract_json_block(content)

    merged_report = dict(current_report)
    raw_updated = parsed.get("updated_report") or {}
    for key in merged_report:
        val = raw_updated.get(key)
        if val is not None and str(val).strip():
            merged_report[key] = str(val).strip()

    return {
        "updated_report": merged_report,
        "detected_language": parsed.get("detected_language") or preferred_language,
        "intent": parsed.get("intent") or "provide_info",
        "escalation_flag": bool(parsed.get("escalation_flag", False)),
        "escalation_reason": parsed.get("escalation_reason"),
        "reply_text": (parsed.get("reply_text") or _format_readback_sentence(merged_report)).strip(),
        "mode": "live",
    }


async def synthesize_tts_timbre(
    text: str,
    language_code: str = "hi-IN",
    voice: str | None = None,
) -> bytes | None:
    """Call Gnani Timbre v3.0 REST TTS endpoint (POST /api/v1/tts/inference).

    Returns raw WAV audio bytes or None if running in offline demo mode.
    """
    if not settings.has_live_key or not text.strip():
        return None

    url = f"{settings.gnani_base_url}/api/v1/tts/inference"
    headers = {
        "Content-Type": "application/json",
        "X-API-Key-ID": settings.gnani_api_key,
    }
    payload = {
        "text": text.strip(),
        "voice": voice or settings.tts_voice or "Shivani",
        "model": settings.tts_model,
        "language": _normalize_language_for_tts(language_code),
        "audio_config": {
            "sample_rate": 24000,
            "encoding": "linear_pcm",
            "container": "wav",
        },
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        return resp.content
