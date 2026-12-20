"""Registro delle giocate: risultati, ROI, CLV (closing line value) e verifica statistica del vantaggio."""
from __future__ import annotations

import datetime as dt
import json
import math
import statistics
import uuid
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

Esito = Literal["in attesa", "vinta", "persa", "rimborsata", "mezza vinta", "mezza persa"]
ESITI: list[str] = ["in attesa", "vinta", "persa", "rimborsata", "mezza vinta", "mezza persa"]


class Bet(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8])
    data: str = Field(default_factory=lambda: dt.date.today().isoformat())
    partita: str
    campionato: Optional[str] = None
    mercato: str
    esito_giocato: str
    bookmaker: Optional[str] = None
    quota: float = Field(gt=1.0, description="Quota presa (decimale)")
    stake: float = Field(gt=0, description="Stake in unita'")
    prob_modello_pct: Optional[float] = None
    quota_chiusura: Optional[float] = Field(default=None, description="Quota dello stesso esito alla chiusura (decimale)")
    fiducia: Optional[str] = None
    risultato: Esito = "in attesa"
    simulata: bool = Field(default=False, description="True = pronostico monitorato senza soldi reali")
    note: Optional[str] = None
    # verifica alle quote di chiusura finali (giocate notificate prima del via): quota equa finale, quota Bet365
    # finale sulla stessa linea, valore della quota presa rispetto alla quota equa finale, ancora valida o no
    verifica_chiusura: Optional[dict] = None


def profit(b: Bet) -> Optional[float]:
    """Profitto in unita' (None se in attesa)."""
    r, q, s = b.risultato, b.quota, b.stake
    return {
        "vinta": s * (q - 1), "persa": -s, "rimborsata": 0.0,
        "mezza vinta": s * (q - 1) / 2, "mezza persa": -s / 2,
    }.get(r)


def clv_pct(b: Bet) -> Optional[float]:
    """CLV: quanto la quota presa batte la quota di chiusura (positivo = meglio del mercato finale)."""
    if not b.quota_chiusura or b.quota_chiusura <= 1:
        return None
    return (b.quota / b.quota_chiusura - 1) * 100


def ev_pct(b: Bet) -> Optional[float]:
    if b.prob_modello_pct is None:
        return None
    return (b.prob_modello_pct / 100 * b.quota - 1) * 100


# ------------------------------------------------------------------ persistenza

class Registro:
    def __init__(self, path: str | Path = "data/registro.json"):
        self.path = Path(path)
        self.bets: list[Bet] = []
        if self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8") or "[]")
            self.bets = [Bet.model_validate(x) for x in raw]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([b.model_dump() for b in self.bets], ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, bet: Bet) -> Bet:
        self.bets.append(bet)
        self.save()
        return bet

    def get(self, bet_id: str) -> Bet:
        for b in self.bets:
            if b.id == bet_id:
                return b
        raise KeyError(f"Giocata {bet_id} non trovata")

    def update(self, bet_id: str, **fields) -> Bet:
        b = self.get(bet_id)
        nb = b.model_copy(update={k: v for k, v in fields.items() if v is not None})
        Bet.model_validate(nb.model_dump())
        self.bets[self.bets.index(b)] = nb
        self.save()
        return nb

    def remove(self, bet_id: str) -> None:
        self.bets.remove(self.get(bet_id))
        self.save()

    def replace_all(self, bets: list[Bet]) -> None:
        self.bets = bets
        self.save()


# ------------------------------------------------------------------ statistiche

def _group_stats(bets: list[Bet]) -> dict:
    settled = [b for b in bets if b.risultato != "in attesa"]
    staked = sum(b.stake for b in settled)
    pnl = sum(profit(b) for b in settled)
    won = sum(1 for b in settled if b.risultato in ("vinta", "mezza vinta"))
    clvs = [c for c in (clv_pct(b) for b in settled) if c is not None]
    return {
        "giocate": len(settled),
        "profitto_u": round(pnl, 2),
        "roi_pct": round(pnl / staked * 100, 2) if staked else None,
        "percentuale_vinte": round(won / len(settled) * 100, 1) if settled else None,
        "quota_media": round(statistics.fmean(b.quota for b in settled), 3) if settled else None,
        "clv_medio_pct": round(statistics.fmean(clvs), 2) if clvs else None,
    }


def summary(bets: list[Bet]) -> dict:
    settled = sorted([b for b in bets if b.risultato != "in attesa"], key=lambda b: (b.data, b.id))
    pending = [b for b in bets if b.risultato == "in attesa"]
    base = _group_stats(settled)

    # andamento cassa e drawdown massimo
    cum, peak, max_dd, curve = 0.0, 0.0, 0.0, []
    for b in settled:
        cum += profit(b)
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)
        curve.append({"data": b.data, "partita": b.partita, "saldo_u": round(cum, 2)})

    # atteso dal modello vs realizzato
    exp = [(b.prob_modello_pct / 100) * b.stake * (b.quota - 1) - (1 - b.prob_modello_pct / 100) * b.stake
           for b in settled if b.prob_modello_pct is not None]
    expected_wins = sum(b.prob_modello_pct / 100 for b in settled if b.prob_modello_pct is not None)
    actual_wins = sum(1 for b in settled if b.prob_modello_pct is not None and b.risultato in ("vinta", "mezza vinta"))

    # significativita': ROI per unita' e CLV
    per_unit = [profit(b) / b.stake for b in settled]
    t_roi = None
    if len(per_unit) >= 10 and statistics.pstdev(per_unit) > 0:
        t_roi = statistics.fmean(per_unit) / (statistics.stdev(per_unit) / math.sqrt(len(per_unit)))
    clvs = [c for c in (clv_pct(b) for b in settled) if c is not None]
    t_clv = None
    if len(clvs) >= 10 and statistics.pstdev(clvs) > 0:
        t_clv = statistics.fmean(clvs) / (statistics.stdev(clvs) / math.sqrt(len(clvs)))
    clv_beat = round(sum(1 for c in clvs if c > 0) / len(clvs) * 100, 1) if clvs else None

    groups = {}
    for key, attr in (("per_mercato", "mercato"), ("per_fiducia", "fiducia"), ("per_campionato", "campionato"),
                      ("per_bookmaker", "bookmaker")):
        g: dict[str, list[Bet]] = {}
        for b in settled:
            g.setdefault(getattr(b, attr) or "n.d.", []).append(b)
        groups[key] = {k: _group_stats(v) for k, v in sorted(g.items(), key=lambda kv: -len(kv[1]))}

    return {
        **base,
        "in_attesa": len(pending),
        "stake_in_attesa_u": round(sum(b.stake for b in pending), 2),
        "drawdown_max_u": round(max_dd, 2),
        "profitto_atteso_modello_u": round(sum(exp), 2) if exp else None,
        "vinte_attese_modello": round(expected_wins, 1) if exp else None,
        "vinte_effettive_con_prob": actual_wins if exp else None,
        "clv_battuto_pct": clv_beat,
        "clv_campione": len(clvs),
        "t_stat_roi": None if t_roi is None else round(t_roi, 2),
        "t_stat_clv": None if t_clv is None else round(t_clv, 2),
        "verdetto": _verdict(len(settled), base["roi_pct"], t_roi, len(clvs), base["clv_medio_pct"], t_clv),
        "andamento": curve,
        **groups,
    }


def _verdict(n: int, roi, t_roi, n_clv: int, clv, t_clv) -> list[str]:
    v = []
    if n < 50:
        v.append(f"Campione ancora troppo piccolo ({n} giocate chiuse): qualsiasi ROI e' dominato dalla fortuna. "
                 "Servono almeno 200-300 giocate per un giudizio sul risultato.")
    elif t_roi is not None:
        if t_roi >= 2:
            v.append(f"ROI {roi:+.1f}% statisticamente significativo (t = {t_roi:.1f}): indizio concreto di un vantaggio reale.")
        elif t_roi <= -2:
            v.append(f"ROI {roi:+.1f}% significativamente negativo (t = {t_roi:.1f}): il metodo, cosi' com'e', perde.")
        else:
            v.append(f"ROI {roi:+.1f}% non ancora distinguibile dal caso (t = {t_roi:.1f}).")
    if n_clv < 30:
        v.append(f"Registra la quota di chiusura di ogni giocata: il CLV (ora {n_clv} giocate) e' l'indicatore piu' rapido "
                 "del vantaggio, affidabile gia' dopo 50-100 giocate.")
    elif t_clv is not None:
        if t_clv >= 2 and clv > 0:
            v.append(f"Batti la quota di chiusura in media del {clv:+.2f}% (t = {t_clv:.1f}): segnale forte di vantaggio, "
                     "anche se il saldo ancora non lo mostra.")
        elif clv is not None and clv <= 0:
            v.append(f"CLV medio {clv:+.2f}%: in media prendi quote peggiori di quelle di chiusura. "
                     "Nel lungo periodo e' difficile essere in profitto cosi'.")
        else:
            v.append(f"CLV medio {clv:+.2f}%, non ancora significativo (t = {t_clv:.1f}).")
    return v
