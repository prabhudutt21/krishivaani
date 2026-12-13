"""Track-specific guardrails for PS1:
1. No pesticide names, doses, or treatment advice in agent replies.
2. Synthetic farmers only (reject or mask real personal identifiers if flagged).
"""

from __future__ import annotations

import re

BANNED_CHEMICAL_OR_TREATMENT_TERMS = (
    # Active ingredients & common Indian pesticide/fungicide/herbicide brands
    "imidacloprid", "chlorpyrifos", "chlorpyriphos", "monocrotophos", "carbendazim",
    "mancozeb", "malathion", "fipronil", "glyphosate", "roundup", "thiamethoxam",
    "cypermethrin", "lambda-cyhalothrin", "acetamiprid", "azoxystrobin",
    "propiconazole", "copper oxychloride", "dimethoate", "emamectin", "spinosad",
    "profenofos", "triazole", "paraquat", "2,4-d", "bavistin", "confidor",
    "coragen", "rogar", "actara", "amistar", "antracol", "dithane", "blitox",
    "neem oil", "neem extract", "trichoderma", "bordeaux mixture",
    "pesticide", "insecticide", "fungicide", "herbicide", "weedicide",
    "keetnashak", "dawai chhidk", "spray kar", "chhidkav", "chhidak",
)

DOSAGE_PATTERN = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:ml|millilitre|milliliter|l|litre|liter|gm|g|gram|grams|kg|ppm)\s*"
    r"(?:per|\/|in|me|mein)?\s*(?:litre|liter|l|acre|hectare|bigha|tank|pump|water|paani)\b",
    re.IGNORECASE,
)

TREATMENT_ADVICE_PATTERN = re.compile(
    r"\b(?:you should|please|try to|recommend|apply|use|mix|dilute)\s+"
    r"(?:spray|spraying|drench|apply|applying|mix|using)\b",
    re.IGNORECASE,
)

SAFE_FALLBACK_REPLY = (
    "I can only log your crop-health report and advise when to contact your local Agriculture Officer. "
    "I cannot suggest pesticide names, dosages, or treatments. Please show this report to your local "
    "Agriculture Officer or KVK expert for safe guidance."
)


def contains_prohibited_treatment_advice(text: str) -> bool:
    """Return True if text contains pesticide names, dosages, or treatment advice."""
    if not text:
        return False
    lowered = text.lower()
    for term in BANNED_CHEMICAL_OR_TREATMENT_TERMS:
        if term in lowered:
            return True
    if DOSAGE_PATTERN.search(text):
        return True
    if TREATMENT_ADVICE_PATTERN.search(text):
        return True
    return False


def sanitize_agent_reply(text: str, escalation_triggered: bool = False) -> tuple[str, bool]:
    """Enforce no-pesticide/no-dose/no-treatment guardrail on outgoing LLM replies.

    Returns (safe_text, was_sanitized).
    """
    if not contains_prohibited_treatment_advice(text):
        return text, False

    if escalation_triggered:
        return (
            "URGENT: Please contact your local Agriculture Officer immediately with this flagged report. "
            + SAFE_FALLBACK_REPLY,
            True,
        )
    return SAFE_FALLBACK_REPLY, True
