"""Backtest: Sbobet come riferimento per i ritardi di Bet365.

Per ogni giocata "Bet365 in ritardo" del metodo attuale (quota equa = consenso di tutti i book) si guarda anche la
quota equa di Sbobet sulla stessa linea (margine tolto):
  - CONFERMATA DA SBOBET: Bet365 paga sopra anche la quota equa di Sbobet;
  - NON CONFERMATA: Bet365 paga sotto la quota equa di Sbobet;
  - SBOBET SU ALTRA LINEA: Sbobet non quota quella linea (nessun confronto diretto).
In più, la variante "solo Sbobet": Bet365 sopra la quota equa di Sbobet di almeno l'1.5% (stessa linea), senza
guardare il consenso.
Regola fissata prima: il filtro Sbobet si adotta solo se le NON CONFERMATE sono negative (o nettamente peggiori)
in entrambi i periodi e le CONFERMATE migliori del metodo attuale in entrambi.

Uso: python scripts/backtest_sbobet_riferimento.py <cartella_archivio>
"""
import gzip
import json
import math
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest import esito_frazione, profitto  # noqa: E402


def fair_sbobet(mkt, esito):
    m = re.match(r"(Casa|Ospite|Over|Under) ([+-]?[\d.]+)", esito)
    if not m:
        return "n.d."
    lato, x = m.group(1), float(m.group(2))
    mk = "AH" if lato in ("Casa", "Ospite") else "OU"
    linea = (x if lato == "Casa" else -x) if mk == "AH" else x
    for q in mkt.get(mk, []):
        if q["bookmaker"] == "Sbobet" and q.get("cur_line") is not None and q.get("cur_a") and q.get("cur_b"):
            if abs(q["cur_line"] - linea) > 1e-9:
                return "altra linea"
            ia, ib = 1 / q["cur_a"], 1 / q["cur_b"]
            p = ia / (ia + ib) if lato in ("Casa", "Over") else ib / (ia + ib)
            return 1 / p
    return "n.d."


def riga(nome, v):
    if len(v) < 2:
        return f"  {nome:<44} n={len(v)}"
    m = sum(v) / len(v)
    t = m / (statistics.pstdev(v) / math.sqrt(len(v)))
    return f"  {nome:<44} n={len(v):<5} ROI {m * 100:+6.1f}%  t {t:+4.1f}"


def main():
    base = Path(sys.argv[1])
    acc = defaultdict(list)
    for fa in sorted((base / "analisi").glob("*.jsonl.gz")):
        per = "ago-set" if fa.name[:7] in ("2026-08", "2026-09") else "ott-dic"
        for l in gzip.open(fa, "rt"):
            r = json.loads(l)
            if not r.get("ris") or "mkt" not in r:
                continue
            gh, ga, ghh, gah = r["ris"]
            # metodo attuale
            for c in r["cand"]:
                if c["esito"] in r["ritardo"] and c["book"] == "Bet365" and c["quota"] and c["f"] is not None \
                        and (c["ev"] or 0) > 0:
                    p = profitto(c["f"], c["quota"])
                    es = c["esito"].replace(" (handicap asiatico)", "")
                    fs = fair_sbobet(r["mkt"], es)
                    acc[(per, "metodo attuale (consenso)")].append(p)
                    if isinstance(fs, float):
                        k = "  confermata da Sbobet" if c["quota"] > fs else "  NON confermata da Sbobet"
                    else:
                        k = "  Sbobet su altra linea / assente"
                    acc[(per, k)].append(p)
            # variante solo Sbobet: Bet365 >= 1.5% sopra la equa Sbobet sulla stessa linea
            for mk in ("AH", "OU"):
                for q in r["mkt"].get(mk, []):
                    if q["bookmaker"] != "Bet365" or q.get("cur_line") is None or not q.get("cur_a") or not q.get("cur_b"):
                        continue
                    L = q["cur_line"]
                    for lato, quota in ((("Casa", L) if mk == "AH" else ("Over", L)), q["cur_a"]), \
                                       ((("Ospite", -L) if mk == "AH" else ("Under", L)), q["cur_b"]):
                        es = f"{lato[0]} {lato[1]:+.2f}" if mk == "AH" else f"{lato[0]} {lato[1]:g}"
                        fs = fair_sbobet(r["mkt"], es)
                        if isinstance(fs, float) and quota >= fs * 1.015:
                            f = esito_frazione(es, gh, ga, ghh, gah)
                            if f is not None:
                                acc[(per, "variante SOLO SBOBET (>=1.5% sopra)")].append(profitto(f, quota))
    for per in ("ago-set", "ott-dic"):
        print(per)
        for k in ("metodo attuale (consenso)", "  confermata da Sbobet", "  NON confermata da Sbobet",
                  "  Sbobet su altra linea / assente", "variante SOLO SBOBET (>=1.5% sopra)"):
            print(riga(k, acc[(per, k)]))


if __name__ == "__main__":
    main()
