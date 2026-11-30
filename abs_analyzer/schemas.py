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


class ConfTrend(BaseModel):
    """Sezione 'Asian Conf Trend' di AsianBetSoccer: esiti storici delle partite con la stessa
    configurazione di quote del bookmaker (TOT = numero di partite del campione)."""

    bookmaker: str = Field(description="Nome del bookmaker, oppure 'Avg' per la riga 'Avg Odds and Stats'")
    is_average: bool = Field(description="True per la riga 'Avg Odds and Stats'")
    tot: Optional[int] = Field(description="Colonna TOT: numero di partite del campione storico")
    euro_1: Optional[int] = Field(description="Euro Odds 1: conteggio vittorie casa")
    euro_x: Optional[int]
    euro_2: Optional[int]
    euro_1_pct: Optional[float] = Field(description="Percentuale sotto il conteggio (es. 40 per '40%')")
    euro_x_pct: Optional[float]
    euro_2_pct: Optional[float]
    over25: Optional[int] = Field(description="2,5 Gol Ov: conteggio")
    under25: Optional[int]
    over25_pct: Optional[float]
    under25_pct: Optional[float]
    gg: Optional[int] = Field(description="GG/NG Yes: conteggio partite con entrambe a segno")
    ng: Optional[int]
    gg_pct: Optional[float]
    ng_pct: Optional[float]
    mg14_yes: Optional[int] = Field(description="MG 1-4 Yes: conteggio partite con 1-4 gol totali")
    mg14_no: Optional[int]
    mg14_yes_pct: Optional[float]
    mg14_no_pct: Optional[float]
    acx: Optional[str] = Field(description="Testo della colonna ACX (suggerimento), es. 'MG 1-3 2T', '1+ Gls 2T'; null se vuota")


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
    live_minute: Optional[int] = Field(default=None, description="Minuto di gioco se la partita e' IN CORSO (es. 10 per \"10'\"); null se pre-partita. 'HT' = 45")
    score_home: Optional[int] = Field(default=None, description="Gol attuali squadra di casa (solo live)")
    score_away: Optional[int] = Field(default=None, description="Gol attuali squadra ospite (solo live)")
    corners_home: Optional[int] = Field(default=None, description="Corner attuali casa (cella 'ck', es. '2 - 0' -> 2)")
    corners_away: Optional[int] = Field(default=None, description="Corner attuali ospite")
    quotes_are_live: bool = Field(default=False, description=(
        "False (predefinito): anche a partita in corso le quote OP/CU di AsianBetSoccer sono PRE-MATCH "
        "(CU = ultima quota prima del fischio d'inizio). True solo se le quote sono davvero in-play."))
    quotes: list[MarketQuote]
    trends: list[ConfTrend] = Field(default_factory=list, description="Righe 'Asian Conf Trend' (una per bookmaker + riga Avg)")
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
    analisi_trend_abs: str = Field(default="", description="Lettura di Asian Conf Trend (storico configurazioni) e suggerimenti ACX")
    analisi_corner: str
    analisi_over05_ht: str
    rischi_e_segnali_contrari: list[str]
    mercati_da_evitare: list[str]
    affidabilita_dati: str
