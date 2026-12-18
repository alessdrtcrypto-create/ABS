"""Backtest: relazione tra variazioni dello spread (handicap asiatico) e della moneyline (1X2).

Ipotesi fissate PRIMA di guardare i risultati:

Misure per partita, dall'apertura alla chiusura, da tutti i book tranne "Avg" (188bet e Crown sono cloni,
contati una volta sola):
  - dS (spread): mediana tra i book della variazione di supremazia casa implicita nell'handicap asiatico,
    in gol. Supremazia = -linea_casa + 4.5 * (prob. equa casa - 0.5): un quarto di linea vale circa 5.5 punti
    percentuali.
  - dM (moneyline): mediana tra i book della variazione di (prob. equa 1 - prob. equa 2), in punti percentuali.
  - movimento spread "netto" se |dS| >= 0.10 gol; moneyline "netta" se |dM| >= 2.0 pp.
  - CONCORDI: entrambi netti nella stessa direzione; DIVERGENTI: entrambi netti in direzioni opposte;
    SOLO SPREAD / SOLO MONEYLINE: uno solo netto; FERMI: nessuno dei due.

Test 1 (il metodo): giocate "Bet365 in ritardo" (stake 1, quota reale Bet365), divise per stato del mercato e
  per lato della giocata rispetto ai movimenti. Si considerano solo le giocate sul risultato (casa/ospite), cioè
  1, 2, handicap Casa/Ospite, doppie chance 1X/X2.
  Ipotesi H1: nelle partite DIVERGENTI le giocate dalla parte dello spread rendono più di quelle dalla parte
  della moneyline.
  Ipotesi H2: le giocate CONCORDI con entrambi i movimenti rendono più di quelle contrarie.

Test 2 (segnale da solo): nelle partite DIVERGENTI, puntare il lato indicato dallo spread sull'handicap asiatico
  alla miglior quota di chiusura tra i book sulla linea Sbobet (o la linea più comune), e confronto con il lato
  della moneyline.

Periodo di scoperta: agosto-settembre. Verifica: ottobre-dicembre. Una regola si adotta solo se regge in entrambi.

Uso: python scripts/backtest_divergenza.py <cartella_archivio> [AAAA-MM-GG_da] [AAAA-MM-GG_a]
"""
from __future__ import annotations

import gzip
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest import esito_frazione, profitto  # noqa: E402

CLONI = {"Crown": "188bet"}
SOGLIA_S, SOGLIA_M = 0.10, 2.0


def _fair2(a, b):
    if not a or not b or a <= 1 or b <= 1:
        return None
    ia, ib = 1 / a, 1 / b
    return ia / (ia + ib)


def _fair3(a, x, b):
    if not a or not x or not b or min(a, x, b) <= 1:
        return None
    s = 1 / a + 1 / x + 1 / b
    return (1 / a / s, 1 / x / s, 1 / b / s)


def misure(snap: dict):
    ds, dm = [], []
    for q in snap.get("quotes", []):
        bk = str(q.get("bookmaker", ""))
        if q.get("period") != "FT" or bk.lower().startswith("avg") or bk in CLONI:
            continue
        if q["market"] == "AH" and q.get("open_line") is not None and q.get("cur_line") is not None:
            po, pc = _fair2(q["open_a"], q["open_b"]), _fair2(q["cur_a"], q["cur_b"])
            if po is not None and pc is not None:
                so = -q["open_line"] + 4.5 * (po - 0.5)
                sc = -q["cur_line"] + 4.5 * (pc - 0.5)
                ds.append(sc - so)
        elif q["market"] == "1X2":
            po = _fair3(q["open_a"], q["open_draw"], q["open_b"])
            pc = _fair3(q["cur_a"], q["cur_draw"], q["cur_b"])
            if po and pc:
                dm.append(((pc[0] - pc[2]) - (po[0] - po[2])) * 100)
    if not ds or not dm:
        return None
    return statistics.median(ds), statistics.median(dm)


def stato(dS, dM):
    ns, nm = abs(dS) >= SOGLIA_S, abs(dM) >= SOGLIA_M
    if ns and nm:
        return "CONCORDI" if dS * dM > 0 else "DIVERGENTI"
    if ns:
        return "SOLO SPREAD"
    if nm:
        return "SOLO MONEYLINE"
    return "FERMI"


def lato(esito: str):
    """+1 casa, -1 ospite, None se non è una giocata sul risultato."""
    if esito.startswith("Casa ") or esito in ("1", "1X"):
        return 1
    if esito.startswith("Ospite ") or esito in ("2", "X2"):
        return -1
    return None


def linea_ah(snap: dict):
    """Linea casa di chiusura di Sbobet (o la più comune) e miglior quota per lato su quella linea."""
    ah = [q for q in snap.get("quotes", []) if q.get("period") == "FT" and q.get("market") == "AH"
          and not str(q.get("bookmaker", "")).lower().startswith("avg") and q.get("cur_line") is not None]
    if not ah:
        return None
    sb = [q for q in ah if q["bookmaker"] == "Sbobet"]
    if sb:
        L = sb[0]["cur_line"]
    else:
        cnt = defaultdict(int)
        for q in ah:
            cnt[q["cur_line"]] += 1
        L = max(cnt, key=cnt.get)
    same = [q for q in ah if q["cur_line"] == L and q.get("cur_a") and q.get("cur_b")]
    if not same:
        return None
    return L, max(q["cur_a"] for q in same), max(q["cur_b"] for q in same)


class Acc:
    def __init__(self):
        self.p = []

    def add(self, f, q, st=1.0):
        self.p.append(profitto(f, q) * st)

    def riga(self, nome):
        n = len(self.p)
        if not n:
            return f"  {nome:<58} n=0"
        m = sum(self.p) / n
        sd = statistics.pstdev(self.p) if n > 1 else 0
        t = m / (sd / math.sqrt(n)) if sd else 0
        return f"  {nome:<58} n={n:<5} ROI {m * 100:+6.1f}%  t {t:+5.1f}  utile {sum(self.p):+7.1f}u"


def main():
    base = Path(sys.argv[1])
    da = sys.argv[2] if len(sys.argv) > 2 else "0000"
    a = sys.argv[3] if len(sys.argv) > 3 else "9999"
    t1 = defaultdict(Acc)
    t2 = defaultdict(Acc)
    stati = defaultdict(int)
    for fa in sorted((base / "analisi").glob("*.jsonl.gz")):
        d = fa.name[:10]
        if not (da <= d <= a):
            continue
        snaps = {}
        for l in gzip.open(base / "dati" / fa.name, "rt"):
            r = json.loads(l)
            snaps[r["id"]] = r["snapshot"]
        for l in gzip.open(fa, "rt"):
            r = json.loads(l)
            snap = snaps.get(r["id"])
            if not snap or not r.get("ris"):
                continue
            mm = misure(snap)
            if mm is None:
                continue
            dS, dM = mm
            st = stato(dS, dM)
            stati[st] += 1
            gh, ga, ghh, gah = r["ris"]
            # ---- test 1: Bet365 in ritardo
            for c in r["cand"]:
                if c["esito"] not in r["ritardo"] or c["book"] != "Bet365" or not c["quota"] \
                        or c["f"] is None or (c["ev"] or 0) <= 0:
                    continue
                es = c["esito"].replace(" (handicap asiatico)", "")
                t1["Bet365 in ritardo: tutte"].add(c["f"], c["quota"])
                sd = lato(es)
                if sd is None:
                    t1["  giocate sui gol (fuori test)"].add(c["f"], c["quota"])
                    continue
                t1["Bet365 sul risultato: tutte"].add(c["f"], c["quota"])
                t1[f"  {st}"].add(c["f"], c["quota"])
                con_s = abs(dS) >= SOGLIA_S and sd * dS > 0
                con_m = abs(dM) >= SOGLIA_M and sd * dM > 0
                if st == "DIVERGENTI":
                    t1["    DIVERGENTI, giocata dalla parte dello spread" if con_s
                       else "    DIVERGENTI, giocata dalla parte della moneyline"].add(c["f"], c["quota"])
                elif st == "CONCORDI":
                    t1["    CONCORDI, giocata a favore dei movimenti" if con_s
                       else "    CONCORDI, giocata contro i movimenti"].add(c["f"], c["quota"])
                elif st == "SOLO SPREAD":
                    t1["    SOLO SPREAD, a favore" if con_s else "    SOLO SPREAD, contro"].add(c["f"], c["quota"])
                elif st == "SOLO MONEYLINE":
                    t1["    SOLO MONEYLINE, a favore" if con_m else "    SOLO MONEYLINE, contro"].add(c["f"], c["quota"])
            # ---- test 2: segnale da solo
            if st in ("DIVERGENTI", "CONCORDI", "SOLO SPREAD"):
                la = linea_ah(snap)
                if la:
                    L, qa, qb = la
                    fc = esito_frazione(f"Casa {L:+.2f}", gh, ga, ghh, gah)
                    fo = esito_frazione(f"Ospite {-L:+.2f}", gh, ga, ghh, gah)
                    if fc is not None and fo is not None:
                        if dS > 0:
                            t2[f"{st}: AH lato spread"].add(fc, qa)
                            t2[f"{st}: AH lato opposto"].add(fo, qb)
                        else:
                            t2[f"{st}: AH lato spread"].add(fo, qb)
                            t2[f"{st}: AH lato opposto"].add(fc, qa)
    tot = sum(stati.values())
    print(f"Periodo {da} - {a}: {tot} partite con spread e moneyline misurabili")
    for k in ("CONCORDI", "DIVERGENTI", "SOLO SPREAD", "SOLO MONEYLINE", "FERMI"):
        print(f"  {k:<16} {stati[k]:>6} ({stati[k] / max(tot, 1) * 100:4.1f}%)")
    print("\nTEST 1 - giocate Bet365 in ritardo per stato del mercato (quota reale Bet365, stake 1)")
    ordine = ["Bet365 in ritardo: tutte", "  giocate sui gol (fuori test)", "Bet365 sul risultato: tutte"]
    for st in ("CONCORDI", "DIVERGENTI", "SOLO SPREAD", "SOLO MONEYLINE", "FERMI"):
        ordine.append(f"  {st}")
        ordine += [k for k in t1 if k.startswith("    " + st)]
    for k in ordine:
        if k in t1:
            print(t1[k].riga(k))
    print("\nTEST 2 - segnale da solo: handicap asiatico alla miglior quota di chiusura (linea Sbobet)")
    for k in sorted(t2):
        print(t2[k].riga(k))


if __name__ == "__main__":
    main()
