from datetime import datetime, timezone

from abs_analyzer.scanner import scan
from abs_analyzer.scraper import parse_table, to_extracted
from abs_analyzer.schemas import MatchSnapshot

JS = """var x = 1; getDatanext1(1, 1, 'sf1', '0,0_2.5,2.5|X', '', 'abc', 'Italy Serie A', 'Cagliari', '2026-12-12T14:00:00Z', '2.82', '3.15', '2.63', '2.42', '3.15', '2.69', 'Venezia') +
getData2none(1, 1, 'sf1', '0,0_2.5,2.5|X', '', 'abc', 'N', 0, 0, '7U', '3', '2.09', '3', '1.85', 'N', 2.5, 2.5, '3U', '3', '2.12', '3', '2.02', '6', 44, '2', 15, 'N', 0, 0, '7D', '3', '1.85', '4', '2.05', '3D', '4', '1.81', '3', '1.86', '4', '0.9%', '2', '0.8%', '', '', '2.82', '2.42', '3.15', '3.15', '2.63', '2.69');"""


def test_parse_e_conversione():
    rows = parse_table(JS)
    d = to_extracted(rows[1])
    snap = MatchSnapshot.model_validate(d)
    ah = next(q for q in snap.quotes if q.market == "AH")
    ou = next(q for q in snap.quotes if q.market == "OU")
    assert (ah.open_a, ah.cur_a, ah.cur_b) == (1.85, 2.09, 1.85)
    assert (ou.cur_line, ou.cur_a, ou.cur_b) == (2.5, 2.12, 1.81)
    assert any(q.market == "1X2" and q.cur_a == 2.82 for q in snap.quotes)


def test_scan_esclude_partite_iniziate():
    assert scan(JS, now=datetime(2026, 12, 12, 15, tzinfo=timezone.utc)) == []
    r = scan(JS, now=datetime(2026, 12, 12, 13, tzinfo=timezone.utc))
    assert len(r) == 1 and r[0]["pronostico"]


def test_parse_confronto():
    from abs_analyzer.scraper import parse_comparison
    js = ('$("#tablematch1").html("<tr><td colspan=\'9\'>Italy Serie A</td></tr><tr><td>H</td><td class=\'name\' colspan=\'2\'>Cagliari</td>'
          '<td rowspan=\'2\' colspan=\'2\' id=\'timeval\' value=2026-12-12T14:00:00Z></td></tr><tr><td>A</td><td class=\'name\' colspan=\'2\'>Venezia</td></tr>'
          '<tr class=\'bnfs\'><td colspan=\'3\' rowspan=\'2\' class=\'bnfsd\'>Sbobet</td><td class=\'dark\'>1</td><td>2.84</td><td class=\'dark\'>X</td><td>3.13</td><td class=\'dark\'>2</td><td>2.63</td></tr>'
          '<tr class=\'bnfs\'><td>2.42</td><td>3.15</td><td>2.69</td></tr>");'
          '$("#tablematch2").html("<tr><td>H</td><td class=\'SN\'>0</td><td>0</td><td></td><td>2.12</td><td>1.85</td><td>2.25</td><td>2.5</td><td>O</td><td></td><td>1.88</td><td>2.02</td><td>49</td><td>-32</td>'
          '<td class=\'t25\'>10</td><td class=\'AFT A1\'>4</td><td class=\'AFT A1\'>3</td><td class=\'AFT A1\'>3</td><td class=\'AFT B3\'>4</td><td class=\'AFT B3\'>6</td>'
          '<td class=\'AFT C1\'>5</td><td class=\'AFT C1\'>5</td><td class=\'AFT mg14\'>8</td><td class=\'AFT mg14\'>2</td><td>MG 1-3</td></tr>'
          '<tr><td>A</td><td>0</td><td>0</td><td></td><td>1.83</td><td>2.05</td><td>U</td><td></td><td>2.04</td><td>1.86</td><td>1.0%</td><td>1.1%</td></tr>");')
    d = parse_comparison(js)
    snap = MatchSnapshot.model_validate(d)
    assert snap.home_team == "Cagliari" and snap.page_type == "comparatore"
    ou = next(q for q in snap.quotes if q.market == "OU")
    assert (ou.open_line, ou.cur_line, ou.cur_a, ou.cur_b) == (2.5, 2.25, 1.88, 2.04)
    assert snap.trends[0].tot == 10 and snap.trends[0].over25 == 4 and snap.trends[0].acx == "MG 1-3"


def test_bet365_in_ritardo():
    from abs_analyzer.scanner import bet365_in_ritardo
    pr = {"book_in_ritardo": [
        {"esito": "Casa -0.25 (handicap asiatico)", "miglior_quota": 2.05, "bookmaker": "Bet365", "quota_fair": 1.92, "ev_pct": 6.8, "prob_pct": 52.0},
        {"esito": "Over 2.5", "miglior_quota": 1.95, "bookmaker": "Sbobet", "quota_fair": 1.90, "ev_pct": 2.6, "prob_pct": 52.6},
    ]}
    out = bet365_in_ritardo(pr)
    assert len(out) == 1 and out[0]["quota"] == 2.05 and out[0]["stake"] == 1.0
    assert bet365_in_ritardo({}) == []


def test_quota_sbobet():
    from abs_analyzer.scanner import quota_sbobet
    data = {"quotes": [
        {"bookmaker": "Sbobet", "market": "AH", "period": "FT", "cur_line": -0.75, "cur_a": 1.95, "cur_b": 1.93},
        {"bookmaker": "Sbobet", "market": "OU", "period": "FT", "cur_line": 2.75, "cur_a": 1.88, "cur_b": 2.0},
        {"bookmaker": "Sbobet", "market": "1X2", "period": "FT", "cur_a": 1.7, "cur_draw": 3.8, "cur_b": 4.9},
        {"bookmaker": "Bet365", "market": "AH", "period": "FT", "cur_line": -0.5, "cur_a": 1.8, "cur_b": 2.05},
    ]}
    assert quota_sbobet(data, "Ospite +0.75 (handicap asiatico)") == "Sbobet @1.93"
    assert quota_sbobet(data, "Casa -0.50 (handicap asiatico)").startswith("Sbobet linea casa -0.75")
    assert quota_sbobet(data, "Under 2.75") == "Sbobet @2.0"
    assert quota_sbobet(data, "Under 3.5").startswith("Sbobet linea 2.75")
    assert quota_sbobet(data, "X") == "Sbobet @3.8"
    assert quota_sbobet(data, "Goal") is None


def test_movimenti_e_contro_movimento():
    from abs_analyzer.scanner import contro_movimento, movimenti

    def q(bk, mk, ol, oa, od, ob, cl, ca, cd, cb):
        return {"bookmaker": bk, "market": mk, "period": "FT", "open_line": ol, "open_a": oa, "open_draw": od,
                "open_b": ob, "cur_line": cl, "cur_a": ca, "cur_draw": cd, "cur_b": cb}
    # mercato che si sposta verso casa su spread e 1X2
    data = {"quotes": [q("Sbobet", "AH", 0.0, 1.95, None, 1.95, -0.25, 1.95, None, 1.95),
                       q("12bet", "AH", 0.0, 1.95, None, 1.95, -0.25, 1.90, None, 2.00),
                       q("Sbobet", "1X2", None, 2.6, 3.2, 2.8, None, 2.3, 3.3, 3.2),
                       q("Avg", "1X2", None, 2.6, 3.2, 2.8, None, 5.0, 3.3, 1.5)]}
    m = movimenti(data)
    assert m["stato"] == "concordi" and m["spread"] > 0.1 and m["moneyline"] > 2
    assert "casa" in m["testo"]
    assert contro_movimento("Ospite +0.25 (handicap asiatico)", m)
    assert contro_movimento("2", m) and contro_movimento("X2", m)
    assert not contro_movimento("Casa -0.25 (handicap asiatico)", m)
    assert not contro_movimento("Over 2.5", m)
    assert not contro_movimento("Ospite +0.25", None)
    # mercato fermo: nessun blocco
    fermo = {"quotes": [q("Sbobet", "AH", 0.0, 1.95, None, 1.95, 0.0, 1.95, None, 1.95),
                        q("Sbobet", "1X2", None, 2.6, 3.2, 2.8, None, 2.6, 3.2, 2.8)]}
    mf = movimenti(fermo)
    assert mf["stato"] == "fermi" and not contro_movimento("2", mf)
    assert movimenti({"quotes": []}) is None


def test_lettura_spread_total():
    from abs_analyzer.scanner import lettura_spread_total, under_bloccato

    def q(bk, mk, cl, ca, cb):
        return {"bookmaker": bk, "market": mk, "period": "FT", "cur_line": cl, "cur_a": ca, "cur_b": cb}
    data = {"quotes": [q("Sbobet", "AH", -1.0, 1.95, 1.95), q("Sbobet", "OU", 2.25, 1.90, 2.00),
                       q("12bet", "OU", 2.5, 2.2, 1.7)]}
    lt = lettura_spread_total(data)
    assert lt["tendenza"] == "over" and lt["linea_gol"] == 2.25 and "Over" in lt["testo"]
    assert under_bloccato("Under 2.25", lt) and not under_bloccato("Over 2.25", lt)
    data2 = {"quotes": [q("Sbobet", "AH", -0.25, 1.95, 1.95), q("Sbobet", "OU", 2.25, 1.90, 2.00)]}
    lt2 = lettura_spread_total(data2)
    assert lt2["tendenza"] is None and not under_bloccato("Under 2.25", lt2)
    assert lettura_spread_total({"quotes": []}) is None


def test_ntfy(monkeypatch):
    from abs_analyzer.notify import invia_ntfy, testo_giocata
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    assert invia_ntfy("t", "m") == "non configurato"
    t, c = testo_giocata({"partita": "A - B", "ora_ita": "15:00", "esito": "Casa -0.25", "quota": 2.05,
                          "sbobet": "Sbobet @1.95", "fair": 1.92, "ev": 6.8, "prob": 52.0, "stake": 1.0,
                          "campionato": "Serie A", "mov": "spread -> casa"})
    assert t == "ABS 15:00 A - B" and "Casa -0.25 @2.05 su Bet365" in c and "Sbobet @1.95" in c and "EV +6.8%" in c


def test_registra_giocate_interpreta():
    import importlib.util
    from abs_analyzer.notify import quota_minima, testo_giocata
    spec = importlib.util.spec_from_file_location("rg", "scripts/registra_giocate.py")
    rg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rg)
    x = {"partita": "A - B", "ora_ita": "15:00", "esito": "Under 2.75", "quota": 1.95, "sbobet": "Sbobet @1.80",
         "fair": 1.83, "ev": 6.6, "prob": 54.6, "stake": 1.0, "campionato": "Serie A", "mov": "fermi", "id": "abc123"}
    t, c = testo_giocata(x)
    assert f"almeno @{quota_minima(1.83)}" in c and quota_minima(1.83) == 1.86
    g = rg.interpreta({"title": t, "message": c, "time": 1766242800})
    assert g["rif"] == "abc123" and g["esito"] == "Under 2.75" and g["quota"] == 1.95 and g["fair"] == 1.83
    assert g["ev"] == 6.6 and g["campionato"] == "Serie A" and g["partita"] == "A - B" and g["sbobet"] == "Sbobet @1.80"
    assert rg.interpreta({"title": "ABS prova", "message": "ciao", "time": 0}) is None
