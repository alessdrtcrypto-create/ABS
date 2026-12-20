"""Backtest: rendimento di "Bet365 in ritardo" per tipo di campionato.

Categorie fissate prima di guardare i risultati (dal nome del campionato):
  giovanili  : U17-U23, Youth, Primavera, Junior, Reserve/Riserve, Academy, "II"/"B" team non distinguibili -> no
  femminili  : Women, Femenina/Femenil, Feminine, Frauen, Ladies, Damallsvenskan, "(W)" nel nome
  amichevoli : Friendly / Club Friendlies
  coppe      : Cup, Copa, Coppa, Pokal, Coupe, Taca, Trophy
  minori     : divisioni basse (Division 2-4, League Two, Liga 3, Tercera, Regional, Segunda RFEF, Lig2/3, Serie C/D,
               National League North/South, Isthmian, Southern, Northern Premier, Oberliga, Regionalliga, ...)
  principali : tutto il resto (prime e seconde divisioni nazionali)
Regola di adozione: una categoria si esclude solo se è negativa sia in agosto-settembre sia in ottobre-dicembre
con almeno 100 giocate per periodo.

Uso: python scripts/backtest_campionati.py <cartella_archivio con analisi/>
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
from backtest import profitto  # noqa: E402

PAT = [
    ("giovanili", r"\bU-?1[5-9]\b|\bU-?2[0-3]\b|youth|primavera|junior|juvenil|reserve|riserve|academy|\bu\d\d\b"),
    ("femminili", r"women|\(w\)|\bw\b|femen|femin|frauen|ladies|damallsvenskan|wsl|nwsl|frauen"),
    ("amichevoli", r"friendl"),
    ("coppe", r"\bcup\b|copa|coppa|pokal|coupe|taca|taça|trophy|shield"),
    ("minori", r"division (2|3|4|two|three|four)|league (two|1|2)\b|liga 3|3\. liga|tercera|regional|segunda (division )?rfef|"
               r"lig ?[23]|serie [cd]\b|national league|isthmian|southern|northern premier|oberliga|regionalliga|"
               r"\b(2nd|3rd|4th)\b|third|fourth|amateur|state league|npl|division 1|ykkonen|kakkonen|ettan|"
               r"landesliga|bezirksliga|1\. division|2\. division|liga ii|liga iii|segunda b"),
]


def categoria(camp: str, partita: str = "") -> str:
    t = f"{camp} {partita}".lower()
    for nome, p in PAT:
        if re.search(p, t):
            return nome
    return "principali"


def main():
    base = Path(sys.argv[1])
    acc = defaultdict(list)
    for fa in sorted((base / "analisi").glob("*.jsonl.gz")):
        per = "ago-set" if fa.name[:7] in ("2026-08", "2026-09") else "ott-dic"
        for l in gzip.open(fa, "rt"):
            r = json.loads(l)
            if not r.get("ris") or "cand" not in r:
                continue
            cat = categoria(r.get("campionato", ""), r.get("partita", ""))
            for c in r["cand"]:
                if c["esito"] in r["ritardo"] and c["book"] == "Bet365" and c["quota"] and c["f"] is not None \
                        and (c["ev"] or 0) > 0:
                    p = profitto(c["f"], c["quota"])
                    acc[(cat, per)].append(p)
                    acc[(cat, "tot")].append(p)
                    acc[("TUTTE", per)].append(p)
    for cat in ("TUTTE", "principali", "minori", "coppe", "giovanili", "femminili", "amichevoli"):
        riga = []
        for per in ("ago-set", "ott-dic", "tot"):
            v = acc.get((cat, per), [])
            if len(v) < 2:
                riga.append(f"{per}: n={len(v)}")
                continue
            m = sum(v) / len(v)
            t = m / (statistics.pstdev(v) / math.sqrt(len(v)))
            riga.append(f"{per}: n={len(v):<5} ROI {m * 100:+6.1f}% t {t:+4.1f}")
        print(f"  {cat:<11} " + " | ".join(riga))


if __name__ == "__main__":
    main()
