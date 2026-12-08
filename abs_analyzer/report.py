"""Esportazione del report in Markdown."""
from __future__ import annotations

from .pipeline import AnalysisResult
from .schemas import Pick


def _pick_md(p: Pick, title: str = "") -> str:
    q = lambda x, f="{:.2f}": "-" if x is None else f.format(x)  # noqa: E731
    return (
        f"{title}**{p.mercato} - {p.esito}**  \n"
        f"Probabilita' {p.probabilita_pct:.1f}% | quota fair {q(p.quota_fair)} | quota minima {q(p.quota_consigliata_min)} | "
        f"miglior quota {q(p.quota_migliore)} ({p.bookmaker_migliore or '-'}) | EV {q(p.valore_atteso_pct, '{:+.1f}%')} | "
        f"fiducia {p.fiducia} | stake {p.stake_unita:g}u  \n"
        f"{p.motivazione}\n"
    )


def to_markdown(res: AnalysisResult) -> str:
    s, q, r = res.snapshot, res.quant, res.report
    out = [f"# {s.home_team} - {s.away_team}", f"{s.league or ''} {s.kickoff or ''}".strip(), ""]
    if q.get("stato_partita"):
        out += [f"**{q['stato_partita']['stato']}** - {q['stato_partita']['nota']}", ""]
    if q.get("live"):
        out += [f"**{q['live']['stato']}** - quote CU in-play. {q['live']['nota']}", ""]
    if r:
        out += ["## Verdetto", r.verdetto_sintetico, "", "## Pronostico principale", _pick_md(r.pronostico_principale), "",
                "## Alternative"]
        out += [_pick_md(p, "- ") for p in r.pronostici_alternativi]
        sections = [
            ("Money line (1X2)", r.lettura_money_line),
            ("Handicap asiatico: quota vs spread", r.lettura_handicap_asiatico),
            ("Total line: quota vs linea", r.lettura_total_line),
            ("Correlazione spread / total", r.correlazione_spread_total),
            ("Comparazione bookmaker e value bet", r.comparazione_bookmaker_value),
            ("Flussi di denaro, sharp e smart money", r.flussi_denaro_sharp_smart),
            ("Statistiche pre-partita", r.analisi_statistica),
            ("Asian Conf Trend e ACX", r.analisi_trend_abs),
            ("Corner", r.analisi_corner),
            ("Over 0.5 primo tempo", r.analisi_over05_ht),
        ]
        for t, body in sections:
            if body:
                out += [f"## {t}", body, ""]
        out += ["## Rischi e segnali contrari"] + [f"- {x}" for x in r.rischi_e_segnali_contrari] + [""]
        out += ["## Mercati da evitare"] + [f"- {x}" for x in r.mercati_da_evitare] + [""]
        out += ["## Affidabilita' dei dati", r.affidabilita_dati, ""]
    pr = q.get("pronostico_regole") or {}
    if pr.get("pronostico_principale"):
        mp = pr["pronostico_principale"]
        out += ["## Pronostico a regole",
                f"**{mp['mercato']} - {mp['esito']}** · {mp['prob_pct']}% · quota equa {mp['quota_fair']} · minima {mp['quota_minima']} · "
                f"fiducia {mp['fiducia']} · stake {mp['stake_unita']:g}u"]
        out += [f"*{mp.get('tipo', '')}* — valore: {mp.get('valore', '-')}"]
        out += [f"- {x}" for x in mp["motivi"]]
        out += [f"- Nota: {x}" for x in pr.get("note", [])]
        if pr.get("book_in_ritardo"):
            out += ["- Book in ritardo: " + "; ".join(f"{c['esito']} a {c['miglior_quota']} ({c['bookmaker']}, EV {c['ev_pct']:+.1f}%)"
                                                     for c in pr["book_in_ritardo"])]
        if pr["alternative"]:
            out += ["", "Alternative: " + "; ".join(f"{c['esito']} ({c['prob_pct']}%, equa {c['quota_fair']})" for c in pr["alternative"])]
        out += [""] + [f"- Evitare: {x}" for x in pr["da_evitare"]] + [""]
    two = q.get("analisi_due_tempi")
    if two:
        out += ["## Analisi a due tempi",
                f"Movimento prima della finestra finale: {two['movimento_prima_della_finestra']} · "
                f"nella finestra finale: {two['movimento_finestra_finale']}"]
        out += [f"- ⚠️ {x}" for x in two["inversioni"]] + [f"- {x}" for x in two["note"]] + [""]
    eq = q.get("equilibrio_e_correlazioni")
    if eq:
        out += ["## Equilibrio delle quote e correlazioni"] + [f"- {x}" for x in eq["sintesi"] + eq["correlazioni"]] + [""]
    m = q.get("modello", {})
    if m:
        g = m["gol_attesi_consenso_cu"]
        out += ["## Modello quantitativo",
                f"Gol attesi: casa {g['casa']} - ospite {g['ospite']} (totale {g['totale']}); "
                f"linea AH equa {m['linea_AH_equa']}, total line equa {m['total_line_equa']}", ""]
    if res.sources:
        out += ["## Fonti web"] + [f"- [{x['titolo']}]({x['url']})" for x in res.sources[:40]] + [""]
    out += ["---", "_Analisi generata automaticamente a scopo informativo. Il gioco e' vietato ai minori e puo' causare "
            "dipendenza: gioca responsabilmente._"]
    return "\n".join(out)
