"""Configurazione centrale (modificabile via variabili d'ambiente)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    model: str = field(default_factory=lambda: os.environ.get("ABS_MODEL", "claude-opus-5-5"))
    # Sforzo di ragionamento per le tre fasi (low|medium|high|xhigh|max)
    effort_extraction: str = field(default_factory=lambda: os.environ.get("ABS_EFFORT_EXTRACTION", "high"))
    effort_research: str = field(default_factory=lambda: os.environ.get("ABS_EFFORT_RESEARCH", "medium"))
    effort_synthesis: str = field(default_factory=lambda: os.environ.get("ABS_EFFORT_SYNTHESIS", "high"))
    web_search_max_uses: int = field(default_factory=lambda: int(os.environ.get("ABS_WEB_SEARCH_MAX_USES", "20")))
    # Soglia EV (%) sopra la quale una quota e' considerata value bet
    value_threshold_pct: float = field(default_factory=lambda: _env_float("ABS_VALUE_THRESHOLD", 2.0))
    # Quota dei gol attesi nel primo tempo (media storica ~44-46%)
    ht_goal_share: float = field(default_factory=lambda: _env_float("ABS_HT_SHARE", 0.45))
    # Correzione Dixon-Coles sui risultati bassi (rho negativo = piu' pareggi 0-0/1-1)
    dixon_coles_rho: float = field(default_factory=lambda: _env_float("ABS_DC_RHO", -0.05))
    history_dir: str = field(default_factory=lambda: os.environ.get("ABS_HISTORY_DIR", "data/history"))
    registry_path: str = field(default_factory=lambda: os.environ.get("ABS_REGISTRY", "data/registro.json"))


# Classificazione bookmaker: sharp (mercato professionale), asian (book asiatici), soft (europei/retail)
SHARP_BOOKS = {
    "pinnacle", "sbobet", "sbo", "singbet", "crown", "isn", "isnbet", "betfair exchange",
    "betfair", "matchbook", "ibcbet", "ibc", "maxbet", "ps3838", "3838", "betisn", "asianodds",
}
ASIAN_BOOKS = {
    "188bet", "188", "12bet", "macauslot", "macau", "vcbet", "mansion88", "m88", "dafabet",
    "fun88", "w88", "letou", "bet188", "yabo", "easybet", "ga288", "coral asian", "sbotop",
    "hg", "ho gaming", "18bet", "iddaa", "wewbet", "bet 188",
}
CATEGORY_WEIGHT = {"sharp": 3.0, "asian": 2.0, "soft": 1.0}


def classify_bookmaker(name: str) -> str:
    n = (name or "").strip().lower()
    n_compact = n.replace(" ", "").replace(".", "").replace("-", "")
    for key in SHARP_BOOKS:
        if key.replace(" ", "") in n_compact:
            # "betfair" generico: e' exchange solo se esplicitato o senza "sportsbook"
            if key == "betfair" and "sportsbook" in n:
                return "soft"
            return "sharp"
    for key in ASIAN_BOOKS:
        if key.replace(" ", "") in n_compact:
            return "asian"
    return "soft"
