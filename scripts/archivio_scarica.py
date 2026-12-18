"""Scarica l'archivio delle partite giocate di AsianBetSoccer per la verifica delle regole (backtest).
Per ogni giorno: tabella "Last game" (risultato finale e del 1° tempo) + pagina Odds comparison and stats di ogni partita
(quote di apertura e chiusura di tutti i book), salvate come JSON compresso: <cartella>/<data>.jsonl.gz.
I giorni gia' scaricati vengono saltati.
Uso: python scripts/archivio_scarica.py <dal AAAA-MM-GG> <al AAAA-MM-GG> <cartella> [thread=12]"""
import gzip
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from abs_analyzer.scraper import DATA_HOST, _calls, book_hash, fetch_comparison, parse_comparison

LAST1_ARGS = ("lcl, pn, lc, fv, acx, curl, league, rh, yh, home, dt, gh, ghh, gah, c1, cx, c2, o1, ox, o2, ra, ya, away, "
              "ga, ch, ca").split(", ")


def fetch_last(day: str, book: str = "sbobet") -> str:
    url = f"{DATA_HOST}/tables/v4/A/tablelast/{day}/{book_hash(book)}.js?date={int(time.time() * 1000)}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.asianbetsoccer.com/lastgame.html"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", errors="ignore")


def one(row: dict) -> dict | None:
    for tentativo in range(3):
        try:
            snap = parse_comparison(fetch_comparison(row["curl"]))
            break
        except Exception as e:  # rete instabile: riprova, poi salta la partita
            err = str(e)[:120]
            time.sleep(2 * (tentativo + 1))
    else:
        return {"id": row["curl"], "errore": err}
    try:
        res = {k: int(row[k]) for k in ("gh", "ga", "ghh", "gah")}
    except (TypeError, ValueError):
        return None  # partita senza risultato (rinviata/sospesa)
    return {"id": row["curl"], "data": row["dt"], "campionato": row["league"], "casa": row["home"], "ospite": row["away"],
            "risultato": res, "snapshot": snap}


def main(dal: str, al: str, out: str, threads: int = 12) -> None:
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    d, end = date.fromisoformat(dal), date.fromisoformat(al)
    while d <= end:
        f = out_dir / f"{d.isoformat()}.jsonl.gz"
        if not f.exists():
            t0 = time.time()
            rows = [dict(zip(LAST1_ARGS, a)) for a in _calls(fetch_last(d.isoformat()), "getDatalast1")]
            rows = [r for r in rows if r.get("curl")]
            with ThreadPoolExecutor(threads) as ex:
                recs = [r for r in ex.map(one, rows) if r]
            ok = [r for r in recs if "errore" not in r]
            tmp = f.with_suffix(".tmp")
            with gzip.open(tmp, "wt", encoding="utf-8") as fh:
                for r in ok:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            tmp.replace(f)
            print(f"{d} partite {len(rows)} salvate {len(ok)} errori {len(recs) - len(ok)} ({time.time() - t0:.0f}s)", flush=True)
        d += timedelta(days=1)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 12)
