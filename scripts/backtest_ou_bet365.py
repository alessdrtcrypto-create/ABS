"""Backtest: "Bet365 in ritardo" esteso alla total line (Over/Under su tutte le linee, anche asiatiche .25/.75/.0).

Oggi i candidati Over/Under del pronostico a regole esistono solo per Over 1.5, Over 2.5, Under 2.5 e Under 3.5,
mentre l'handicap asiatico è valutato su tutte le linee: per questo i segnali Bet365 sono quasi tutti sullo spread.

Ricostruzione (stessi criteri del motore, dal modello salvato nell'archivio):
  - gol attesi casa/ospite e rho del modello (spread + total di tutti i book);
  - per ogni quota OU di chiusura di ogni book: quota equa = 1 + B/A (A, B = quote di vincita/perdita con rimborsi
    e mezze), EV = A*(quota-1) - B;
  - candidato "book in ritardo" se il book ha la miglior quota per (lato, linea), EV >= 1.5%, probabilità
    equivalente >= 35% e coerenza col segnale gol >= 0 (Over con segnale gol >= 0, Under con segnale <= 0);
  - giocata Bet365 = candidato il cui miglior book è Bet365 con EV > 0.
Controllo di fedeltà: la stessa ricostruzione sull'handicap asiatico deve ritrovare le giocate Bet365 AH salvate.

Regola di adozione fissata prima: si estende alla total line se le giocate OU Bet365 nuove (linee non coperte
oggi) sono positive in agosto-settembre e restano positive in ottobre-dicembre (ROI > 0 in entrambi, t >= 1.5
sull'insieme).

Uso: python scripts/backtest_ou_bet365.py <cartella_archivio>
"""
from __future__ import annotations

import gzip
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from backtest import esito_frazione, profitto  # noqa: E402
from abs_analyzer.poisson import ah_home_shares, ou_over_shares, score_matrix  # noqa: E402

GIA_COPERTI = {"Over 1.5", "Over 2.5", "Under 2.5", "Under 3.5"}


def cand_bet365(snap, lam, g, s):
    m = score_matrix(lam[0], lam[1], rho=lam[2] or 0.0)
    best = {}
    for q in snap.get("quotes", []):
        bk = str(q.get("bookmaker", ""))
        if q.get("period") != "FT" or bk.lower().startswith("avg") or q.get("cur_line") is None:
            continue
        if not q.get("cur_a") or not q.get("cur_b"):
            continue
        L = q["cur_line"]
        if q["market"] == "OU":
            A, B = ou_over_shares(m, L)
            sides = [(f"Over {L:g}", q["cur_a"], A, B, 1.0, "OU"), (f"Under {L:g}", q["cur_b"], B, A, -1.0, "OU")]
        elif q["market"] == "AH":
            A, B = ah_home_shares(m, L)
            sides = [(f"Casa {L:+.2f}", q["cur_a"], A, B, 1.0, "AH"), (f"Ospite {-L:+.2f}", q["cur_b"], B, A, -1.0, "AH")]
        else:
            continue
        for es, o, a_, b_, tilt, mk in sides:
            if es not in best or o > best[es]["q"]:
                best[es] = {"q": o, "book": bk, "A": a_, "B": b_, "tilt": tilt, "mk": mk}
    out = []
    for es, c in best.items():
        if c["book"] != "Bet365" or not c["A"]:
            continue
        ev = c["A"] * (c["q"] - 1) - c["B"]
        fair = 1 + c["B"] / c["A"]
        coh = c["tilt"] * (g if c["mk"] == "OU" else s)
        if ev * 100 >= 1.5 and 1 / fair >= 0.35 and coh >= 0:
            out.append((c["mk"], es, c["q"], ev))
    return out


class Acc:
    def __init__(self):
        self.p = []

    def riga(self, nome):
        n = len(self.p)
        if n < 2:
            return f"  {nome:<52} n={n}"
        mm = sum(self.p) / n
        sd = statistics.pstdev(self.p)
        t = mm / (sd / math.sqrt(n)) if sd else 0
        return f"  {nome:<52} n={n:<5} ROI {mm * 100:+6.1f}%  t {t:+5.1f}  utile {sum(self.p):+7.1f}u"


def main():
    base = Path(sys.argv[1])
    acc = defaultdict(Acc)
    fedelta = defaultdict(int)
    for fa in sorted((base / "analisi").glob("*.jsonl.gz")):
        per = "ago-set" if fa.name[:7] in ("2026-08", "2026-09") else "ott-dic"
        snaps = {json.loads(l)["id"]: json.loads(l)["snapshot"] for l in gzip.open(base / "dati" / fa.name, "rt")}
        for l in gzip.open(fa, "rt"):
            r = json.loads(l)
            snap = snaps.get(r["id"])
            if not snap or not r.get("lam") or not r.get("ris") or r["lam"][0] is None:
                continue
            gh, ga, ghh, gah = r["ris"]
            salvate_ah = {c["esito"].replace(" (handicap asiatico)", "") for c in r["cand"]
                          if c["esito"] in r["ritardo"] and c["book"] == "Bet365" and (c["ev"] or 0) > 0
                          and c["mercato"] == "Handicap asiatico"}
            nuove = cand_bet365(snap, r["lam"], r["g"] or 0.0, r["s"] or 0.0)
            ric_ah = {es for mk, es, q, ev in nuove if mk == "AH"}
            fedelta["AH salvate"] += len(salvate_ah)
            fedelta["AH ritrovate"] += len(salvate_ah & ric_ah)
            fedelta["AH in più"] += len(ric_ah - salvate_ah)
            for mk, es, q, ev in nuove:
                if mk != "OU":
                    continue
                f = esito_frazione(es, gh, ga, ghh, gah)
                if f is None:
                    continue
                p = profitto(f, q)
                tipo = "già coperte oggi (1.5/2.5/3.5)" if es in GIA_COPERTI else "NUOVE linee"
                for k in (f"{per} | OU Bet365 tutte", f"{per} | OU Bet365 {tipo}",
                          f"{per} | OU Bet365 {es.split()[0]}", f"tot | OU Bet365 {tipo}"):
                    acc[k].p.append(p)
                lin = es.split()[1]
                kind = "linea .25/.75" if lin.endswith((".25", ".75")) else ("linea intera" if lin.endswith(("0", ".0")) and "." not in lin or lin.endswith(".0") else "linea .5")
                acc[f"{per} | OU Bet365 {kind}"].p.append(p)
                acc[f"{per} | EV {'>=5%' if ev >= 0.05 else '1.5-5%'}"].p.append(p)
    print("Controllo di fedeltà sull'handicap asiatico:", dict(fedelta))
    for k in sorted(acc):
        print(acc[k].riga(k))


if __name__ == "__main__":
    main()
