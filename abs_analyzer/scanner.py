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


# ------------------------------------------------------------------ movimenti spread / moneyline
_CLONI = {"crown"}  # stesso fornitore di 188bet: contato una volta sola
SOGLIA_SPREAD, SOGLIA_1X2 = 0.10, 2.0


def _fair2(a, b):
    if not a or not b or a <= 1 or b <= 1:
        return None
    return (1 / a) / (1 / a + 1 / b)


def _fair3(a, x, b):
    if not a or not x or not b or min(a, x, b) <= 1:
        return None
    s = 1 / a + 1 / x + 1 / b
    return (1 / a / s, 1 / x / s, 1 / b / s)


def movimenti(data: dict) -> dict | None:
    """Variazione dall'apertura dello spread (handicap asiatico, in gol di supremazia casa) e della moneyline
    (1X2, prob. equa 1 meno prob. equa 2, in punti percentuali): mediana tra i book, escluso Avg e i cloni.
    Stessa misura del backtest scripts/backtest_divergenza.py."""
    import statistics
    ds, dm = [], []
    for q in data.get("quotes", []):
        bk = str(q.get("bookmaker", "")).lower()
        if q.get("period", "FT") != "FT" or bk.startswith("avg") or bk in _CLONI:
            continue
        if q.get("market") == "AH" and q.get("open_line") is not None and q.get("cur_line") is not None:
            po, pc = _fair2(q.get("open_a"), q.get("open_b")), _fair2(q.get("cur_a"), q.get("cur_b"))
            if po is not None and pc is not None:
                ds.append((-q["cur_line"] + 4.5 * (pc - 0.5)) - (-q["open_line"] + 4.5 * (po - 0.5)))
        elif q.get("market") == "1X2":
            po = _fair3(q.get("open_a"), q.get("open_draw"), q.get("open_b"))
            pc = _fair3(q.get("cur_a"), q.get("cur_draw"), q.get("cur_b"))
            if po and pc:
                dm.append(((pc[0] - pc[2]) - (po[0] - po[2])) * 100)
    if not ds or not dm:
        return None
    dS, dM = statistics.median(ds), statistics.median(dm)
    ns, nm = abs(dS) >= SOGLIA_SPREAD, abs(dM) >= SOGLIA_1X2
    if ns and nm:
        stato = "concordi" if dS * dM > 0 else "DIVERGENTI"
    else:
        stato = "solo spread" if ns else ("solo 1X2" if nm else "fermi")

    def d(x, soglia, unita):
        if abs(x) < soglia:
            return f"fermo ({x:+.2f}{unita})" if unita == " gol" else f"fermo ({x:+.1f}{unita})"
        return f"-> {'casa' if x > 0 else 'ospite'} ({x:+.2f}{unita})" if unita == " gol" \
            else f"-> {'casa' if x > 0 else 'ospite'} ({x:+.1f}{unita})"
    testo = f"spread {d(dS, SOGLIA_SPREAD, ' gol')}, 1X2 {d(dM, SOGLIA_1X2, ' pp')}: {stato}"
    return {"spread": round(dS, 3), "moneyline": round(dM, 2), "stato": stato, "testo": testo}


def lato_esito(esito: str) -> int | None:
    """+1 se l'esito punta sulla squadra di casa, -1 sull'ospite, None se non è un esito sul risultato."""
    if esito.startswith("Casa ") or esito in ("1", "1X"):
        return 1
    if esito.startswith("Ospite ") or esito in ("2", "X2"):
        return -1
    return None


def contro_movimento(esito: str, mov: dict | None) -> bool:
    """True se spread e 1X2 si sono mossi entrambi (concordi) nella direzione opposta all'esito.
    Backtest ago-dic 2026: puntare contro il movimento concorde ha reso -5.6% e -4.7% (circa 7.000 partite per
    periodo), quindi queste giocate non vengono segnalate."""
    sd = lato_esito(esito)
    return bool(mov and sd and mov["stato"] == "concordi" and sd * mov["spread"] < 0)


# ------------------------------------------------------------------ spread contro total line (Over/Under)
def lettura_spread_total(data: dict) -> dict | None:
    """Confronta spread (supremazia del favorito in gol) e linea gol principale alle quote attuali.
    Backtest ago-dic 2026 (scripts/backtest_spread_total.py): con favorito netto (0.75-1.25 gol) e linea gol
    <= 2.25 l'Over ha reso +4.4% e +5.8% alla miglior quota (tendenza, non verificata con certezza) e l'Under
    -9.8% e -11.5% (da evitare)."""
    import statistics
    sup, ou = [], []
    for q in data.get("quotes", []):
        bk = str(q.get("bookmaker", "")).lower()
        if q.get("period", "FT") != "FT" or bk.startswith("avg") or bk in _CLONI or q.get("cur_line") is None:
            continue
        if q.get("market") == "AH":
            p = _fair2(q.get("cur_a"), q.get("cur_b"))
            if p is not None:
                sup.append(-q["cur_line"] + 4.5 * (p - 0.5))
        elif q.get("market") == "OU" and q.get("cur_a") and q.get("cur_b"):
            ou.append(q)
    if not sup or not ou:
        return None
    sb = [q for q in ou if str(q.get("bookmaker", "")).lower() == "sbobet"]
    if sb:
        T = sb[0]["cur_line"]
    else:
        cnt: dict = {}
        for q in ou:
            cnt[q["cur_line"]] = cnt.get(q["cur_line"], 0) + 1
        T = max(cnt, key=cnt.get)
    S = statistics.median(sup)
    tendenza = "over" if 0.75 <= abs(S) < 1.25 and T <= 2.25 else None
    testo = (f"tendenza Over (favorito netto {'casa' if S > 0 else 'ospite'} {abs(S):.2f} gol, linea gol bassa {T})"
             if tendenza else None)
    return {"supremazia": round(S, 3), "linea_gol": T, "tendenza": tendenza, "testo": testo}


def under_bloccato(esito: str, lt: dict | None) -> bool:
    """True se l'esito è un Under in una partita con tendenza Over (favorito netto e linea gol bassa)."""
    return bool(lt and lt.get("tendenza") == "over" and esito.startswith("Under "))
