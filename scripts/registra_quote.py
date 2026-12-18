"""Registro orario delle quote prima del calcio d'inizio (per misurare se i segnali anticipano i movimenti di Sbobet).
Ogni esecuzione salva, per tutte le partite che iniziano nelle prossime <ore> ore, le quote attuali di tutti i book
(pagina Odds comparison and stats) e i segnali del motore, in data/quote50/<data UTC>.jsonl.gz (una riga per partita).
Le quote di chiusura si recuperano poi dall'archivio (scripts/archivio_scarica.py) e si confrontano con queste.
Uso: python scripts/registra_quote.py [ore=3] [cartella=data/quote50]"""
import gzip
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from abs_analyzer.config import Settings  # noqa: E402
from abs_analyzer.engine import analyze  # noqa: E402
from abs_analyzer.schemas import MatchSnapshot  # noqa: E402
from abs_analyzer.scraper import fetch_comparison, fetch_table, next_matches, parse_comparison  # noqa: E402

ORE = float(sys.argv[1]) if len(sys.argv) > 1 else 3
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "data/quote50"


def rec(m: dict, now: datetime) -> dict | None:
    try:
        snap = parse_comparison(fetch_comparison(m["id"]))
    except Exception as e:
        return {"id": m["id"], "errore": str(e)[:120]}
    r = {"ts": now.isoformat(timespec="seconds"), "id": m["id"], "partita": m["partita"], "campionato": m["campionato"],
         "kickoff": m["kickoff"], "quote": [{k: q.get(k) for k in ("bookmaker", "market", "open_line", "open_a", "open_draw",
                                                                   "open_b", "cur_line", "cur_a", "cur_draw", "cur_b")}
                                           for q in snap.get("quotes", []) if q.get("period", "FT") == "FT"]}
    try:
        pr = analyze(MatchSnapshot.model_validate(snap), Settings())["pronostico_regole"]
        p = pr.get("pronostico_principale") or {}
        r.update(g=pr.get("segnale_gol"), s=pr.get("segnale_risultato"), res_g=pr.get("pressione_residua_gol"),
                 res_s=pr.get("pressione_residua_risultato"), liq=pr.get("liquidita"),
                 main={k: p.get(k) for k in ("esito", "prob_pct", "quota_fair", "quota_minima", "miglior_quota", "bookmaker", "fiducia", "valore")},
                 ritardo=[(c["esito"], c["miglior_quota"], c["bookmaker"], c["ev_pct"]) for c in pr.get("book_in_ritardo", [])])
    except Exception as e:
        r["errore_analisi"] = str(e)[:120]
    return r


def main() -> None:
    now = datetime.now(timezone.utc)
    hi = now + timedelta(hours=ORE)
    ms = {}
    for d in sorted({0, (hi.date() - now.date()).days}):
        try:
            for m in next_matches(fetch_table("sbobet", d)):
                ko = datetime.fromisoformat(m["kickoff"].replace("Z", "+00:00"))
                if now < ko <= hi:
                    ms[m["id"]] = m
        except Exception as e:
            print("tabella giorno", d, "non disponibile:", e)
    with ThreadPoolExecutor(8) as ex:
        rows = [r for r in ex.map(lambda m: rec(m, now), ms.values()) if r]
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / f"{now.date().isoformat()}.jsonl.gz"
    with gzip.open(f, "at", encoding="utf-8") as fh:  # membri gzip concatenati: file sempre leggibile
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    ok = sum("errore" not in r for r in rows)
    print(f"{now:%Y-%m-%d %H:%M} UTC: {len(ms)} partite nelle prossime {ORE:g} ore, salvate {ok}, errori {len(rows) - ok} -> {f}")


if __name__ == "__main__":
    main()
