"""Modelli dati (Pydantic) usati per estrazione, analisi e pronostico."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

MarketType = Literal["AH", "OU", "1X2"]
Period = Literal["FT", "HT"]


class MarketQuote(BaseModel):
    """Una riga della stringa asiatica: un bookmaker, un mercato, apertura (OP) e attuale (CU)."""

    bookmaker: str = Field(description="Nome del bookmaker (es. Pinnacle, SBOBET, 188Bet, Bet365)")
    market: MarketType = Field(description="AH = handicap asiatico, OU = Under/Over (total line), 1X2 = money line europea")
    period: Period = Field(description="FT = finale, HT = primo tempo")
    open_line: Optional[float] = Field(
        description="Linea OP. AH: handicap della SQUADRA DI CASA (negativo = casa favorita, es. -0.75; positivo = casa riceve). OU: total line (es. 2.75). 1X2: null."
    )
    open_a: Optional[float] = Field(description="Quota OP: AH=casa, OU=over, 1X2=1")
    open_draw: Optional[float] = Field(description="Quota OP del pareggio (solo 1X2, altrimenti null)")
    open_b: Optional[float] = Field(description="Quota OP: AH=ospite, OU=under, 1X2=2")
    cur_line: Optional[float] = Field(description="Linea CU (stessa convenzione di open_line)")
    cur_a: Optional[float] = Field(description="Quota CU: AH=casa, OU=over, 1X2=1")
    cur_draw: Optional[float] = Field(description="Quota CU del pareggio (solo 1X2)")
    cur_b: Optional[float] = Field(description="Quota CU: AH=ospite, OU=under, 1X2=2")
    points: Optional[float] = Field(description="Valore della colonna Pt (Points) cosi' come appare, con segno")
    payout: Optional[float] = Field(description="Valore della colonna Pay (Payout %) cosi' come appare, con segno")
    raw_text: Optional[str] = Field(description="Testo grezzo letto per la riga (linee nel formato originale, es. '0.5/1')")


class MatchSnapshot(BaseModel):
    """Tutti i dati leggibili da uno (o piu') screenshot AsianBetSoccer."""

    home_team: str
    away_team: str
    league: Optional[str]
    kickoff: Optional[str] = Field(description="Data/ora calcio d'inizio se visibile")
    page_type: Literal["comparatore", "book_singolo", "sconosciuto"]
    odds_format: Literal["decimal", "hk", "malay", "indo", "unknown"] = Field(
        description="Formato delle quote AH/OU nell'immagine"
    )
    quotes: list[MarketQuote]
    extraction_notes: list[str] = Field(description="Valori illeggibili, dubbi di lettura, convenzioni dedotte")


# ---------------------------------------------------------------- Pronostico finale

class Pick(BaseModel):
    mercato: str = Field(description="Es. '1X2', 'Handicap asiatico', 'Under/Over FT', 'Over 0.5 HT', 'Multigol', 'Corner', 'Goal/NoGoal', 'Doppia chance'")
    esito: str = Field(description="Esito preciso, es. 'Over 2.5', 'Casa -0.25', 'Multigol 2-4', 'Over 9.5 corner'")
    probabilita_pct: float = Field(description="Probabilita' stimata 0-100")
    quota_fair: Optional[float] = Field(description="Quota equa = 100/probabilita'")
    quota_consigliata_min: Optional[float] = Field(description="Quota minima alla quale la giocata ha senso")
    quota_migliore: Optional[float] = Field(description="Miglior quota osservata, se nota")
    bookmaker_migliore: Optional[str]
    valore_atteso_pct: Optional[float] = Field(description="EV % alla miglior quota, se calcolabile")
    fiducia: Literal["alta", "media", "bassa"]
    stake_unita: float = Field(description="Stake suggerito in unita' (0.5 - 3)")
    motivazione: str


class PredictionReport(BaseModel):
    partita: str
    verdetto_sintetico: str = Field(description="2-4 frasi: lettura complessiva e scelta finale")
    pronostico_principale: Pick
    pronostici_alternativi: list[Pick] = Field(description="3-8 alternative su mercati diversi (1X2, gol, multigol, HT, corner...)")
    lettura_money_line: str
    lettura_handicap_asiatico: str
    lettura_total_line: str
    correlazione_spread_total: str
    comparazione_bookmaker_value: str
    flussi_denaro_sharp_smart: str
    analisi_statistica: str = Field(description="Classifica, forma, gol casa/trasferta, H2H, infortuni")
    analisi_corner: str
    analisi_over05_ht: str
    rischi_e_segnali_contrari: list[str]
    mercati_da_evitare: list[str]
    affidabilita_dati: str
