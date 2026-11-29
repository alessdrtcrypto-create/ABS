import json
from pathlib import Path

import pytest

from abs_analyzer.corners import corner_model
from abs_analyzer.engine import analyze
from abs_analyzer.llm import parse_research_stats
from abs_analyzer.odds import detect_pair_format, devig_power, parse_line, split_quarter, to_decimal
from abs_analyzer.poisson import ah_home_q, fit_lambdas, markets_from_lambdas, ou_over_q, score_matrix
from abs_analyzer.schemas import MatchSnapshot

EXAMPLE = Path(__file__).parent.parent / "examples" / "esempio_stringa.json"


@pytest.mark.parametrize("raw,val", [("0.5/1", 0.75), ("-0/0.5", -0.25), ("2.5/3", 2.75), ("1", 1.0), ("-1.25", -1.25), ("2-2.5", 2.25)])
def test_parse_line(raw, val):
    assert parse_line(raw) == pytest.approx(val)


def test_split_quarter():
    assert split_quarter(-0.75) == [-1.0, -0.5]
    assert split_quarter(2.5) == [2.5]


def test_formats():
    assert detect_pair_format(0.95, 0.91) == "hk"
    assert detect_pair_format(-0.95, 0.88) == "malay"
    assert detect_pair_format(1.95, 1.91) == "decimal"
    assert to_decimal(0.9, "hk") == pytest.approx(1.9)
    assert to_decimal(-0.8, "malay") == pytest.approx(2.25)


def test_devig_power_sums_to_one():
    p = devig_power([1.6, 4.2, 5.5])
    assert sum(p) == pytest.approx(1.0)
    assert p[0] > p[1] > p[2]


@pytest.mark.parametrize("lh,la,ah,ou", [(1.6, 1.0, -0.5, 2.5), (1.1, 1.4, 0.25, 2.25), (2.3, 0.7, -1.5, 3.25)])
def test_fit_recovers_lambdas(lh, la, ah, ou):
    m = score_matrix(lh, la, rho=-0.05)
    f = fit_lambdas(ah, ah_home_q(m, ah), ou, ou_over_q(m, ou), rho=-0.05)
    assert f.lh == pytest.approx(lh, abs=1e-3)
    assert f.la == pytest.approx(la, abs=1e-3)


def test_markets_consistency():
    mk = markets_from_lambdas(1.5, 1.1)
    assert sum(mk["1X2"].values()) == pytest.approx(1.0)
    assert mk["under_over"]["2.5"]["over"] + mk["under_over"]["2.5"]["under"] == pytest.approx(1.0)
    assert 0 < mk["primo_tempo"]["over_0.5"] < mk["under_over"]["0.5"]["over"]


def test_example_analysis():
    snap = MatchSnapshot.model_validate_json(EXAMPLE.read_text(encoding="utf-8"))
    r = analyze(snap)
    assert "errore" not in r
    assert r["flussi_denaro"]["direzione_sharp"] == "casa"
    assert r["evoluzione_op_cu"]["Over 2.5"]["delta_pp"] > 0
    assert r["modello"]["gol_attesi_consenso_cu"]["casa"] > r["modello"]["gol_attesi_consenso_cu"]["ospite"]
    json.dumps(r)  # serializzabile


def test_sign_fix():
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    for q in data["quotes"]:
        if q["market"] == "AH" and q["bookmaker"] == "Bet365":
            q["open_line"], q["cur_line"] = 0.75, 1.0  # segno invertito
    r = analyze(MatchSnapshot.model_validate(data))
    assert any("invertito" in w for w in r["avvisi"])


def test_corners_with_stats():
    c = corner_model(1.6, 1.0, {"corner_casa_battuti_in_casa": 6.5, "corner_ospite_subiti_in_trasferta": 6.0,
                                "corner_ospite_battuti_in_trasferta": 3.5, "corner_casa_subiti_in_casa": 4.0})
    assert c["corner_attesi"]["casa"] > c["corner_attesi"]["ospite"]
    assert 0 < c["totale_over"]["9.5"] < 1


def test_parse_research_stats():
    txt = "dossier...\n```json\n{\"media_corner_campionato\": 9.8}\n```"
    assert parse_research_stats(txt) == {"media_corner_campionato": 9.8}
