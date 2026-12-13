"""FastAPI backend for KrishiVaani (Hack Odisha 6.0 - PS1 Agriculture Voice Agent)."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Any

import websockets
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import BASE_DIR, SYNTHETIC_FARMERS, settings
from app.escalation import evaluate_escalation
from app.gnani_client import (
    build_gnani_stt_ws_headers,
    build_gnani_stt_ws_url,
    pcm16_to_wav_bytes,
    run_llm_turn,
    synthesize_tts_timbre,
    transcribe_rest_prisma,
)
from app.guardrails import sanitize_agent_reply
from app.session_store import CropReport, FarmerSession, SessionStore

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("krishivaani")

app = FastAPI(
    title="KrishiVaani - PS1 Voice Crop-Health Agent",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
store = SessionStore()

MAX_AUDIO_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB

STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.middleware("http")
async def add_security_headers(request: Request, call_next) -> Response:
    response = await call_next(request)
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=(self)"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data:; "
        "media-src 'self' data: blob:; "
        "connect-src 'self' ws: wss:; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    return response


class CreateSessionRequest(BaseModel):
    farmer_id: str | None = None
    preferred_language: str = "indic-auto"


class TextTurnRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=64)
    transcript: str = Field(..., min_length=1, max_length=4000)
    language_code: str | None = Field(default=None, max_length=32)
    include_tts: bool = True
    tts_voice: str | None = Field(default=None, max_length=32)


class ReadbackRequest(BaseModel):
    include_tts: bool = True
    tts_voice: str | None = Field(default=None, max_length=32)


class TtsRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    language_code: str = Field(default="hi-IN", max_length=32)
    voice: str | None = Field(default=None, max_length=32)


async def _process_utterance(
    session: FarmerSession,
    transcript: str,
    *,
    language_hint: str | None = None,
    include_tts: bool = True,
    tts_voice: str | None = None,
    request_type: str = "turn",
) -> dict[str, Any]:
    clean_transcript = transcript.strip()
    if request_type != "readback" and not clean_transcript:
        raise HTTPException(status_code=400, detail="Transcript cannot be empty.")

    lang_for_turn = language_hint or session.preferred_language
    if request_type != "readback":
        session.turns.append({"role": "farmer", "text": clean_transcript})

    llm_result = await run_llm_turn(
        transcript=clean_transcript,
        current_report=session.report.to_dict(),
        history=session.turns,
        preferred_language=lang_for_turn,
        request_type=request_type,
    )

    updated = llm_result["updated_report"]
    session.report = CropReport(
        crop=updated.get("crop"),
        sowing_date=updated.get("sowing_date"),
        growth_stage=updated.get("growth_stage"),
        symptom=updated.get("symptom"),
        area_affected=updated.get("area_affected"),
        since_when=updated.get("since_when"),
    )

    detected_lang = llm_result.get("detected_language") or lang_for_turn
    esc = evaluate_escalation(
        symptom=session.report.symptom,
        area_affected=session.report.area_affected,
        since_when=session.report.since_when,
        transcript=clean_transcript,
        llm_flagged=bool(llm_result.get("escalation_flag")),
        llm_reason=llm_result.get("escalation_reason"),
        preferred_language=detected_lang,
    )

    session.escalation = {
        "triggered": esc.triggered,
        "severity": esc.severity,
        "matched_signs": esc.matched_signs,
        "guideline_ref": esc.guideline_ref,
        "farmer_action": esc.farmer_action,
    }

    reply_text, was_sanitized = sanitize_agent_reply(
        llm_result.get("reply_text", ""),
        escalation_triggered=esc.triggered,
    )

    if esc.triggered:
        lower_reply = reply_text.lower()
        if "agriculture officer" not in lower_reply and "कृषि अधिकारी" not in reply_text:
            reply_text = f"{esc.farmer_action} {reply_text}".strip()
        session.status = "escalated"
    elif llm_result.get("intent") == "confirm" and not session.report.missing_fields():
        session.status = "confirmed"
    elif not session.report.missing_fields() or request_type == "readback":
        session.status = "readback"
    else:
        session.status = "collecting"

    session.turns.append({
        "role": "agent",
        "text": reply_text,
        "sanitized": was_sanitized,
    })

    saved_record = None
    if session.status in ("escalated", "confirmed"):
        saved_record = store.save_report(session)

    audio_base64 = None
    tts_error = None
    if include_tts:
        try:
            wav_bytes = await synthesize_tts_timbre(
                text=reply_text,
                language_code=detected_lang,
                voice=tts_voice,
            )
            if wav_bytes:
                audio_base64 = base64.b64encode(wav_bytes).decode("ascii")
        except Exception as exc:
            logger.warning("TTS synthesis failed: %s", exc)
            tts_error = "Voice synthesis temporarily unavailable."

    return {
        "session": session.to_dict(),
        "transcript": clean_transcript,
        "reply_text": reply_text,
        "detected_language": detected_lang,
        "intent": llm_result.get("intent"),
        "guardrail_sanitized": was_sanitized,
        "mode": llm_result.get("mode", "live" if settings.has_live_key else "demo"),
        "audio_base64": audio_base64,
        "tts_error": tts_error,
        "saved_record": saved_record,
    }


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/robots.txt", include_in_schema=False)
async def robots_txt(request: Request) -> PlainTextResponse:
    base = str(request.base_url).rstrip("/")
    body = f"User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: {base}/sitemap.xml\n"
    return PlainTextResponse(body)


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap_xml(request: Request) -> Response:
    base = str(request.base_url).rstrip("/")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"  <url><loc>{base}/</loc></url>\n"
        "</urlset>\n"
    )
    return Response(content=xml, media_type="application/xml")


@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "live_gnani_api": settings.has_live_key,
        "models": {
            "stt": settings.stt_model,
            "llm": settings.llm_model,
            "tts": settings.tts_model,
        },
        "synthetic_farmers": SYNTHETIC_FARMERS,
    }


@app.post("/api/session")
async def create_session(req: CreateSessionRequest) -> dict[str, Any]:
    session = store.create_session(
        farmer_id=req.farmer_id,
        preferred_language=req.preferred_language,
    )
    return {"session": session.to_dict()}


@app.get("/api/session/{session_id}")
async def get_session(session_id: str) -> dict[str, Any]:
    session = store.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    return {"session": session.to_dict()}


@app.post("/api/turn/text")
async def text_turn(req: TextTurnRequest) -> dict[str, Any]:
    session = store.get(req.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    return await _process_utterance(
        session,
        req.transcript,
        language_hint=req.language_code,
        include_tts=req.include_tts,
        tts_voice=req.tts_voice,
    )


@app.post("/api/turn/audio")
async def audio_turn(
    session_id: str = Form(...),
    language_code: str = Form("indic-auto"),
    include_tts: bool = Form(True),
    tts_voice: str = Form("Shivani"),
    audio_file: UploadFile = File(...),
) -> dict[str, Any]:
    session = store.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")

    audio_bytes = await audio_file.read(MAX_AUDIO_UPLOAD_BYTES + 1)
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Empty audio recording.")
    if len(audio_bytes) > MAX_AUDIO_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Audio recording exceeds 10 MB limit.")

    stt_res = await transcribe_rest_prisma(
        audio_bytes=audio_bytes,
        filename=audio_file.filename or "recording.wav",
        language_code=language_code,
    )
    transcript = stt_res.get("transcript", "").strip()
    if not transcript:
        return JSONResponse(
            status_code=200,
            content={
                "session": session.to_dict(),
                "transcript": "",
                "reply_text": stt_res.get("warning") or "Could not hear speech clearly. Please press and speak again.",
                "mode": stt_res.get("mode", "demo"),
                "stt_empty": True,
            },
        )

    return await _process_utterance(
        session,
        transcript,
        language_hint=stt_res.get("detected_language") or language_code,
        include_tts=include_tts,
        tts_voice=tts_voice,
    )


@app.post("/api/session/{session_id}/readback")
async def readback_session(session_id: str, req: ReadbackRequest) -> dict[str, Any]:
    session = store.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    return await _process_utterance(
        session,
        "Please read back my report",
        include_tts=req.include_tts,
        tts_voice=req.tts_voice,
        request_type="readback",
    )


@app.post("/api/session/{session_id}/confirm")
async def confirm_session(session_id: str) -> dict[str, Any]:
    session = store.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found.")
    if not session.escalation.get("triggered"):
        session.status = "confirmed"
    record = store.save_report(session)
    return {"session": session.to_dict(), "saved_record": record}


@app.get("/api/reports")
async def list_reports() -> dict[str, Any]:
    return {"reports": store.list_reports()}


@app.post("/api/tts")
async def tts_endpoint(req: TtsRequest) -> dict[str, Any]:
    safe_text, was_sanitized = sanitize_agent_reply(req.text)
    wav_bytes = await synthesize_tts_timbre(
        text=safe_text,
        language_code=req.language_code,
        voice=req.voice,
    )
    return {
        "audio_base64": base64.b64encode(wav_bytes).decode("ascii") if wav_bytes else None,
        "sanitized": was_sanitized,
        "mode": "live" if settings.has_live_key else "demo",
    }


@app.websocket("/ws/stt")
async def stt_websocket_proxy(websocket: WebSocket) -> None:
    """Real-time streaming STT proxy to Gnani Prisma v3.0 (wss://api.vachana.ai/stt/v3/stream)
    with automatic REST WAV fallback if streaming yields no final text.
    """
    await websocket.accept()
    language_code = websocket.query_params.get("language_code", "indic-auto")
    sample_rate = int(websocket.query_params.get("sample_rate", "16000"))

    if not settings.has_live_key:
        await websocket.send_json({
            "event": "demo_mode",
            "message": "GNANI_API_KEY not configured in .env. Using browser/text simulation.",
        })
        await websocket.close()
        return

    pcm_buffer = bytearray()
    final_segments: list[str] = []
    latest_interim = ""
    upstream_ws = None
    upstream_reader_task = None

    try:
        upstream_url = build_gnani_stt_ws_url(language_code=language_code, sample_rate=sample_rate)
        upstream_headers = build_gnani_stt_ws_headers(language_code=language_code, sample_rate=sample_rate)
        upstream_ws = await websockets.connect(
            upstream_url,
            additional_headers=upstream_headers,
            ping_interval=20,
            ping_timeout=20,
        )

        async def read_upstream() -> None:
            nonlocal latest_interim
            async for raw_msg in upstream_ws:
                if isinstance(raw_msg, bytes):
                    continue
                try:
                    data = json.loads(raw_msg)
                except json.JSONDecodeError:
                    continue

                text = (
                    data.get("transcript")
                    or data.get("text")
                    or data.get("data", {}).get("transcript")
                    or ""
                ).strip()
                event_type = str(data.get("event") or data.get("type") or "").lower()
                is_final = bool(data.get("is_final") or data.get("final") or event_type == "final")

                if text:
                    if is_final:
                        final_segments.append(text)
                        latest_interim = ""
                    else:
                        latest_interim = text

                await websocket.send_json({
                    "event": "transcript",
                    "text": " ".join([*final_segments, latest_interim]).strip(),
                    "is_final": is_final,
                    "raw_event": event_type,
                })

        upstream_reader_task = asyncio.create_task(read_upstream())
        await websocket.send_json({"event": "ready", "model": settings.stt_model})

        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if "bytes" in msg and msg["bytes"] is not None:
                chunk = msg["bytes"]
                pcm_buffer.extend(chunk)
                await upstream_ws.send(chunk)
            elif "text" in msg and msg["text"]:
                try:
                    ctrl = json.loads(msg["text"])
                except json.JSONDecodeError:
                    ctrl = {}
                if ctrl.get("event") == "stop":
                    try:
                        await upstream_ws.send(json.dumps({"event": "end"}))
                    except Exception:
                        pass
                    await asyncio.sleep(0.5)
                    break

        combined = " ".join([*final_segments, latest_interim]).strip()
        if not combined and len(pcm_buffer) > 3200:
            wav_bytes = pcm16_to_wav_bytes(bytes(pcm_buffer), sample_rate=sample_rate)
            rest_res = await transcribe_rest_prisma(wav_bytes, language_code=language_code)
            combined = rest_res.get("transcript", "").strip()

        await websocket.send_json({"event": "completed", "transcript": combined})
    except WebSocketDisconnect:
        logger.info("Client WebSocket disconnected.")
    except Exception as exc:
        logger.exception("WebSocket STT proxy error: %s", exc)
        # Try REST fallback if we captured audio before upstream error
        combined = ""
        if len(pcm_buffer) > 3200:
            try:
                wav_bytes = pcm16_to_wav_bytes(bytes(pcm_buffer), sample_rate=sample_rate)
                rest_res = await transcribe_rest_prisma(wav_bytes, language_code=language_code)
                combined = rest_res.get("transcript", "").strip()
            except Exception:
                pass
        try:
            await websocket.send_json({
                "event": "error",
                "message": "Speech streaming interrupted; please try again.",
                "transcript": combined,
            })
        except Exception:
            pass
    finally:
        if upstream_reader_task:
            upstream_reader_task.cancel()
        if upstream_ws:
            try:
                await upstream_ws.close()
            except Exception:
                pass
