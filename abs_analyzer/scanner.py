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


def quota_sbobet(data: dict, esito: str) -> str | None:
    """Quota di Sbobet per l'esito (dati della pagina di confronto), come riferimento nelle notifiche.
    Se Sbobet quota una linea diversa da quella dell'esito, riporta la sua linea principale."""
    import re
    sb = {q["market"]: q for q in data.get("quotes", []) if str(q.get("bookmaker", "")).lower() == "sbobet"
          and q.get("period", "FT") == "FT"}
    m = re.match(r"(Over|Under) ([\d.]+)", esito)
    if m and "OU" in sb and sb["OU"].get("cur_a"):
        q, x = sb["OU"], float(m.group(2))
        if q["cur_line"] is not None and abs(q["cur_line"] - x) < 1e-9:
            return f"Sbobet @{q['cur_a'] if m.group(1) == 'Over' else q['cur_b']}"
        return f"Sbobet linea {q['cur_line']}: Over @{q['cur_a']} / Under @{q['cur_b']}"
    m = re.match(r"(Casa|Ospite) ([+-]?[\d.]+)", esito)
    if m and "AH" in sb and sb["AH"].get("cur_a"):
        q, x = sb["AH"], float(m.group(2))
        home_line = x if m.group(1) == "Casa" else -x
        if q["cur_line"] is not None and abs(q["cur_line"] - home_line) < 1e-9:
            return f"Sbobet @{q['cur_a'] if m.group(1) == 'Casa' else q['cur_b']}"
        return f"Sbobet linea casa {q['cur_line']:+.2f}: Casa @{q['cur_a']} / Ospite @{q['cur_b']}"
    if esito in ("1", "X", "2") and "1X2" in sb and sb["1X2"].get("cur_a"):
        q = sb["1X2"]
        return f"Sbobet @{ {'1': q['cur_a'], 'X': q['cur_draw'], '2': q['cur_b']}[esito] }"
    return None
