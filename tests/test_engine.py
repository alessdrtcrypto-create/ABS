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


# ---------------------------------------------------------------- layout reale AsianBetSoccer (vista Advance)

REAL = Path(__file__).parent.parent / "examples" / "atletico_mineiro_vasco.json"


def _real():
    return analyze(MatchSnapshot.model_validate_json(REAL.read_text(encoding="utf-8")))


def test_real_avg_row_excluded():
    r = _real()
    names = [b["nome"] for b in r["bookmaker_analizzati"]]
    assert names == ["188bet", "Bet365", "Sbobet", "Crown", "12bet", "18bet"]


def test_real_market_reading():
    r = _real()
    # spread 0 -> -0.25 su tutti i book e 1X2 in calo sulla casa: denaro verso la casa
    assert r["flussi_denaro"]["direzione_sharp"] == "casa"
    assert r["flussi_denaro"]["accordo_book_sharp_pct"] == 100
    assert r["evoluzione_op_cu"]["1"]["delta_pp"] > 3
    # over in aumento / under in calo: gol attesi in leggero calo
    assert r["evoluzione_op_cu"]["gol_attesi_totali"]["delta"] < 0
    assert r["modello"]["linea_AH_equa"] == "-0.25"


def test_real_trends_and_acx():
    tr = _real()["trend_abs"]
    assert tr["riferimento"] == "riga Avg Odds and Stats" and tr["campione_riferimento"] == 337
    assert set(tr["campioni_piccoli"]) == {"Sbobet", "18bet"}
    mg = next(c for c in tr["confronto_con_modello"] if c["esito"] == "Multigol 1-4")
    assert mg["trend_pct"] == 80.0 and abs(mg["differenza_pp"]) < 3
    acx = {a["esito"]: a for a in tr["acx_valutati"]}
    assert acx["Multigol 1-3 2° tempo"]["citato_da"] == ["188bet", "Crown", "Avg"]
    assert "Almeno 1 gol 2° tempo" in acx


def test_acx_parser():
    from abs_analyzer.trends import evaluate_acx

    mk = {"multigol": {"1-3": 0.6}}
    out = evaluate_acx("1+ Gls 2T, MG 1-3 2T", 2.7, 0.45, mk)
    assert {o["esito"] for o in out} == {"Multigol 1-3 2° tempo", "Almeno 1 gol 2° tempo"}
    assert evaluate_acx("MG 1-3", 2.7, 0.45, mk)[0]["prob_modello"] == 0.6


def test_validation_real_ok():
    from abs_analyzer.validation import validate

    v = validate(MatchSnapshot.model_validate_json(REAL.read_text(encoding="utf-8")))
    assert v["esito"] == "OK", v


def test_validation_catches_misreads():
    from abs_analyzer.validation import validate

    data = json.loads(REAL.read_text(encoding="utf-8"))
    for q in data["quotes"]:
        if q["bookmaker"] == "Sbobet" and q["market"] == "AH":
            q["cur_a"] = 2.80  # cifra letta male
    for t in data["trends"]:
        if t["bookmaker"] == "Avg":
            t["gg_pct"] = 55  # percentuale letta male
    v = validate(MatchSnapshot.model_validate(data))
    assert any("Avg" in e and "GG/NG" in e for e in v["errori"])
    assert any("Sbobet AH CU" in e for e in v["errori"]) or any("AH CU a" in w for w in v["avvisi"])


# ---------------------------------------------------------------- partite live

LIVE = Path(__file__).parent.parent / "examples" / "miedz_polonia_live.json"


def test_match_in_progress_quotes_prematch_by_default():
    r = analyze(MatchSnapshot.model_validate_json(LIVE.read_text(encoding="utf-8")))
    assert r["live"] is None and "in corso" in r["stato_partita"]["stato"]
    assert r["evoluzione_op_cu"]["gol_attesi_totali"]["op"] > 3  # nessuna riduzione per il tempo


def test_live_time_adjustment():
    data = json.loads(LIVE.read_text(encoding="utf-8"))
    data["quotes_are_live"] = True
    r = analyze(MatchSnapshot.model_validate(data))
    assert r["live"]["minuto"] == 10 and r["live"]["corner"] == "2-0"
    # la total resta a 3 dopo 10' senza gol: rispetto all'apertura riportata al minuto, il mercato vuole PIU' gol
    assert r["evoluzione_op_cu"]["gol_attesi_totali"]["delta"] > 0.2
    assert r["flussi_denaro"]["direzione_sharp"] == "ospite"
    assert r["corner"]["corner_attesi"]["casa"] > 2  # include i 2 corner gia' battuti


def test_live_score_offset():
    from abs_analyzer.live import LiveState
    from abs_analyzer.poisson import markets_from_lambdas

    mk = markets_from_lambdas(0.6, 0.4, live=LiveState(minute=70, score_home=1, score_away=0))
    assert mk["1X2"]["1"] > 0.6  # in vantaggio a 20' dalla fine
    assert mk["under_over"]["0.5"]["over"] == pytest.approx(1.0)  # un gol c'e' gia'
    assert mk["primo_tempo"] is None  # primo tempo finito
    assert mk["goal_nogoal"]["Goal"] == pytest.approx(1 - __import__("math").exp(-0.4), abs=0.02)


def test_live_first_half_share():
    from abs_analyzer.live import LiveState

    s = LiveState(minute=10)
    assert 0.4 < s.rest_first_half_share < 0.5 and s.remaining_fraction == pytest.approx(86 / 96)
    assert LiveState(minute=60).rest_first_half_share == 0


def test_equilibrium_and_line_move_refinement():
    r = analyze(MatchSnapshot.model_validate_json((Path(__file__).parent.parent / "examples" / "goztepe_trabzonspor_live.json").read_text(encoding="utf-8")))
    eq = r["equilibrio_e_correlazioni"]
    assert eq["total"]["linea_principale"] == 2.75
    # 3 -> 2.75 con over stabile: steam sull'under riconosciuto su (quasi) tutti i book
    assert "steam" in eq["correlazioni"][1]
    lab = next(b for b in r["per_bookmaker"] if b["bookmaker"] == "Sbobet")["mercati"]["OU_FT"]["lettura"]
    assert "steam vero su under" in lab


# ---------------------------------------------------------------- aperture fuori mercato

def _ex(name):
    return analyze(MatchSnapshot.model_validate_json((Path(__file__).parent.parent / "examples" / f"{name}.json").read_text(encoding="utf-8")))


def test_offmarket_openings_are_not_smart_money():
    r = _ex("guarani_trinidense")  # Bet365/18bet aperti con l'ospite favorito e poi allineati
    fl = r["flussi_denaro"]
    assert any("Bet365" in a for a in fl["allineamenti_esclusi"]) and any("18bet" in a for a in fl["allineamenti_esclusi"])
    assert not any("Solo i book soft" in s or "DIVERGENZA" in s for s in fl["smart_money"])
    for name in ("goztepe_trabzonspor_live", "cagliari_milan", "latina_grosseto", "odense_nordsjaelland"):
        assert not any("DIVERGENZA" in s or "Solo i book soft" in s for s in _ex(name)["flussi_denaro"]["smart_money"]), name


def test_convergence_from_opposite_openings():
    fl = _ex("arba_saida")["flussi_denaro"]
    assert fl["convergenza_da_aperture_opposte"] is True
    assert not any(s.startswith("STEAM") for s in fl["smart_money"])


def test_real_steam_still_detected():
    for name in ("miedz_polonia_live", "maccabipt_hapoelpt", "catanzaro_avellino"):
        assert any(s.startswith("STEAM") for s in _ex(name)["flussi_denaro"]["smart_money"]), name


def test_soft_catch_up_is_not_public_money():
    fl = _ex("sevilla_malaga")["flussi_denaro"]
    assert not any("Solo i book soft" in s for s in fl["smart_money"])
    assert any("raggiungere il livello" in s for s in fl["smart_money"])
