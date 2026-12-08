"""Analisi a due tempi: confronta uno screenshot precedente (es. 1-3 ore prima) con uno a ridosso del match.

Le colonne OP/CU di AsianBetSoccer mostrano solo apertura e chiusura: un'ondata di denaro che si inverte
nell'ultima ora resta nascosta. Confrontando i CU dei due screenshot si isola il movimento finale, spesso il piu'
informato (arriva dopo formazioni e ultime notizie), e si segnalano le inversioni rispetto al movimento precedente.
"""
from __future__ import annotations

import copy
from typing import Optional

from .schemas import MatchSnapshot
from .trends import is_average_name


def late_window_snapshot(early: MatchSnapshot, late: MatchSnapshot) -> Optional[MatchSnapshot]:
    """Snapshot sintetico con OP = quote CU dello screenshot precedente e CU = quote dello screenshot finale."""
    prev = {(q.bookmaker.strip().lower(), q.market, q.period): q for q in early.quotes}
    quotes = []
    for q in late.quotes:
        p = prev.get((q.bookmaker.strip().lower(), q.market, q.period))
        if p is None or is_average_name(q.bookmaker):
            continue
        nq = q.model_copy(update={"open_line": p.cur_line, "open_a": p.cur_a, "open_draw": p.cur_draw, "open_b": p.cur_b,
                                  "points": None, "payout": None})
        quotes.append(nq)
    if not quotes:
        return None
    d = late.model_dump()
    d.update(quotes=[q.model_dump() for q in quotes], trends=[], live_minute=None, score_home=None, score_away=None,
             corners_home=None, corners_away=None, quotes_are_live=False,
             extraction_notes=["Finestra finale: OP = quote dello screenshot precedente, CU = quote a ridosso del match."])
    return MatchSnapshot.model_validate(d)


def _sign(x: float, eps: float) -> int:
    return 0 if abs(x) < eps else (1 if x > 0 else -1)


def compare(full: dict, late_a: dict) -> dict:
    """Confronta il movimento dell'intero periodo (apertura -> finale) con quello della sola finestra finale."""
    from .picks import goal_signal, side_signal

    ev_f, ev_l = full.get("evoluzione_op_cu") or {}, late_a.get("evoluzione_op_cu") or {}
    tot_f = (ev_f.get("gol_attesi_totali") or {}).get("delta") or 0.0
    tot_l = (ev_l.get("gol_attesi_totali") or {}).get("delta") or 0.0
    sup_f = (ev_f.get("supremazia_casa") or {}).get("delta") or 0.0
    sup_l = (ev_l.get("supremazia_casa") or {}).get("delta") or 0.0
    # movimento PRIMA della finestra finale = intero periodo - finestra finale
    tot_before, sup_before = tot_f - tot_l, sup_f - sup_l
    g_late, why_g = goal_signal(late_a)
    s_late, why_s = side_signal(late_a)

    inversions, notes = [], []
    if _sign(tot_before, 0.08) and _sign(tot_l, 0.05) and _sign(tot_before, 0.08) != _sign(tot_l, 0.05):
        inversions.append(
            f"TOTAL: prima denaro su {'over' if tot_before > 0 else 'under'} ({tot_before:+.2f} gol), nell'ultima finestra "
            f"su {'over' if tot_l > 0 else 'under'} ({tot_l:+.2f} gol): il movimento finale va CONTRO quello precedente")
    if _sign(sup_before, 0.08) and _sign(sup_l, 0.05) and _sign(sup_before, 0.08) != _sign(sup_l, 0.05):
        inversions.append(
            f"RISULTATO: prima denaro su {'casa' if sup_before > 0 else 'ospite'} ({sup_before:+.2f} gol), nell'ultima finestra "
            f"su {'casa' if sup_l > 0 else 'ospite'} ({sup_l:+.2f} gol): il movimento finale va CONTRO quello precedente")
    if not inversions:
        if abs(tot_l) >= 0.05 and _sign(tot_l, 0.05) == _sign(tot_before, 0.08):
            notes.append(f"Total: il movimento finale CONFERMA quello precedente ({tot_l:+.2f} gol nell'ultima finestra)")
        if abs(sup_l) >= 0.05 and _sign(sup_l, 0.05) == _sign(sup_before, 0.08):
            notes.append(f"Risultato: il movimento finale CONFERMA quello precedente ({sup_l:+.2f} gol nell'ultima finestra)")
        if abs(tot_l) < 0.05 and abs(sup_l) < 0.05:
            notes.append("Nell'ultima finestra il mercato e' rimasto fermo: nessuna informazione nuova a ridosso del match")
    return {
        "movimento_prima_della_finestra": {"gol_totali": round(tot_before, 3), "supremazia": round(sup_before, 3)},
        "movimento_finestra_finale": {"gol_totali": round(tot_l, 3), "supremazia": round(sup_l, 3)},
        "segnale_gol_finale": g_late, "segnale_risultato_finale": s_late,
        "lettura_finestra": ["[ultima finestra] " + x.replace("dall'apertura", "nell'ultima finestra")
                             for x in why_g + why_s if "correlazione" in x],
        "inversioni": inversions,
        "note": notes,
        "per_bookmaker": [
            {"bookmaker": e["bookmaker"],
             **{k: m.get("lettura") for k, m in e["mercati"].items() if k in ("AH_FT", "OU_FT") and m.get("lettura")}}
            for e in late_a.get("per_bookmaker", [])],
    }


def combine_signals(g_full: float, s_full: float, two: dict) -> tuple[float, float]:
    """Il movimento finale pesa il doppio di quello complessivo; un'inversione prevale."""
    gl, sl = two["segnale_gol_finale"], two["segnale_risultato_finale"]
    g = max(-1.0, min(1.0, 0.5 * g_full + 1.0 * gl))
    s = max(-1.0, min(1.0, 0.5 * s_full + 1.0 * sl))
    return round(g, 3), round(s, 3)
