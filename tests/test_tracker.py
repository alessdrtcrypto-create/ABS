import pytest

from abs_analyzer.tracker import Bet, Registro, clv_pct, profit, summary


def _b(**kw):
    base = dict(partita="A - B", mercato="Multigol", esito_giocato="1-4", quota=1.30, stake=1.0)
    base.update(kw)
    return Bet(**base)


def test_profit_variants():
    assert profit(_b(risultato="vinta", quota=2.0, stake=2)) == pytest.approx(2.0)
    assert profit(_b(risultato="persa", stake=2)) == -2
    assert profit(_b(risultato="mezza vinta", quota=1.9)) == pytest.approx(0.45)
    assert profit(_b(risultato="mezza persa")) == -0.5
    assert profit(_b(risultato="rimborsata")) == 0
    assert profit(_b()) is None


def test_clv():
    assert clv_pct(_b(quota=2.10, quota_chiusura=2.00)) == pytest.approx(5.0)
    assert clv_pct(_b()) is None


def test_summary_and_verdict():
    bets = [_b(risultato="vinta", quota=1.30, prob_modello_pct=80, quota_chiusura=1.25) for _ in range(8)]
    bets += [_b(risultato="persa", quota=1.30, prob_modello_pct=80, quota_chiusura=1.32) for _ in range(2)]
    bets.append(_b())
    s = summary(bets)
    assert s["giocate"] == 10 and s["in_attesa"] == 1
    assert s["profitto_u"] == pytest.approx(8 * 0.3 - 2)
    assert s["roi_pct"] == pytest.approx(4.0)
    assert s["vinte_attese_modello"] == 8.0
    assert s["clv_battuto_pct"] == 80.0
    assert s["drawdown_max_u"] >= 0
    assert any("troppo piccolo" in v for v in s["verdetto"])
    assert "Multigol" in s["per_mercato"]


def test_registro_persistenza(tmp_path):
    p = tmp_path / "reg.json"
    r = Registro(p)
    b = r.add(_b())
    r.update(b.id, risultato="vinta", quota_chiusura=1.28)
    r2 = Registro(p)
    assert r2.get(b.id).risultato == "vinta"
    assert r2.get(b.id).quota_chiusura == 1.28
    r2.remove(b.id)
    assert Registro(p).bets == []
