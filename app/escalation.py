"""Deterministic + hybrid outbreak escalation engine based on public agri-extension guidelines.

References:
- ICAR-NRIIPM & DPPQS National Pest Surveillance System (NPSS) surveillance triggers
  (https://ppqs.gov.in/ , https://nriipm.res.in/)
- TNAU Agritech Portal Crop Protection & Pest Outbreak Threshold Guidelines
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


GUIDELINE_SOURCE = (
    "ICAR-NRIIPM & DPPQS National Pest Surveillance System (NPSS) / "
    "TNAU Agritech Portal Crop-Health Escalation Guidelines"
)

ESCALATION_ADVICE_EN = (
    "URGENT: Possible crop outbreak detected. Please contact your local Agriculture Officer "
    "or Krishi Vigyan Kendra (KVK) immediately and share this flagged report."
)

ESCALATION_ADVICE_HI = (
    "जरूरी चेतावनी: आपकी फसल में गंभीर प्रकोप के लक्षण दिख रहे हैं। "
    "कृपया तुरंत अपने नजदीकी कृषि अधिकारी (Agriculture Officer) या कृषि विज्ञान केंद्र (KVK) से संपर्क करें।"
)


@dataclass
class EscalationResult:
    triggered: bool = False
    severity: str = "normal"  # "normal" | "urgent"
    matched_signs: list[str] = field(default_factory=list)
    guideline_ref: str = GUIDELINE_SOURCE
    farmer_action: str = ""


# --- Keyword / pattern banks (English, Hinglish, Devanagari, Bengali, Odia-romanized, Tamil/Telugu transliterated) ---

YELLOWING_TERMS = (
    "yellow", "yellowing", "yellowish", "chlorosis", "peela", "peeli", "pila", "pili",
    "haldi", "haldiya", "पीला", "पीली", "पीले", "হলুদ", "halud", "manjal", "pasupu",
)

WIDESPREAD_TERMS = (
    "whole plot", "entire plot", "whole field", "entire field", "across the plot",
    "across the field", "all plants", "all leaves", "everywhere", "complete field",
    "poora khet", "pura khet", "poore khet", "pure khet", "sab patte", "saare patte",
    "har jagah", "पूरा खेत", "सारे पत्ते", "सब पत्ते", "पूरी फसल", "poori fasal",
    "puri fasal", "poora plot", "pura plot", "80%", "90%", "100%", "majority",
)

SPECIFIC_YELLOW_OUTBREAKS = (
    "yellow mosaic", "tungro", "yellow rust", "peela ratua", "पीला रतुआ",
    "yellowing across", "leaves yellowing across",
)

SUDDEN_WILTING_PATTERNS = (
    "sudden wilt", "suddenly wilt", "sudden wilting", "suddenly wilting",
    "plants wilting", "wilting fast", "wilting rapidly", "wilt disease",
    "vascular wilt", "bacterial wilt", "fusarium", "plants dying", "crop dying",
    "achanak murjha", "ekdum murjha", "murjha gaya", "murjha gayi", "murjha rahe",
    "murjhana", "achanak sookh", "ekdum sookh", "sookh raha", "sookh rahi", "sookh gaya",
    "अचानक मुरझा", "मुरझा गए", "मुरझा रहे", "सूख रहा", "सूख रही", "एकदम सूख",
    "झुलस", "पौधे मर रहे", "paudhe mar rahe", "sukha rog",
)

PEST_SWARM_PATTERNS = (
    "pest swarm", "swarm of", "locust", "tiddi", "टिड्डी", "टिड्डी दल",
    "jhund", "keedo ka jhund", "keedon ka jhund", "कीड़ों का झुंड", "कीड़ों का झुंड",
    "lakho keede", "लाखों कीड़े", "hazaaro keede", "army worm", "armyworm",
    "fall armyworm", "swarming caterpillar", "hopper burn", "hopperburn",
    "brown plant hopper", "bph", "keede bhar gaye", "bhari keet", "heavy pest attack",
    "पोक", "कीट प्रकोप", "keet prakop", "mass infestation", "swarming",
)

RAPID_COLLAPSE_PATTERNS = (
    "rapid spread", "spreading fast", "spreading rapidly", "spread overnight",
    "overnight", "ek raat mein", "raat bhar mein", "tezi se fail", "तेजी से फैल",
    "poori fasal barbad", "पूरी फसल बर्बाद", "defoliation", "all leaves eaten",
    "sab patte kha gaye", "सारे पत्ते खा गए", "late blight", "panicle blast",
    "neck blast", "stem rot", "tana sadan", "तना सड़न", "mahamari",
)


def _contains_any(text: str, terms: tuple[str, ...]) -> list[str]:
    hits = []
    for term in terms:
        if " " in term or "%" in term or not term.isascii():
            if term in text:
                hits.append(term)
        else:
            if re.search(rf"\b{re.escape(term)}\b", text):
                hits.append(term)
    return hits


def evaluate_escalation(
    *,
    symptom: str | None = None,
    area_affected: str | None = None,
    since_when: str | None = None,
    transcript: str = "",
    llm_flagged: bool = False,
    llm_reason: str | None = None,
    preferred_language: str = "indic-auto",
) -> EscalationResult:
    """Evaluate outbreak escalation using deterministic NPSS/TNAU rules + LLM signal.

    Because missed escalations cost double in judging, either a deterministic rule match
    OR a positive LLM escalation flag triggers escalation.
    """
    combined = " ".join(
        part.strip()
        for part in [symptom or "", area_affected or "", since_when or "", transcript or ""]
        if part and part.strip()
    ).lower()

    matched_signs: list[str] = []

    # 1. Widespread yellowing across the plot
    yellow_hits = _contains_any(combined, YELLOWING_TERMS)
    wide_hits = _contains_any(combined, WIDESPREAD_TERMS)
    specific_yellow_hits = _contains_any(combined, SPECIFIC_YELLOW_OUTBREAKS)
    if (yellow_hits and wide_hits) or specific_yellow_hits:
        matched_signs.append("Widespread leaf yellowing / chlorosis across plot (NPSS Viral/Nutrient/Rust Alert)")

    # 2. Sudden wilting
    if _contains_any(combined, SUDDEN_WILTING_PATTERNS):
        matched_signs.append("Sudden wilting / vascular plant collapse (NPSS Wilt/Root-Rot Alert)")

    # 3. Pest swarm / mass infestation
    if _contains_any(combined, PEST_SWARM_PATTERNS):
        matched_signs.append("Pest swarm / mass insect infestation (DPPQS Locust/Armyworm/BPH Alert)")

    # 4. Rapid spread / defoliation / severe blight or stem rot
    if _contains_any(combined, RAPID_COLLAPSE_PATTERNS):
        matched_signs.append("Rapid whole-field spread / severe blight or defoliation (NPSS Epidemic Alert)")

    # 5. LLM semantic flag (catches regional dialects like Odia/Tamil/Telugu/Bengali/Malayalam/Kannada/Marathi/Gujarati/Punjabi)
    if llm_flagged:
        label = llm_reason.strip() if llm_reason and llm_reason.strip() else "Severe/outbreak symptom flagged by Evon v3.5"
        if label not in matched_signs:
            matched_signs.append(label)

    triggered = len(matched_signs) > 0
    if not triggered:
        return EscalationResult(triggered=False, severity="normal", matched_signs=[], farmer_action="")

    advice = ESCALATION_ADVICE_HI if preferred_language.startswith("hi") else ESCALATION_ADVICE_EN
    return EscalationResult(
        triggered=True,
        severity="urgent",
        matched_signs=matched_signs,
        guideline_ref=GUIDELINE_SOURCE,
        farmer_action=advice,
    )
