"""Rapporto del backtest: legge <cartella>/analisi/*.jsonl.gz prodotti da scripts/backtest.py e misura
1) calibrazione delle probabilita' del modello (e confronto con il mercato sulle linee principali);
2) resa delle regole attuali (pronostico principale, fiducia, soglia quota);
3) valore reale: candidati con quota reale dei book, per fascia di EV, e "book in ritardo";
4) contenuto informativo dei movimenti (segnale gol e risultato) oltre la quota di chiusura;
5) campionati per liquidita'.
Uso: python scripts/backtest_rapporto.py <cartella_archivio> [dal AAAA-MM-GG] [al AAAA-MM-GG]"""
import gzip
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from backtest import esito_frazione, profitto  # noqa: E402


def carica(base: Path, dal: str = "", al: str = "9999") -> list[dict]:
    rows = []
    for f in sorted((base / "analisi").glob("*.jsonl.gz")):
        d = f.name[:10]
        if dal <= d <= al:
            rows += [x for x in map(json.loads, gzip.open(f, "rt", encoding="utf-8")) if "errore" not in x]
    return rows


def famiglia(c: dict) -> str:
    e = c["esito"]
    if c["mercato"] == "Under/Over":
        return "Over/Under"
    if c["mercato"] == "Handicap asiatico":
        return "Handicap asiatico"
    if e in ("1", "X", "2"):
        return "1X2"
    if e in ("1X", "X2", "12"):
        return "Doppia chance"
    if e in ("Goal", "NoGoal"):
        return "Goal/NoGoal"
    if "tempo" in e:
        return "Gol per tempo"
    return c["mercato"]


def punteggio(f: float) -> float:
    """Frazione vinta -> 'quanto e' stata vinta' in [0,1] (mezza vinta 0.75, rimborso 0.5, mezza persa 0.25)."""
    return (f + 1) / 2


def stat(bets: list[tuple[float, float, float]]) -> dict:
    """bets = [(frazione, quota, stake)] -> giocate, % vinte, profitto, ROI e t del ROI."""
    if not bets:
        return {"n": 0}
    prof = [profitto(f, q) * s for f, q, s in bets]
    stake = sum(s for _, _, s in bets)
    roi = sum(prof) / stake * 100
    sd = statistics.pstdev(prof) if len(prof) > 1 else 0
    t = (sum(prof) / len(prof)) / (sd / math.sqrt(len(prof))) if sd else 0
    return {"n": len(bets), "vinte_pct": round(100 * sum(f > 0 for f, _, _ in bets) / len(bets), 1),
            "perse_pct": round(100 * sum(f < 0 for f, _, _ in bets) / len(bets), 1),
            "quota_media": round(statistics.mean(q for _, q, _ in bets), 3), "profitto": round(sum(prof), 2),
            "roi_pct": round(roi, 2), "t": round(t, 2)}


def riga(nome: str, s: dict) -> str:
    if not s.get("n"):
        return f"  {nome:<44} -"
    return (f"  {nome:<44} n={s['n']:>6}  vinte {s['vinte_pct']:>5}%  quota {s['quota_media']:>5}  "
            f"profitto {s['profitto']:>+9.2f}u  ROI {s['roi_pct']:>+6.2f}%  t={s['t']:>+5.2f}")


# ------------------------------------------------------------------ mercato (quote di chiusura, senza margine)
def linea_consenso(lst: list[dict]):
    lines = [q["cur_line"] for q in lst if q.get("cur_line") is not None and q.get("cur_a") and q.get("cur_b")]
    return Counter(lines).most_common(1)[0][0] if lines else None


def prob_mercato(lst: list[dict], line, chiusura: bool = True):
    """Probabilita' senza margine del lato 'a' (over / casa) sulla linea data, media tra i book; e quote massime."""
    k = "cur" if chiusura else "open"
    ps, qa, qb = [], [], []
    for q in lst:
        if q.get(f"{k}_line") == line and q.get(f"{k}_a") and q.get(f"{k}_b"):
            a, b = 1 / q[f"{k}_a"], 1 / q[f"{k}_b"]
            ps.append(a / (a + b))
            qa.append(q[f"{k}_a"])
            qb.append(q[f"{k}_b"])
    if not ps:
        return None
    return statistics.mean(ps), max(qa), max(qb)


def prob_modello(esito: str, lam) -> float | None:
    """Punteggio atteso (0-1, rimborsi = 0.5) dell'esito secondo il modello, su qualsiasi linea."""
    if not lam or lam[0] is None or lam[1] is None:
        return None
    from abs_analyzer.poisson import score_matrix
    m = score_matrix(lam[0], lam[1], lam[2] or 0.0)
    tot, acc = 0.0, 0.0
    for i, row in enumerate(m):
        for j, p in enumerate(row):
            f = esito_frazione(esito, i, j, 0, 0)
            if f is None:
                return None
            acc += p * punteggio(f)
            tot += p
    return acc / tot if tot else None


def main() -> None:
    base = Path(sys.argv[1])
    rows = carica(base, *(sys.argv[2:4]))
    if not rows:
        print("nessuna partita analizzata")
        return
    date = sorted(r["data"][:10] for r in rows)
    print(f"BACKTEST su {len(rows)} partite dal {date[0]} al {date[-1]} (quote di chiusura, come la conferma al via)\n")

    # 1) calibrazione
    print("1) CALIBRAZIONE: probabilita' del modello contro frequenza reale (tutti i candidati)")
    fasce = [(50, 60), (60, 70), (70, 80), (80, 90), (90, 101)]
    cal = defaultdict(lambda: defaultdict(list))
    for r in rows:
        for c in r["cand"]:
            if c["f"] is None or c["mercato"] == "ACX":
                continue
            for lo, hi in fasce:
                if lo <= c["prob"] < hi:
                    cal[famiglia(c)][(lo, hi)].append((c["prob"] / 100, punteggio(c["f"])))
    for fam in sorted(cal):
        parts = []
        for k in fasce:
            v = cal[fam].get(k)
            if v and len(v) >= 30:
                parts.append(f"{k[0]}-{min(k[1], 100)}%: stima {100 * statistics.mean(p for p, _ in v):.1f} "
                             f"reale {100 * statistics.mean(s for _, s in v):.1f} (n={len(v)})")
        print(f"  {fam}: " + " | ".join(parts))

    # confronto modello vs mercato sulle linee principali (Brier: piu' basso = migliore)
    sys.path.insert(0, str(ROOT))
    print("\n   Modello contro mercato sulla linea principale (errore di Brier, piu' basso = migliore):")
    for mk, lato in (("OU", "Over"), ("AH", "Casa")):
        bm, bk, n = 0.0, 0.0, 0
        for r in rows:
            line = linea_consenso(r["mkt"][mk])
            pm = prob_mercato(r["mkt"][mk], line) if line is not None else None
            if not pm:
                continue
            esito = f"Over {line}" if mk == "OU" else f"Casa {line:+.2f}"
            f = esito_frazione(esito, *r["ris"])
            pmod = prob_modello(esito, r.get("lam"))
            if f is None or pmod is None:
                continue
            y = punteggio(f)
            bm += (pmod - y) ** 2
            bk += (pm[0] - y) ** 2
            n += 1
        if n:
            print(f"   {lato} linea principale: modello {bm / n:.4f}  mercato {bk / n:.4f}  (n={n})")

    # 2) regole attuali
    print("\n2) REGOLE ATTUALI: pronostico principale (quota reale se visibile, altrimenti quota minima indicata)")
    def q_main(m):
        return m["quota"] or m["minima"]
    sel = defaultdict(list)
    for r in rows:
        m = r["main"]
        if m["f"] is None or not q_main(m):
            continue
        b = (m["f"], q_main(m), 1.0)
        sel["tutti i pronostici principali"].append(b)
        sel[f"fiducia {m['fiducia']}"].append(b)
        if m["fiducia"] in ("media", "alta"):
            sel["CONFERME (fiducia media/alta)"].append(b)
            if q_main(m) >= 1.40:
                sel["CONFERME con quota >= 1.40"].append(b)
            sel[f"  conferme - {famiglia(m)}"].append(b)
            sel[f"  conferme - valore {m['valore']}"].append(b)
            sel[f"  conferme - liquidita' {r['liq']}"].append(b)
    for k in sorted(sel, key=lambda k: (not k.startswith("tutti"), k.startswith("  "), k)):
        print(riga(k, stat(sel[k])))
    top = Counter(r["main"]["esito"] for r in rows if r["main"]["fiducia"] in ("media", "alta"))
    print("   esiti piu' frequenti tra le conferme:", ", ".join(f"{e} ({n})" for e, n in top.most_common(6)))

    # 3) valore reale
    print("\n3) VALORE REALE: candidati con quota reale di chiusura (miglior book), per fascia di EV dichiarato")
    ev_f = [(-99, 0), (0, 2), (2, 5), (5, 10), (10, 999)]
    vb = defaultdict(list)
    for r in rows:
        for c in r["cand"]:
            if c["f"] is None or not c["quota"] or c["ev"] is None or c["mercato"] == "ACX":
                continue
            for lo, hi in ev_f:
                if lo <= c["ev"] < hi:
                    vb[(famiglia(c), lo)].append((c["f"], c["quota"], 1.0))
                    vb[("TUTTI", lo)].append((c["f"], c["quota"], 1.0))
        for c in r["cand"]:
            if c["esito"] in r["ritardo"] and c["quota"] and c["f"] is not None:
                vb[("BOOK IN RITARDO", 0)].append((c["f"], c["quota"], 1.0))
                if c["esito"] == r["ritardo"][0]:
                    vb[("BOOK IN RITARDO (solo il primo)", 0)].append((c["f"], c["quota"], 1.0))
    for (fam, lo), b in sorted(vb.items(), key=lambda kv: (kv[0][0] != "TUTTI", kv[0][0], kv[0][1])):
        nome = fam if fam.startswith("BOOK") else f"{fam} EV {lo if lo > -99 else '<0'}{'' if lo == -99 else '+'}%"
        print(riga(nome, stat(b)))

    # 4) i movimenti contengono informazione oltre la chiusura?
    print("\n4) MOVIMENTI: il segnale predice il risultato meglio della quota di chiusura?")
    print("   (scarto = frequenza reale dell'esito Over/Casa - probabilita' di mercato senza margine: con segnale negativo")
    print("    il segnale ha ragione se lo scarto e' negativo, con segnale positivo se e' positivo)")
    for mk, key, lato in (("OU", "g", "Over"), ("AH", "s", "Casa")):
        b = defaultdict(list)
        for r in rows:
            line = linea_consenso(r["mkt"][mk])
            pm = prob_mercato(r["mkt"][mk], line) if line is not None else None
            if not pm or r.get(key) is None:
                continue
            esito = f"Over {line}" if mk == "OU" else f"Casa {line:+.2f}"
            f = esito_frazione(esito, *r["ris"])
            if f is None or f == 0:
                continue
            v = r[key]
            fascia = "<-0.5" if v < -0.5 else "-0.5/-0.2" if v < -0.2 else "-0.2/0.2" if v <= 0.2 else "0.2/0.5" if v <= 0.5 else ">0.5"
            b[fascia].append((punteggio(f) - pm[0], f, pm[1], pm[2]))
        print(f"   {lato} sulla linea principale per fascia di segnale {'gol' if key == 'g' else 'risultato'}:")
        for fascia in ("<-0.5", "-0.5/-0.2", "-0.2/0.2", "0.2/0.5", ">0.5"):
            v = b.get(fascia, [])
            if not v:
                continue
            sc = statistics.mean(x[0] for x in v)
            se = statistics.pstdev(x[0] for x in v) / math.sqrt(len(v))
            # giocata nella direzione del segnale alla quota massima di chiusura
            if fascia.startswith("<") or fascia.startswith("-0.5"):
                s_ = stat([(-x[1], x[3], 1.0) for x in v])
                lab = "Under" if key == "g" else "Ospite"
            else:
                s_ = stat([(x[1], x[2], 1.0) for x in v])
                lab = "Over" if key == "g" else "Casa"
            print(f"     {fascia:>10}: n={len(v):>6} scarto {100 * sc:+.2f} punti (±{100 * se:.2f})"
                  f"  | giocando {lab} alla quota max: ROI {s_.get('roi_pct', 0):+.2f}% t={s_.get('t', 0):+.2f}")

    # 5) campionati
    print("\n5) CONFERME PER CAMPIONATO (almeno 25 conferme), ordinate per ROI")
    per = defaultdict(list)
    for r in rows:
        m = r["main"]
        if m["fiducia"] in ("media", "alta") and m["f"] is not None and q_main(m):
            per[r["campionato"]].append((m["f"], q_main(m), 1.0))
    lst = sorted(((k, stat(v)) for k, v in per.items() if len(v) >= 25), key=lambda kv: -kv[1]["roi_pct"])
    for k, s in lst[:8] + ([("...", {"n": 0})] if len(lst) > 16 else []) + lst[-8:]:
        print(riga(k[:44], s))


if __name__ == "__main__":
    main()
