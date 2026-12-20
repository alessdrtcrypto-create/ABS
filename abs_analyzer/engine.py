"""Motore quantitativo: legge la stringa asiatica (OP vs CU) e produce indicatori oggettivi.

Copre:
- money line (1X2) e sue variazioni
- handicap asiatico: correlazione variazione quota <-> variazione spread
- total line: correlazione variazione quota <-> variazione linea (U/O, con focus 2.5)
- correlazione spread <-> total (gol attesi per squadra)
- comparazione tra bookmaker, value bet e quote sovra/sottostimate
- flussi di denaro su mercato asiatico vs europeo, sharp money e smart money
- Points (Pt) e Payout (Pay) di AsianBetSoccer
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Optional

from .config import CATEGORY_WEIGHT, Settings, classify_bookmaker, league_liquidity
from .corners import corner_model
from .odds import (
    detect_pair_format,
    devig_multiplicative,
    devig_power,
    format_ah,
    payout_pct,
    pct_change,
    safe_round,
    to_decimal,
)
from .poisson import (
    Fit,
    ah_home_shares,
    ev_two_way,
    fit_lambdas,
    markets_from_lambdas,
    ou_over_shares,
    score_matrix,
)
from .schemas import MarketQuote, MatchSnapshot
from .live import LiveState, from_snapshot as live_from_snapshot, match_state
from .poisson import shift_matrix
from .trends import analyze_trends, is_average_name
from .validation import validate


# =============================================================== normalizzazione

@dataclass
class Side:
    line: Optional[float] = None
    a: Optional[float] = None
    d: Optional[float] = None
    b: Optional[float] = None

    def complete(self, market: str) -> bool:
        if market == "1X2":
            return all(v is not None and v > 1 for v in (self.a, self.d, self.b))
        return self.line is not None and all(v is not None and v > 1 for v in (self.a, self.b))

    def odds(self, market: str) -> list[Optional[float]]:
        return [self.a, self.d, self.b] if market == "1X2" else [self.a, self.b]


@dataclass
class Row:
    bookmaker: str
    category: str
    market: str
    period: str
    op: Side
    cu: Side
    points: Optional[float]
    payout_col: Optional[float]
    detected_format: str = "decimal"


@dataclass
class BookView:
    name: str
    category: str
    rows: dict = field(default_factory=dict)  # (market, period) -> Row

    def get(self, market: str, period: str = "FT") -> Optional[Row]:
        return self.rows.get((market, period))


def _norm_side(q: MarketQuote, which: str, fmt: str) -> Side:
    line = getattr(q, f"{which}_line")
    a, d, b = getattr(q, f"{which}_a"), getattr(q, f"{which}_draw"), getattr(q, f"{which}_b")
    if q.market == "1X2":
        conv = lambda x: to_decimal(x, "decimal")  # noqa: E731
        return Side(None, conv(a), conv(d), conv(b))
    return Side(line, to_decimal(a, fmt), None, to_decimal(b, fmt))


def normalize(snapshot: MatchSnapshot) -> list[BookView]:
    books: dict[str, BookView] = {}
    for q in snapshot.quotes:
        name = (q.bookmaker or "?").strip()
        if is_average_name(name):
            continue  # la riga "Avg Odds and Stats" e' una media, non un bookmaker
        key = name.lower()
        if key not in books:
            books[key] = BookView(name=name, category=classify_bookmaker(name))
        fmt = "decimal"
        if q.market in ("AH", "OU"):
            fmt = detect_pair_format(q.cur_a if q.cur_a is not None else q.open_a,
                                     q.cur_b if q.cur_b is not None else q.open_b,
                                     snapshot.odds_format)
        op = _norm_side(q, "open", fmt)
        cu = _norm_side(q, "cur", fmt)
        # se manca CU usa OP (riga senza movimenti) e viceversa
        if not cu.complete(q.market) and op.complete(q.market):
            cu = Side(op.line, op.a, op.d, op.b)
        if not op.complete(q.market) and cu.complete(q.market):
            op = Side(cu.line, cu.a, cu.d, cu.b)
        books[key].rows[(q.market, q.period)] = Row(
            bookmaker=name, category=books[key].category, market=q.market, period=q.period,
            op=op, cu=cu, points=q.points, payout_col=q.payout, detected_format=fmt,
        )
    return list(books.values())


def _detect_clones(books: list[BookView]) -> dict[str, str]:
    """Book con quote identiche a un altro (stesso fornitore, es. 188bet e Crown): non sono fonti indipendenti."""
    def sig(b: BookView):
        return tuple(sorted((k, r.op.line, r.op.a, r.op.d, r.op.b, r.cu.line, r.cu.a, r.cu.d, r.cu.b)
                            for k, r in b.rows.items()))
    seen: dict = {}
    out: dict[str, str] = {}
    for b in books:
        k = sig(b)
        if k in seen:
            out[b.name] = seen[k]
        else:
            seen[k] = b.name
    return out


def fix_handicap_signs(books: list[BookView]) -> list[str]:
    """Controllo di coerenza: la squadra favorita nel 1X2 deve essere quella che concede nell'AH.
    Se il segno letto e' palesemente invertito lo corregge e lo segnala."""
    diffs = []
    for b in books:
        r = b.get("1X2")
        if r and r.cu.complete("1X2"):
            p = devig_power(r.cu.odds("1X2"))
            diffs.append(p[0] - p[2])
    if not diffs:
        return []
    fav = statistics.fmean(diffs)
    notes = []
    for b in books:
        for (market, period), r in b.rows.items():
            if market != "AH" or r.cu.line is None:
                continue
            wrong = (fav > 0.12 and r.cu.line >= 0.25) or (fav < -0.12 and r.cu.line <= -0.25)
            if wrong:
                for side in (r.op, r.cu):
                    if side.line is not None:
                        side.line = -side.line
                notes.append(f"{b.name} AH {period}: segno dell'handicap invertito per coerenza con il 1X2 "
                             f"(la favorita del 1X2 deve concedere).")
    return notes


# =============================================================== fit per bookmaker

def _q_two_way(side: Side) -> Optional[float]:
    p = devig_multiplicative([side.a, side.b])
    return p[0] if p else None


def _fit_side(book: BookView, which: str, rho: float, default_total: float,
              live: Optional[LiveState] = None) -> Optional[Fit]:
    """Fit dei gol attesi. Per le quote live (which='cu' con `live`) restituisce i gol attesi RIMANENTI:
    la total line viene ridotta dei gol gia' segnati e il 1X2 si usa solo a punteggio in parita'."""
    ah, ou, x = book.get("AH"), book.get("OU"), book.get("1X2")
    is_live = live is not None and which == "cu"
    kw: dict = {"rho": rho, "default_total": default_total}
    if ah and getattr(ah, which).complete("AH"):
        s = getattr(ah, which)
        kw.update(ah_line=s.line, q_home=_q_two_way(s))
    if ou and getattr(ou, which).complete("OU"):
        s = getattr(ou, which)
        line = s.line - (live.goals if is_live else 0)
        if line > 0:
            kw.update(total_line=line, q_over=_q_two_way(s))
    if x and getattr(x, which).complete("1X2") and not (is_live and live.score_home != live.score_away):
        kw.update(p1x2=devig_power(getattr(x, which).odds("1X2")))
    if "ah_line" not in kw and "p1x2" not in kw and "total_line" not in kw:
        return None
    return fit_lambdas(**kw)


def _weighted_fit(fits: list[tuple[Fit, float]]) -> Optional[Fit]:
    if not fits:
        return None
    w = sum(wt for _, wt in fits)
    lh = sum(f.lh * wt for f, wt in fits) / w
    la = sum(f.la * wt for f, wt in fits) / w
    return Fit(lh, la, method=f"consenso ponderato di {len(fits)} bookmaker")


def _book_weight(book: BookView) -> float:
    w = CATEGORY_WEIGHT.get(book.category, 1.0)  # noqa: E501
    if "pinnacle" in book.name.lower():
        w *= 1.5
    return w


# =============================================================== classificazioni movimenti

def _ah_move_label(d_line: float, d_home: Optional[float], d_away: Optional[float]) -> tuple[str, str]:
    """Correlazione variazione spread <-> variazione quote (prospettiva casa).
    d_line < 0  => la linea si sposta verso la casa (casa concede di piu')."""
    eps = 0.015
    dh = d_home or 0.0
    if abs(d_line) < 1e-9:
        if dh < -eps:
            return "casa", "linea ferma, quota casa in calo: denaro sulla casa (movimento solo di prezzo)"
        if dh > eps:
            return "ospite", "linea ferma, quota casa in aumento: denaro sull'ospite (movimento solo di prezzo)"
        return "neutro", "linea e quote sostanzialmente stabili"
    if d_line < 0:
        if dh <= eps:
            return "casa", "linea verso la casa e quota casa stabile/in calo: steam forte sulla casa"
        return "casa", ("linea verso la casa ma quota casa allungata: il book ha spostato lo spread per il "
                        "denaro sulla casa e poi ha riequilibrato il prezzo (movimento meno aggressivo)")
    if dh >= -eps:
        return "ospite", "linea verso l'ospite e quota casa stabile/in aumento: steam forte sull'ospite"
    return "ospite", ("linea verso l'ospite ma quota casa scesa: spostamento compensato, "
                      "pressione sull'ospite moderata")


def _ou_move_label(d_line: float, d_over: Optional[float]) -> tuple[str, str]:
    eps = 0.015
    do = d_over or 0.0
    if abs(d_line) < 1e-9:
        if do < -eps:
            return "over", "total ferma, quota over in calo: denaro sull'over"
        if do > eps:
            return "under", "total ferma, quota over in aumento: denaro sull'under"
        return "neutro", "total line e quote stabili"
    if d_line > 0:
        if do <= eps:
            return "over", "total line alzata con over stabile/in calo: steam forte sull'over"
        return "over", "total line alzata ma over allungato: linea mossa dal denaro sull'over, prezzo riequilibrato"
    if do >= -eps:
        return "under", "total line abbassata con over stabile/in aumento: steam forte sull'under"
    return "under", "total line abbassata ma over sceso: spostamento compensato, pressione under moderata"


def _refine_line_move(market: str, d_line: float, d_goals: float) -> tuple[str, str]:
    """Correlazione linea<->quota misurata in gol attesi: uno spostamento di linea di un quarto, a prezzo invariato,
    vale circa 0.25 gol. Se il prezzo assorbe tutto lo spostamento il movimento e' compensato; se lo segue e' steam."""
    pos, neg = ("casa", "ospite") if market == "AH" else ("over", "under")
    toward = pos if (d_line < 0 if market == "AH" else d_line > 0) else neg
    sign = 1 if toward == pos else -1
    eff = d_goals * sign  # gol attesi spostati nella direzione della linea
    n_q = abs(d_line) / 0.25
    if eff >= 0.15 * n_q:
        return toward, (f"linea spostata verso {toward} di {abs(d_line):.2f} e prezzo concorde: steam vero su {toward} "
                        f"({d_goals:+.2f} gol attesi)")
    if eff >= 0.05 * n_q:
        return toward, (f"linea spostata verso {toward} con prezzo parzialmente compensato: denaro su {toward} moderato "
                        f"({d_goals:+.2f} gol attesi)")
    if eff > -0.05 * n_q:
        return "neutro", (f"linea spostata verso {toward} ma prezzo che assorbe lo spostamento: riequilibrio del book, "
                          f"nessun flusso netto ({d_goals:+.2f} gol attesi)")
    other = neg if toward == pos else pos
    return other, (f"linea spostata verso {toward} ma prezzo che va oltre nell'altra direzione: pressione su {other} "
                   f"({d_goals:+.2f} gol attesi)")


def _intensity(x: float, strong: float) -> str:
    a = abs(x)
    if a >= strong:
        return "forte"
    if a >= strong * 0.4:
        return "moderato"
    if a >= strong * 0.12:
        return "lieve"
    return "nullo"


# =============================================================== analisi principale

def analyze(snapshot: MatchSnapshot, settings: Optional[Settings] = None, stats: Optional[dict] = None,
            previous: Optional[MatchSnapshot] = None) -> dict:
    """Analisi completa. `previous`: screenshot precedente della stessa partita (facoltativo) per l'analisi a due tempi."""
    settings = settings or Settings()
    rho, ht_share = settings.dixon_coles_rho, settings.ht_goal_share
    books = normalize(snapshot)
    clones = _detect_clones(books)
    live = live_from_snapshot(snapshot)
    warnings: list[str] = fix_handicap_signs(books) if live is None else []
    f_rem = live.remaining_fraction if live else 1.0

    def scale(fit: Optional[Fit]) -> Optional[Fit]:
        """Riporta un fit pre-partita (OP) al minuto attuale della partita live."""
        if fit is None or live is None:
            return fit
        return Fit(fit.lh * f_rem, fit.la * f_rem, method=fit.method + f" (riportato al {live.minute}')")

    # ---- 1) total di riferimento (per i book con solo AH)
    ou_books = []
    for b in books:
        r = b.get("OU")
        if settings.dedup_clones and b.name in clones:
            continue
        if r and r.cu.complete("OU") and r.cu.line - (live.goals if live else 0) > 0:
            f = fit_lambdas(total_line=r.cu.line - (live.goals if live else 0), q_over=_q_two_way(r.cu), rho=rho)
            if f:
                ou_books.append((f.total, _book_weight(b)))
    default_total = (sum(t * w for t, w in ou_books) / sum(w for _, w in ou_books)) if ou_books else 2.6 * f_rem
    if not ou_books:
        warnings.append("Nessuna total line leggibile: gol totali attesi assunti a 2.6 (media europea).")

    # ---- 2) analisi per bookmaker
    per_book = []
    fits_cu, fits_op = [], []
    book_fits: dict[str, tuple] = {}
    for b in books:
        entry: dict = {"bookmaker": b.name, "categoria": b.category, "mercati": {}}
        f_op = scale(_fit_side(b, "op", rho, default_total / f_rem))
        f_cu = _fit_side(b, "cu", rho, default_total, live)
        book_fits[b.name] = (f_op, f_cu, _book_weight(b))
        if settings.dedup_clones and b.name in clones:
            f_cu_cons = f_op_cons = None  # stesso fornitore di un altro book: fuori dal consenso
        else:
            f_cu_cons, f_op_cons = f_cu, f_op
        if f_cu_cons:
            fits_cu.append((f_cu, _book_weight(b)))
        if f_op_cons:
            fits_op.append((f_op, _book_weight(b)))
        if f_op and f_cu:
            entry["gol_attesi"] = {
                "op": {"casa": safe_round(f_op.lh), "ospite": safe_round(f_op.la), "totale": safe_round(f_op.total)},
                "cu": {"casa": safe_round(f_cu.lh), "ospite": safe_round(f_cu.la), "totale": safe_round(f_cu.total)},
                "delta_supremazia": safe_round(f_cu.supremacy - f_op.supremacy),
                "delta_totale": safe_round(f_cu.total - f_op.total),
                "metodo": f_cu.method,
            }

        for (market, period), r in sorted(b.rows.items()):
            m: dict = {
                "periodo": period,
                "formato_quote_rilevato": r.detected_format,
                "points_ABS": r.points,
                "payout_ABS": r.payout_col,
                "payout_op_pct": safe_round(payout_pct(r.op.odds(market)), 2),
                "payout_cu_pct": safe_round(payout_pct(r.cu.odds(market)), 2),
            }
            if m["payout_op_pct"] is not None and m["payout_cu_pct"] is not None:
                m["delta_payout_pp"] = round(m["payout_cu_pct"] - m["payout_op_pct"], 2)
            if market == "AH" and r.op.complete("AH") and r.cu.complete("AH"):
                d_line = r.cu.line - r.op.line
                d_h, d_a = r.cu.a - r.op.a, r.cu.b - r.op.b
                side, label = _ah_move_label(d_line, d_h, d_a)
                if abs(d_line) > 1e-9 and f_op and f_cu:
                    side, label = _refine_line_move("AH", d_line, f_cu.supremacy - f_op.supremacy)
                qo, qc = _q_two_way(r.op), _q_two_way(r.cu)
                m.update({
                    "linea_op": format_ah(r.op.line), "linea_cu": format_ah(r.cu.line),
                    "quote_op": [r.op.a, r.op.b], "quote_cu": [r.cu.a, r.cu.b],
                    "delta_linea": d_line, "delta_quota_casa": safe_round(d_h), "delta_quota_ospite": safe_round(d_a),
                    "var_pct_casa": safe_round(pct_change(r.cu.a, r.op.a), 2),
                    "var_pct_ospite": safe_round(pct_change(r.cu.b, r.op.b), 2),
                    "prob_casa_copre_op": safe_round(qo), "prob_casa_copre_cu": safe_round(qc),
                    "direzione_denaro": side,
                    "lettura": label + (" [live: parte del movimento e' dovuta a tempo e punteggio; "
                                        "vedi i gol attesi riportati al minuto]" if live else ""),
                })
            elif market == "OU" and r.op.complete("OU") and r.cu.complete("OU"):
                d_line = r.cu.line - r.op.line
                d_o = r.cu.a - r.op.a
                side, label = _ou_move_label(d_line, d_o)
                if abs(d_line) > 1e-9 and f_op and f_cu:
                    side, label = _refine_line_move("OU", d_line, f_cu.total - f_op.total)
                m.update({
                    "linea_op": r.op.line, "linea_cu": r.cu.line,
                    "quote_op": [r.op.a, r.op.b], "quote_cu": [r.cu.a, r.cu.b],
                    "delta_linea": d_line, "delta_quota_over": safe_round(d_o),
                    "delta_quota_under": safe_round(r.cu.b - r.op.b),
                    "var_pct_over": safe_round(pct_change(r.cu.a, r.op.a), 2),
                    "var_pct_under": safe_round(pct_change(r.cu.b, r.op.b), 2),
                    "prob_over_op": safe_round(_q_two_way(r.op)), "prob_over_cu": safe_round(_q_two_way(r.cu)),
                    "direzione_denaro": side, "lettura": label,
                })
            elif market == "1X2" and r.op.complete("1X2") and r.cu.complete("1X2"):
                po, pc = devig_power(r.op.odds("1X2")), devig_power(r.cu.odds("1X2"))
                d = [pc[i] - po[i] for i in range(3)]
                idx = max(range(3), key=lambda i: d[i])
                lab = "1X"[idx] if idx < 2 else "2"
                m.update({
                    "quote_op": r.op.odds("1X2"), "quote_cu": r.cu.odds("1X2"),
                    "var_pct": [safe_round(pct_change(r.cu.odds("1X2")[i], r.op.odds("1X2")[i]), 2) for i in range(3)],
                    "prob_fair_op": [safe_round(p) for p in po], "prob_fair_cu": [safe_round(p) for p in pc],
                    "delta_prob_pp": [safe_round(x * 100, 2) for x in d],
                    "esito_che_prende_denaro": lab if max(d) > 0.005 else "nessuno (stabile)",
                })
                # coerenza 1X2 vs modello AH/OU dello stesso book
                if f_cu and ("AH" in f_cu.method):
                    mk = markets_from_lambdas(f_cu.lh, f_cu.la, rho=rho, live=live)
                    model = [mk["1X2"]["1"], mk["1X2"]["X"], mk["1X2"]["2"]]
                    m["coerenza_con_AH_OU_pp"] = [safe_round((pc[i] - model[i]) * 100, 2) for i in range(3)]
            entry["mercati"][f"{market}_{period}"] = m
        per_book.append(entry)

    ref_cu = _weighted_fit(fits_cu)
    ref_op = _weighted_fit(fits_op)

    for e in per_book:
        if e["bookmaker"] in clones:
            e["clone_di"] = clones[e["bookmaker"]]

    # aperture fuori mercato che si allineano al consenso: non sono flussi di denaro
    align = _detect_alignment({k: v for k, v in book_fits.items() if k not in clones})
    for c, orig in clones.items():
        if orig in align:
            align[c] = {**align[orig], "nota": align[orig]["nota"].replace(orig, c, 1)}
    for e in per_book:
        a = align.get(e["bookmaker"])
        if a:
            e["allineamento_apertura"] = a["nota"]
    clean = [n for n in book_fits if not align.get(n, {}).get("supremazia") and not align.get(n, {}).get("totale")]
    if align and ref_cu and len(clean) >= 2:
        # movimenti apertura->chiusura misurati solo sui book senza apertura anomala
        ref_op_mov = _weighted_fit([(book_fits[n][0], book_fits[n][2]) for n in clean if book_fits[n][0]]) or ref_op
        ref_cu_mov = _weighted_fit([(book_fits[n][1], book_fits[n][2]) for n in clean if book_fits[n][1]]) or ref_cu
        shift_s = ref_cu.supremacy - ref_cu_mov.supremacy
        shift_t = ref_cu.total - ref_cu_mov.total
        # riporta il consenso di apertura "pulito" sulla scala del consenso attuale completo
        if ref_op_mov:
            lh = ref_op_mov.lh + (shift_t + shift_s) / 2
            la = ref_op_mov.la + (shift_t - shift_s) / 2
            ref_op = Fit(max(lh, 0.05), max(la, 0.05), method=ref_op_mov.method + " (aperture anomale escluse)")
    if not ref_cu:
        return {"errore": "Dati insufficienti: nessun mercato completo (AH, OU o 1X2) leggibile.", "avvisi": warnings}

    # Pinnacle come riferimento sharp se presente
    pinn = next((b for b in books if "pinnacle" in b.name.lower()), None)
    pinn_fit = _fit_side(pinn, "cu", rho, default_total, live) if pinn else None

    markets_cu = markets_from_lambdas(ref_cu.lh, ref_cu.la, rho=rho, ht_share=ht_share, live=live)
    markets_op = markets_from_lambdas(ref_op.lh, ref_op.la, rho=rho, ht_share=ht_share, live=live) if ref_op else None

    # ---- 3) evoluzione mercato (apertura -> attuale) sui mercati chiave
    evol = {}
    if markets_op:
        def pair(path):
            a, c = markets_op, markets_cu
            for k in path:
                a, c = a[k], c[k]
            return {"op": safe_round(a * 100, 1), "cu": safe_round(c * 100, 1), "delta_pp": safe_round((c - a) * 100, 1)}

        evol = {
            "1": pair(["1X2", "1"]), "X": pair(["1X2", "X"]), "2": pair(["1X2", "2"]),
            "Over 1.5": pair(["under_over", "1.5", "over"]),
            "Over 2.5": pair(["under_over", "2.5", "over"]),
            "Over 3.5": pair(["under_over", "3.5", "over"]),
            "Goal": pair(["goal_nogoal", "Goal"]),
            **({"Over 0.5 HT": pair(["primo_tempo", "over_0.5"])} if markets_cu.get("primo_tempo") else {}),
            "gol_attesi_totali": {"op": safe_round(ref_op.total, 2), "cu": safe_round(ref_cu.total, 2),
                                  "delta": safe_round(ref_cu.total - ref_op.total, 2)},
            "supremazia_casa": {"op": safe_round(ref_op.supremacy, 2), "cu": safe_round(ref_cu.supremacy, 2),
                                "delta": safe_round(ref_cu.supremacy - ref_op.supremacy, 2)},
        }

    # ---- 4) flussi di denaro: asiatico vs europeo, sharp vs soft
    flows = _money_flows(books, per_book, align, clones)

    # ---- 5) correlazione spread <-> total
    corr = _spread_total_correlation(ref_op, ref_cu, markets_cu, live)
    equil = _equilibrium(books, per_book, ref_op, ref_cu, align)

    # ---- 6) comparazione bookmaker e value
    comparison = _compare_and_value(books, ref_cu, rho, settings.value_threshold_pct, live)

    # ---- 7) corner
    if live:
        # il modello corner lavora sull'intera partita: usa il profilo pre-partita (o live riportato a 96')
        base = ref_op or ref_cu
        corners = corner_model(base.lh / f_rem, base.la / f_rem, stats or {}, live=live)
    else:
        corners = corner_model(ref_cu.lh, ref_cu.la, stats or {})

    # ---- 8) Asian Conf Trend e ACX
    if live and ref_op:
        # i trend ABS sono statistiche pre-partita: confronto con il modello pre-partita (apertura, partita intera)
        mk_pre = markets_from_lambdas(ref_op.lh / f_rem, ref_op.la / f_rem, rho=rho, ht_share=ht_share)
        trend = analyze_trends(snapshot.trends, mk_pre, ht_share)
        if trend:
            trend["nota"] += " Partita live: confronto fatto con il modello PRE-PARTITA (quote di apertura)."
    else:
        trend = analyze_trends(snapshot.trends, markets_cu, ht_share)

    # ---- 9) candidati del modello
    candidates = _candidates(markets_cu, comparison)

    result = {
        "partita": f"{snapshot.home_team} - {snapshot.away_team}",
        "stato_partita": None if (ms := match_state(snapshot)) is None or live is not None else {
            "stato": ms.label().replace("LIVE", "Partita in corso:"),
            "nota": ("Le quote dello screenshot sono PRE-MATCH (CU = chiusura): l'analisi e' pre-partita. "
                     "Minuto e punteggio sono solo informativi; le quote CU sono le quote di chiusura, utili per il CLV."),
        },
        "live": None if live is None else {
            "stato": live.label(),
            "minuto": live.minute, "punteggio": f"{live.score_home}-{live.score_away}",
            "corner": None if live.corners_home is None else f"{live.corners_home}-{live.corners_away}",
            "frazione_partita_rimanente": round(f_rem, 3),
            "nota": ("Quote CU = live. I gol attesi 'op' sono quelli pre-partita RIPORTATI al minuto attuale, "
                     "cosi' il confronto OP->CU misura il vero cambiamento del mercato e non il tempo trascorso. "
                     "Handicap asiatico live = gol da adesso alla fine; Over/Under e 1X2 = risultato finale."),
        },
        "campionato": snapshot.league,
        "bookmaker_analizzati": [{"nome": b.name, "categoria": b.category} for b in books],
        "modello": {
            "gol_attesi_consenso_cu": {"casa": safe_round(ref_cu.lh, 3), "ospite": safe_round(ref_cu.la, 3),
                                       "totale": safe_round(ref_cu.total, 3), "supremazia": safe_round(ref_cu.supremacy, 3)},
            "gol_attesi_pinnacle_cu": ({"casa": safe_round(pinn_fit.lh, 3), "ospite": safe_round(pinn_fit.la, 3)}
                                       if pinn_fit else None),
            "linea_AH_equa": corr["linea_ah_equa"],
            "total_line_equa": corr["total_line_equa"],
            "rho_dixon_coles": rho,
            "quota_gol_primo_tempo": ht_share,
        },
        "probabilita_mercati": _round_tree(markets_cu, 4),
        "evoluzione_op_cu": evol,
        "per_bookmaker": per_book,
        "flussi_denaro": flows,
        "equilibrio_e_correlazioni": equil,
        "liquidita_campionato": dict(zip(("fattore", "livello"), league_liquidity(snapshot.league))),
        "correlazione_spread_total": corr,
        "comparazione_e_value": comparison,
        "trend_abs": trend,
        "controlli_lettura": validate(snapshot),
        "corner": _round_tree(corners, 3),
        "candidati_modello": candidates,
        "avvisi": warnings,
    }
    from .picks import rule_based_pick  # import locale: picks legge l'analisi completa

    two = None
    if previous is not None:
        from .timing import compare, late_window_snapshot

        late_snap = late_window_snapshot(previous, snapshot)
        if late_snap is not None:
            late_a = analyze(late_snap, settings, None)
            if "errore" not in late_a:
                two = compare(result, late_a)
    result["analisi_due_tempi"] = two
    result["pronostico_regole"] = rule_based_pick(result, two)
    return result


# =============================================================== flussi

def _equilibrium(books: list[BookView], per_book: list[dict], ref_op: Optional[Fit], ref_cu: Fit,
                 align: Optional[dict] = None) -> dict:
    """Equilibrio delle quote e correlazioni: quota<->spread, quota<->total, spread<->total, coerenza 1X2/AH/OU."""
    align = align or {}
    out: dict = {"handicap": None, "total": None, "coerenza_1X2_vs_AH_OU_pp": None, "correlazioni": [], "sintesi": []}

    def side_balance(market: str, labels: tuple[str, str]):
        rows = [(b, b.get(market)) for b in books]
        rows = [(b, r) for b, r in rows if r and r.cu.complete(market)]
        if not rows:
            return None
        lines = [r.cu.line for _, r in rows]
        main = max(set(lines), key=lambda L: (lines.count(L), -abs(L)))
        at_main = [(b, r) for b, r in rows if r.cu.line == main]
        w = sum(_book_weight(b) for b, _ in at_main)
        q = sum(_q_two_way(r.cu) * _book_weight(b) for b, r in at_main) / w
        qo = None
        op_main = [(b, r) for b, r in rows if r.op.complete(market) and r.op.line == main]
        if op_main:
            wo = sum(_book_weight(b) for b, _ in op_main)
            qo = sum(_q_two_way(r.op) * _book_weight(b) for b, r in op_main) / wo
        a_cu = statistics.fmean(r.cu.a for _, r in at_main)
        b_cu = statistics.fmean(r.cu.b for _, r in at_main)
        sk = (q - 0.5) * 100
        if abs(sk) < 2.5:
            txt = f"linea {format_ah(main) if market == 'AH' else main} in equilibrio ({a_cu:.2f} / {b_cu:.2f})"
        else:
            fav = labels[0] if sk > 0 else labels[1]
            nxt = (main - 0.25 if sk > 0 else main + 0.25) if market == "AH" else (main + 0.25 if sk > 0 else main - 0.25)
            nxt_s = format_ah(nxt) if market == "AH" else nxt
            txt = (f"prezzo sbilanciato su {fav} ({a_cu:.2f} / {b_cu:.2f}, {abs(sk):.1f} punti oltre il 50%): "
                   f"la linea {'e' if abs(sk) >= 5 else 'potrebbe essere'} vicina a passare a {nxt_s}")
        return {"linea_principale": main, "book_sulla_linea": len(at_main), "quote_medie": [round(a_cu, 3), round(b_cu, 3)],
                "prob_no_vig_" + labels[0]: round(q, 3), "prob_no_vig_apertura": None if qo is None else round(qo, 3),
                "squilibrio_pp": round(sk, 1), "lettura": txt}

    out["handicap"] = side_balance("AH", ("casa", "ospite"))
    out["total"] = side_balance("OU", ("over", "under"))
    for k in ("handicap", "total"):
        if out[k]:
            out["sintesi"].append(("Handicap: " if k == "handicap" else "Total: ") + out[k]["lettura"])

    # coerenza 1X2 vs AH/OU (media dei book): positivo = il 1X2 prezza l'esito piu' probabile dell'handicap
    coh = [e["mercati"]["1X2_FT"]["coerenza_con_AH_OU_pp"] for e in per_book
           if "1X2_FT" in e["mercati"] and e["mercati"]["1X2_FT"].get("coerenza_con_AH_OU_pp")]
    if coh:
        v = [round(statistics.fmean(c[i] for c in coh), 2) for i in range(3)]
        out["coerenza_1X2_vs_AH_OU_pp"] = v
        big = max(range(3), key=lambda i: abs(v[i]))
        if abs(v[big]) >= 1.5:
            name = ["la casa", "il pareggio", "l'ospite"][big]
            out["sintesi"].append(f"1X2 vs handicap/total: il mercato europeo prezza {name} "
                                  f"{'piu' if v[big] > 0 else 'meno'} probabile ({v[big]:+.1f} punti) di quanto implichino "
                                  f"spread e total: possibile denaro del pubblico europeo o valore sul lato opposto.")
        else:
            out["sintesi"].append("1X2, handicap e total sono coerenti tra loro (differenze sotto 1.5 punti).")

    # correlazione quota <-> linea per mercato (quanti book: linea mossa / solo prezzo / compensato)
    def move_mix(market):
        mix = {"linea+prezzo concordi (steam)": 0, "linea con prezzo parzialmente compensato": 0,
               "linea mossa ma compensata (nessun flusso)": 0, "solo prezzo": 0, "fermo": 0}
        key = f"{market}_FT"
        for e in per_book:
            m = e["mercati"].get(key)
            if not m or "delta_linea" not in m:
                continue
            al = align.get(e["bookmaker"], {})
            if al.get("supremazia" if market == "AH" else "totale"):
                mix["allineamento da apertura fuori mercato"] = mix.get("allineamento da apertura fuori mercato", 0) + 1
                continue
            lab = m.get("lettura", "")
            if abs(m["delta_linea"]) < 1e-9:
                mix["fermo" if m.get("direzione_denaro") == "neutro" else "solo prezzo"] += 1
            elif "steam vero" in lab or "steam forte" in lab:
                mix["linea+prezzo concordi (steam)"] += 1
            elif "parzialmente" in lab or "moderat" in lab:
                mix["linea con prezzo parzialmente compensato"] += 1
            else:
                mix["linea mossa ma compensata (nessun flusso)"] += 1
        return mix

    for market, lab in (("AH", "Quota-spread"), ("OU", "Quota-total")):
        mix = move_mix(market)
        n = sum(mix.values())
        if n:
            out["correlazioni"].append(f"{lab}: " + ", ".join(f"{k} {v}" for k, v in mix.items() if v) + f" (su {n} book)")
    if ref_op:
        ds, dt = ref_cu.supremacy - ref_op.supremacy, ref_cu.total - ref_op.total
        quad = ("fermi" if abs(ds) < 0.05 and abs(dt) < 0.05 else
                f"spread verso {'casa' if ds > 0 else 'ospite'} ({ds:+.2f}) e total {'su' if dt > 0 else 'giu'} ({dt:+.2f})")
        out["correlazioni"].append(f"Spread-total: {quad}")
        out["sintesi"].append(f"Spread-total: {quad}.")
    return out


def _detect_alignment(book_fits: dict[str, tuple]) -> dict[str, dict]:
    """Un book che apre lontano dal consenso degli altri e chiude vicino al consenso si e' solo ALLINEATO:
    il suo movimento non e' denaro (tipico di Bet365/18bet). Soglie in gol attesi."""
    out: dict[str, dict] = {}
    names = [n for n, (fo, fc, _) in book_fits.items() if fo and fc]
    if len(names) < 3:
        return out
    for n in names:
        fo, fc, _ = book_fits[n]
        others = [m for m in names if m != n]
        res = {}
        for key, get in (("supremazia", lambda f: f.supremacy), ("totale", lambda f: f.total)):
            cons_op = statistics.median(get(book_fits[m][0]) for m in others)
            cons_cu = statistics.median(get(book_fits[m][1]) for m in others)
            dev_op = get(fo) - cons_op
            dev_cu = get(fc) - cons_cu
            move = get(fc) - get(fo)
            cons_move = cons_cu - cons_op
            if abs(dev_op) >= 0.2 and abs(dev_cu) <= 0.5 * abs(dev_op) and (move - cons_move) * dev_op < 0:
                res[key] = round(-dev_op + dev_cu, 3)  # parte del movimento dovuta all'allineamento
        if res:
            parts = []
            if "supremazia" in res:
                parts.append(f"handicap ({res['supremazia']:+.2f} gol di allineamento)")
            if "totale" in res:
                parts.append(f"total ({res['totale']:+.2f} gol di allineamento)")
            res["nota"] = (f"{n} aveva aperto fuori mercato su " + " e ".join(parts) +
                           " e si e' allineato agli altri book: movimento escluso dai flussi di denaro.")
            out[n] = res
    return out


def _money_flows(books: list[BookView], per_book: list[dict], align: Optional[dict] = None,
                 clones: Optional[dict] = None) -> dict:
    align = align or {}
    clones = clones or {}
    groups = {"sharp": [], "asian": [], "soft": []}
    tot_groups = {"sharp": [], "asian": [], "soft": []}
    euro_1x2 = []
    payout_alerts = []
    pt_sum: dict[str, list[float]] = {}
    pay_sum: dict[str, list[float]] = {}
    lines = []
    euro_aligned: list[str] = []

    # allineamento sul 1X2: apertura lontana dal consenso (p1-p2) e chiusura vicina
    gaps = {}
    for e in per_book:
        m = e["mercati"].get("1X2_FT", {})
        if m.get("prob_fair_op") and m.get("prob_fair_cu"):
            gaps[e["bookmaker"]] = (m["prob_fair_op"][0] - m["prob_fair_op"][2], m["prob_fair_cu"][0] - m["prob_fair_cu"][2])
    if len(gaps) >= 3:
        for n, (g_op, g_cu) in gaps.items():
            oth = [v for k, v in gaps.items() if k != n]
            c_op, c_cu = statistics.median(o[0] for o in oth), statistics.median(o[1] for o in oth)
            d_op, d_cu = g_op - c_op, g_cu - c_cu
            if abs(d_op) >= 0.06 and abs(d_cu) <= 0.5 * abs(d_op):
                euro_aligned.append(n)  # aperto fuori mercato, poi allineato
            elif abs(g_op - c_cu) <= 0.045 and abs(c_cu - c_op) >= 0.05:
                euro_aligned.append(n)  # "apripista": aveva gia' aperto dove il mercato e' arrivato, il resto e' rumore

    for b, e in zip(books, per_book):
        ga = e.get("gol_attesi")
        al = align.get(b.name, {})
        if b.name in clones:
            ga = None  # stesso fornitore di un altro book: contato una volta sola
        if ga:
            if not al.get("supremazia"):
                groups[b.category].append(ga["delta_supremazia"] or 0.0)
            if not al.get("totale"):
                tot_groups[b.category].append(ga["delta_totale"] or 0.0)
        for key, m in e["mercati"].items():
            if m.get("points_ABS") is not None:
                pt_sum.setdefault(key, []).append(m["points_ABS"])
            if m.get("payout_ABS") is not None:
                pay_sum.setdefault(key, []).append(m["payout_ABS"])
            dp = m.get("delta_payout_pp")
            if dp is not None and dp <= -0.5 and m.get("direzione_denaro") not in (None, "neutro"):
                payout_alerts.append(
                    f"{b.name} {key}: payout {m['payout_op_pct']}% -> {m['payout_cu_pct']}% ({dp:+.2f} pp) con denaro "
                    f"su {m['direzione_denaro']}: il book allarga il margine per proteggersi da un flusso unidirezionale"
                )
            if dp is not None and dp >= 0.5:
                lines.append(f"{b.name} {key}: payout in aumento ({dp:+.2f} pp): mercato piu' competitivo/liquido, il book accetta volumi")
            if key == "1X2_FT" and "delta_prob_pp" in m and not al.get("supremazia") and b.name not in euro_aligned \
                    and b.name not in clones:
                euro_1x2.append((b.category, m["delta_prob_pp"]))

    def mean(vals):
        return statistics.fmean(vals) if vals else None

    s_sharp = mean(groups["sharp"] + groups["asian"])
    s_pure_sharp = mean(groups["sharp"])
    s_soft = mean(groups["soft"])
    t_sharp = mean(tot_groups["sharp"] + tot_groups["asian"])
    t_soft = mean(tot_groups["soft"])

    # flusso europeo sul 1X2 (in punti percentuali di probabilita')
    euro_soft = [d for c, d in euro_1x2 if c == "soft"]
    euro_all = [d for _, d in euro_1x2]

    def mean_vec(vs):
        if not vs:
            return None
        return [round(statistics.fmean(v[i] for v in vs), 2) for i in range(3)]

    e_soft, e_all = mean_vec(euro_soft), mean_vec(euro_all)

    def side_name(x, pos="casa", neg="ospite"):
        if x is None:
            return "n.d."
        if abs(x) < 0.03:
            return "neutro"
        return pos if x > 0 else neg

    # accordo dei book sharp/asiatici
    sharp_vals = groups["sharp"] + groups["asian"]
    agree = None
    if sharp_vals:
        pos = sum(1 for v in sharp_vals if v > 0.02)
        neg = sum(1 for v in sharp_vals if v < -0.02)
        agree = round(max(pos, neg) / len(sharp_vals) * 100)

    signals = []
    sharp_dir = side_name(s_sharp)
    if s_sharp is not None and sharp_dir != "neutro":
        signals.append(f"Mercato asiatico/sharp: spostamento di {s_sharp:+.2f} gol di supremazia verso {sharp_dir} "
                       f"(intensita' {_intensity(s_sharp, 0.25)}, accordo tra book {agree}%)")
    if t_sharp is not None and abs(t_sharp) >= 0.03:
        signals.append(f"Total asiatico/sharp: gol attesi {t_sharp:+.2f} -> denaro su {'over' if t_sharp > 0 else 'under'} "
                       f"(intensita' {_intensity(t_sharp, 0.2)})")

    # direzione europea: dalla variazione 1X2 (p1 - p2)
    euro_vec = e_soft or e_all
    euro_dir = None
    if euro_vec:
        diff = euro_vec[0] - euro_vec[2]
        euro_dir = "casa" if diff > 2.0 else ("ospite" if diff < -2.0 else "neutro")
        signals.append(f"Mercato europeo (1X2): variazione prob. fair 1/X/2 = {euro_vec[0]:+.2f}/{euro_vec[1]:+.2f}/{euro_vec[2]:+.2f} pp "
                       f"-> flusso verso {euro_dir}")
        if euro_vec[1] > 1.0:
            signals.append("Il pareggio sta prendendo denaro sul mercato europeo (quota X in calo)")

    smart = []
    al_moves = [e["gol_attesi"]["delta_supremazia"] for e in per_book
                if align.get(e["bookmaker"], {}).get("supremazia") and e.get("gol_attesi")]
    bilateral = any(m >= 0.08 for m in al_moves) and any(m <= -0.08 for m in al_moves)
    convergence = bilateral or (bool(al_moves) and s_sharp is not None and statistics.fmean(al_moves) * s_sharp < 0
                                and abs(statistics.fmean(al_moves)) >= 0.08)
    if convergence:
        smart.append("CONVERGENZA: i book con apertura anomala e gli altri si sono mossi in direzioni opposte verso un prezzo "
                     "comune. Il movimento residuo e' probabilmente anch'esso un assestamento del mercato, non denaro: "
                     "nessun segnale sharp/smart affidabile sul risultato.")
        signals.append("Movimenti sull'handicap dovuti a convergenza da aperture opposte (vedi smart money).")
    if convergence:
        pass
    elif sharp_dir in ("casa", "ospite") and euro_dir in ("casa", "ospite") and sharp_dir != euro_dir:
        smart.append(f"DIVERGENZA: i book sharp/asiatici spingono su {sharp_dir} mentre il mercato europeo/retail va su {euro_dir}: "
                     f"tipico schema smart money ({sharp_dir}) contro denaro del pubblico ({euro_dir}).")
    if s_pure_sharp is not None and s_soft is not None and abs(s_pure_sharp) >= 0.08 and abs(s_pure_sharp) > 2 * abs(s_soft):
        smart.append(f"I book sharp si sono mossi molto piu' dei soft ({s_pure_sharp:+.2f} vs {s_soft:+.2f} gol): "
                     f"movimento guidato da scommettitori professionali verso {side_name(s_pure_sharp)}.")
    # un book soft che si muove solo per raggiungere il livello a cui gli sharp avevano gia' aperto non e' pubblico
    sharp_op = [e["gol_attesi"]["op"]["casa"] - e["gol_attesi"]["op"]["ospite"] for b, e in zip(books, per_book)
                if b.category in ("sharp", "asian") and e.get("gol_attesi")]
    catch_up = False
    if sharp_op:
        med = statistics.median(sharp_op)
        for b, e in zip(books, per_book):
            ga = e.get("gol_attesi")
            if b.category == "soft" and ga and abs(ga["delta_supremazia"] or 0) >= 0.1:
                s_op = ga["op"]["casa"] - ga["op"]["ospite"]
                if (med - s_op) * ga["delta_supremazia"] > 0 and abs(med - s_op) >= 0.5 * abs(ga["delta_supremazia"]):
                    catch_up = True
    if catch_up and s_soft is not None and abs(s_soft) >= 0.1 and s_pure_sharp is not None and abs(s_pure_sharp) < 0.04:
        smart.append("Il movimento dei book soft serve solo a raggiungere il livello a cui i book sharp avevano gia' aperto: "
                     "allineamento, non denaro del pubblico.")
    elif s_pure_sharp is not None and s_soft is not None and abs(s_soft) >= 0.1 and abs(s_pure_sharp) < 0.04:
        smart.append(f"Solo i book soft si sono mossi ({s_soft:+.2f} gol) mentre gli sharp sono fermi: flusso del pubblico, "
                     f"non smart money. Possibile valore sul lato opposto ({side_name(-s_soft)}).")
    if not convergence and agree is not None and agree >= 80 and s_sharp is not None and abs(s_sharp) >= 0.12:
        smart.append(f"STEAM: {agree}% dei book asiatici/sharp concordi verso {sharp_dir}: movimento coordinato = sharp money.")
    if t_sharp is not None and t_soft is not None and abs(t_sharp) >= 0.08 and (t_sharp * t_soft < 0):
        smart.append(f"Total: sharp verso {'over' if t_sharp > 0 else 'under'} e soft verso {'over' if t_soft > 0 else 'under'}: divergenza sul mercato gol.")

    return {
        "asiatico_sharp_delta_supremazia": safe_round(s_sharp, 3),
        "solo_sharp_delta_supremazia": safe_round(s_pure_sharp, 3),
        "soft_delta_supremazia": safe_round(s_soft, 3),
        "asiatico_sharp_delta_gol_totali": safe_round(t_sharp, 3),
        "soft_delta_gol_totali": safe_round(t_soft, 3),
        "direzione_sharp": sharp_dir,
        "direzione_europea_1X2": euro_dir,
        "variazione_1X2_europea_pp": euro_vec,
        "accordo_book_sharp_pct": agree,
        "points_ABS_per_mercato": {k: {"somma": round(sum(v), 3), "media": round(statistics.fmean(v), 3), "n": len(v)} for k, v in pt_sum.items()},
        "payout_ABS_per_mercato": {k: {"somma": round(sum(v), 3), "media": round(statistics.fmean(v), 3), "n": len(v)} for k, v in pay_sum.items()},
        "allineamenti_esclusi": [a["nota"] for a in align.values()]
        + [f"{n}: 1X2 aperto fuori mercato (o gia' al prezzo finale) e poi allineato, escluso dal flusso europeo."
           for n in euro_aligned],
        "convergenza_da_aperture_opposte": convergence,
        "book_clonati": [f"{k} = {v} (quote identiche: contato una volta)" for k, v in clones.items()],
        "book_indipendenti": len(sharp_vals),
        "segnali": signals,
        "smart_money": smart or ["Nessuno schema smart money netto rilevato dalle sole quote."],
        "allarmi_payout": payout_alerts,
        "note_payout": lines,
    }


# =============================================================== spread <-> total

def _fair_line(fn, lines) -> float:
    return min(lines, key=lambda L: abs(fn(L) - 0.5))


def _spread_total_correlation(ref_op: Optional[Fit], ref_cu: Fit, mk: dict, live: Optional[LiveState] = None) -> dict:
    m = score_matrix(ref_cu.lh, ref_cu.la)
    m_fin = shift_matrix(m, live.score_home, live.score_away) if live else m
    ah_lines = [x / 4 for x in range(-12, 13)]
    ou_lines = [x / 4 for x in range(2, 25 + 4 * (live.goals if live else 0))]

    def qh(L):
        A, B = ah_home_shares(m, L)
        return A / (A + B) if A + B else 0.5

    def qo(L):
        A, B = ou_over_shares(m_fin, L)
        return A / (A + B) if A + B else 0.5

    out = {
        "linea_ah_equa": format_ah(_fair_line(qh, ah_lines)),
        "total_line_equa": _fair_line(qo, ou_lines),
        "gol_attesi_cu": {"casa": round(ref_cu.lh, 2), "ospite": round(ref_cu.la, 2)},
        "lettura": [],
    }
    L = out["lettura"]
    share = ref_cu.lh / ref_cu.total if ref_cu.total else 0.5
    if live:
        L.append(f"{live.label()}: i gol attesi sono quelli RIMANENTI; quelli di apertura sono riportati al minuto attuale.")
    L.append(f"Profilo attuale: {ref_cu.lh:.2f} gol attesi casa vs {ref_cu.la:.2f} ospite (totale {ref_cu.total:.2f}; "
             f"la casa produce il {share * 100:.0f}% dei gol attesi).")
    if ref_cu.total >= 2.9 and abs(ref_cu.supremacy) >= 0.6:
        L.append("Spread ampio + total alta: il mercato si aspetta che la favorita segni molto (team total favorita over).")
    elif ref_cu.total <= 2.35 and abs(ref_cu.supremacy) >= 0.5:
        L.append("Favorita netta ma total bassa: vittoria 'di misura' attesa, under e clean sheet favorita interessanti.")
    elif ref_cu.total <= 2.35:
        L.append("Spread stretto e total bassa: partita bloccata, pareggio e under sono esiti naturali.")
    elif ref_cu.total >= 2.9:
        L.append("Spread stretto e total alta: partita aperta, Goal e over sono coerenti con le linee.")
    if ref_op:
        ds, dt = ref_cu.supremacy - ref_op.supremacy, ref_cu.total - ref_op.total
        dlh, dla = ref_cu.lh - ref_op.lh, ref_cu.la - ref_op.la
        out["delta_gol_attesi"] = {"casa": round(dlh, 3), "ospite": round(dla, 3), "supremazia": round(ds, 3), "totale": round(dt, 3)}
        if abs(ds) < 0.03 and abs(dt) < 0.03:
            L.append("Spread e total non si sono mossi in modo significativo dall'apertura.")
        else:
            fav = "casa" if ds > 0 else "ospite"
            more = "casa" if dlh > dla else "ospite"
            if abs(dt) >= 0.05 and abs(ds) >= 0.03:
                if dt > 0:
                    L.append(f"Spread verso {fav} e total in salita ({dt:+.2f} gol): il mercato si aspetta piu' gol, "
                             f"soprattutto della {more} (gol attesi casa {dlh:+.2f}, ospite {dla:+.2f}).")
                else:
                    less = "ospite" if more == "casa" else "casa"
                    L.append(f"Spread verso {fav} e total in calo ({dt:+.2f} gol): il mercato riduce i gol, soprattutto "
                             f"della {less} (gol attesi casa {dlh:+.2f}, ospite {dla:+.2f}) - scenario copertura {fav} con under.")
            elif abs(dt) >= 0.05:
                L.append(f"Spread quasi fermo, total {'in salita' if dt > 0 else 'in calo'} ({dt:+.2f} gol): denaro sul mercato gol, "
                         f"non sul risultato.")
            else:
                L.append(f"Spread verso {fav} ({ds:+.2f} gol) a total invariata: denaro sul risultato, non sui gol.")
    return out


# =============================================================== comparazione e value

def _compare_and_value(books: list[BookView], ref: Fit, rho: float, thr: float, live: Optional[LiveState] = None) -> dict:
    m = score_matrix(ref.lh, ref.la, rho=rho)  # gol futuri (handicap asiatico live)
    m_fin = shift_matrix(m, live.score_home, live.score_away) if live else m  # punteggio finale (U/O, 1X2)
    mk = markets_from_lambdas(ref.lh, ref.la, rho=rho, live=live)
    p1x2 = [mk["1X2"]["1"], mk["1X2"]["X"], mk["1X2"]["2"]]
    quotes, best = [], {}

    def add(book, market, outcome, line, odds, ev, fair):
        rec = {"bookmaker": book.name, "categoria": book.category, "mercato": market, "esito": outcome,
               "linea": line, "quota": odds, "quota_fair_modello": safe_round(fair, 3), "ev_pct": safe_round(ev * 100, 2)}
        quotes.append(rec)
        k = (market, outcome, line)
        if k not in best or odds > best[k]["quota"]:
            best[k] = rec

    for b in books:
        for (market, period), r in b.rows.items():
            if period != "FT" or not r.cu.complete(market):
                continue
            c = r.cu
            if market == "1X2":
                for i, name in enumerate(["1", "X", "2"]):
                    o = c.odds("1X2")[i]
                    add(b, "1X2", name, None, o, p1x2[i] * o - 1, 1 / p1x2[i])
            elif market == "AH":
                A, B = ah_home_shares(m, c.line)
                add(b, "AH", "casa", format_ah(c.line), c.a, ev_two_way(A, B, c.a), 1 + B / A if A else None)
                add(b, "AH", "ospite", format_ah(-c.line), c.b, ev_two_way(B, A, c.b), 1 + A / B if B else None)
            elif market == "OU":
                A, B = ou_over_shares(m_fin, c.line)
                add(b, "OU", "over", c.line, c.a, ev_two_way(A, B, c.a), 1 + B / A if A else None)
                add(b, "OU", "under", c.line, c.b, ev_two_way(B, A, c.b), 1 + A / B if B else None)

    value = sorted([q for q in quotes if q["ev_pct"] is not None and q["ev_pct"] >= thr], key=lambda q: -q["ev_pct"])
    under = sorted([q for q in quotes if q["ev_pct"] is not None and q["ev_pct"] <= -6.0], key=lambda q: q["ev_pct"])

    # dispersione delle quote 1X2 tra book (indice di disaccordo del mercato)
    disp = {}
    for i, name in enumerate(["1", "X", "2"]):
        vals = [q["quota"] for q in quotes if q["mercato"] == "1X2" and q["esito"] == name]
        if len(vals) >= 2:
            disp[name] = {"min": min(vals), "max": max(vals), "media": round(statistics.fmean(vals), 3),
                          "spread_pct": round((max(vals) / min(vals) - 1) * 100, 2)}

    return {
        "riferimento": "probabilita' eque dal consenso ponderato (sharp x3, asiatici x2, soft x1, Pinnacle x1.5)",
        "migliori_quote": sorted(best.values(), key=lambda q: (q["mercato"], str(q["linea"]), q["esito"])),
        "value_bet_quote_sovrastimate": value[:12],
        "quote_sottostimate_penalizzate": under[:10],
        "dispersione_1X2": disp,
        "tutte_le_quote": quotes,
        "nota": ("Quota 'sovrastimata' = il book paga piu' del valore equo (EV positivo, value bet). "
                 "Quota 'sottostimata/penalizzata' = il book paga molto meno del valore equo: spesso indica il lato su cui "
                 "il book ha gia' molta esposizione (denaro del pubblico)."),
    }


# =============================================================== candidati

def _candidates(mk: dict, comparison: dict) -> list[dict]:
    c = []

    def add(mercato, esito, p):
        if p is None or p <= 0:
            return
        c.append({"mercato": mercato, "esito": esito, "prob_pct": round(p * 100, 1), "quota_fair": round(1 / p, 2)})

    for k, v in mk["1X2"].items():
        add("1X2", k, v)
    for k, v in mk["doppia_chance"].items():
        add("Doppia chance", k, v)
    for t, v in mk["under_over"].items():
        add("Under/Over FT", f"Over {t}", v["over"])
        add("Under/Over FT", f"Under {t}", v["under"])
    for k, v in mk["multigol"].items():
        add("Multigol", k, v)
    for k, v in mk["goal_nogoal"].items():
        add("Goal/NoGoal", k, v)
    pt = mk["primo_tempo"]
    if pt:
        add("Primo tempo", "Over 0.5 HT", pt["over_0.5"])
        add("Primo tempo", "Over 1.5 HT", pt["over_1.5"])
        add("Primo tempo", "Under 1.5 HT", pt["under_1.5"])
        for k, v in pt["1X2"].items():
            add("1X2 primo tempo", k, v)
    add("Secondo tempo", "Over 0.5 2T", mk["secondo_tempo"]["over_0.5"])
    add("Squadre", "Casa over 0.5", mk["squadra_casa_over"]["0.5"])
    add("Squadre", "Casa over 1.5", mk["squadra_casa_over"]["1.5"])
    add("Squadre", "Ospite over 0.5", mk["squadra_ospite_over"]["0.5"])
    add("Squadre", "Ospite over 1.5", mk["squadra_ospite_over"]["1.5"])
    return sorted(c, key=lambda x: -x["prob_pct"])


def _round_tree(obj, n):
    if isinstance(obj, float):
        return round(obj, n)
    if isinstance(obj, dict):
        return {k: _round_tree(v, n) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_round_tree(v, n) for v in obj]
    return obj
