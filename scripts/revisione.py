"""Revisione periodica del metodo sulle giocate reali (registro automatico Bet365 inviate su ntfy).

Serve a imparare dagli errori con i numeri, non con le impressioni:
  - rendimento totale, ultimi 7 e 30 giorni, per mercato (spread / Over-Under) e per tipo di campionato;
  - confronto con l'atteso del backtest (circa +11%): segnala se il vantaggio sembra sparito;
  - verifica alle quote di chiusura finali: quante giocate erano ancora valide al via, valore reale della quota
    presa, CLV su Bet365;
  - anomalie da correggere: giocate in attesa da troppo tempo, notifiche arrivate a partita iniziata.
Non cambia mai il metodo da sola: le proposte vanno verificate con un backtest (vedi CLAUDE.md).

Uso: python scripts/revisione.py [registro=data/registro.json]
"""
import json
import math
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from backtest_campionati import categoria  # noqa: E402

ATTESO = 0.11  # ROI atteso dal backtest ago-dic 2026 (Bet365 in ritardo)
PROFITTO = {"vinta": lambda q: q - 1, "mezza vinta": lambda q: (q - 1) / 2, "rimborsata": lambda q: 0.0,
            "mezza persa": lambda q: -0.5, "persa": lambda q: -1.0}


def stat(p):
    n = len(p)
    if n == 0:
        return n, None, None, 0.0
    m = sum(p) / n
    sd = statistics.pstdev(p) if n > 1 else 0
    se = sd / math.sqrt(n) if sd else None
    return n, m, se, sum(p)


def riga(nome, p):
    n, m, se, tot = stat(p)
    if not n:
        return f"  {nome:<28} nessuna giocata"
    t = f"t {m / se:+4.1f}" if se else ""
    return f"  {nome:<28} n={n:<4} ROI {m * 100:+6.1f}%  utile {tot:+6.2f}u  {t}"


def main():
    path = ROOT / (sys.argv[1] if len(sys.argv) > 1 else "data/registro.json")
    reg = [x for x in json.loads(path.read_text()) if "[NTFY BET365]" in (x.get("note") or "")]
    oggi = datetime.now(timezone.utc).date()
    chiuse = [x for x in reg if x["risultato"] in PROFITTO]
    for x in chiuse:
        x["_p"] = PROFITTO[x["risultato"]](x["quota"]) * x.get("stake", 1.0)
    print(f"REVISIONE DEL METODO - {oggi} - giocate Bet365 notificate: {len(reg)}, chiuse {len(chiuse)}")
    print("\nRendimento")
    print(riga("totale", [x["_p"] for x in chiuse]))
    for gg in (7, 30):
        lim = (oggi - timedelta(days=gg)).isoformat()
        print(riga(f"ultimi {gg} giorni", [x["_p"] for x in chiuse if x["data"] > lim]))
    print("\nPer mercato")
    for nome, cond in (("handicap asiatico", lambda x: x["mercato"] == "Handicap asiatico"),
                       ("Over/Under", lambda x: x["mercato"] != "Handicap asiatico")):
        print(riga(nome, [x["_p"] for x in chiuse if cond(x)]))
    print("\nPer tipo di campionato")
    cat = defaultdict(list)
    for x in chiuse:
        cat[categoria(x.get("campionato") or "", x.get("partita") or "")].append(x["_p"])
    for k in sorted(cat, key=lambda k: -len(cat[k])):
        print(riga(k, cat[k]))

    print("\nConfronto con l'atteso del backtest (+11%)")
    n, m, se, _ = stat([x["_p"] for x in chiuse])
    if n < 50 or not se:
        print(f"  campione ancora piccolo ({n} giocate): servono almeno 50-100 giocate per un giudizio")
    else:
        z_zero, z_att = m / se, (m - ATTESO) / se
        if z_zero <= -1.0 and n >= 100:
            print(f"  ALLARME: ROI {m * 100:+.1f}% su {n} giocate, sotto zero (t {z_zero:+.1f}). "
                  "Rifare subito la verifica sui mesi nuovi dell'archivio prima di continuare.")
        elif z_att <= -2.0:
            print(f"  ATTENZIONE: ROI {m * 100:+.1f}% nettamente sotto l'atteso (t {z_att:+.1f} rispetto a +11%). "
                  "Il vantaggio potrebbe essersi ridotto: controllare per mercato e categoria.")
        else:
            print(f"  in linea con l'atteso: ROI {m * 100:+.1f}% (t {z_zero:+.1f} rispetto a zero, {z_att:+.1f} rispetto a +11%)")

    ver = [x["verifica_chiusura"] for x in reg if x.get("verifica_chiusura")]
    print("\nVerifica alle quote di chiusura finali (notifica prima del via -> fischio d'inizio)")
    if ver:
        valide = sum(1 for v in ver if v["ancora_valida"])
        evs = [v["ev_quota_presa_pct"] for v in ver]
        clv = [v["clv_su_bet365_pct"] for v in ver if v.get("clv_su_bet365_pct") is not None]
        print(f"  ancora valide al via: {valide}/{len(ver)} ({valide / len(ver) * 100:.0f}%)")
        print(f"  valore medio della quota presa rispetto alla quota equa finale: {statistics.fmean(evs):+.1f}%")
        if clv:
            print(f"  CLV medio su Bet365 (quota presa contro chiusura Bet365): {statistics.fmean(clv):+.1f}% "
                  f"({sum(1 for c in clv if c > 0)} migliori, {sum(1 for c in clv if c < 0)} peggiori su {len(clv)})")
        if len(ver) >= 50 and valide / len(ver) < 0.8:
            print("  ATTENZIONE: piu' del 20% delle giocate perde valore prima del via: valutare una quota minima "
                  "piu' alta o un controllo piu' vicino al fischio d'inizio.")
    else:
        print("  nessuna giocata ancora verificata")

    print("\nAnomalie da correggere")
    anom = 0
    for x in reg:
        if x["risultato"] == "in attesa" and x["data"] < (oggi - timedelta(days=2)).isoformat():
            print(f"  in attesa da oltre 2 giorni: {x['data']} {x['partita']} {x['esito_giocato']} (cercare il risultato)")
            anom += 1
        if "partita iniziata" in (x.get("note") or ""):
            print(f"  notifica arrivata a partita iniziata: {x['data']} {x['partita']}")
            anom += 1
    if not anom:
        print("  nessuna")


if __name__ == "__main__":
    main()
