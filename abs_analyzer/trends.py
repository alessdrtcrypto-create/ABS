"""Analisi della sezione 'Asian Conf Trend' e dei suggerimenti ACX di AsianBetSoccer,
confrontati con le probabilita' del modello."""
from __future__ import annotations

import math
import re
from typing import Optional

from .schemas import ConfTrend

AVG_NAMES = ("avg", "average", "media", "avg odds")


def is_average_name(name: str) -> bool:
    n = (name or "").strip().lower()
    return any(n.startswith(a) for a in AVG_NAMES)


def _pct(count: Optional[int], pct: Optional[float], tot: Optional[int]) -> Optional[float]:
    """Percentuale (0-1): usa quella mostrata, altrimenti la ricava da conteggio/TOT."""
    if pct is not None:
        return pct / 100.0
    if count is not None and tot:
        return count / tot
    return None


def _poisson_cdf(k: int, lam: float) -> float:
    return sum(math.exp(-lam) * lam ** i / math.factorial(i) for i in range(k + 1))


def _range_prob(lo: int, hi: Optional[int], lam: float) -> float:
    p_hi = 1.0 if hi is None else _poisson_cdf(hi, lam)
    p_lo = 0.0 if lo <= 0 else _poisson_cdf(lo - 1, lam)
    return p_hi - p_lo


_ACX_MG = re.compile(r"MG\s*(\d)\s*-\s*(\d)\s*(2T|HT|1T|FT)?", re.I)
_ACX_PLUS = re.compile(r"(\d)\s*\+\s*G(?:ls|ol|oal)?s?\s*(2T|HT|1T|FT)?", re.I)


def evaluate_acx(text: str, mu: float, ht_share: float, mk: dict) -> list[dict]:
    """Traduce i suggerimenti ACX in probabilita' del modello."""
    out = []
    lam = {"FT": mu, "HT": mu * ht_share, "1T": mu * ht_share, "2T": mu * (1 - ht_share)}
    label = {"FT": "partita", "HT": "1° tempo", "1T": "1° tempo", "2T": "2° tempo"}
    for m in _ACX_MG.finditer(text or ""):
        lo, hi, per = int(m.group(1)), int(m.group(2)), (m.group(3) or "FT").upper()
        key = f"{lo}-{hi}"
        p = mk["multigol"][key] if per == "FT" and key in mk.get("multigol", {}) else _range_prob(lo, hi, lam[per])
        out.append({"suggerimento": m.group(0).strip(), "esito": f"Multigol {lo}-{hi} {label[per]}",
                    "prob_modello": round(p, 4), "quota_fair": round(1 / p, 2) if p else None})
    for m in _ACX_PLUS.finditer(text or ""):
        n, per = int(m.group(1)), (m.group(2) or "FT").upper()
        p = _range_prob(n, None, lam[per])
        out.append({"suggerimento": m.group(0).strip(), "esito": f"Almeno {n} gol {label[per]}",
                    "prob_modello": round(p, 4), "quota_fair": round(1 / p, 2) if p else None})
    return out


def analyze_trends(trends: list[ConfTrend], mk: dict, ht_share: float) -> Optional[dict]:
    if not trends:
        return None
    mu = mk["gol_attesi"]["totale"]
    model = {
        "1": mk["1X2"]["1"], "X": mk["1X2"]["X"], "2": mk["1X2"]["2"],
        "Over 2.5": mk["under_over"]["2.5"]["over"], "Under 2.5": mk["under_over"]["2.5"]["under"],
        "Goal": mk["goal_nogoal"]["Goal"], "NoGoal": mk["goal_nogoal"]["NoGoal"],
        "Multigol 1-4": mk["multigol"]["1-4"],
    }

    def row_pcts(t: ConfTrend) -> dict:
        gg_bad = t.gg is not None and t.ng is not None and t.tot and t.gg + t.ng > t.tot
        if gg_bad:  # dato incoerente nella pagina ABS (GG+NG > TOT): escluso
            t = t.model_copy(update={"gg": None, "ng": None, "gg_pct": None, "ng_pct": None})
        return {
            "1": _pct(t.euro_1, t.euro_1_pct, t.tot), "X": _pct(t.euro_x, t.euro_x_pct, t.tot),
            "2": _pct(t.euro_2, t.euro_2_pct, t.tot),
            "Over 2.5": _pct(t.over25, t.over25_pct, t.tot), "Under 2.5": _pct(t.under25, t.under25_pct, t.tot),
            # GG+NG puo' essere < TOT (partite non classificate): normalizza sul totale GG+NG
            "Goal": t.gg / (t.gg + t.ng) if t.gg is not None and t.ng and t.gg + t.ng else _pct(t.gg, t.gg_pct, t.tot),
            "NoGoal": t.ng / (t.gg + t.ng) if t.gg is not None and t.ng is not None and t.gg + t.ng else _pct(t.ng, t.ng_pct, t.tot),
            "Multigol 1-4": _pct(t.mg14_yes, t.mg14_yes_pct, t.tot),
        }

    per_book = []
    for t in trends:
        per_book.append({"bookmaker": t.bookmaker, "media": t.is_average or is_average_name(t.bookmaker),
                         "tot": t.tot, "acx": t.acx, **{k: (None if v is None else round(v * 100, 1)) for k, v in row_pcts(t).items()}})

    # Riferimento: riga Avg se presente, altrimenti media ponderata per TOT dei book
    avg = next((t for t in trends if t.is_average or is_average_name(t.bookmaker)), None)
    if avg is not None:
        ref, ref_tot, ref_src = row_pcts(avg), avg.tot, "riga Avg Odds and Stats"
    else:
        books = [t for t in trends if t.tot]
        ref_tot = sum(t.tot for t in books)
        ref = {}
        for k in model:
            num = [(row_pcts(t)[k], t.tot) for t in books if row_pcts(t)[k] is not None]
            ref[k] = (sum(v * w for v, w in num) / sum(w for _, w in num)) if num else None
        ref_src = "media dei bookmaker ponderata per TOT"

    confronto, segnali = [], []
    for k, pm in model.items():
        pt = ref.get(k)
        if pt is None:
            continue
        diff = (pt - pm) * 100
        # errore standard binomiale del campione storico
        se = math.sqrt(max(pt * (1 - pt), 1e-6) / ref_tot) * 100 if ref_tot else None
        sig = se is not None and abs(diff) > 2 * se and abs(diff) >= 5
        confronto.append({"esito": k, "trend_pct": round(pt * 100, 1), "modello_pct": round(pm * 100, 1),
                          "differenza_pp": round(diff, 1), "errore_std_pp": None if se is None else round(se, 1),
                          "divergenza_significativa": sig})
        if sig:
            segnali.append(f"{k}: lo storico ABS ({pt * 100:.0f}% su {ref_tot} partite) "
                           f"{'supera' if diff > 0 else 'e sotto'} il modello ({pm * 100:.0f}%) di {abs(diff):.1f} punti.")
        else:
            segnali.append(f"{k}: storico ABS e modello concordano ({pt * 100:.0f}% vs {pm * 100:.0f}%, "
                           f"differenza entro il margine statistico).")

    acx: dict[str, dict] = {}
    for t in trends:
        for e in evaluate_acx(t.acx or "", mu, ht_share, mk):
            rec = acx.setdefault(e["esito"], {**e, "citato_da": []})
            rec["citato_da"].append(t.bookmaker)
    acx = sorted(acx.values(), key=lambda e: -len(e["citato_da"]))

    small = [b["bookmaker"] for b in per_book if b["tot"] is not None and b["tot"] < 30 and not b["media"]]
    return {
        "riferimento": ref_src,
        "campione_riferimento": ref_tot,
        "per_bookmaker": per_book,
        "confronto_con_modello": confronto,
        "segnali": segnali,
        "acx_valutati": acx,
        "campioni_piccoli": small,
        "nota": ("Asian Conf Trend = esiti storici delle partite con la stessa configurazione di quote. "
                 "Campioni sotto ~30 partite sono poco affidabili."),
    }
