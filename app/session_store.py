"""Session state and persistent field-report storage (synthetic farmers only)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import BASE_DIR, SYNTHETIC_FARMERS

DATA_DIR = BASE_DIR / "data"
REPORTS_FILE = DATA_DIR / "reports.json"

REQUIRED_FIELDS = (
    "crop",
    "sowing_date",
    "growth_stage",
    "symptom",
    "area_affected",
    "since_when",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class CropReport:
    crop: str | None = None
    sowing_date: str | None = None
    growth_stage: str | None = None
    symptom: str | None = None
    area_affected: str | None = None
    since_when: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return asdict(self)

    def missing_fields(self) -> list[str]:
        data = self.to_dict()
        return [key for key in REQUIRED_FIELDS if not data.get(key)]

    def completeness_pct(self) -> int:
        filled = len(REQUIRED_FIELDS) - len(self.missing_fields())
        return round((filled / len(REQUIRED_FIELDS)) * 100)


@dataclass
class FarmerSession:
    session_id: str
    farmer_id: str
    farmer_name: str
    village: str
    preferred_language: str
    report: CropReport = field(default_factory=CropReport)
    escalation: dict[str, Any] = field(
        default_factory=lambda: {
            "triggered": False,
            "severity": "normal",
            "matched_signs": [],
            "guideline_ref": "",
            "farmer_action": "",
        }
    )
    status: str = "collecting"  # collecting | readback | confirmed | escalated
    turns: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "farmer_id": self.farmer_id,
            "farmer_name": self.farmer_name,
            "village": self.village,
            "preferred_language": self.preferred_language,
            "report": self.report.to_dict(),
            "missing_fields": self.report.missing_fields(),
            "completeness_pct": self.report.completeness_pct(),
            "escalation": self.escalation,
            "status": self.status,
            "turns": self.turns,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class SessionStore:
    def __init__(self, reports_file: Path = REPORTS_FILE) -> None:
        self._sessions: dict[str, FarmerSession] = {}
        self._reports_file = reports_file
        self._reports_file.parent.mkdir(parents=True, exist_ok=True)

    def create_session(
        self,
        farmer_id: str | None = None,
        preferred_language: str = "indic-auto",
    ) -> FarmerSession:
        farmer = next(
            (f for f in SYNTHETIC_FARMERS if f["farmer_id"] == farmer_id),
            SYNTHETIC_FARMERS[0],
        )
        session = FarmerSession(
            session_id=f"SES-{uuid.uuid4().hex[:8].upper()}",
            farmer_id=farmer["farmer_id"],
            farmer_name=farmer["name"],
            village=farmer["village"],
            preferred_language=preferred_language or farmer["preferred_language"],
        )
        self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> FarmerSession | None:
        return self._sessions.get(session_id)

    def save_report(self, session: FarmerSession) -> dict[str, Any]:
        session.updated_at = _now_iso()
        records = self.list_reports()
        record = {
            "report_id": f"RPT-{session.session_id.replace('SES-', '')}",
            "session_id": session.session_id,
            "farmer_id": session.farmer_id,
            "farmer_name": session.farmer_name,
            "village": session.village,
            "language": session.preferred_language,
            "report": session.report.to_dict(),
            "completeness_pct": session.report.completeness_pct(),
            "escalation": session.escalation,
            "status": session.status,
            "saved_at": _now_iso(),
            "transcript_history": [
                {"role": t["role"], "text": t["text"]} for t in session.turns
            ],
        }
        # Replace existing report for same session if re-saved after correction
        records = [r for r in records if r.get("session_id") != session.session_id]
        records.insert(0, record)
        self._reports_file.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
        return record

    def list_reports(self) -> list[dict[str, Any]]:
        if not self._reports_file.exists():
            return []
        try:
            data = json.loads(self._reports_file.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []
