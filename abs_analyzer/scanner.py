"""Scansione automatica di una tabella Next Game di AsianBetSoccer: analizza ogni partita non ancora
iniziata con il motore a regole e le ordina per forza e coerenza del segnale."""
from __future__ import annotations

from datetime import datetime, timezone

from .config import Settings
from .engine import analyze
from .schemas import MatchSnapshot
from .scraper import parse_table, to_extracted, upcoming

_FID = {"alta": 1.0, "media": 0.75, "bassa": 0.5}


def _real_odds_candidates(pr: dict, min_odds: float) -> list[dict]:
    """Candidati con quota reale sul book (linee AH/OU e 1X2) almeno pari a min_odds."""
    out = []
    for c in pr.get("candidati", []):
        q = c.get("miglior_quota")
        if q and q >= min_odds:
            out.append({"esito": c["esito"], "quota": q, "prob_pct": c["prob_pct"], "quota_fair": c["quota_fair"],
                        "ev_pct": c.get("ev_pct")})
    return sorted(out, key=lambda x: -(x["ev_pct"] if x["ev_pct"] is not None else -99))


def scan(js: str, book: str = "sbobet", now: datetime | None = None, min_odds: float = 1.70,
         settings: Settings | None = None) -> list[dict]:
    settings = settings or Settings()
    res = []
    for row in upcoming(parse_table(js), now or datetime.now(timezone.utc)):
        data = to_extracted(row, book)
        if not any(q["market"] == "AH" for q in data["quotes"]) or not any(q["market"] == "OU" for q in data["quotes"]):
            continue
        try:
            snap = MatchSnapshot.model_validate(data)
            a = analyze(snap, settings)
        except Exception as e:  # una riga anomala non deve fermare la scansione
            res.append({"partita": f"{data['home_team']} - {data['away_team']}", "errore": str(e)[:200]})
            continue
        pr = a["pronostico_regole"]
        m = pr.get("pronostico_principale")
        if not m:
            continue
        sg, sr = pr.get("segnale_gol", 0.0), pr.get("segnale_risultato", 0.0)
        asse = m.get("asse")
        forza = abs(sg) if asse == "gol" else abs(sr) if asse == "risultato" else max(abs(sg), abs(sr))
        res_g, res_r = pr.get("pressione_residua_gol") or 0.0, pr.get("pressione_residua_risultato") or 0.0
        score = forza * _FID.get(m.get("fiducia"), 0.5) * (m["prob_pct"] / 100)
        res.append({
            "partita": a["partita"], "campionato": data["league"], "kickoff_utc": data["kickoff"],
            "pronostico": m["esito"], "mercato": m["mercato"], "prob_pct": m["prob_pct"], "quota_fair": m["quota_fair"],
            "quota_minima": m.get("quota_minima"), "miglior_quota": m.get("miglior_quota"), "valore": m.get("valore"),
            "fiducia": m.get("fiducia"), "stake": m.get("stake_unita"), "segnale_gol": sg, "segnale_risultato": sr,
            "pressione_residua_gol": res_g, "pressione_residua_risultato": res_r, "liquidita": pr.get("liquidita"),
            "segnali": pr.get("lettura_segnali", []), "da_evitare": pr.get("da_evitare", []),
            "alternative": [(c["esito"], c["prob_pct"], c["quota_fair"]) for c in pr.get("alternative", [])],
            "quote_reali_ok": _real_odds_candidates(pr, min_odds), "trend_tot": sum(t["tot"] for t in data["trends"]),
            "punteggio": round(score, 4), "dati": data,
        })
    return sorted(res, key=lambda r: -r.get("punteggio", -1))


def bet365_in_ritardo(pr: dict) -> list[dict]:
    """Esiti in cui Bet365 paga sopra la quota equa del mercato (book in ritardo, valore verificato a quota reale).
    E' l'unico segnale con vantaggio confermato dal backtest (ago-dic 2026: 2.775 giocate, ROI +11.4%,
    positivo anche fuori campione), quindi viene segnalato come giocata principale, stake 1u, senza soglia di quota."""
    out = []
    for c in pr.get("book_in_ritardo", []) or []:
        if str(c.get("bookmaker", "")).lower() == "bet365" and c.get("miglior_quota") and (c.get("ev_pct") or 0) > 0:
            out.append({"esito": c["esito"], "quota": c["miglior_quota"], "fair": c["quota_fair"],
                        "ev": c["ev_pct"], "prob": c["prob_pct"], "stake": 1.0})
    return out
