"""Automated tests for KrishiVaani PS1:
- Outbreak escalation accuracy (zero missed escalations)
- No pesticide/dosage/treatment advice guardrail
- Code-mixed field extraction & voice corrections ("nahi, paanch acre")
- End-to-end FastAPI session & report logging flow
"""

from pathlib import Path
from fastapi.testclient import TestClient

from app.escalation import evaluate_escalation
from app.guardrails import contains_prohibited_treatment_advice, sanitize_agent_reply
from app.main import app, store
from app.session_store import SessionStore


def test_escalation_whole_plot_yellowing():
    res = evaluate_escalation(
        symptom="leaves yellowing across the whole plot",
        area_affected="2 acres",
        since_when="3 days",
    )
    assert res.triggered is True
    assert res.severity == "urgent"
    assert any("yellowing" in s.lower() for s in res.matched_signs)


def test_escalation_hinglish_yellowing_and_swarm_and_wilting():
    res_yellow = evaluate_escalation(transcript="poora khet peela pad gaya hai")
    assert res_yellow.triggered is True

    res_wilt = evaluate_escalation(transcript="paudhe achanak murjha gaye hain")
    assert res_wilt.triggered is True

    res_swarm = evaluate_escalation(transcript="tiddi aur pest swarm aa gaya")
    assert res_swarm.triggered is True


def test_non_outbreak_localized_issue_does_not_escalate():
    res = evaluate_escalation(
        symptom="few small spots on lower leaves",
        area_affected="1 corner of 1 acre",
        since_when="2 days",
        transcript="thoda sa daag hai lower leaves par",
    )
    assert res.triggered is False
    assert res.severity == "normal"


def test_guardrail_blocks_pesticides_and_dosages_but_allows_field_area():
    assert contains_prohibited_treatment_advice("Spray Imidacloprid 2 ml per litre") is True
    assert contains_prohibited_treatment_advice("Use Carbendazim 500 gm per acre") is True
    # Valid field area and normal read-back must NOT be blocked
    assert contains_prohibited_treatment_advice("Crop Paddy, Area affected 5 acres, Since 3 weeks") is False

    safe_text, was_sanitized = sanitize_agent_reply("Aap Chlorpyrifos 2 ml per litre spray karo", escalation_triggered=True)
    assert was_sanitized is True
    assert "agriculture officer" in safe_text.lower()
    assert "chlorpyrifos" not in safe_text.lower()


def test_end_to_end_voice_collection_correction_and_escalation(tmp_path: Path):
    # Isolate report file to tmp_path during test
    store._reports_file = tmp_path / "reports.json"
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["models"]["stt"] == "prisma-v3.0"
    assert health.json()["models"]["llm"] == "evon-v3.5"
    assert health.json()["models"]["tts"] == "timbre-v3.0"

    ses_res = client.post("/api/session", json={"farmer_id": "SYN-OD-001", "preferred_language": "indic-auto"})
    assert ses_res.status_code == 200
    session_id = ses_res.json()["session"]["session_id"]

    # Turn 1: initial code-mix complaint
    t1 = client.post(
        "/api/turn/text",
        json={
            "session_id": session_id,
            "transcript": "Dhan ki fasal mein do acre mein keede lage hain teen hafte se, sowing 15 October, tillering stage",
            "include_tts": False,
        },
    )
    assert t1.status_code == 200
    rep1 = t1.json()["session"]["report"]
    assert rep1["crop"] == "Paddy (Dhan)"
    assert rep1["area_affected"] == "2 acres"
    assert rep1["since_when"] == "3 weeks ago"
    assert rep1["growth_stage"] == "Tillering"

    # Turn 2: voice correction ("nahi, paanch acre")
    t2 = client.post(
        "/api/turn/text",
        json={
            "session_id": session_id,
            "transcript": "nahi, paanch acre",
            "include_tts": False,
        },
    )
    assert t2.status_code == 200
    rep2 = t2.json()["session"]["report"]
    assert rep2["area_affected"] == "5 acres"
    assert rep2["crop"] == "Paddy (Dhan)"  # previous fields preserved

    # Turn 3: outbreak escalation symptom
    t3 = client.post(
        "/api/turn/text",
        json={
            "session_id": session_id,
            "transcript": "Ab leaves yellowing across the whole plot aur sudden wilting ho rahi hai",
            "include_tts": False,
        },
    )
    assert t3.status_code == 200
    data3 = t3.json()
    assert data3["session"]["escalation"]["triggered"] is True
    assert data3["session"]["status"] == "escalated"
    assert "agriculture officer" in data3["reply_text"].lower()

    reports = client.get("/api/reports").json()["reports"]
    assert len(reports) == 1
    assert reports[0]["escalation"]["triggered"] is True
