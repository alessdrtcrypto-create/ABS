"""Controlli di coerenza sui dati letti dallo screenshot, per intercettare errori di lettura."""
from __future__ import annotations

import statistics

from .odds import payout_pct
from .schemas import MatchSnapshot
from .trends import is_average_name


def validate(snap: MatchSnapshot) -> dict:
    errors, warnings, ok = [], [], []
    books = [q for q in snap.quotes if not is_average_name(q.bookmaker)]
    avg = [q for q in snap.quotes if is_average_name(q.bookmaker)]

    # 1) linee multiple di 0.25 e quote plausibili
    for q in books:
        for side in ("open", "cur"):
            line = getattr(q, f"{side}_line")
            if q.market in ("AH", "OU") and line is not None and abs(line * 4 - round(line * 4)) > 1e-6:
                errors.append(f"{q.bookmaker} {q.market} {side.upper()}: linea {line} non multipla di 0.25")
            if q.market == "OU" and line is not None and not 0.5 <= line <= 7:
                errors.append(f"{q.bookmaker} OU {side.upper()}: total line {line} fuori scala")
            vals = [getattr(q, f"{side}_a"), getattr(q, f"{side}_b")] + ([getattr(q, f"{side}_draw")] if q.market == "1X2" else [])
            if snap.odds_format == "decimal" and any(v is not None and not 1.01 <= v <= 40 for v in vals):
                errors.append(f"{q.bookmaker} {q.market} {side.upper()}: quota fuori scala {vals}")
            if all(v is not None for v in vals) and snap.odds_format == "decimal":
                pay = payout_pct(vals)
                lo, hi = (80, 99.5) if q.market == "1X2" else (85, 99.8)
                if pay is not None and not lo <= pay <= hi:
                    errors.append(f"{q.bookmaker} {q.market} {side.upper()}: payout {pay:.1f}% implausibile -> quote {vals} da ricontrollare")
                elif pay is not None and q.market != "1X2" and pay < 90:
                    warnings.append(f"{q.bookmaker} {q.market} {side.upper()}: payout basso {pay:.1f}% (margine alto) -> verifica {vals}")
                elif pay is not None and q.market == "1X2" and pay > 98:
                    warnings.append(f"{q.bookmaker} 1X2 {side.upper()}: payout {pay:.1f}% molto alto, ricontrolla {vals}")

    # 2) quote dei book vs riga Avg (controllo incrociato forte)
    fields = [("open_a", "OP a"), ("open_b", "OP b"), ("cur_a", "CU a"), ("cur_b", "CU b"), ("open_draw", "OP X"), ("cur_draw", "CU X")]
    for a in avg:
        same = [q for q in books if q.market == a.market and q.period == a.period]
        if a.market in ("AH", "OU"):
            lines = {(q.open_line, q.cur_line) for q in same}
            if len(lines) > 1:
                ok.append(f"{a.market}: linee diverse tra i book, la riga Avg di AsianBetSoccer non e' una media semplice "
                          f"-> confronto saltato (verifica visiva)")
                continue
        for f, lab in fields:
            ref = getattr(a, f)
            side = f.split("_")[0]
            # confronta solo i book con la stessa linea della riga Avg (una linea diversa ha quote diverse)
            pool = [q for q in same if a.market == "1X2" or getattr(q, f"{side}_line") == getattr(a, f"{side}_line")]
            vals = [getattr(q, f) for q in pool if getattr(q, f) is not None]
            if ref is None or len(vals) < 2:
                continue
            m = statistics.fmean(vals)
            if abs(m - ref) > 0.035:
                warnings.append(f"{a.market} {lab}: media dei book {m:.3f} vs riga Avg {ref} (diff {m - ref:+.3f}) "
                                f"-> possibile errore di lettura su uno dei book")
            else:
                ok.append(f"{a.market} {lab}: media book {m:.3f} coerente con Avg {ref}")

    # 3) trend: conteggi vs TOT e percentuali vs conteggi
    for t in snap.trends:
        if not t.tot:
            continue
        groups = [("1X2", [t.euro_1, t.euro_x, t.euro_2], [t.euro_1_pct, t.euro_x_pct, t.euro_2_pct], True),
                  ("2.5 gol", [t.over25, t.under25], [t.over25_pct, t.under25_pct], True),
                  ("MG 1-4", [t.mg14_yes, t.mg14_no], [t.mg14_yes_pct, t.mg14_no_pct], True),
                  ("GG/NG", [t.gg, t.ng], [t.gg_pct, t.ng_pct], False)]  # GG+NG puo' essere < TOT
        for name, cnt, pct, must_sum in groups:
            if name == "GG/NG" and all(c is not None for c in cnt) and sum(cnt) > t.tot:
                warnings.append(f"Trend {t.bookmaker} GG/NG: somma conteggi {sum(cnt)} > TOT {t.tot} (anomalia nota di ABS: "
                     "GG/NG esclusi dall'analisi)")
                continue
            if all(c is not None for c in cnt):
                s = sum(cnt)
                if (must_sum and s != t.tot) or s > t.tot:
                    errors.append(f"Trend {t.bookmaker} {name}: somma conteggi {s} != TOT {t.tot}")
            for c, p in zip(cnt, pct):
                if c is not None and p is not None and abs(c / t.tot * 100 - p) > 1.6:
                    errors.append(f"Trend {t.bookmaker} {name}: {c}/{t.tot} = {c / t.tot * 100:.0f}% ma letto {p}%")
    n_tr = sum(1 for t in snap.trends if t.tot)
    if n_tr:
        ok.append(f"Trend: verificati conteggi e percentuali di {n_tr} righe")

    # 4) completezza
    by_book: dict[str, set] = {}
    for q in books:
        by_book.setdefault(q.bookmaker, set()).add(q.market)
    for b, ms in by_book.items():
        miss = {"AH", "OU", "1X2"} - ms
        if miss:
            warnings.append(f"{b}: mercati mancanti {sorted(miss)}")

    return {"esito": "OK" if not errors and not warnings else ("ERRORI" if errors else "AVVISI"),
            "errori": errors, "avvisi": warnings, "verifiche_superate": ok}
