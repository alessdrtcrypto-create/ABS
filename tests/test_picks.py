from pathlib import Path

from abs_analyzer.engine import analyze
from abs_analyzer.schemas import MatchSnapshot

EX = Path(__file__).parent.parent / "examples"


def _pick(name):
    return analyze(MatchSnapshot.model_validate_json((EX / f"{name}.json").read_text(encoding="utf-8")))["pronostico_regole"]


def test_pick_structure_and_hierarchy():
    pr = _pick("catanzaro_avellino")  # under unanime + steam ospite
    m = pr["pronostico_principale"]
    assert pr["segnale_gol"] < -0.4
    assert m["esito"] in {"Under 3.5", "Multigol 1-4", "Multigol 1-3", "Under 2.5"}
    assert m["quota_minima"] > m["quota_fair"] and 60 <= m["prob_pct"] <= 90
    assert any("Over" in x for x in pr["da_evitare"])


def test_acx_never_main_and_low_dc_odds_excluded():
    for name in ("atletico_mineiro_vasco", "latina_grosseto", "maccabipt_hapoelpt"):
        m = _pick(name)["pronostico_principale"]
        assert m["mercato"] != "ACX", name
        assert m["esito"] not in {"1X", "X2"}, name  # doppia chance a quota sotto la equa


def test_convergence_blocks_side_picks():
    pr = _pick("arba_saida")
    assert pr["pronostico_principale"]["asse"] == "gol"
    assert any("segno" in x for x in pr["da_evitare"])


def test_over_signal_picks_over_family():
    pr = _pick("latina_grosseto")  # steam casa + over
    assert pr["segnale_gol"] > 0.3
    assert pr["pronostico_principale"]["inclinazione"] > 0


def test_unplayable_main_rejected_and_value_handicap_preferred():
    pr = _pick("molynes_humblelions")  # steam casa fortissimo, 188bet/Crown in ritardo a -1
    m = pr["pronostico_principale"]
    assert m["mercato"] == "Handicap asiatico" and m["ev_pct"] > 2 and m["inclinazione"] > 0
    assert m["miglior_quota"] >= m["quota_minima"]
