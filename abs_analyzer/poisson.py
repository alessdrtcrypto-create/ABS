"""Modello di Poisson (con correzione Dixon-Coles) per tradurre linee e quote in gol attesi
e derivare le probabilita' di tutti i mercati (1X2, AH, U/O, multigol, HT, ...)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Optional

from .odds import split_quarter

MAX_GOALS = 10


def _pois(k: int, lam: float) -> float:
    return math.exp(-lam) * lam ** k / math.factorial(k)


def score_matrix(lh: float, la: float, rho: float = 0.0, max_goals: int = MAX_GOALS) -> list[list[float]]:
    lh, la = max(lh, 0.01), max(la, 0.01)
    ph = [_pois(i, lh) for i in range(max_goals + 1)]
    pa = [_pois(j, la) for j in range(max_goals + 1)]
    m = [[ph[i] * pa[j] for j in range(max_goals + 1)] for i in range(max_goals + 1)]
    if rho:
        # Dixon-Coles tau sui punteggi bassi
        m[0][0] *= max(1 - lh * la * rho, 0)
        m[0][1] *= max(1 + lh * rho, 0)
        m[1][0] *= max(1 + la * rho, 0)
        m[1][1] *= max(1 - rho, 0)
    tot = sum(map(sum, m))
    return [[v / tot for v in row] for row in m]


# ------------------------------------------------------------------ settlement AH / OU

def _shares(matrix, value_fn: Callable[[int, int], float], line: float) -> tuple[float, float]:
    """Ritorna (A, B) = peso vincita e peso perdita (le mezze vincite/perdite contano 1/2).
    La quota equa e' 1 + B/A; la 'probabilita' normalizzata' e' A/(A+B)."""
    parts = split_quarter(line)
    w = 1.0 / len(parts)
    A = B = 0.0
    n = len(matrix)
    for i in range(n):
        for j in range(n):
            p = matrix[i][j]
            if p == 0:
                continue
            v = value_fn(i, j)
            for ln in parts:
                r = v + ln
                if r > 1e-9:
                    A += p * w
                elif r < -1e-9:
                    B += p * w
    return A, B


def ah_home_shares(matrix, home_line: float) -> tuple[float, float]:
    return _shares(matrix, lambda i, j: i - j, home_line)


def ou_over_shares(matrix, total_line: float) -> tuple[float, float]:
    return _shares(matrix, lambda i, j: i + j, -total_line)


def ah_home_q(matrix, home_line: float) -> float:
    A, B = ah_home_shares(matrix, home_line)
    return A / (A + B) if A + B else 0.5


def ou_over_q(matrix, total_line: float) -> float:
    A, B = ou_over_shares(matrix, total_line)
    return A / (A + B) if A + B else 0.5


def ev_two_way(A: float, B: float, odds: float) -> float:
    """Valore atteso per 1 unita' su un esito AH/OU con quota decimale `odds`."""
    return A * (odds - 1.0) - B


# ------------------------------------------------------------------ fit gol attesi

@dataclass
class Fit:
    lh: float
    la: float
    method: str

    @property
    def total(self) -> float:
        return self.lh + self.la

    @property
    def supremacy(self) -> float:
        return self.lh - self.la


def _bisect(f: Callable[[float], float], target: float, lo: float, hi: float, increasing: bool, it: int = 40) -> float:
    for _ in range(it):
        mid = (lo + hi) / 2
        v = f(mid)
        if (v < target) == increasing:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _lam(mu: float, s: float) -> tuple[float, float]:
    s = max(min(s, mu - 0.04), -(mu - 0.04))
    return (mu + s) / 2, (mu - s) / 2


def fit_lambdas(
    ah_line: Optional[float] = None,
    q_home: Optional[float] = None,
    total_line: Optional[float] = None,
    q_over: Optional[float] = None,
    p1x2: Optional[list[float]] = None,
    rho: float = 0.0,
    default_total: float = 2.6,
) -> Optional[Fit]:
    """Trova (lambda casa, lambda ospite) coerenti con le linee di mercato.

    Priorita': AH + OU (metodo principale); altrimenti 1X2 (+ OU se presente);
    altrimenti AH con total di default."""
    have_ah = ah_line is not None and q_home is not None
    have_ou = total_line is not None and q_over is not None
    have_1x2 = p1x2 is not None and len(p1x2) == 3

    if not (have_ah or have_1x2):
        if have_ou:
            mu = _bisect(lambda m: ou_over_q(score_matrix(*_lam(m, 0.0), rho=rho), total_line), q_over, 0.3, 7.0, True)
            return Fit(*_lam(mu, 0.0), method="solo OU (supremazia 0)")
        return None

    def s_target(mu: float) -> float:
        if have_ah:
            return _bisect(lambda s: ah_home_q(score_matrix(*_lam(mu, s), rho=rho), ah_line), q_home, -4.5, 4.5, True)
        ph, _, pa = p1x2  # type: ignore[misc]
        target = ph / (ph + pa)

        def f(s):
            m = score_matrix(*_lam(mu, s), rho=rho)
            h = sum(m[i][j] for i in range(len(m)) for j in range(len(m)) if i > j)
            a = sum(m[i][j] for i in range(len(m)) for j in range(len(m)) if i < j)
            return h / (h + a)

        return _bisect(f, target, -4.5, 4.5, True)

    def mu_target(s: float) -> float:
        if have_ou:
            return _bisect(lambda m: ou_over_q(score_matrix(*_lam(m, s), rho=rho), total_line), q_over, 0.3, 7.0, True)
        if have_1x2:
            pd = p1x2[1]  # type: ignore[index]

            def fd(m):
                mat = score_matrix(*_lam(m, s), rho=rho)
                return sum(mat[i][i] for i in range(len(mat)))

            return _bisect(fd, pd, 0.3, 7.0, False)
        return default_total

    mu, s = default_total, 0.0
    for _ in range(25):
        s_new = s_target(mu)
        mu_new = mu_target(s_new)
        if abs(s_new - s) < 1e-5 and abs(mu_new - mu) < 1e-5:
            s, mu = s_new, mu_new
            break
        s, mu = s_new, mu_new

    method = []
    method.append("AH" if have_ah else "1X2")
    method.append("OU" if have_ou else ("pareggio 1X2" if have_1x2 and not have_ou else f"total default {default_total}"))
    return Fit(*_lam(mu, s), method=" + ".join(method))


# ------------------------------------------------------------------ mercati derivati

def markets_from_lambdas(lh: float, la: float, rho: float = 0.0, ht_share: float = 0.45) -> dict:
    m = score_matrix(lh, la, rho=rho)
    n = len(m)
    cells = [(i, j, m[i][j]) for i in range(n) for j in range(n)]

    def P(cond) -> float:
        return sum(p for i, j, p in cells if cond(i, j))

    home, draw, away = P(lambda i, j: i > j), P(lambda i, j: i == j), P(lambda i, j: i < j)
    out: dict = {
        "gol_attesi": {"casa": lh, "ospite": la, "totale": lh + la, "supremazia": lh - la},
        "1X2": {"1": home, "X": draw, "2": away},
        "doppia_chance": {"1X": home + draw, "X2": draw + away, "12": home + away},
        "draw_no_bet": {"1": home / (home + away), "2": away / (home + away)},
        "goal_nogoal": {"Goal": P(lambda i, j: i > 0 and j > 0), "NoGoal": P(lambda i, j: i == 0 or j == 0)},
        "under_over": {},
        "multigol": {},
        "squadra_casa_over": {},
        "squadra_ospite_over": {},
        "handicap_asiatico_casa": {},
        "risultati_esatti_top": [],
    }
    for t in (0.5, 1.5, 2.5, 3.5, 4.5, 5.5):
        ov = P(lambda i, j, t=t: i + j > t)
        out["under_over"][f"{t}"] = {"over": ov, "under": 1 - ov}
    for lo, hi in ((1, 2), (1, 3), (1, 4), (2, 3), (2, 4), (2, 5), (3, 4), (3, 5), (3, 6), (4, 6)):
        out["multigol"][f"{lo}-{hi}"] = P(lambda i, j, lo=lo, hi=hi: lo <= i + j <= hi)
    for t in (0.5, 1.5, 2.5):
        out["squadra_casa_over"][f"{t}"] = P(lambda i, j, t=t: i > t)
        out["squadra_ospite_over"][f"{t}"] = P(lambda i, j, t=t: j > t)
    for line in (-2.0, -1.75, -1.5, -1.25, -1.0, -0.75, -0.5, -0.25, 0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0):
        A, B = ah_home_shares(m, line)
        out["handicap_asiatico_casa"][f"{line:+.2f}"] = {
            "q_casa": A / (A + B) if A + B else None,
            "quota_fair_casa": 1 + B / A if A else None,
            "quota_fair_ospite": 1 + A / B if B else None,
        }
    top = sorted(cells, key=lambda c: -c[2])[:8]
    out["risultati_esatti_top"] = [{"risultato": f"{i}-{j}", "prob": p} for i, j, p in top]

    # Primo tempo (HT) e secondo tempo
    lh1, la1 = lh * ht_share, la * ht_share
    mh = score_matrix(lh1, la1, rho=rho * 0.5)
    nh = len(mh)
    cells_h = [(i, j, mh[i][j]) for i in range(nh) for j in range(nh)]
    ph = lambda c: sum(p for i, j, p in cells_h if c(i, j))  # noqa: E731
    mu2 = (lh + la) * (1 - ht_share)
    out["primo_tempo"] = {
        "gol_attesi": lh1 + la1,
        "1X2": {"1": ph(lambda i, j: i > j), "X": ph(lambda i, j: i == j), "2": ph(lambda i, j: i < j)},
        "over_0.5": ph(lambda i, j: i + j > 0),
        "over_1.5": ph(lambda i, j: i + j > 1),
        "under_1.5": ph(lambda i, j: i + j <= 1),
        "casa_segna": 1 - math.exp(-lh1),
        "ospite_segna": 1 - math.exp(-la1),
    }
    out["secondo_tempo"] = {"gol_attesi": mu2, "over_0.5": 1 - math.exp(-mu2), "over_1.5": 1 - math.exp(-mu2) * (1 + mu2)}
    out["gol_in_entrambi_i_tempi"] = (1 - math.exp(-(lh1 + la1))) * (1 - math.exp(-mu2))
    return out
