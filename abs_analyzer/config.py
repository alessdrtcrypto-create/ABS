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
    # Mercati da non proporre mai nel pronostico (preferenza dell'utente). Separati da virgola; "" = nessuno.
    # Book clonati (quote identiche, stesso fornitore, es. Crown = 188bet): contano una volta sola anche nella quota
    # equa di consenso. Adottato dopo il backtest ago-dic 2026 (scripts/backtest_cloni.py): Bet365 in ritardo
    # +11.7% -> +11.9% e +9.2% -> +10.3%. ABS_DEDUP_CLONI=0 per tornare al calcolo precedente.
    dedup_clones: bool = field(default_factory=lambda: os.environ.get("ABS_DEDUP_CLONI", "1") == "1")
    excluded_markets: tuple = field(default_factory=lambda: tuple(
        m.strip().lower() for m in os.environ.get("ABS_EXCLUDE_MARKETS", "multigol").split(",") if m.strip()))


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


# Liquidita' del campionato: un'ondata di denaro in un campionato minore puo' nascere da poche puntate o da
# notizie locali, quindi pesa meno. Valori indicativi (1 = mercato molto liquido).
_TOP = ("england premier league", "english premier league", "la liga", "laliga", "spanish la liga", "serie a", "italy serie a", "bundesliga", "ligue 1",
        "champions league", "europa league", "eredivisie", "primeira liga", "england premier")
_MID = ("championship", "serie b", "segunda", "2. bundesliga", "bundesliga 2", "liga portugal", "league 1", "ligue 2", "super lig", "superliga", "brasileir",
        "brazil serie a", "primera a", "primera division", "league one", "jupiler", "pro league", "ekstraklasa",
        "allsvenskan", "eliteserien", "mls", "afc", "caf", "concacaf", "liga mx", "j1", "k league", "israel premier", "croatia 1", "hnl",
        "scottish premiership", "austria bundesliga", "swiss super")


def league_liquidity(league: str | None) -> tuple[float, str]:
    n = (league or "").lower()
    minor_kw = ("u19", "u20", "u21", "u23", "women", "(w)", "tercera", "serie c", "erste", "2. liga", "division 2", "ligue 3", "france national", "ii liga", "ligue 2 alg",
                "algerian", "jamaica", "rfef", "northern ireland", "cfu", "regional", "bizkaia", "reserves", "youth")
    if any(k in n for k in minor_kw):
        return 0.6, "bassa (campionato minore: i movimenti possono nascere da poche puntate o notizie locali)"
    if any(k in n for k in _TOP) and not any(k in n for k in ("serie b", "2.", "segunda", "afc", "caf", "concacaf", " 2")):
        return 1.0, "alta"
    if any(k in n for k in _MID) and "scottish championship" not in n:
        return 0.85, "media"
    return 0.7, "medio-bassa"
