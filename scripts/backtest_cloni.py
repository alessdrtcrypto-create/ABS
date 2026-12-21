"""Backtest: book clonati (Crown = 188bet, quote identiche) contati una volta sola nella quota equa di consenso.

Confronto tra due analisi complete dello stesso archivio con il programma attuale:
  - BASE: consenso come oggi (Crown e 188bet contano entrambi, peso 3 + 2);
  - DEDUP: ABS_DEDUP_CLONI=1, il clone esce dal consenso.
Giocate confrontate: "Bet365 in ritardo" (candidato in ritardo con miglior quota Bet365 ed EV > 0), handicap asiatico
e Over/Under su tutte le linee, stake 1, quota reale Bet365.
Regola fissata prima: si adotta DEDUP solo se il ROI è migliore in entrambi i periodi (agosto-settembre e
ottobre-dicembre) senza un calo drastico del numero di giocate.

Uso: python scripts/backtest_cloni.py <cartella_base> <cartella_dedup>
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


def giocate(fa):
    out = []
    for l in gzip.open(fa, "rt"):
        r = json.loads(l)
        if not r.get("ris") or "cand" not in r:
            continue
        for c in r["cand"]:
            if c["esito"] in r["ritardo"] and c["book"] == "Bet365" and c["quota"] and c["f"] is not None \
                    and (c["ev"] or 0) > 0:
                mk = "spread" if c["mercato"] == "Handicap asiatico" else "Over/Under"
                out.append((r["id"], c["esito"], mk, profitto(c["f"], c["quota"])))
    return out


def riga(nome, v):
    if len(v) < 2:
        return f"  {nome:<26} n={len(v)}"
    m = sum(v) / len(v)
    t = m / (statistics.pstdev(v) / math.sqrt(len(v)))
    return f"  {nome:<26} n={len(v):<5} ROI {m * 100:+6.1f}%  t {t:+4.1f}  utile {sum(v):+7.1f}u"


def main():
    b, d = Path(sys.argv[1]) / "analisi", Path(sys.argv[2]) / "analisi"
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
            for k in ("tutte", "spread", "Over/Under", "  tolte da dedup", "  aggiunte da dedup"):
                if (per, nome, k) in acc:
                    print(riga(f"{nome} {k}", acc[(per, nome, k)]))


if __name__ == "__main__":
    main()
