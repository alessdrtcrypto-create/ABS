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
    pr = _pick("latina_grosseto")  # steam casa + over (Serie C: segnale ridotto per la liquidita')
    assert pr["segnale_gol"] > 0.2 and pr["liquidita"] < 1
    assert pr["pronostico_principale"]["inclinazione"] > 0


def test_unplayable_main_rejected_and_value_handicap_preferred():
    pr = _pick("molynes_humblelions")  # steam casa fortissimo, 188bet/Crown in ritardo a -1
    m = pr["pronostico_principale"]
    assert m["mercato"] == "Handicap asiatico" and m["ev_pct"] > 2 and m["inclinazione"] > 0
    assert m["miglior_quota"] >= m["quota_minima"] and m["valore"] == "verificato"
    assert pr["book_in_ritardo"] and pr["book_in_ritardo"][0]["bookmaker"] in ("188bet", "Crown")


def test_every_match_has_pick_with_value_label_and_confidence():
    for f in EX.glob("*.json"):
        if f.name.startswith("esempio"):
            continue
        m = _pick(f.stem)["pronostico_principale"]
        assert m["fiducia"] in ("alta", "media", "bassa") and m["valore"] in ("verificato", "marginale", "da verificare", "assente")
        assert m["stake_unita"] in (0.5, 1.0, 2.0)
        if m["valore"] != "verificato":
            assert m["fiducia"] != "alta"  # mai fiducia alta senza valore verificato


def test_clones_counted_once_and_minor_league_discount():
    r = analyze(MatchSnapshot.model_validate_json((EX / "floridsdorf_voitsberg.json").read_text(encoding="utf-8")))
    assert any("Crown = 188bet" in c for c in r["flussi_denaro"]["book_clonati"])
    assert r["liquidita_campionato"]["fattore"] < 1
    pr = r["pronostico_regole"]
    assert pr["pronostico_principale"]["fiducia"] == "bassa"
    assert any("gia' nel prezzo" in n for n in pr["note"])


def test_two_time_analysis_detects_late_reversal():
    prev = MatchSnapshot.model_validate_json((EX / "floridsdorf_voitsberg.json").read_text(encoding="utf-8"))
    late = MatchSnapshot.model_validate_json((EX / "floridsdorf_voitsberg_kickoff.json").read_text(encoding="utf-8"))
    single = analyze(late)
    both = analyze(late, previous=prev)
    assert single["analisi_due_tempi"] is None
    two = both["analisi_due_tempi"]
    assert two["movimento_prima_della_finestra"]["gol_totali"] < 0 < two["movimento_finestra_finale"]["gol_totali"]
    assert any("TOTAL" in x for x in two["inversioni"])
    pr = both["pronostico_regole"]
    assert pr["segnale_gol"] > single["pronostico_regole"]["segnale_gol"]
    assert pr["pronostico_principale"]["inclinazione"] >= 0  # non piu' sul lato "pochi gol"
    assert pr["pronostico_principale"]["fiducia"] == "bassa"


def test_multigol_escluso_su_richiesta(monkeypatch):
    import json
    from abs_analyzer.engine import analyze
    from abs_analyzer.schemas import MatchSnapshot

    snap = MatchSnapshot.model_validate(json.load(open("examples/boulogne_rodez.json")))
    monkeypatch.setenv("ABS_EXCLUDE_MARKETS", "multigol")
    r = analyze(snap)["pronostico_regole"]
    tutti = [r["pronostico_principale"]] + r["alternative"] + r.get("candidati", [])
    assert all("multigol" not in (c["mercato"] + c["esito"]).lower() for c in tutti)
    monkeypatch.setenv("ABS_EXCLUDE_MARKETS", "")
    r = analyze(snap)["pronostico_regole"]
    assert any("multigol" in c["esito"].lower() for c in r.get("candidati", []))
