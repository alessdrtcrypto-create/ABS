"""Utility per quote: conversione formati, parsing linee asiatiche, rimozione margine."""
from __future__ import annotations

import math
import re
from typing import Iterable, Optional


# ------------------------------------------------------------------ formati quota

def to_decimal(x: Optional[float], fmt: str = "decimal") -> Optional[float]:
    """Converte una quota (HK, Malay, Indo, decimale) in decimale."""
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    if x == 0:
        return None
    if fmt == "hk":
        return 1.0 + x
    if fmt == "malay":
        return 1.0 + x if x > 0 else 1.0 + 1.0 / abs(x)
    if fmt == "indo":
        return 1.0 + x if x > 0 else 1.0 + 1.0 / abs(x)
    return x


def detect_pair_format(a: Optional[float], b: Optional[float], declared: str = "unknown") -> str:
    """Deduce il formato di una coppia di quote AH/OU."""
    vals = [v for v in (a, b) if v is not None]
    if not vals:
        return "decimal"
    if any(v < 0 for v in vals):
        return "malay" if all(abs(v) <= 1.0 for v in vals) else "indo"
    if all(v < 1.3 for v in vals):
        # Una coppia decimale non puo' avere entrambe le quote sotto 1.3: e' HK (0.85 / 1.05)
        return "hk"
    if declared in ("hk", "malay", "indo") and all(v < 1.6 for v in vals):
        return declared
    return "decimal"


# ------------------------------------------------------------------ linee asiatiche

_SPLIT = re.compile(r"\s*[/,]\s*|\s+-\s+|(?<=\d)-(?=\d)")


def parse_line(raw) -> Optional[float]:
    """'0.5/1' -> 0.75 ; '-0/0.5' -> -0.25 ; '2.5/3' -> 2.75 ; '1.25' -> 1.25."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip().replace(",", ".").replace("−", "-").replace("–", "-")
    if not s:
        return None
    sign = 1.0
    if s[0] in "+-":
        sign = -1.0 if s[0] == "-" else 1.0
        s = s[1:].strip()
    parts = [p for p in re.split(r"\s*/\s*|(?<=\d)-(?=\d)|\s*:\s*", s) if p]
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if not nums:
        return None
    return sign * (sum(nums) / len(nums))


def split_quarter(line: float) -> list[float]:
    """Divide una linea quarter (x.25 / x.75) nelle due mezze linee."""
    q = round(line * 4)
    if q % 2 != 0:  # quarter line
        return [(q - 1) / 4.0, (q + 1) / 4.0]
    return [q / 4.0]


def format_ah(line: Optional[float]) -> str:
    if line is None:
        return "-"
    return f"{line:+.2f}".replace("+0.00", "0.00")


# ------------------------------------------------------------------ margine e probabilita'

def overround(odds: Iterable[Optional[float]]) -> Optional[float]:
    odds = list(odds)
    if any(o is None or o <= 1.0 for o in odds):
        return None
    return sum(1.0 / o for o in odds)


def payout_pct(odds: Iterable[Optional[float]]) -> Optional[float]:
    ov = overround(odds)
    return None if ov is None else 100.0 / ov


def devig_multiplicative(odds: list[Optional[float]]) -> Optional[list[float]]:
    ov = overround(odds)
    if ov is None:
        return None
    return [(1.0 / o) / ov for o in odds]  # type: ignore[operator]


def devig_power(odds: list[Optional[float]]) -> Optional[list[float]]:
    """Metodo 'power': corregge il favourite-longshot bias (adatto al 1X2)."""
    if overround(odds) is None:
        return None
    imp = [1.0 / o for o in odds]  # type: ignore[operator]
    lo, hi = 0.5, 3.0
    for _ in range(80):
        k = (lo + hi) / 2
        s = sum(p ** k for p in imp)
        if s > 1.0:
            lo = k
        else:
            hi = k
    k = (lo + hi) / 2
    probs = [p ** k for p in imp]
    tot = sum(probs)
    return [p / tot for p in probs]


def pct_change(new: Optional[float], old: Optional[float]) -> Optional[float]:
    if new is None or old is None or old == 0:
        return None
    return (new - old) / old * 100.0


def safe_round(x: Optional[float], n: int = 3) -> Optional[float]:
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return None
    return round(x, n)
