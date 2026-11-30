"""Gestione delle stringhe LIVE: minuto, punteggio e corner correnti.

IMPORTANTE: su AsianBetSoccer, anche quando la partita e' in corso, le quote OP/CU restano quelle PRE-MATCH
(CU = chiusura). Le correzioni live si applicano solo se `quotes_are_live` e' True.

Convenzioni dei mercati asiatici in-play:
- Handicap asiatico live: si applica ai gol segnati DA ADESSO alla fine (il punteggio attuale e' azzerato).
- Over/Under live: la linea si riferisce al totale FINALE (gol gia' segnati inclusi).
- 1X2 live: risultato finale (punteggio attuale + gol futuri).
Le quote di apertura (OP) sono pre-partita: per confrontarle con quelle live vanno riportate al minuto attuale.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

MATCH_MINUTES = 96.0  # 90' + recuperi medi (circa 2' nel 1T e 4' nel 2T)
FIRST_HALF_END = 47.0


@dataclass
class LiveState:
    minute: int
    score_home: int = 0
    score_away: int = 0
    corners_home: Optional[int] = None
    corners_away: Optional[int] = None

    @property
    def goals(self) -> int:
        return self.score_home + self.score_away

    @property
    def elapsed(self) -> float:
        """Minuti 'effettivi' trascorsi sulla scala di 96'."""
        m = float(self.minute)
        return m + 2.0 if m > 45 else m

    @property
    def remaining_fraction(self) -> float:
        """Quota dei gol attesi della partita ancora da giocare."""
        return max(MATCH_MINUTES - self.elapsed, 1.0) / MATCH_MINUTES

    @property
    def in_first_half(self) -> bool:
        return self.minute < 45

    @property
    def rest_first_half_share(self) -> float:
        """Quota dei gol RIMANENTI attesa entro la fine del 1T (0 se siamo nel 2T)."""
        if not self.in_first_half:
            return 0.0
        return max(FIRST_HALF_END - self.minute, 0.0) / max(MATCH_MINUTES - self.elapsed, 1.0)

    @property
    def second_half_share(self) -> float:
        """Quota dei gol rimanenti che cadra' nel 2T (1 se siamo gia' nel 2T)."""
        return 1.0 - self.rest_first_half_share

    def label(self) -> str:
        c = ""
        if self.corners_home is not None and self.corners_away is not None:
            c = f", corner {self.corners_home}-{self.corners_away}"
        return f"LIVE {self.minute}' sul {self.score_home}-{self.score_away}{c}"


def from_snapshot(snap) -> Optional[LiveState]:
    """Stato live da usare NEI CALCOLI: solo se le quote sono davvero in-play (quotes_are_live).
    Su AsianBetSoccer le quote restano pre-match anche a partita iniziata."""
    if not getattr(snap, "quotes_are_live", False):
        return None
    return match_state(snap)


def match_state(snap) -> Optional[LiveState]:
    """Stato della partita (minuto, punteggio, corner) a solo scopo informativo."""
    m = getattr(snap, "live_minute", None)
    if m is None or m <= 0:
        return None
    return LiveState(
        minute=int(m),
        score_home=int(getattr(snap, "score_home", None) or 0),
        score_away=int(getattr(snap, "score_away", None) or 0),
        corners_home=getattr(snap, "corners_home", None),
        corners_away=getattr(snap, "corners_away", None),
    )
