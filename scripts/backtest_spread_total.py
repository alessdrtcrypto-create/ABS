"""Backtest: spread e total line messi a confronto per dire se una partita è da Over o da Under.

Domanda: la combinazione tra quanto è favorita una squadra (spread dell'handicap asiatico) e la linea dei gol
(total) indica partite in cui il mercato sbaglia il prezzo di Over/Under? Solo Over/Under: niente pareggi o NoGoal.

Misure alla chiusura (tutti i book tranne Avg; Crown è un clone di 188bet e conta una volta):
  - S = supremazia attesa del favorito in gol, dallo spread: |-linea_casa + 4.5 * (prob. equa casa - 0.5)|,
    mediana tra i book;
  - T = linea Over/Under principale (quella di Sbobet, se manca la più quotata);
  - p = probabilità equa dell'Over sulla linea T (mediana tra i book, margine tolto);
  - quote: miglior quota tra i book su T, e quota Bet365 su T.

Fasce fissate prima di guardare i dati:
  favorito: equilibrata S < 0.25 | leggero 0.25-0.75 | netto 0.75-1.25 | forte >= 1.25
  gol:      linea bassa T <= 2.25 | media 2.5-2.75 | alta T >= 3.0
  + rapporto S/T (quota della linea gol "spiegata" dal favorito): < 0.15 | 0.15-0.35 | >= 0.35

Test 1: per ogni fascia, ROI di Over e di Under alla quota equa (misura pura dell'errore di prezzo, senza margine)
  e alla miglior quota di chiusura (quello che si incassa davvero).
Test 2: modello ABS (gol attesi delle due squadre stimati da spread + total di tutti i book, Poisson):
  si gioca Over o Under sulla linea T quando il valore atteso alla miglior quota supera +2% / +5%.

Regola di adozione (prima della verifica): una fascia o una soglia del modello si adotta solo se in
agosto-settembre ha ROI alla miglior quota >= +3% con t >= 2 e almeno 150 giocate, e poi in ottobre-dicembre
resta positiva con t >= 1.5.

Uso: python scripts/backtest_spread_total.py <cartella_archivio> [AAAA-MM-GG_da] [AAAA-MM-GG_a]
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
from abs_analyzer.poisson import score_matrix  # noqa: E402

CLONI = {"crown"}


def _fair2(a, b):
    if not a or not b or a <= 1 or b <= 1:
        return None
    return (1 / a) / (1 / a + 1 / b)


def _q(snap):
    for q in snap.get("quotes", []):
        bk = str(q.get("bookmaker", "")).lower()
        if q.get("period", "FT") == "FT" and not bk.startswith("avg") and bk not in CLONI:
            yield q


def misure(snap):
    sup = []
    ou = []
    for q in _q(snap):
        if q["market"] == "AH" and q.get("cur_line") is not None:
            p = _fair2(q.get("cur_a"), q.get("cur_b"))
            if p is not None:
                sup.append(-q["cur_line"] + 4.5 * (p - 0.5))
        elif q["market"] == "OU" and q.get("cur_line") is not None and q.get("cur_a") and q.get("cur_b"):
            ou.append(q)
    if not sup or not ou:
        return None
    sb = [q for q in ou if q["bookmaker"] == "Sbobet"]
    if sb:
        T = sb[0]["cur_line"]
    else:
        cnt = defaultdict(int)
        for q in ou:
            cnt[q["cur_line"]] += 1
        T = max(cnt, key=cnt.get)
    same = [q for q in ou if q["cur_line"] == T]
    ps = [p for p in (_fair2(q["cur_a"], q["cur_b"]) for q in same) if p is not None]
    if not ps:
        return None
    b365 = [q for q in same if q["bookmaker"] == "Bet365"]
    return {"S": statistics.median(sup), "T": T, "p": statistics.median(ps),
            "best_o": max(q["cur_a"] for q in same), "best_u": max(q["cur_b"] for q in same),
            "b365": (b365[0]["cur_a"], b365[0]["cur_b"]) if b365 else None}


def fascia_s(s):
    s = abs(s)
    return "equilibrata (<0.25)" if s < 0.25 else "leggero (0.25-0.75)" if s < 0.75 else \
        "netto (0.75-1.25)" if s < 1.25 else "forte (>=1.25)"


def fascia_t(t):
    return "bassa (<=2.25)" if t <= 2.25 else "media (2.5-2.75)" if t < 3.0 else "alta (>=3)"


def fascia_r(s, t):
    r = abs(s) / t if t else 0
    return "S/T <0.15" if r < 0.15 else "S/T 0.15-0.35" if r < 0.35 else "S/T >=0.35"


def ev_modello(lam, T, q_over, q_under, gh_max=10):
    """Valore atteso (in unità) di Over e Under sulla linea T alle quote date, dal modello Poisson."""
    m = score_matrix(lam[0], lam[1], lam[2] if len(lam) > 2 else 0.0)
    eo = eu = 0.0
    for i, row in enumerate(m):
        for j, pr in enumerate(row):
            if pr < 1e-12:
                continue
            fo = esito_frazione(f"Over {T}", i, j, 0, 0)
            fu = esito_frazione(f"Under {T}", i, j, 0, 0)
            eo += pr * profitto(fo, q_over)
            eu += pr * profitto(fu, q_under)
    return eo, eu


class Acc:
    def __init__(self):
        self.p = []

    def add(self, v):
        self.p.append(v)

    def stat(self):
        n = len(self.p)
        if n < 2:
            return n, 0.0, 0.0
        m = sum(self.p) / n
        sd = statistics.pstdev(self.p)
        return n, m, (m / (sd / math.sqrt(n)) if sd else 0.0)


def riga(nome, a_eq_o, a_eq_u, a_o, a_u):
    n, eo, _ = a_eq_o.stat()
    _, eu, _ = a_eq_u.stat()
    _, bo, to = a_o.stat()
    _, bu, tu = a_u.stat()
    return (f"  {nome:<34} n={n:<6} equa: Over {eo * 100:+5.1f}% Under {eu * 100:+5.1f}% | "
            f"miglior quota: Over {bo * 100:+5.1f}% (t {to:+4.1f})  Under {bu * 100:+5.1f}% (t {tu:+4.1f})")


def main():
    base = Path(sys.argv[1])
    da = sys.argv[2] if len(sys.argv) > 2 else "0000"
    a = sys.argv[3] if len(sys.argv) > 3 else "9999"
    cell = defaultdict(lambda: [Acc(), Acc(), Acc(), Acc()])
    mod = defaultdict(Acc)
    for fd in sorted((base / "dati").glob("*.jsonl.gz")):
        d = fd.name[:10]
        if not (da <= d <= a):
            continue
        lams = {}
        fa = base / "analisi" / fd.name
        if fa.exists():
            for l in gzip.open(fa, "rt"):
                r = json.loads(l)
                if r.get("lam"):
                    lams[r["id"]] = r["lam"]
        for l in gzip.open(fd, "rt"):
            r = json.loads(l)
            res = r.get("risultato") or {}
            if res.get("gh") is None:
                continue
            m = misure(r["snapshot"])
            if not m:
                continue
            gh, ga = res["gh"], res["ga"]
            fo = esito_frazione(f"Over {m['T']}", gh, ga, 0, 0)
            fu = esito_frazione(f"Under {m['T']}", gh, ga, 0, 0)
            if fo is None:
                continue
            p = m["p"]
            keys = ["TUTTE", "fav " + fascia_s(m["S"]), "gol " + fascia_t(m["T"]), fascia_r(m["S"], m["T"]),
                    f"{fascia_s(m['S'])[:6]} x {fascia_t(m['T'])[:5]}"]
            for k in keys:
                c = cell[k]
                c[0].add(profitto(fo, 1 / p))
                c[1].add(profitto(fu, 1 / (1 - p)))
                c[2].add(profitto(fo, m["best_o"]))
                c[3].add(profitto(fu, m["best_u"]))
            lam = lams.get(r["id"])
            if lam:
                eo, eu = ev_modello(lam, m["T"], m["best_o"], m["best_u"])
                for soglia in (0.02, 0.05):
                    if eo >= soglia and eo >= eu:
                        mod[f"modello EV >= {soglia:.0%}: Over"].add(profitto(fo, m["best_o"]))
                        mod[f"modello EV >= {soglia:.0%}: tutte"].add(profitto(fo, m["best_o"]))
                    elif eu >= soglia:
                        mod[f"modello EV >= {soglia:.0%}: Under"].add(profitto(fu, m["best_u"]))
                        mod[f"modello EV >= {soglia:.0%}: tutte"].add(profitto(fu, m["best_u"]))
                if m["b365"]:
                    eo3, eu3 = ev_modello(lam, m["T"], *m["b365"])
                    if eo3 >= 0.02 and eo3 >= eu3:
                        mod["modello EV >= 2% su Bet365"].add(profitto(fo, m["b365"][0]))
                    elif eu3 >= 0.02:
                        mod["modello EV >= 2% su Bet365"].add(profitto(fu, m["b365"][1]))
    print(f"Periodo {da} - {a}")
    print("TEST 1 - Over/Under sulla linea principale, per fascia di spread e di total")
    gruppi = [["TUTTE"], sorted(k for k in cell if k.startswith("fav ")), sorted(k for k in cell if k.startswith("gol ")),
              sorted(k for k in cell if k.startswith("S/T")), sorted(k for k in cell if " x " in k)]
    for g in gruppi:
        for k in g:
            print(riga(k, *cell[k]))
        print()
    print("TEST 2 - modello ABS (spread + total -> gol attesi) contro la miglior quota Over/Under di chiusura")
    for k in sorted(mod):
        n, mm, t = mod[k].stat()
        print(f"  {k:<34} n={n:<6} ROI {mm * 100:+6.1f}%  t {t:+5.1f}")


if __name__ == "__main__":
    main()
