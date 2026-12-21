"""Backtest: book clonati (Crown = 188bet, quote identiche) contati una volta sola nella quota equa di consenso.

Confronto tra due analisi complete dello stesso archivio con il programma attuale:
  - BASE: consenso come oggi (Crown e 188bet contano entrambi, peso 3 + 2);
  - DEDUP: ABS_DEDUP_CLONI=1, il clone esce dal consenso.
Giocate confrontate: "Bet365 in ritardo" (candidato in ritardo con miglior quota Bet365 ed EV > 0), handicap asiatico
e Over/Under su tutte le linee, stake 1, quota reale Bet365.
Regola fissata prima: si adotta DEDUP solo se il ROI è migliore in entrambi i periodi (agosto-settembre e
ottobre-dicembre) senza un calo drastico del numero di giocate.

Uso: python scripts/backtest_cloni.py <cartella_base> <cartella_dedup> [--tutti]
  --tutti: usa la lista completa dei book in ritardo invece dei primi 4 esposti dal motore (controllo: sull'archivio
           il risultato è identico, il taglio ai primi 4 non esclude giocate Bet365)
"""
import gzip
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest import profitto  # noqa: E402


TUTTI = "--tutti" in sys.argv  # lista completa dei book in ritardo invece dei primi 4


def giocate(fa):
    out = []
    for l in gzip.open(fa, "rt"):
        r = json.loads(l)
        if not r.get("ris") or "cand" not in r:
            continue
        for c in r["cand"]:
            # lista completa dei book in ritardo (stessi criteri del motore, senza il taglio ai primi 4)
            lag = c.get("valore") == "verificato" and (c.get("coerenza") or 0) >= 0 and (c.get("prob") or 0) >= 35 \
                and c["mercato"] != "ACX" and not (r.get("conv") and c.get("asse") == "risultato")
            if (lag if TUTTI else c["esito"] in r["ritardo"]) and c["book"] == "Bet365" and c["quota"] \
                    and c["f"] is not None and (c["ev"] or 0) > 0:
                mk = "spread" if c["mercato"] == "Handicap asiatico" else (
                    "Over/Under" if c["esito"].startswith(("Over", "Under")) else "1X2 e altri")
                out.append((r["id"], c["esito"], mk, profitto(c["f"], c["quota"])))
    return out


def riga(nome, v):
    if len(v) < 2:
        return f"  {nome:<26} n={len(v)}"
    m = sum(v) / len(v)
    t = m / (statistics.pstdev(v) / math.sqrt(len(v)))
    return f"  {nome:<26} n={len(v):<5} ROI {m * 100:+6.1f}%  t {t:+4.1f}  utile {sum(v):+7.1f}u"


def main():
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    b, d = Path(args[0]) / "analisi", Path(args[1]) / "analisi"
    print("Book in ritardo:", "lista completa" if TUTTI else "primi 4 (come il motore oggi)")
    giorni = sorted({f.name for f in b.glob("*.jsonl.gz")} & {f.name for f in d.glob("*.jsonl.gz")})
    acc = defaultdict(list)
    diff = defaultdict(int)
    for g in giorni:
        per = "ago-set" if g[:7] in ("2026-08", "2026-09") else "ott-dic"
        gb, gd = giocate(b / g), giocate(d / g)
        kb, kd = {(i, e) for i, e, _, _ in gb}, {(i, e) for i, e, _, _ in gd}
        diff[(per, "solo base")] += len(kb - kd)
        diff[(per, "solo dedup")] += len(kd - kb)
        diff[(per, "in comune")] += len(kb & kd)
        for nome, gg in (("BASE", gb), ("DEDUP", gd)):
            for _, _, mk, p in gg:
                acc[(per, nome, "tutte")].append(p)
                acc[(per, nome, mk)].append(p)
        for i, e, mk, p in gb:
            if (i, e) not in kd:
                acc[(per, "BASE", "  tolte da dedup")].append(p)
        for i, e, mk, p in gd:
            if (i, e) not in kb:
                acc[(per, "DEDUP", "  aggiunte da dedup")].append(p)
    print(f"Giorni confrontati: {len(giorni)} ({giorni[0][:10]} - {giorni[-1][:10]})")
    for per in ("ago-set", "ott-dic"):
        print(f"\n{per}: giocate in comune {diff[(per, 'in comune')]}, solo base {diff[(per, 'solo base')]}, "
              f"solo dedup {diff[(per, 'solo dedup')]}")
        for nome in ("BASE", "DEDUP"):
            for k in ("tutte", "spread", "Over/Under", "1X2 e altri", "  tolte da dedup", "  aggiunte da dedup"):
                if (per, nome, k) in acc:
                    print(riga(f"{nome} {k}", acc[(per, nome, k)]))


if __name__ == "__main__":
    main()
