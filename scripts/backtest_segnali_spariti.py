"""Segnali Bet365 presenti prima del via (rilevazione delle :52) e spariti alle quote di chiusura: valgono?

CRITERIO FISSATO PRIMA DI GUARDARE I RISULTATI (21 dicembre 2026)
Per ogni partita si usa l'ultima rilevazione di data/quote50 fatta entro 60 minuti dal via e si ricalcolano i segnali
Bet365 in ritardo con il codice attuale, blocchi compresi, sulle quote di allora e su quelle di chiusura. Gruppi:
  confermati: segnale prima del via, e ancora presente in chiusura sullo stesso mercato e lato
  spariti:    segnale prima del via, assente in chiusura sullo stesso mercato e lato
  nuovi:      segnale solo in chiusura
Misura principale: valore della quota presa PRIMA contro la quota equa di CHIUSURA (molto meno rumorosa del ROI).
Il ROI alla quota presa prima e' la conferma. L'invio su ntfy anche dei segnali prima del via si propone solo se:
  1) scoperta (partite fino al 21/12/2026): valore medio e ROI degli spariti entrambi positivi;
  2) verifica (partite dal 22/12/2026): almeno 200 spariti, valore medio >= +1.5% con t >= 2, e ROI positivo.
Finche' la verifica non arriva a 200 non si cambia nulla.
Nota onesta: Croissant Msaken e US Tataouine (21/12, +0.78u) erano gia' noti quando e' stato scritto il criterio;
per questo il totale della scoperta e' riportato anche senza di loro.
Controllo fatto il 21/12: togliendo lo storico i segnali sono identici, e i soli segnali salvati prima del via danno
lo stesso quadro (53 spariti, ROI +45.3%; 15 confermati, +17.2%), quindi il risultato della partita non inquina i dati.
Il valore contro la chiusura dice soprattutto che gli altri book non si sono mossi: non prova che la quota mostrata
dal sito fosse ancora giocabile su Bet365 (il sito potrebbe aggiornare Bet365 in ritardo).
Limiti: 'storico' della pagina letto alla chiusura (non salvato prima); solo linee principali dei book.

Uso: python scripts/backtest_segnali_spariti.py [cartella_cache]
"""
import copy
import gzip
import json
import math
import re
import statistics
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from abs_analyzer.config import Settings  # noqa: E402
from abs_analyzer.engine import analyze  # noqa: E402
from abs_analyzer.poisson import ah_home_shares, ou_over_shares, score_matrix  # noqa: E402
from abs_analyzer.scanner import (bet365_in_ritardo, contro_movimento, lettura_spread_total, movimenti,  # noqa: E402
                                  under_bloccato)
from abs_analyzer.schemas import MatchSnapshot  # noqa: E402
from abs_analyzer.scraper import _calls, fetch_comparison, parse_comparison  # noqa: E402
from archivio_scarica import LAST1_ARGS, fetch_last  # noqa: E402
from backtest import esito_frazione, profitto  # noqa: E402

VERIFICA_DA = "2026-12-22"
NOTI = ("Croissant Msaken", "US Tataouine")
CACHE = Path(sys.argv[1]) if len(sys.argv) > 1 else None


def quando(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def lato(es):
    m = re.match(r"(Casa|Ospite|Over|Under) ", es)
    return m.group(1) if m else "1X2 " + es


def segnali(data):
    a = analyze(MatchSnapshot.model_validate(data), Settings())
    mov, lt = movimenti(data), lettura_spread_total(data)
    s = {}
    for c in bet365_in_ritardo(a["pronostico_regole"]):
        if not (contro_movimento(c["esito"], mov) or under_bloccato(c["esito"], lt)):
            es = c["esito"].replace(" (handicap asiatico)", "")
            s.setdefault(lato(es), {**c, "esito": es})
    return s, a


def valore(a, es, quota):
    """Valore % della quota contro la quota equa del modello a (consenso di tutti i book)."""
    m = re.match(r"(Casa|Ospite|Over|Under) ([+-]?[\d.]+)$", es)
    mod = a.get("modello") or {}
    g = mod.get("gol_attesi_consenso_cu") or {}
    if not m or not g.get("casa") or not g.get("ospite"):
        return None
    mat, l, x = score_matrix(g["casa"], g["ospite"], rho=mod.get("rho_dixon_coles") or 0.0), m.group(1), float(m.group(2))
    A, B = ou_over_shares(mat, x) if l in ("Over", "Under") else ah_home_shares(mat, x if l == "Casa" else -x)
    if l in ("Ospite", "Under"):
        A, B = B, A
    return (A * (quota - 1) - B) * 100


def b365(quote, mercato):
    return next(((q["cur_line"], q["cur_a"], q["cur_b"]) for q in quote if q["bookmaker"] == "Bet365" and q["market"] == mercato), None)


def lavora(x):
    r, ris = x
    try:
        f = CACHE / f"{r['id']}.json" if CACHE else None
        if f and f.exists():
            fin = json.loads(f.read_text())
        else:
            fin = parse_comparison(fetch_comparison(r["id"]))
            if f:
                f.write_text(json.dumps(fin))
        prima = copy.deepcopy(fin)
        prima["quotes"] = [{**{k: None for k in fin["quotes"][0]}, **q, "period": "FT"} for q in r["quote"]]
        sp, ap = segnali(prima)
        sc, ac = segnali(fin)
    except Exception as e:
        return [{"errore": repr(e)[:100]}]
    gol = [int(ris[k] or 0) for k in ("gh", "ga", "ghh", "gah")]
    out = []
    for l in set(sp) | set(sc):
        c = sp.get(l) or sc[l]
        fr = esito_frazione(c["esito"], *gol)
        if fr is None:
            continue
        mk = "OU" if l in ("Over", "Under") else "AH" if l in ("Casa", "Ospite") else "1X2"
        out.append(dict(gruppo="confermati" if l in sp and l in sc else "spariti" if l in sp else "nuovi", giorno=r["kickoff"][:10],
                        partita=r["partita"], esito=c["esito"], quota=c["quota"], ev=c["ev"], mk=mk, p=profitto(fr, c["quota"]),
                        val=valore(ac, c["esito"], c["quota"]) if l in sp else None,
                        salvato=any(x[2] == "Bet365" and x[0].replace(" (handicap asiatico)", "") == c["esito"] for x in r.get("ritardo", [])),
                        mosso=b365(r["quote"], mk) != b365(fin["quotes"], mk),
                        anticipo=(quando(r["kickoff"]) - quando(r["ts"])).total_seconds() / 60, ris=f"{gol[0]}-{gol[1]}"))
    return out


def st(v):
    if not v:
        return "n.d."
    m = statistics.mean(v)
    sd = statistics.stdev(v) if len(v) > 1 else 0
    return f"{m:+6.1f}% (t {m / (sd / math.sqrt(len(v))):+.1f})" if sd else f"{m:+6.1f}%"


def tabella(titolo, R):
    print(f"\n{titolo}")
    for g in ("confermati", "spariti", "nuovi"):
        x = [r for r in R if r["gruppo"] == g]
        print(f"  {g:<11} n={len(x):<4} valore contro chiusura {st([r['val'] for r in x if r['val'] is not None]):<18} "
              f"ROI {st([r['p'] * 100 for r in x]):<18} utile {sum(r['p'] for r in x):+.2f}u")


def main():
    if CACHE:
        CACHE.mkdir(parents=True, exist_ok=True)
    ultima = {}
    for f in sorted((ROOT / "data/quote50").glob("*.jsonl.gz")):
        for riga in gzip.open(f, "rt"):
            r = json.loads(riga)
            if r.get("quote") and timedelta(0) < quando(r["kickoff"]) - quando(r["ts"]) <= timedelta(minutes=60):
                ultima[r["id"]] = r
    ris = {}
    for g in sorted({r["kickoff"][:10] for r in ultima.values()}):
        for a in _calls(fetch_last(g), "getDatalast1"):
            d = dict(zip(LAST1_ARGS, a))
            if str(d["gh"]).isdigit() and str(d["ga"]).isdigit():
                ris[str(d["curl"])] = d
    lavori = [(r, ris[k]) for k, r in ultima.items() if k in ris]
    with ProcessPoolExecutor() as ex:
        R = [y for o in ex.map(lavora, lavori, chunksize=4) for y in o]
    err = [r for r in R if "errore" in r]
    R = [r for r in R if "errore" not in r]
    print(f"partite con rilevazione entro 60 minuti dal via: {len(ultima)}, finite e abbinate {len(lavori)}, errori {len(err)} {err[:2]}")
    sco, ver = [r for r in R if r["giorno"] < VERIFICA_DA], [r for r in R if r["giorno"] >= VERIFICA_DA]
    tabella("SCOPERTA (fino al 21/12/2026)", sco)
    tabella("SCOPERTA senza le 2 partite gia' note", [r for r in sco if not r["partita"].startswith(NOTI)])
    for g in sorted({r["giorno"] for r in sco}):
        tabella("  giorno " + g, [r for r in sco if r["giorno"] == g])
    for mk in ("AH", "OU", "1X2"):
        tabella("  mercato " + mk, [r for r in sco if r["mk"] == mk])
    tabella("VERIFICA (dal 22/12/2026)", ver)
    s = [r for r in R if r["gruppo"] == "spariti"]
    print(f"\nspariti: Bet365 ha cambiato quota o linea in {sum(r['mosso'] for r in s)} casi su {len(s)}; "
          f"negli altri si e' mossa la quota equa")
    d = [r for r in R if r["gruppo"] != "nuovi" and r["giorno"] >= "2026-12-21"]
    print(f"controllo: segnali prima del via gia' salvati allora con lo stesso codice (dal 21/12): {sum(r['salvato'] for r in d)} su {len(d)}")
    if s:
        print(f"anticipo mediano sul via: {statistics.median(r['anticipo'] for r in s):.0f} minuti")
    for r in sorted(s, key=lambda r: r["giorno"]):
        print(f"  {r['giorno']} -{r['anticipo']:.0f}' {r['partita']} | {r['esito']} @{r['quota']} EV {r['ev']:+.1f}% -> in chiusura "
              f"{'n.d.' if r['val'] is None else format(r['val'], '+.1f') + '%'} | {r['ris']} {r['p']:+.2f}u")


if __name__ == "__main__":
    main()
