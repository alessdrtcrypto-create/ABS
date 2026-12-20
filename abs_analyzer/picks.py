"""Pronostico automatico a regole.

Applica la gerarchia di criteri fissata per il progetto:
  1. equilibrio delle quote (squilibrio del prezzo su handicap e total);
  2. correlazioni quota<->spread, quota<->total e spread<->total (movimenti in gol attesi, book per book);
  3. flussi di denaro (accordo tra i book, steam, convergenze e aperture anomale gia' escluse);
  4. Asian Conf Trend e ACX solo come conferma o spareggio.
Le probabilita' sono sempre quelle del modello sulle quote: le regole scelgono QUALE esito proporre.
"""
from __future__ import annotations

from typing import Optional


def _clip(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


# ------------------------------------------------------------------ segnali

def goal_signal(a: dict) -> tuple[float, list[str]]:
    """Segnale gol in [-1, 1]: positivo = piu' gol (over), negativo = meno gol (under)."""
    why = []
    eq = a.get("equilibrio_e_correlazioni") or {}
    tot = eq.get("total") or {}
    g1 = _clip((tot.get("squilibrio_pp") or 0) / 5)
    d_tot = ((a.get("evoluzione_op_cu") or {}).get("gol_attesi_totali") or {}).get("delta") or 0.0
    g2 = _clip(d_tot / 0.2)
    over = under = n = 0
    for e in a.get("per_bookmaker", []):
        if "total (" in (e.get("allineamento_apertura") or "") or e.get("clone_di"):
            continue
        m = e["mercati"].get("OU_FT")
        if not m or "direzione_denaro" not in m:
            continue
        n += 1
        over += m["direzione_denaro"] == "over"
        under += m["direzione_denaro"] == "under"
    g3 = (over - under) / n if n else 0.0
    g = 0.35 * g1 + 0.35 * g2 + 0.30 * g3
    if tot:
        why.append(f"equilibrio total {tot.get('linea_principale')}: squilibrio {tot.get('squilibrio_pp', 0):+.1f} punti verso "
                   f"{'over' if (tot.get('squilibrio_pp') or 0) > 0 else 'under'}")
    why.append(f"correlazione quota-total: gol attesi {d_tot:+.2f} dall'apertura; book indipendenti verso over {over}, "
               f"verso under {under} su {n}")
    return round(g, 3), why


def residual_pressure(a: dict, axis: str) -> float:
    """Pressione RESIDUA del prezzo (squilibrio a chiusura) in [-1, 1]: e' l'unica parte del segnale che il mercato
    non ha ancora incorporato. I movimenti apertura->chiusura sono informazione gia' nel prezzo."""
    eq = a.get("equilibrio_e_correlazioni") or {}
    sec = eq.get("total" if axis == "gol" else "handicap") or {}
    return _clip((sec.get("squilibrio_pp") or 0) / 5)


def side_signal(a: dict) -> tuple[float, list[str]]:
    """Segnale risultato in [-1, 1]: positivo = casa, negativo = ospite."""
    why = []
    eq = a.get("equilibrio_e_correlazioni") or {}
    ah = eq.get("handicap") or {}
    fl = a.get("flussi_denaro") or {}
    s1 = _clip((ah.get("squilibrio_pp") or 0) / 5)
    d_sup = ((a.get("evoluzione_op_cu") or {}).get("supremazia_casa") or {}).get("delta") or 0.0
    conv = bool(fl.get("convergenza_da_aperture_opposte"))
    s2 = 0.0 if conv else _clip(d_sup / 0.25)
    home = away = n = 0
    for e in a.get("per_bookmaker", []):
        if "handicap (" in (e.get("allineamento_apertura") or "") or e.get("clone_di"):
            continue
        m = e["mercati"].get("AH_FT")
        if not m or "direzione_denaro" not in m:
            continue
        n += 1
        home += m["direzione_denaro"] == "casa"
        away += m["direzione_denaro"] == "ospite"
    s3 = 0.0 if conv else ((home - away) / n if n else 0.0)
    s = 0.30 * s1 + 0.40 * s2 + 0.30 * s3
    if ah:
        why.append(f"equilibrio handicap {ah.get('linea_principale'):+.2f}: squilibrio {ah.get('squilibrio_pp', 0):+.1f} punti "
                   f"verso {'casa' if (ah.get('squilibrio_pp') or 0) > 0 else 'ospite'}")
    why.append(f"correlazione quota-spread: supremazia {d_sup:+.2f} gol dall'apertura; book indipendenti verso casa {home}, "
               f"verso ospite {away} su {n}"
               + (" (convergenza da aperture opposte: movimento non considerato)" if conv else ""))
    return round(s, 3), why


# ------------------------------------------------------------------ candidati

GOAL_MARKETS = [  # (esito, famiglia, chiave probabilita', inclinazione verso i gol)
    ("Over 1.5", "Under/Over", ("under_over", "1.5", "over"), 0.6),
    ("Over 2.5", "Under/Over", ("under_over", "2.5", "over"), 1.0),
    ("Under 2.5", "Under/Over", ("under_over", "2.5", "under"), -1.0),
    ("Under 3.5", "Under/Over", ("under_over", "3.5", "under"), -0.6),
    ("Multigol 1-3", "Multigol", ("multigol", "1-3"), -0.7),
    ("Multigol 1-4", "Multigol", ("multigol", "1-4"), -0.3),
    ("Multigol 2-4", "Multigol", ("multigol", "2-4"), 0.1),
    ("Multigol 2-5", "Multigol", ("multigol", "2-5"), 0.4),
    ("Goal", "Goal/NoGoal", ("goal_nogoal", "Goal"), 0.5),
    ("NoGoal", "Goal/NoGoal", ("goal_nogoal", "NoGoal"), -0.5),
]
SIDE_MARKETS = [  # (esito, famiglia, chiave, inclinazione verso la casa)
    ("1X", "Doppia chance", ("doppia_chance", "1X"), 0.6),
    ("X2", "Doppia chance", ("doppia_chance", "X2"), -0.6),
    ("1", "1X2", ("1X2", "1"), 1.0),
    ("2", "1X2", ("1X2", "2"), -1.0),
]
TREND_KEYS = {"Over 2.5": "Over 2.5", "Under 2.5": "Under 2.5", "Goal": "Goal", "NoGoal": "NoGoal",
              "Multigol 1-4": "Multigol 1-4", "1": "1", "2": "2"}


def _get(d: dict, path) -> Optional[float]:
    for k in path:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d if isinstance(d, (int, float)) else None


def _dc_odds(a: dict, esito: str, p: float) -> tuple[Optional[float], Optional[str], Optional[float]]:
    """Quota stimata della doppia chance dai 1X2 dei book (1/(1/o1+1/oX)): i book la quotano con margine simile."""
    rows = {}
    for q in (a.get("comparazione_e_value") or {}).get("tutte_le_quote", []):
        if q["mercato"] == "1X2":
            rows.setdefault(q["bookmaker"], {})[q["esito"]] = q["quota"]
    best = None
    for book, o in rows.items():
        pair = ("1", "X") if esito == "1X" else (("X", "2") if esito == "X2" else ("1", "2"))
        if all(k in o for k in pair):
            dc = 1 / (1 / o[pair[0]] + 1 / o[pair[1]])
            if best is None or dc > best[0]:
                best = (round(dc, 2), book)
    if not best:
        return None, None, None
    return best[0], best[1], round((p * best[0] - 1) * 100, 2)


def _best_odds(a: dict, mercato: str, esito: str) -> tuple[Optional[float], Optional[str], Optional[float]]:
    """Miglior quota osservata nello screenshot per un esito (solo 1X2 e U/O a linea .5)."""
    best = None
    for q in (a.get("comparazione_e_value") or {}).get("tutte_le_quote", []):
        ok = False
        if mercato == "1X2" and q["mercato"] == "1X2" and q["esito"] == esito:
            ok = True
        elif mercato == "Under/Over" and q["mercato"] == "OU":
            lab = f"{'Over' if q['esito'] == 'over' else 'Under'} {q['linea']}"
            ok = lab == esito
        if ok and (best is None or q["quota"] > best["quota"]):
            best = q
    if not best:
        return None, None, None
    return best["quota"], best["bookmaker"], best["ev_pct"]


def build_candidates(a: dict, g: float, s: float) -> list[dict]:
    pm = a["probabilita_mercati"]
    ta = a.get("trend_abs") or {}
    # lo storico ABS conta solo con un campione di almeno 30 partite
    trend = {c["esito"]: c for c in (ta.get("confronto_con_modello") or [])} if (ta.get("campione_riferimento") or 0) >= 30 else {}
    acx = {}
    for x in ((a.get("trend_abs") or {}).get("acx_valutati") or []):
        acx[x["esito"].replace(" partita", "")] = x
    conv = bool((a.get("flussi_denaro") or {}).get("convergenza_da_aperture_opposte"))
    out = []

    def add(esito, fam, p, tilt, axis, extra_why=None):
        if p is None or p <= 0.01:
            return
        signal = g if axis == "gol" else s
        coh = tilt * signal
        prob_score = _clip(1 - abs(p - 0.75) / 0.2)
        if fam == "Doppia chance":
            odds, book, ev = _dc_odds(a, esito, p)
        else:
            odds, book, ev = _best_odds(a, "1X2" if fam == "1X2" else fam, esito)
        val = 0.0
        if ev is not None:
            val = _clip(ev * 0.15, -0.3, 0.6) if ev > 0 else (-0.3 if ev < -4 else 0.0)
        tr, tr_txt = 0.0, None
        t = trend.get(TREND_KEYS.get(esito, ""))
        if t:
            if t["divergenza_significativa"] and t["differenza_pp"] < 0:
                tr, tr_txt = -0.3, f"storico ABS sotto il modello ({t['trend_pct']}% vs {t['modello_pct']}%, differenza significativa)"
            elif t["differenza_pp"] >= -4:
                tr = 0.25 if t["divergenza_significativa"] else 0.15
                tr_txt = f"storico ABS concorde ({t['trend_pct']}% vs {t['modello_pct']}% del modello)"
        ax = acx.get(esito)
        ac = min(0.1 * len(ax["citato_da"]), 0.3) if ax else 0.0
        score = prob_score + 1.2 * coh + val + tr + ac
        why = []
        if abs(signal) >= 0.15:
            dir_txt = ("piu' gol" if signal > 0 else "meno gol") if axis == "gol" else ("casa" if signal > 0 else "ospite")
            why.append(f"{'coerente' if coh > 0 else 'in contrasto'} con il segnale {dir_txt} ({signal:+.2f})")
        if tr_txt:
            why.append(tr_txt)
        if ax:
            why.append(f"suggerito da ACX ({', '.join(ax['citato_da'])})")
        if ev is not None:
            why.append(f"miglior quota {'stimata ' if fam == 'Doppia chance' else ''}{odds} ({book}), valore atteso {ev:+.1f}%")
        if extra_why:
            why.append(extra_why)
        out.append({"mercato": fam, "esito": esito, "prob_pct": round(p * 100, 1), "quota_fair": round(1 / p, 2),
                    "quota_minima": round(1 / p * 1.05, 2), "miglior_quota": odds, "bookmaker": book,
                    "ev_pct": ev, "asse": axis, "inclinazione": tilt, "coerenza": round(coh, 3),
                    "punteggio": round(score, 3), "motivi": why})

    for esito, fam, path, tilt in GOAL_MARKETS:
        add(esito, fam, _get(pm, path), tilt, "gol")
    for esito, fam, path, tilt in SIDE_MARKETS:
        add(esito, fam, _get(pm, path), tilt, "risultato",
            "convergenza da aperture opposte: segnale sul risultato inaffidabile" if conv else None)
    # handicap asiatico: migliore quota per linea e lato, con valore atteso rispetto al consenso
    best_ah: dict = {}
    for q in (a.get("comparazione_e_value") or {}).get("tutte_le_quote", []):
        if q["mercato"] != "AH" or not q.get("quota_fair_modello"):
            continue
        k = (q["esito"], q["linea"])
        if k not in best_ah or q["quota"] > best_ah[k]["quota"]:
            best_ah[k] = q
    for (side, line), q in best_ah.items():
        fair = q["quota_fair_modello"]
        p_eq = 1 / fair  # probabilita' "equivalente" (tiene conto di rimborsi e mezze vincite)
        tilt = 1.0 if side == "casa" else -1.0
        signal = s
        coh = tilt * signal
        ev = q["ev_pct"]
        prob_score = _clip(1 - abs(p_eq - 0.6) / 0.2)
        val = _clip(ev * 0.15, -0.3, 0.6) if ev > 0 else (-0.3 if ev < -4 else 0.0)
        name = f"{'Casa' if side == 'casa' else 'Ospite'} {line} (handicap asiatico)"
        why = [f"miglior quota {q['quota']} ({q['bookmaker']}), quota equa {fair}, valore atteso {ev:+.1f}%"]
        if abs(signal) >= 0.15:
            why.insert(0, f"{'coerente' if coh > 0 else 'in contrasto'} con il segnale {'casa' if signal > 0 else 'ospite'} ({signal:+.2f})")
        if conv:
            why.append("convergenza da aperture opposte: segnale sul risultato inaffidabile")
        out.append({"mercato": "Handicap asiatico", "esito": name, "prob_pct": round(p_eq * 100, 1), "quota_fair": fair,
                    "quota_minima": round(fair * 1.02, 2), "miglior_quota": q["quota"], "bookmaker": q["bookmaker"],
                    "ev_pct": ev, "asse": "risultato", "inclinazione": tilt, "coerenza": round(coh, 3),
                    "punteggio": round(prob_score + 1.2 * coh + val, 3), "motivi": why})

    # total line: migliore quota per linea e lato su TUTTE le linee (anche .25/.75/intere), come per l'handicap.
    # Backtest ago-dic 2026 (scripts/backtest_ou_bet365.py): Bet365 in ritardo sulle linee OU nuove +6.4% / +16.0%.
    best_ou: dict = {}
    for q in (a.get("comparazione_e_value") or {}).get("tutte_le_quote", []):
        if q["mercato"] != "OU" or not q.get("quota_fair_modello") or q.get("linea") is None:
            continue
        k = (q["esito"], float(q["linea"]))
        if k not in best_ou or q["quota"] > best_ou[k]["quota"]:
            best_ou[k] = q
    gia = {c["esito"] for c in out}
    for (side, line), q in best_ou.items():
        name = f"{'Over' if side == 'over' else 'Under'} {line:g}"
        if name in gia:
            continue
        fair = q["quota_fair_modello"]
        p_eq = 1 / fair
        tilt = 1.0 if side == "over" else -1.0
        coh = tilt * g
        ev = q["ev_pct"]
        prob_score = _clip(1 - abs(p_eq - 0.6) / 0.2)
        val = _clip(ev * 0.15, -0.3, 0.6) if ev > 0 else (-0.3 if ev < -4 else 0.0)
        why = [f"miglior quota {q['quota']} ({q['bookmaker']}), quota equa {fair}, valore atteso {ev:+.1f}%"]
        if abs(g) >= 0.15:
            why.insert(0, f"{'coerente' if coh > 0 else 'in contrasto'} con il segnale {'piu' if g > 0 else 'meno'} gol ({g:+.2f})")
        out.append({"mercato": "Under/Over linea asiatica", "esito": name, "prob_pct": round(p_eq * 100, 1),
                    "quota_fair": fair, "quota_minima": round(fair * 1.02, 2), "miglior_quota": q["quota"],
                    "bookmaker": q["bookmaker"], "ev_pct": ev, "asse": "gol", "inclinazione": tilt,
                    "coerenza": round(coh, 3), "punteggio": round(prob_score + 1.2 * coh + val, 3), "motivi": why})

    # mercati suggeriti da ACX non coperti sopra (1° tempo, 2° tempo, squadre)
    for name, x in acx.items():
        if any(c["esito"] == name for c in out):
            continue
        tilt = 0.3 if name.startswith("Almeno") else (-0.3 if "1-2" in name or "1-3" in name else 0.0)
        add(name, "ACX", x["prob_modello"], tilt, "gol")
    from .config import Settings

    excl = Settings().excluded_markets
    return [c for c in out if not any(m in c["mercato"].lower() or m in c["esito"].lower() for m in excl)]


def _value_class(c: dict) -> str:
    if c["ev_pct"] is None:
        return "da verificare"
    if c["ev_pct"] >= 1.5:
        return "verificato"
    if c["ev_pct"] >= 0:
        return "marginale"
    return "assente"


def rule_based_pick(a: dict, two: Optional[dict] = None) -> dict:
    """Sceglie SEMPRE un pronostico, ma distingue:
    - giocata di valore verificato (quota reale sopra la quota equa, tipicamente un book in ritardo sul flusso);
    - pronostico con valore da verificare (quota non visibile: va giocato solo se la quota reale supera la minima);
    - pronostico senza valore (quota reale sotto la equa: fiducia bassa, solo indicativo).
    I movimenti gia' avvenuti contano poco: a chiusura sono nel prezzo. Conta la pressione residua."""
    if "probabilita_mercati" not in a:
        return {"errore": "analisi incompleta"}
    from .config import league_liquidity

    liq, liq_txt = league_liquidity(a.get("campionato"))
    g_raw, why_g = goal_signal(a)
    s_raw, why_s = side_signal(a)
    if two:
        from .timing import combine_signals

        g_raw, s_raw = combine_signals(g_raw, s_raw, two)
        why_s = why_s + ["analisi a due tempi: il movimento dell'ultima finestra pesa il doppio"] + two["lettura_finestra"]
    g, s = round(g_raw * liq, 3), round(s_raw * liq, 3)
    cands = build_candidates(a, g, s)
    conv = bool((a.get("flussi_denaro") or {}).get("convergenza_da_aperture_opposte"))
    n_ind = (a.get("flussi_denaro") or {}).get("book_indipendenti") or 0
    res_g, res_s = residual_pressure(a, "gol"), residual_pressure(a, "risultato")
    for c in cands:
        c["valore"] = _value_class(c)

    def playable(c):
        return c["miglior_quota"] is None or c["miglior_quota"] >= c["quota_minima"]

    # 1) valore verificato nella direzione del flusso (o neutro): book in ritardo
    lagging = [c for c in cands if c["valore"] == "verificato" and c["coerenza"] >= 0 and c["prob_pct"] >= 35
               and c["mercato"] != "ACX" and not (conv and c["asse"] == "risultato")]
    lagging.sort(key=lambda c: -(c["ev_pct"] + 3 * c["coerenza"]))

    # 2) altrimenti il miglior esito coerente, preferendo quote non visibili (da verificare) a quote senza valore
    def eligible(c):
        if c["mercato"] in ("ACX", "Handicap asiatico", "Under/Over linea asiatica") or not playable(c):
            return False
        if c["prob_pct"] < 60 or c["coerenza"] < -0.25:
            return False
        if c["asse"] == "risultato":
            return abs(s) >= 0.5 and not conv and c["coerenza"] > 0
        return True

    ranked = sorted(cands, key=lambda c: -c["punteggio"])
    pool = [c for c in ranked if eligible(c)]
    pool.sort(key=lambda c: ({"da verificare": 0, "marginale": 0, "assente": 1}.get(c["valore"], 1), -c["punteggio"]))

    if lagging:
        main = lagging[0]
        tipo = "giocata di valore (book in ritardo rispetto al mercato)"
        strong = main["coerenza"] >= 0.3 and main["ev_pct"] >= 3
        fid = "alta" if strong and liq >= 0.85 else "media"
        stake = 2.0 if fid == "alta" else 1.0
    else:
        main = pool[0] if pool else (ranked[0] if ranked else None)
        if main is None:
            return {"errore": "nessun candidato"}
        res = res_g if main["asse"] == "gol" else res_s
        sig = g if main["asse"] == "gol" else s
        if main["valore"] == "assente":
            tipo = "pronostico senza valore (la quota attuale e' sotto quella equa)"
            fid, stake = "bassa", 0.5
        else:
            tipo = ("pronostico con valore da verificare: giocalo solo se la quota del tuo bookmaker e' almeno "
                    f"{main['quota_minima']}")
            solid = abs(sig) >= 0.4 and res * (1 if sig > 0 else -1) >= 0.3 and liq >= 0.85 and n_ind >= 3
            fid, stake = ("media", 1.0) if solid else ("bassa", 0.5)
    if two and two["inversioni"] and main.get("valore") != "verificato" and fid != "bassa":
        fid, stake = "bassa", 0.5  # inversione nell'ultima finestra: mercato instabile
    main = {**main, "tipo": tipo, "fiducia": fid, "stake_unita": stake}

    alts, seen = [], {main["esito"]}
    for c in ranked:
        if c["esito"] in seen or c["prob_pct"] < 50 or c["coerenza"] < -0.25:
            continue
        if c["valore"] == "assente" and c["mercato"] not in ("Handicap asiatico", "Under/Over linea asiatica"):
            continue
        if c["mercato"] in ("Handicap asiatico", "Under/Over linea asiatica") and c["valore"] != "verificato":
            continue
        if c["asse"] == "risultato" and (conv or abs(s) < 0.3 or c["coerenza"] <= 0):
            continue
        alts.append(c)
        seen.add(c["esito"])
        if len(alts) == 4:
            break

    avoid = []
    if g <= -0.35:
        avoid.append("Over 2.5 / Over della total line: va contro equilibrio e movimenti verso l'under")
    if g >= 0.35:
        avoid.append("Under 2.5 / Under della total line: va contro equilibrio e movimenti verso l'over")
    if abs(s) >= 0.5 and not conv:
        avoid.append(f"Esiti a favore della {'ospite' if s > 0 else 'casa'} (handicap e 1X2): vanno contro il flusso sul risultato")
    if abs(s) < 0.3 or conv:
        avoid.append("Puntare su un segno: nessun segnale affidabile sul risultato")

    notes = [f"liquidita' del campionato {liq_txt}: segnali ridotti al {int(liq * 100)}%"]
    if two:
        notes += [f"⚠️ INVERSIONE nell'ultima finestra - {x}" for x in two["inversioni"]] + two["note"]
    else:
        notes.append("screenshot singolo: per l'analisi a due tempi manda anche uno screenshot di 1-3 ore prima")
    clones = (a.get("flussi_denaro") or {}).get("book_clonati") or []
    if clones:
        notes.append("book con quote identiche contati una volta: " + "; ".join(clones))
    moved = abs(g_raw) >= 0.4 or abs(s_raw) >= 0.4
    if moved and not lagging and not two and max(abs(res_g), abs(res_s)) < 0.4:
        notes.append("il movimento del mercato e' gia' nel prezzo di chiusura: il valore c'era all'apertura. "
                     "Per sfruttare le ondate di denaro manda lo screenshot il prima possibile (meglio 1-3 ore prima)")
    notes.append("modello con code piu' realistiche (miscela sul ritmo di gioco): partite da molti gol meno sottostimate")

    value = [{"esito": f"{q['mercato']} {q['esito']} {q['linea'] or ''}".strip(), "quota": q["quota"], "bookmaker": q["bookmaker"],
              "ev_pct": q["ev_pct"]} for q in (a.get("comparazione_e_value") or {}).get("value_bet_quote_sovrastimate", [])]
    return {
        "metodo": "regole: valore verificato prima di tutto; poi equilibrio e correlazioni -> flussi -> Asian Conf Trend/ACX",
        "analisi_due_tempi": bool(two), "inversioni": (two or {}).get("inversioni", []),
        "segnale_gol": g, "segnale_risultato": s, "pressione_residua_gol": round(res_g, 2),
        "pressione_residua_risultato": round(res_s, 2), "liquidita": liq,
        "lettura_segnali": why_g + why_s,
        "pronostico_principale": main,
        "book_in_ritardo": lagging[:4],
        "alternative": alts,
        "value_bet": value,
        "da_evitare": avoid,
        "note": notes,
        "candidati": ranked,
    }
