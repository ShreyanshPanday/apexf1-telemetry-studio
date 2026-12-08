"""Configuration and F1 domain metadata for ApexF1 Telemetry Studio."""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / "cache"
FRONTEND_DIR = BASE_DIR / "frontend"

CACHE_DIR.mkdir(parents=True, exist_ok=True)

OPENF1_BASE_URL = "https://api.openf1.org/v1"
JOLPICA_BASE_URL = "https://api.jolpi.ca/ergast/f1"

# Standard team power unit / engine suppliers by season era & team name substring
ENGINE_SUPPLIER_MAP = {
    2026: {
        "Red Bull": "Red Bull Ford",
        "Racing Bulls": "Red Bull Ford",
        "RB": "Red Bull Ford",
        "Ferrari": "Ferrari 067",
        "Mercedes": "Mercedes-AMG F1 M17",
        "McLaren": "Mercedes-AMG F1 M17",
        "Williams": "Mercedes-AMG F1 M17",
        "Alpine": "Mercedes-AMG F1 M17",
        "Aston Martin": "Honda RA626H",
        "Haas": "Ferrari 067",
        "Audi": "Audi AFR 26",
        "Sauber": "Audi AFR 26",
        "Kick Sauber": "Audi AFR 26",
        "Cadillac": "Ferrari 067",
    },
    "default_modern": {
        "Red Bull": "Honda RBPT",
        "RB": "Honda RBPT",
        "Racing Bulls": "Honda RBPT",
        "AlphaTauri": "Honda RBPT",
        "Toro Rosso": "Honda",
        "Ferrari": "Ferrari",
        "Haas": "Ferrari",
        "Alfa Romeo": "Ferrari",
        "Sauber": "Ferrari",
        "Kick Sauber": "Ferrari",
        "Mercedes": "Mercedes",
        "McLaren": "Mercedes",
        "Aston Martin": "Mercedes",
        "Williams": "Mercedes",
        "Racing Point": "Mercedes",
        "Force India": "Mercedes",
        "Alpine": "Renault E-Tech",
        "Renault": "Renault E-Tech",
    },
}

TEAM_COLORS_FALLBACK = {
    "Red Bull Racing": "#3671C6",
    "Ferrari": "#E8002D",
    "Mercedes": "#27F4D2",
    "McLaren": "#FF8000",
    "Aston Martin": "#229971",
    "Alpine": "#FF87BC",
    "Williams": "#64C4FF",
    "RB": "#6692FF",
    "Racing Bulls": "#6692FF",
    "Kick Sauber": "#52E252",
    "Sauber": "#52E252",
    "Haas F1 Team": "#B6BABD",
    "Audi": "#F50537",
    "Cadillac": "#C0C0C0",
    "AlphaTauri": "#5E8FAA",
    "Alfa Romeo": "#C92D4B",
    "Renault": "#FFF500",
    "Racing Point": "#F596C8",
}

COMPOUND_COLORS = {
    "SOFT": "#FF3333",
    "MEDIUM": "#FFD400",
    "HARD": "#F0F0F0",
    "INTERMEDIATE": "#39B54A",
    "WET": "#00AEEF",
    "UNKNOWN": "#8A94A6",
    "TEST_UNKNOWN": "#8A94A6",
}


def get_engine_supplier(team_name: str, year: int) -> str:
    """Resolve power unit / engine manufacturer for a team in a given season."""
    if not team_name:
        return "Unknown PU"
    if year >= 2026:
        table = ENGINE_SUPPLIER_MAP[2026]
    else:
        table = ENGINE_SUPPLIER_MAP["default_modern"]
    for key, engine in table.items():
        if key.lower() in team_name.lower():
            return engine
    if year <= 2020 and "mclaren" in team_name.lower():
        return "Renault E-Tech"
    if year <= 2020 and "red bull" in team_name.lower():
        return "Honda"
    return "FIA Spec PU"


def get_max_fuel_kg(year: int, session_name: str) -> float:
    """Return regulatory race starting fuel allowance (kg) for fuel estimation."""
    s = (session_name or "").lower()
    if "sprint" in s:
        return 38.0
    if "race" in s:
        if year >= 2026:
            return 100.0
        if year >= 2019:
            return 110.0
        return 105.0
    # Practice / Qualifying run light fuel loads (~15-30 kg)
    return 25.0
