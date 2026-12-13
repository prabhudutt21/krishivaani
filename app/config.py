"""Application configuration and domain vocabulary for Gnani Prisma STT biasing."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    gnani_api_key: str = os.getenv("GNANI_API_KEY", "").strip()
    gnani_base_url: str = os.getenv("GNANI_BASE_URL", "https://api.vachana.ai").rstrip("/")
    gnani_ws_base_url: str = os.getenv("GNANI_WS_BASE_URL", "wss://api.vachana.ai").rstrip("/")
    stt_model: str = os.getenv("GNANI_STT_MODEL", "prisma-v3.0")
    llm_model: str = os.getenv("GNANI_LLM_MODEL", "evon-v3.5")
    tts_model: str = os.getenv("GNANI_TTS_MODEL", "timbre-v3.0")
    tts_voice: str = os.getenv("GNANI_TTS_VOICE", "Shivani")

    @property
    def has_live_key(self) -> bool:
        return bool(self.gnani_api_key) and self.gnani_api_key != "your_gnani_api_key_here"


settings = Settings()

# Up to 200 domain keyterms to boost Prisma v3.0 accuracy in noisy outdoor field audio
AGRI_STT_KEYTERMS: list[str] = [
    # Major Indian crops (English + Hindi/Odia/regional)
    "paddy", "rice", "dhan", "dhaan", "chawal", "wheat", "gehu", "gehun",
    "maize", "makka", "bhutta", "tomato", "tamatar", "potato", "aloo",
    "brinjal", "baingan", "chilli", "mirch", "mirchi", "okra", "bhindi",
    "onion", "pyaz", "mustard", "sarson", "groundnut", "moongfali",
    "soybean", "cotton", "kapas", "sugarcane", "ganna", "turmeric", "haldi",
    "moong", "urad", "arhar", "tur", "chana", "chickpea", "pigeonpea",
    "banana", "kela", "cauliflower", "gobhi", "cabbage", "pulses",
    # Growth stages
    "nursery", "beej", "germination", "seedling", "paudha", "transplanting",
    "ropai", "vegetative", "tillering", "kalle", "flowering", "phool",
    "fruiting", "phal", "pod", "grain filling", "daana", "milking",
    "ripening", "pakna", "harvest", "katai",
    # Area & time units (code-mix)
    "acre", "ekad", "hectare", "bigha", "katha", "guntha", "decimal",
    "disimil", "plot", "khet", "field", "hafta", "hafte", "mahina", "din",
    "kal", "parso", "subah", "aaj", "weeks", "days", "months",
    # Pests, diseases & outbreak symptoms
    "yellowing", "peela", "peeli", "pila", "haldiya", "chlorosis", "mosaic",
    "wilting", "wilt", "murjhana", "murjha", "sookh", "sukhna", "drying",
    "swarm", "tiddi", "locust", "jhund", "keeda", "keede", "keet", "pest",
    "caterpillar", "illli", "sundi", "borer", "stem borer", "tana chhedak",
    "leaf folder", "hopper", "bph", "brown plant hopper", "mahoo", "aphid",
    "whitefly", "safed makkhi", "thrips", "mite", "blight", "jhulsa",
    "blast", "rust", "gerua", "rot", "sadan", "dhabba", "spot", "spots",
    "curl", "marod", "kokda", "gandhi bug", "fall armyworm", "defoliation",
    # Corrections & conversational markers
    "nahi", "galat", "badal", "change", "correct", "paanch", "do", "teen",
    "chaar", "ek", "aadha", "poora", "khet", "confirm", "haan", "sahi",
]

SYNTHETIC_FARMERS = [
    {
        "farmer_id": "SYN-OD-001",
        "name": "Rameshwar Behera (Synthetic)",
        "village": "Niali Demo Block, Cuttack",
        "preferred_language": "indic-auto",
    },
    {
        "farmer_id": "SYN-OD-002",
        "name": "Savitri Devi (Synthetic)",
        "village": "Pipili Demo Block, Puri",
        "preferred_language": "hi-IN",
    },
    {
        "farmer_id": "SYN-OD-003",
        "name": "Mahesh Panda (Synthetic)",
        "village": "Bargarh Demo Cluster",
        "preferred_language": "en-IN",
    },
]
