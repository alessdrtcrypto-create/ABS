"""Lettura delle tabelle "Next Game" di AsianBetSoccer.

Il sito carica i dati da file JavaScript del tipo
    https://botbot3.space/tables/v4/<stats>/tablenext/day<N>/<book_hash>.js
che contengono chiamate getDatanext1(...) (squadre, campionato, orario, 1X2) e
getData2(...) / getData2none(...) (handicap, total, punti, payout, trend), collegate
dal primo argomento (indice di riga). Questo modulo trasforma quel file nel JSON di
dati usato dal motore (schemas.ExtractedData), senza eseguire JavaScript.
"""
from __future__ import annotations

import ast
import re
import warnings
from datetime import datetime, timezone

DATA_HOST = "https://botbot3.space"
BOOKS = {
    "188bet": "5910238007a2615a09fbe595ce0496e6955a53ac",
    "bet365": "86f9caa237d01733aa21fcc56cbe72bc3e80e15f",
    "sbobet": "ba88b5a236cc5b533026b4dc0cf9183af304dbf2",
    "crown": "05f5092cb16f3297f95a2eb4589adf772c2d6541",
    "12bet": "bacd877e544d683aaeeb560e99c68020b47a0a1e",
    "18bet": "9e8796fb4378316489390fed6da5f6e33084e5c4",
    "avgodds": "9369a4eed5ae67b353e901cdebdea75e30927a00",
}
_BOOK_MENU = {"188bet": "188bet", "bet365": "bet365", "sbobet": "sbobet", "crown": "crown", "12bet": "12bet",
              "18bet": "18bet", "avgodds": "avgodds"}
_hash_cache: dict[str, str] = {}


def book_hash(book: str) -> str:
    """Codice attuale del book. Il sito cambia periodicamente questi codici: li rilegge dal menu dei book
    della pagina nextgame.html (una volta per processo); se non ci riesce usa quelli memorizzati in BOOKS."""
    if not _hash_cache:
        try:
            import urllib.request
            req = urllib.request.Request("https://www.asianbetsoccer.com/nextgame.html", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                html = r.read().decode("utf-8", errors="ignore")
            for h, name in re.findall(r"<option[^>]*value=['\"]([0-9a-f]{40})['\"][^>]*>\s*([^<\s]+)", html):
                _hash_cache[name.strip().lower()] = h
        except Exception:
            pass
    return _hash_cache.get(_BOOK_MENU.get(book, book), BOOKS[book])


BOOK_LABEL = {"188bet": "188bet", "bet365": "Bet365", "sbobet": "Sbobet", "crown": "Crown", "12bet": "12bet",
              "18bet": "18bet", "avgodds": "Avg"}

NEXT1_ARGS = ["lcl", "pn", "lc", "fv", "acx", "curl", "league", "home", "datetime", "curr1", "currX", "curr2",
              "open1", "openX", "open2", "away"]
DATA2_ARGS = ("lcl, pn, lc, fv, curl, s1c, s1o, s1d, s2c, s2o, s2d, o1c, o1o, o1v, o1cd, o1od, o2c, o2o, o2v, o2cd, "
              "o2od, tc, to, td, oc, oo, ov, ocd, ood, uc, uo, uv, ucd, uod, pto, ptod, ptuo, ptuod, payo, payod, payuo, "
              "payuod, curr1, open1, currX, openX, curr2, open2, tot, QFT1AH, QFTXAH, QFT2AH, QFT1, QFTX, QFT2, QFT1X, "
              "QFT12, QFTX2, QFTOVT, QFTUNT, QFTTT, QFTOV05, QFTUN05, QFTOV15, QFTUN15, QFTOV25, QFTUN25, QFTOV35, "
              "QFTUN35, QFTOV45, QFTUN45, QFTT1, QFTT2, QFTT3, QFTT4, QFTT5, QFTT6, QFTGG, QFTNG, QFTH05, QFTH15, QFTH25, "
              "QFTA05, QFTA15, QFTA25, QFTM16, QFTM15, QFTM14").split(", ")
DATA2NONE_ARGS = ("lcl, pn, lc, fv, acx, curl, s1d, s1c, s1o, o1v, o1cd, o1c, o1od, o1o, td, tc, to, ov, ocd, oc, ood, "
                  "oo, ptod, pto, ptuod, ptuo, s2d, s2c, s2o, o2v, o2cd, o2c, o2od, o2o, uv, ucd, uc, uod, uo, payod, "
                  "payo, payuod, payuo, tipsStr, st, curr1, open1, currX, openX, curr2, open2").split(", ")


def table_url(book: str = "sbobet", day: int = 0, stats: str = "A") -> str:
    return f"{DATA_HOST}/tables/v4/{stats}/tablenext/day{day}/{book_hash(book)}.js"


def fetch_table(book: str = "sbobet", day: int = 0, stats: str = "A", timeout: int = 30) -> str:
    """Scarica la tabella Next Game (richiede che l'host dei dati sia raggiungibile)."""
    import time
    import urllib.request
    url = f"{table_url(book, day, stats)}?date={int(time.time() * 1000)}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.asianbetsoccer.com/nextgame.html"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="ignore")


def _calls(js: str, name: str) -> list[list]:
    out = []
    for m in re.finditer(r"\b%s\((.*?)\)(?=\s*[;+,)]|\s*$)" % re.escape(name), js, re.S):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                args = ast.literal_eval("[" + m.group(1) + "]")
        except (ValueError, SyntaxError):
            continue
        out.append(args)
    return out


def _f(v):
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace("%", ""))
    except ValueError:
        return None


def parse_table(js: str) -> dict[int, dict]:
    """Ritorna {indice: {campi grezzi}} unendo getDatanext1 e getData2/getData2none."""
    rows: dict[int, dict] = {}
    for a in _calls(js, "getDatanext1"):
        rows.setdefault(a[0], {}).update(dict(zip(NEXT1_ARGS, a)))
    for a in _calls(js, "getData2"):
        rows.setdefault(a[0], {}).update({k: v for k, v in zip(DATA2_ARGS, a) if k not in ("curr1", "open1", "currX", "openX", "curr2", "open2") or v not in (None, "")})
    for a in _calls(js, "getData2none"):
        d = dict(zip(DATA2NONE_ARGS, a))
        d["tot"] = 0
        rows.setdefault(a[0], {}).update({k: v for k, v in d.items() if k not in ("curr1", "open1", "currX", "openX", "curr2", "open2") or v not in (None, "")})
    return {k: v for k, v in rows.items() if "home" in v and "tc" in v}


def _pct(n, tot):
    return round(100 * n / tot) if tot else 0


def to_extracted(row: dict, book: str = "sbobet") -> dict:
    """Converte una riga grezza nel dizionario di schemas.ExtractedData."""
    bk = BOOK_LABEL.get(book, book)
    ko = row.get("datetime")
    q = [
        dict(bookmaker=bk, market="AH", period="FT", open_line=_f(row.get("s1o")), open_a=_f(row.get("o1o")), open_draw=None,
             open_b=_f(row.get("o2o")), cur_line=_f(row.get("s1c")), cur_a=_f(row.get("o1c")), cur_draw=None,
             cur_b=_f(row.get("o2c")), points=_f(row.get("pto")), payout=_f(row.get("payo")), raw_text=None),
        dict(bookmaker=bk, market="OU", period="FT", open_line=_f(row.get("to")), open_a=_f(row.get("oo")), open_draw=None,
             open_b=_f(row.get("uo")), cur_line=_f(row.get("tc")), cur_a=_f(row.get("oc")), cur_draw=None,
             cur_b=_f(row.get("uc")), points=_f(row.get("ptuo")), payout=_f(row.get("payuo")), raw_text=None),
    ]
    c1, o1 = _f(row.get("curr1")), _f(row.get("open1"))
    if c1 and o1 and c1 > 1.0 and o1 > 1.0:
        q.append(dict(bookmaker=bk, market="1X2", period="FT", open_line=None, open_a=o1, open_draw=_f(row.get("openX")),
                      open_b=_f(row.get("open2")), cur_line=None, cur_a=c1, cur_draw=_f(row.get("currX")),
                      cur_b=_f(row.get("curr2")), points=None, payout=None, raw_text=None))
    q = [x for x in q if None not in (x["cur_a"], x["cur_b"]) and (x["market"] == "1X2" or x["cur_line"] is not None)]
    trends = []
    tot = int(_f(row.get("tot")) or 0)
    if tot > 0:
        g = lambda k: int(_f(row.get(k)) or 0)
        e1, ex, e2, ov, un, gg, ng, mg = g("QFT1"), g("QFTX"), g("QFT2"), g("QFTOV25"), g("QFTUN25"), g("QFTGG"), g("QFTNG"), g("QFTM14")
        trends.append(dict(bookmaker=bk, is_average=book == "avgodds", tot=tot, euro_1=e1, euro_x=ex, euro_2=e2,
                           euro_1_pct=_pct(e1, tot), euro_x_pct=_pct(ex, tot), euro_2_pct=_pct(e2, tot),
                           over25=ov, under25=un, over25_pct=_pct(ov, tot), under25_pct=_pct(un, tot),
                           gg=gg, ng=ng, gg_pct=_pct(gg, tot), ng_pct=_pct(ng, tot),
                           mg14_yes=mg, mg14_no=tot - mg, mg14_yes_pct=_pct(mg, tot), mg14_no_pct=_pct(tot - mg, tot), acx=None))
    return dict(home_team=row["home"], away_team=row["away"], league=row.get("league"), kickoff=ko,
                page_type="book_singolo", odds_format="decimal", live_minute=None, score_home=None, score_away=None,
                corners_home=None, corners_away=None, quotes_are_live=False, quotes=q, trends=trends,
                extraction_notes=[f"Tabella Next Game AsianBetSoccer ({bk}), letta in automatico; quote pre-partita."])


def upcoming(rows: dict[int, dict], now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    out = []
    for r in rows.values():
        try:
            ko = datetime.fromisoformat(str(r.get("datetime")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if ko > now:
            out.append(r)
    return sorted(out, key=lambda r: r["datetime"])


# ------------------------------------------------------------------ Pagina di confronto (oddsComp)
def comparison_url(match_id: str) -> str:
    return f"{DATA_HOST}/tables/v4/oddsComp/{match_id}.js"


def fetch_comparison(match_id: str, timeout: int = 30) -> str:
    import time
    import urllib.request
    url = f"{comparison_url(match_id)}?date={int(time.time() * 1000)}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.asianbetsoccer.com/oddsComp.html"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="ignore")


def match_ids(js_table: str) -> dict[str, str]:
    """{"Casa - Ospite": id della pagina di confronto} dalla tabella Next Game."""
    out = {}
    for a in _calls(js_table, "getDatanext1"):
        d = dict(zip(NEXT1_ARGS, a))
        if d.get("curl"):
            out[f"{d['home']} - {d['away']}"] = d["curl"]
    return out


def _block(js: str, el: str) -> str:
    m = re.search(r'\$\("#%s"\)\.html\("(.*?)"\);' % el, js, re.S)
    return m.group(1) if m else ""


def _cells(row_html: str) -> list[tuple[str, str]]:
    out = []
    for attr, c in re.findall(r"<td([^>]*)>(.*?)</td>", row_html, re.S):
        cl = re.search(r"class='([^']*)'", attr)
        out.append((cl.group(1) if cl else "", re.sub(r"<[^>]+>", "", c).strip()))
    return out


def _book_name(label: str) -> tuple[str, bool]:
    if label.lower().startswith("avg"):
        return "Avg", True
    return label, False


def parse_comparison(js: str, stats: str = "A") -> dict:
    """Converte la pagina di confronto quote di una partita nel dizionario di MatchSnapshot (page_type comparatore)."""
    h1 = _block(js, "tablematch1")
    names = re.findall(r"class='name'[^>]*>([^<]*)<", h1)
    league = re.search(r"<td colspan='9'>([^<]+)</td>", h1)
    ko = re.search(r"id='timeval' value=([0-9TZ:\-]+)", h1)
    books, eu = [], {}
    for m in re.finditer(r"class='bnfsd'>([^<]+)</td>(.*?)</tr><tr class='bnfs'>(.*?)</tr>", h1, re.S):
        bk, _ = _book_name(m.group(1).strip())
        cur = [v for _, v in _cells(m.group(2)) if re.fullmatch(r"\d+\.\d+", v)]
        op = [v for _, v in _cells(m.group(3)) if re.fullmatch(r"\d+\.\d+", v)]
        books.append(m.group(1).strip())
        if len(cur) == 3 and len(op) == 3:
            eu[bk] = ([float(x) for x in cur], [float(x) for x in op])
    rows = [r for r in re.findall(r"<tr[^>]*>(.*?)</tr>", _block(js, "tablematch2"), re.S)]
    pairs = []
    for i, r in enumerate(rows):
        c = _cells(r)
        if c and c[0][1] == "H" and i + 1 < len(rows):
            pairs.append((c, _cells(rows[i + 1])))
    quotes, trends = [], []
    for label, (hc, ac) in zip(books, pairs):
        bk, avg = _book_name(label)
        hv = [v for _, v in hc]
        av = [v for _, v in ac]
        try:
            s1c, s1o, o1c, o1o, tc, to = _f(hv[1]), _f(hv[2]), _f(hv[4]), _f(hv[5]), _f(hv[6]), _f(hv[7])
            oc, oo, pto, ptuo = _f(hv[10]), _f(hv[11]), _f(hv[12]), _f(hv[13])
            o2c, o2o, uc, uo, payo, payuo = _f(av[4]), _f(av[5]), _f(av[8]), _f(av[9]), _f(av[10]), _f(av[11])
        except IndexError:
            continue
        if None not in (s1c, o1c, o2c):
            quotes.append(dict(bookmaker=bk, market="AH", period="FT", open_line=s1o, open_a=o1o, open_draw=None, open_b=o2o,
                               cur_line=s1c, cur_a=o1c, cur_draw=None, cur_b=o2c, points=pto, payout=payo, raw_text=None))
        if None not in (tc, oc, uc):
            quotes.append(dict(bookmaker=bk, market="OU", period="FT", open_line=to, open_a=oo, open_draw=None, open_b=uo,
                               cur_line=tc, cur_a=oc, cur_draw=None, cur_b=uc, points=ptuo, payout=payuo, raw_text=None))
        if bk in eu:
            (c1, cx, c2), (p1, px, p2) = eu[bk]
            quotes.append(dict(bookmaker=bk, market="1X2", period="FT", open_line=None, open_a=p1, open_draw=px, open_b=p2,
                               cur_line=None, cur_a=c1, cur_draw=cx, cur_b=c2, points=None, payout=None, raw_text=None))
        tot_cell = next((v for cl, v in hc if "t25" in cl or cl.startswith("t")), None)
        tot = int(_f(tot_cell) or 0)
        if tot > 0:
            def grp(cls):
                return [int(_f(v) or 0) for cl, v in hc if cl.split()[-2:] == [f"{stats}FT", cls]]
            e, ou, gg, mg = grp("A1"), grp("B3"), grp("C1"), grp("mg14")
            acx = hv[-1] if hv and not re.fullmatch(r"[\d.%-]*", hv[-1]) else None
            if len(e) == 3 and len(ou) == 2 and len(gg) == 2 and len(mg) == 2:
                trends.append(dict(bookmaker=bk, is_average=avg, tot=tot, euro_1=e[0], euro_x=e[1], euro_2=e[2],
                                   euro_1_pct=_pct(e[0], tot), euro_x_pct=_pct(e[1], tot), euro_2_pct=_pct(e[2], tot),
                                   over25=ou[0], under25=ou[1], over25_pct=_pct(ou[0], tot), under25_pct=_pct(ou[1], tot),
                                   gg=gg[0], ng=gg[1], gg_pct=_pct(gg[0], tot), ng_pct=_pct(gg[1], tot),
                                   mg14_yes=mg[0], mg14_no=mg[1], mg14_yes_pct=_pct(mg[0], tot), mg14_no_pct=_pct(mg[1], tot),
                                   acx=acx or None))
    return dict(home_team=names[0] if names else "?", away_team=names[1] if len(names) > 1 else "?",
                league=league.group(1) if league else None, kickoff=ko.group(1) if ko else None, page_type="comparatore",
                odds_format="decimal", live_minute=None, score_home=None, score_away=None, corners_home=None,
                corners_away=None, quotes_are_live=False, quotes=quotes, trends=trends,
                extraction_notes=["Pagina di confronto AsianBetSoccer letta in automatico; quote pre-partita. Crown = 188bet (clone)."])


# ------------------------------------------------------------------ Tabella Live (partite appena iniziate)
LIVE1_ARGS = ["lcl", "pn", "lc", "fv", "acx", "curl", "league", "redh", "yelh", "home", "minute", "ggh_ft", "ggh_ht",
              "gga_ht", "curr1", "currX", "curr2", "open1", "openX", "open2", "reda", "yela", "away", "gga_ft",
              "cornh", "corna", "status"]


def fetch_live(book: str = "sbobet", stats: str = "A", timeout: int = 30) -> str:
    """Scarica la tabella Live: contiene il codice della pagina di confronto anche dopo il calcio d'inizio."""
    import time
    import urllib.request
    url = f"{DATA_HOST}/tables/v4/{stats}/livegame/{book_hash(book)}.js?date={int(time.time() * 1000)}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.asianbetsoccer.com/livegame.html"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="ignore")


def live_matches(js_live: str) -> list[dict]:
    """Partite in corso: [{partita, campionato, id, minuto}] (minuto None se non numerico, es. HT)."""
    out = []
    for a in _calls(js_live, "getDatalive1"):
        d = dict(zip(LIVE1_ARGS, a))
        if not d.get("curl"):
            continue
        mm = re.match(r"\s*(\d+)", str(d.get("minute", "")))
        out.append({"partita": f"{d['home']} - {d['away']}", "campionato": d.get("league", ""), "id": d["curl"],
                    "minuto": int(mm.group(1)) if mm else None})
    return out


def next_matches(js_table: str) -> list[dict]:
    """Tutte le partite della tabella Next Game: [{partita, campionato, id, kickoff}]."""
    out = []
    for a in _calls(js_table, "getDatanext1"):
        d = dict(zip(NEXT1_ARGS, a))
        if d.get("curl"):
            out.append({"partita": f"{d['home']} - {d['away']}", "campionato": d.get("league", ""), "id": d["curl"],
                        "kickoff": str(d.get("datetime", ""))})
    return out
