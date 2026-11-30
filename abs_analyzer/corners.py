"""Modello corner: combina il profilo di partita implicito nelle quote (gol attesi, supremazia)
con le statistiche corner delle squadre (se disponibili dalla ricerca web)."""
from __future__ import annotations

import math
from typing import Optional

# Rapporto varianza/media tipico dei corner in una partita (sovradispersione)
DISPERSION = 1.35


def _nb_pmf(k: int, mean: float, disp: float = DISPERSION) -> float:
    """Binomiale negativa parametrizzata con media e rapporto var/media."""
    mean = max(mean, 0.05)
    if disp <= 1.0001:
        return math.exp(-mean) * mean ** k / math.factorial(k)
    p = 1.0 / disp
    r = mean * p / (1 - p)
    return math.exp(math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1) + r * math.log(p) + k * math.log(1 - p))


def _dist(mean: float, kmax: int = 30, disp: float = DISPERSION) -> list[float]:
    d = [_nb_pmf(k, mean, disp) for k in range(kmax + 1)]
    s = sum(d)
    return [x / s for x in d]


def _num(x) -> Optional[float]:
    try:
        v = float(x)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def corner_model(lh: float, la: float, stats: Optional[dict] = None, live=None) -> dict:
    """lh/la = gol attesi dell'intera partita. Con `live` i corner gia' battuti vengono sommati
    alla stima dei corner del tempo rimanente."""
    stats = stats or {}
    mu, s = lh + la, lh - la
    league_avg = _num(stats.get("media_corner_campionato")) or 10.0

    # 1) Prior dal mercato: partite con piu' gol attesi -> piu' corner; la favorita ne batte di piu'
    market_total = league_avg + 0.9 * (mu - 2.65)
    share_home = min(max(0.53 + 0.09 * s, 0.25), 0.78)
    mk_h, mk_a = market_total * share_home, market_total * (1 - share_home)

    # 2) Statistiche squadre (casa in casa, ospite in trasferta)
    hf, ha = _num(stats.get("corner_casa_battuti_in_casa")), _num(stats.get("corner_casa_subiti_in_casa"))
    af, aa = _num(stats.get("corner_ospite_battuti_in_trasferta")), _num(stats.get("corner_ospite_subiti_in_trasferta"))
    used_stats = False
    exp_h, exp_a = mk_h, mk_a
    if hf and aa:
        exp_h = 0.5 * mk_h + 0.5 * ((hf + aa) / 2)
        used_stats = True
    elif hf:
        exp_h = 0.6 * mk_h + 0.4 * hf
        used_stats = True
    if af and ha:
        exp_a = 0.5 * mk_a + 0.5 * ((af + ha) / 2)
        used_stats = True
    elif af:
        exp_a = 0.6 * mk_a + 0.4 * af
        used_stats = True

    ch = ca = 0
    frac, ht_frac = 1.0, 0.46
    if live is not None:
        frac = live.remaining_fraction
        ht_frac = live.rest_first_half_share * frac  # quota dei corner della partita ancora da battere nel 1T
        ch, ca = live.corners_home or 0, live.corners_away or 0
    rem_h, rem_a = exp_h * frac, exp_a * frac
    total_rem = rem_h + rem_a
    dt = [0.0] * (ch + ca) + _dist(total_rem)
    dh = [0.0] * ch + _dist(rem_h, disp=1.25)
    da = [0.0] * ca + _dist(rem_a, disp=1.25)
    dht = [0.0] * (ch + ca) + _dist((exp_h + exp_a) * ht_frac, disp=1.25) if ht_frac > 0 else None

    def over(dist, line):
        return sum(p for k, p in enumerate(dist) if k > line)

    p_home_more = sum(dh[i] * da[j] for i in range(len(dh)) for j in range(len(da)) if i > j)
    p_eq = sum(dh[i] * da[i] for i in range(min(len(dh), len(da))))
    total = ch + ca + total_rem
    fonte = "quote + statistiche squadre" if used_stats else "solo profilo di mercato (statistiche corner non disponibili)"
    if live is not None:
        fonte += f" | live: {ch}-{ca} corner gia' battuti + stima del tempo rimanente"
    return {
        "fonte": fonte,
        "corner_attesi": {"casa": ch + rem_h, "ospite": ca + rem_a, "totale": total,
                          "primo_tempo": None if dht is None else ch + ca + (exp_h + exp_a) * ht_frac},
        "totale_over": {f"{l}": over(dt, l) for l in (7.5, 8.5, 9.5, 10.5, 11.5, 12.5)},
        "casa_over": {f"{l}": over(dh, l) for l in (3.5, 4.5, 5.5, 6.5)},
        "ospite_over": {f"{l}": over(da, l) for l in (2.5, 3.5, 4.5, 5.5)},
        "primo_tempo_over": None if dht is None else {f"{l}": over(dht, l) for l in (3.5, 4.5, 5.5)},
        "1X2_corner": {"1": p_home_more, "X": p_eq, "2": 1 - p_home_more - p_eq},
    }
