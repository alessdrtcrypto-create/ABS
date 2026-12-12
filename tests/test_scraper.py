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
