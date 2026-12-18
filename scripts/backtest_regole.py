"""Confronto tra le regole attuali e quelle proposte dopo il backtest di agosto-settembre.
Le regole proposte sono fissate PRIMA di guardare il periodo di verifica (ottobre-dicembre):
  - si conferma solo il primo "book in ritardo" (valore verificato a quota reale);
  - esclusi come book in ritardo Sbobet e 12bet (negativi in agosto-settembre);
  - niente pronostici "valore da verificare" (quota non visibile);
  - stake secondo l'EV: 1u sotto il 5%, 1.5u tra 5 e 10%, 2u dal 10%.
Uso: python scripts/backtest_regole.py <cartella_archivio> <dal> <al>"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backtest_rapporto import carica, famiglia, riga, stat  # noqa: E402

ESCLUSI = {"Sbobet", "12bet"}


def stake_ev(ev: float) -> float:
    return 2.0 if ev >= 10 else 1.5 if ev >= 5 else 1.0


def main() -> None:
    base, dal, al = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
    rows = carica(base, dal, al)
    print(f"Periodo {dal} - {al}: {len(rows)} partite\n")
    g = defaultdict(list)
    for r in rows:
        m = r["main"]
        q = m["quota"] or m["minima"]
        if m["fiducia"] in ("media", "alta") and m["f"] is not None and q:
            g["ATTUALI: conferme (fiducia media/alta)"].append((m["f"], q, 1.0))
            if q >= 1.40:
                g["ATTUALI: conferme con quota >= 1.40"].append((m["f"], q, 1.0))
            key = "verificato" if m["valore"] == "verificato" else "da verificare (quota minima, non reale)"
            g[f"  attuali - {key}"].append((m["f"], q, 1.0))
        cands = {c["esito"]: c for c in r["cand"]}
        lag = [cands[e] for e in r["ritardo"] if e in cands and cands[e]["quota"] and cands[e]["f"] is not None]
        for c in lag:
            g[f"  tutti i book in ritardo - {c['book']}"].append((c["f"], c["quota"], 1.0))
        ok = [c for c in lag if c["book"] not in ESCLUSI]
        if ok:
            c = ok[0]
            g["PROPOSTE: primo book in ritardo (no Sbobet/12bet), 1u"].append((c["f"], c["quota"], 1.0))
            g["PROPOSTE: idem con stake secondo EV"].append((c["f"], c["quota"], stake_ev(c["ev"] or 0)))
            g[f"  proposte - {famiglia(c)}"].append((c["f"], c["quota"], 1.0))
            g[f"  proposte - liquidita' {r['liq']}"].append((c["f"], c["quota"], 1.0))
            ev = c["ev"] or 0
            g[f"  proposte - EV {'2-5' if ev < 5 else '5-10' if ev < 10 else '10+'}%"].append((c["f"], c["quota"], 1.0))
    for k in sorted(g, key=lambda k: (k.startswith("  "), k)):
        print(riga(k, stat(g[k])))


if __name__ == "__main__":
    main()
