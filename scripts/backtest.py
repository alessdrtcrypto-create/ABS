"""Verifica delle regole sull'archivio (backtest).

Fase 1 (lenta, una volta sola): per ogni partita dell'archivio scaricato con archivio_scarica.py esegue il motore sulle
quote di chiusura (come la conferma al via) e salva in forma compatta segnali, pronostico a regole e tutti i candidati,
gia' liquidati con il risultato finale: <cartella>/analisi/<data>.jsonl.gz.
Fase 2 (veloce): i rapporti si calcolano con scripts/backtest_rapporto.py leggendo quei file.

Uso: python scripts/backtest.py <cartella_archivio> [processi=4]"""
import gzip
import json
import re
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


# ------------------------------------------------------------------ liquidazione degli esiti
def _half(v: float) -> int:
    return 1 if v > 1e-9 else (0 if abs(v) < 1e-9 else -1)


def _lines(x: float) -> list[float]:
    return [x - 0.25, x + 0.25] if abs((x * 4) % 2 - 1) < 1e-9 else [x]


def esito_frazione(esito: str, gh: int, ga: int, ghh: int, gah: int):
    """Frazione vinta: 1 vinta, 0.5 mezza vinta, 0 rimborso, -0.5 mezza persa, -1 persa; None se non liquidabile."""
    t = gh + ga
    m = re.match(r"(Over|Under) ([\d.]+)$", esito)
    if m:
        sg = 1 if m.group(1) == "Over" else -1
        vals = [_half(sg * (t - l)) for l in _lines(float(m.group(2)))]
        return sum(vals) / len(vals)
    m = re.match(r"(Casa|Ospite) ([+-]?[\d.]+)", esito)
    if m:
        d = gh - ga if m.group(1) == "Casa" else ga - gh
        vals = [_half(d + l) for l in _lines(float(m.group(2)))]
        return sum(vals) / len(vals)
    segno = "1" if gh > ga else ("X" if gh == ga else "2")
    if esito in ("1", "X", "2"):
        return 1.0 if esito == segno else -1.0
    if esito in ("1X", "X2", "12"):
        return 1.0 if segno in esito else -1.0
    if esito == "Goal":
        return 1.0 if gh and ga else -1.0
    if esito == "NoGoal":
        return -1.0 if gh and ga else 1.0
    m = re.match(r"Almeno (\d+) gol (\d)° tempo", esito)
    if m:
        n = int(m.group(1))
        g = ghh + gah if m.group(2) == "1" else t - ghh - gah
        return 1.0 if g >= n else -1.0
    m = re.match(r"Almeno (\d+) gol$", esito)
    if m:
        return 1.0 if t >= int(m.group(1)) else -1.0
    return None


def profitto(frazione: float, quota: float) -> float:
    return frazione * (quota - 1) if frazione > 0 else frazione


# ------------------------------------------------------------------ quote di mercato reali (chiusura)
def mercato_reale(snap: dict) -> dict:
    """Linee principali e quote di chiusura/apertura per book (AH, OU, 1X2), escluso il book 'Avg'."""
    out = {"AH": [], "OU": [], "1X2": []}
    for q in snap.get("quotes", []):
        if q.get("period") != "FT" or q.get("market") not in out or str(q.get("bookmaker", "")).lower().startswith("avg"):
            continue
        out[q["market"]].append({k: q.get(k) for k in ("bookmaker", "open_line", "open_a", "open_draw", "open_b",
                                                         "cur_line", "cur_a", "cur_draw", "cur_b")})
    return out


def analizza(rec: dict) -> dict | None:
    from abs_analyzer.config import Settings
    from abs_analyzer.engine import analyze
    from abs_analyzer.schemas import MatchSnapshot
    try:
        a = analyze(MatchSnapshot.model_validate(rec["snapshot"]), Settings())
    except Exception as e:
        return {"id": rec["id"], "errore": str(e)[:150]}
    pr = a.get("pronostico_regole") or {}
    if "pronostico_principale" not in pr:
        return {"id": rec["id"], "errore": pr.get("errore", "nessun pronostico")}
    r = rec["risultato"]
    res = (r["gh"], r["ga"], r["ghh"], r["gah"])
    fl = a.get("flussi_denaro") or {}

    def c_out(c):
        f = esito_frazione(c["esito"], *res)
        return {"esito": c["esito"], "mercato": c["mercato"], "asse": c.get("asse"), "prob": c["prob_pct"],
                "fair": c["quota_fair"], "minima": c.get("quota_minima"), "quota": c.get("miglior_quota"),
                "book": c.get("bookmaker"), "ev": c.get("ev_pct"), "coerenza": c.get("coerenza"),
                "punteggio": c.get("punteggio"), "valore": c.get("valore"), "f": f}

    m = pr["pronostico_principale"]
    mod = a.get("modello") or {}
    ga_ = mod.get("gol_attesi_consenso_cu") or {}
    return {
        "id": rec["id"], "data": rec["data"], "campionato": rec["campionato"], "partita": f"{rec['casa']} - {rec['ospite']}",
        "ris": list(res), "g": pr.get("segnale_gol"), "s": pr.get("segnale_risultato"),
        "res_g": pr.get("pressione_residua_gol"), "res_s": pr.get("pressione_residua_risultato"), "liq": pr.get("liquidita"),
        "lam": [ga_.get("casa"), ga_.get("ospite"), mod.get("rho_dixon_coles") or 0.0],
        "n_ind": fl.get("book_indipendenti"), "conv": bool(fl.get("convergenza_da_aperture_opposte")),
        "main": {**c_out(m), "fiducia": m.get("fiducia"), "stake": m.get("stake_unita"), "tipo": m.get("tipo")},
        "ritardo": [c["esito"] for c in pr.get("book_in_ritardo", [])],
        "cand": [c_out(c) for c in pr.get("candidati", [])],
        "mkt": mercato_reale(rec["snapshot"]),
    }


def giorno(args):
    f, out = args
    recs = [json.loads(l) for l in gzip.open(f, "rt", encoding="utf-8")]
    rows = [x for x in map(analizza, recs) if x]
    tmp = out.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        for x in rows:
            fh.write(json.dumps(x, ensure_ascii=False) + "\n")
    tmp.replace(out)
    return f"{f.name}: {len(rows)} partite, {sum('errore' in x for x in rows)} errori"


if __name__ == "__main__":
    base = Path(sys.argv[1])
    procs = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    (base / "analisi").mkdir(exist_ok=True)
    jobs = [(f, base / "analisi" / f.name) for f in sorted((base / "dati").glob("*.jsonl.gz"))
            if not (base / "analisi" / f.name).exists()]
    with Pool(procs) as p:
        for msg in p.imap_unordered(giorno, jobs):
            print(msg, flush=True)
