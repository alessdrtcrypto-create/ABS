"""ABS Analyzer - interfaccia web.  Avvio:  streamlit run app.py"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import pandas as pd
import streamlit as st

from abs_analyzer.config import Settings
from abs_analyzer.engine import analyze
from abs_analyzer.pipeline import AnalysisResult, list_history, save_history
from abs_analyzer.report import to_markdown
from abs_analyzer.schemas import ConfTrend, MarketQuote, MatchSnapshot, Pick

st.set_page_config(page_title="ABS Analyzer - Stringhe asiatiche", page_icon="⚽", layout="wide")

EXAMPLE = Path(__file__).parent / "examples" / "atletico_mineiro_vasco.json"
QUOTE_COLS = list(MarketQuote.model_fields.keys())
TREND_COLS = list(ConfTrend.model_fields.keys())
ss = st.session_state
ss.setdefault("snapshot", None)
ss.setdefault("result", None)
ss.setdefault("prev_snapshot", None)


# ============================================================ sidebar

with st.sidebar:
    st.title("⚽ ABS Analyzer")
    st.caption("Analisi professionale delle stringhe asiatiche AsianBetSoccer")
    api_key = st.text_input("Chiave API Anthropic", type="password",
                            value=os.environ.get("ANTHROPIC_API_KEY", ""),
                            help="Lascia vuoto se hai gia' configurato ANTHROPIC_API_KEY o `ant auth login`.")
    model = st.selectbox("Modello", ["claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"], index=0)
    do_research = st.toggle("Ricerca web (statistiche, forma, infortuni, quote esterne)", value=True)
    with st.expander("Parametri del modello"):
        value_thr = st.slider("Soglia value bet (EV %)", 0.0, 10.0, 2.0, 0.5)
        ht_share = st.slider("Quota gol nel 1° tempo", 0.38, 0.50, 0.45, 0.01)
        rho = st.slider("Correzione Dixon-Coles (rho)", -0.15, 0.05, -0.05, 0.01)
        effort = st.selectbox("Profondita' di ragionamento (sintesi)", ["medium", "high", "xhigh", "max"], index=1)
    settings = Settings(model=model, value_threshold_pct=value_thr, ht_goal_share=ht_share,
                        dixon_coles_rho=rho, effort_synthesis=effort)

    st.divider()
    st.subheader("Storico analisi")
    hist = list_history(settings.history_dir)
    if hist:
        choice = st.selectbox("Apri un'analisi salvata", ["-"] + [p.name for p in hist[:100]])
        if choice != "-" and st.button("Carica"):
            data = json.loads((Path(settings.history_dir) / choice).read_text(encoding="utf-8"))
            ss.result = AnalysisResult.from_dict(data)
            ss.snapshot = ss.result.snapshot
            st.rerun()
    else:
        st.caption("Nessuna analisi salvata.")


def _client_key():
    return api_key.strip() or None


# ============================================================ helpers

def snapshot_to_df(snap: MatchSnapshot) -> pd.DataFrame:
    return pd.DataFrame([q.model_dump() for q in snap.quotes], columns=QUOTE_COLS)


def _clean(v):
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if v is pd.NA or (hasattr(pd, "isna") and not isinstance(v, (list, dict)) and pd.isna(v)):
        return None
    return v


def trends_to_df(snap: MatchSnapshot) -> pd.DataFrame:
    return pd.DataFrame([t.model_dump() for t in snap.trends], columns=TREND_COLS)


def df_to_trends(df: pd.DataFrame) -> list[ConfTrend]:
    out = []
    for rec in df.to_dict(orient="records"):
        rec = {k: _clean(v) for k, v in rec.items()}
        if not rec.get("bookmaker"):
            continue
        rec["is_average"] = bool(rec.get("is_average"))
        for k in ("tot", "euro_1", "euro_x", "euro_2", "over25", "under25", "gg", "ng", "mg14_yes", "mg14_no"):
            if rec.get(k) is not None:
                rec[k] = int(rec[k])
        out.append(ConfTrend.model_validate(rec))
    return out


def df_to_quotes(df: pd.DataFrame) -> list[MarketQuote]:
    out = []
    for rec in df.to_dict(orient="records"):
        rec = {k: _clean(v) for k, v in rec.items()}
        if not rec.get("bookmaker") or not rec.get("market"):
            continue
        rec.setdefault("period", "FT")
        rec["period"] = rec.get("period") or "FT"
        out.append(MarketQuote.model_validate(rec))
    return out


def tbl(data) -> pd.DataFrame:
    """DataFrame con colonne miste convertite in testo (evita errori di serializzazione Arrow)."""
    df = data if isinstance(data, pd.DataFrame) else pd.DataFrame(data)
    for col in df.columns:
        if df[col].dtype == object:
            df[col] = df[col].map(lambda v: "" if v is None else (v if isinstance(v, str) else str(v)))
    return df


def pct(x):
    return "-" if x is None else f"{x * 100:.1f}%"


def add_to_registry_form(p: Pick, key: str):
    from abs_analyzer.tracker import Bet, Registro

    res_ = ss.get("result")
    with st.popover("➕ Aggiungi al registro giocate"):
        with st.form(f"reg_{key}"):
            quota = st.number_input("Quota presa", min_value=1.01, value=float(p.quota_migliore or p.quota_consigliata_min or 1.9), step=0.01)
            stake = st.number_input("Stake (unita')", min_value=0.1, value=float(p.stake_unita), step=0.5)
            book = st.text_input("Bookmaker", p.bookmaker_migliore or "")
            if st.form_submit_button("Salva"):
                snap_ = res_.snapshot if res_ else None
                Registro(Settings().registry_path).add(Bet(
                    partita=f"{snap_.home_team} - {snap_.away_team}" if snap_ else "?",
                    campionato=snap_.league if snap_ else None, mercato=p.mercato, esito_giocato=p.esito,
                    bookmaker=book or None, quota=quota, stake=stake, prob_modello_pct=p.probabilita_pct,
                    fiducia=p.fiducia))
                st.success("Giocata salvata: aggiorna risultato e quota di chiusura nella pagina 'Registro giocate'.")


def show_pick(p: Pick, main: bool = False):
    color = {"alta": "🟢", "media": "🟡", "bassa": "🔴"}[p.fiducia]
    box = st.container(border=True)
    box.markdown(f"### {color} {p.mercato}: **{p.esito}**" if main else f"**{color} {p.mercato}: {p.esito}**")
    c = box.columns(6)
    c[0].metric("Probabilita'", f"{p.probabilita_pct:.1f}%")
    c[1].metric("Quota fair", "-" if p.quota_fair is None else f"{p.quota_fair:.2f}")
    c[2].metric("Quota minima", "-" if p.quota_consigliata_min is None else f"{p.quota_consigliata_min:.2f}")
    c[3].metric("Miglior quota", "-" if p.quota_migliore is None else f"{p.quota_migliore:.2f}",
                p.bookmaker_migliore or None, delta_color="off")
    c[4].metric("EV", "-" if p.valore_atteso_pct is None else f"{p.valore_atteso_pct:+.1f}%")
    c[5].metric("Stake", f"{p.stake_unita:g} u", p.fiducia, delta_color="off")
    box.write(p.motivazione)
    with box:
        add_to_registry_form(p, f"{p.mercato}_{p.esito}_{main}")


# ============================================================ input

st.header("1 · Carica la stringa asiatica")
col_up, col_note = st.columns([3, 2])
with col_up:
    files = st.file_uploader("Screenshot AsianBetSoccer (book singolo o comparatore; anche piu' immagini della stessa partita)",
                             type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True)
    if files:
        st.image([f.getvalue() for f in files], width=320)
    prev_files = st.file_uploader("Facoltativo: screenshot PRECEDENTE della stessa partita (es. 1-3 ore prima) "
                                  "per l'analisi a due tempi", type=["png", "jpg", "jpeg", "webp"],
                                  accept_multiple_files=True, key="prev_upl")
    if prev_files:
        st.image([f.getvalue() for f in prev_files], width=220)
with col_note:
    notes = st.text_area("Note per l'analisi (facoltative)",
                         placeholder="Es. 'la linea handicap e' riferita all'ospite', 'interessa soprattutto il mercato gol', "
                                     "'partita di coppa', ...", height=120)
    b1, b2, b3 = st.columns(3)
    read_btn = b1.button("📷 Leggi immagine", disabled=not files, width="stretch")
    full_btn = b2.button("🚀 Analisi completa", type="primary", disabled=not files, width="stretch")
    demo_btn = b3.button("🧪 Dati di esempio", width="stretch")


def _images():
    return [(f.getvalue(), f.type or "image/png") for f in files] if files else []


if demo_btn:
    ss.snapshot = MatchSnapshot.model_validate_json(EXAMPLE.read_text(encoding="utf-8"))
    ss.prev_snapshot = None
    ss.result = None

if read_btn or full_btn:
    from abs_analyzer import llm

    try:
        with st.spinner("Lettura dei dati dall'immagine..."):
            ss.snapshot = llm.extract_snapshot(llm.make_client(_client_key()), _images(), settings, hint=notes)
        ss.prev_snapshot = None
        if prev_files:
            with st.spinner("Lettura dello screenshot precedente..."):
                ss.prev_snapshot = llm.extract_snapshot(llm.make_client(_client_key()),
                                                        [(f.getvalue(), f.type or "image/png") for f in prev_files],
                                                        settings, hint=notes)
        ss.result = None
    except Exception as e:  # noqa: BLE001
        st.error(f"Errore nella lettura dell'immagine: {e}")


def run_analysis(snap: MatchSnapshot):
    from abs_analyzer import llm

    client = llm.make_client(_client_key())
    research, stats, sources = "", {}, []
    with st.status("Analisi in corso...", expanded=True) as status:
        if do_research:
            st.write("🔎 Ricerca web: quote esterne, U/O 2.5, volumi, classifica, forma, H2H, infortuni, corner...")
            research, stats, sources = llm.research_match(client, snap, settings)
            st.write(f"Fonti consultate: {len(sources)}")
        st.write("📐 Motore quantitativo: Poisson/Dixon-Coles, correlazioni, flussi sharp/smart, value bet...")
        quant = analyze(snap, settings, stats, previous=ss.get("prev_snapshot"))
        if "errore" in quant:
            status.update(label="Dati insufficienti", state="error")
            st.error(quant["errore"])
            return
        st.write("🧠 Sintesi e pronostico...")
        report = llm.synthesize(client, snap, quant, research, settings, notes)
        res = AnalysisResult(snap, quant, research, stats, sources, report)
        save_history(res, settings.history_dir)
        ss.result = res
        status.update(label="Analisi completata", state="complete", expanded=False)


# ============================================================ verifica dati

if ss.snapshot is not None:
    snap: MatchSnapshot = ss.snapshot
    st.header("2 · Verifica i dati letti")
    st.caption("Controlla e, se serve, correggi i valori. Convenzioni: AH = handicap della CASA (negativo = casa favorita); "
               "a = casa / over / 1, b = ospite / under / 2. Le quote AH/OU possono restare nel formato originale (HK, Malay...).")
    c = st.columns(4)
    home = c[0].text_input("Casa", snap.home_team)
    away = c[1].text_input("Ospite", snap.away_team)
    league = c[2].text_input("Campionato", snap.league or "")
    kickoff = c[3].text_input("Calcio d'inizio", snap.kickoff or "")
    fmt = st.selectbox("Formato quote AH/OU", ["decimal", "hk", "malay", "indo", "unknown"],
                       index=["decimal", "hk", "malay", "indo", "unknown"].index(snap.odds_format))
    st.markdown("**Partita in corso?** Lascia il minuto a 0 se e' pre-partita.")
    lc = st.columns(5)
    live_min = lc[0].number_input("Minuto", 0, 130, int(snap.live_minute or 0))
    sc_h = lc[1].number_input("Gol casa", 0, 20, int(snap.score_home or 0))
    sc_a = lc[2].number_input("Gol ospite", 0, 20, int(snap.score_away or 0))
    ck_h = lc[3].number_input("Corner casa", 0, 40, int(snap.corners_home or 0))
    ck_a = lc[4].number_input("Corner ospite", 0, 40, int(snap.corners_away or 0))
    quotes_live = False
    if live_min:
        quotes_live = st.checkbox("Le quote sono davvero in-play (non pre-match)", value=bool(snap.quotes_are_live),
                                  help="Su AsianBetSoccer le quote restano pre-match anche a partita iniziata: "
                                       "lascia deselezionato salvo casi particolari.")
        st.info(f"Partita in corso al {live_min}' sul {sc_h}-{sc_a}. "
                + ("Quote trattate come IN-PLAY." if quotes_live else
                   "Quote trattate come PRE-MATCH (CU = chiusura): analisi pre-partita."))
    df = st.data_editor(
        snapshot_to_df(snap), num_rows="dynamic", width="stretch", key="editor",
        column_config={
            "market": st.column_config.SelectboxColumn("market", options=["AH", "OU", "1X2"], required=True),
            "period": st.column_config.SelectboxColumn("period", options=["FT", "HT"], required=True),
        },
    )
    with st.expander(f"Asian Conf Trend e ACX ({len(snap.trends)} righe)", expanded=False):
        st.caption("Storico delle partite con la stessa configurazione di quote: TOT = partite, poi conteggi e "
                   "percentuali per 1/X/2, Over/Under 2.5, GG/NG, MG 1-4, e il suggerimento ACX. La riga Avg ha is_average = vero.")
        tdf = st.data_editor(trends_to_df(snap), num_rows="dynamic", width="stretch", key="trend_editor")
    if snap.extraction_notes:
        with st.expander("Note di lettura"):
            for n in snap.extraction_notes:
                st.write("• " + n)
    try:
        edited = MatchSnapshot(home_team=home, away_team=away, league=league or None, kickoff=kickoff or None,
                               page_type=snap.page_type, odds_format=fmt, quotes=df_to_quotes(df),
                               trends=df_to_trends(tdf),
                               live_minute=live_min or None, score_home=sc_h if live_min else None,
                               score_away=sc_a if live_min else None,
                               corners_home=ck_h if live_min else None, corners_away=ck_a if live_min else None,
                               quotes_are_live=quotes_live,
                               extraction_notes=snap.extraction_notes)
    except Exception as e:  # noqa: BLE001
        st.error(f"Dati non validi: {e}")
        edited = None

    if edited is not None:
        from abs_analyzer.validation import validate

        v = validate(edited)
        if v["esito"] == "OK":
            st.success(f"Controlli di lettura superati ({len(v['verifiche_superate'])} verifiche, incluso il confronto con la riga Avg).")
        for e in v["errori"]:
            st.error("Da ricontrollare: " + e)
        for w in v["avvisi"]:
            st.warning(w)

    cc = st.columns(2)
    go = cc[0].button("📊 Analizza e crea il pronostico", type="primary", disabled=edited is None, width="stretch")
    quick = cc[1].button("📐 Solo analisi quantitativa (senza AI)", disabled=edited is None, width="stretch")
    if edited is not None and (go or (full_btn and ss.result is None)):
        try:
            run_analysis(edited)
        except Exception as e:  # noqa: BLE001
            st.error(f"Errore durante l'analisi: {e}")
    if edited is not None and quick:
        ss.result = AnalysisResult(edited, analyze(edited, settings, previous=ss.get("prev_snapshot")))


# ============================================================ risultati

res: AnalysisResult | None = ss.result
if res is not None:
    q = res.quant
    st.header(f"3 · {res.snapshot.home_team} - {res.snapshot.away_team}")
    if "errore" in q:
        st.error(q["errore"])
        st.stop()
    if q.get("stato_partita"):
        st.info(f"⏱ {q['stato_partita']['stato']} — {q['stato_partita']['nota']}")
    if q.get("live"):
        st.error(f"🔴 {q['live']['stato']} — {q['live']['nota']}")
    for w in q.get("avvisi", []):
        st.warning(w)

    tabs = st.tabs(["🎯 Pronostico", "📈 Movimenti & correlazioni", "💰 Flussi / sharp / smart",
                    "⚖️ Comparazione & value", "🧭 Trend ABS", "📊 Probabilita' mercati", "🚩 Corner & HT", "📚 Statistiche & news", "🗂 Dati"])

    with tabs[0]:
        r = res.report
        pr = q.get("pronostico_regole") or {}
        if pr.get("pronostico_principale"):
            mp = pr["pronostico_principale"]
            with st.container(border=True):
                st.markdown(f"#### 🧮 Pronostico a regole: **{mp['mercato']} – {mp['esito']}**")
                c = st.columns(5)
                c[0].metric("Probabilita'", f"{mp['prob_pct']}%")
                c[1].metric("Quota equa", mp["quota_fair"])
                c[2].metric("Quota minima", mp["quota_minima"])
                c[3].metric("Fiducia", mp["fiducia"])
                c[4].metric("Stake", f"{mp['stake_unita']:g} u")
                st.markdown(f"**{mp.get('tipo', '')}** · valore: **{mp.get('valore', '-')}**")
                st.caption(f"Segnale gol {pr['segnale_gol']:+.2f} · segnale risultato {pr['segnale_risultato']:+.2f} · "
                           f"pressione residua gol {pr.get('pressione_residua_gol', 0):+.2f} / risultato "
                           f"{pr.get('pressione_residua_risultato', 0):+.2f} — " + pr["metodo"])
                for x in mp["motivi"]:
                    st.write("• " + x)
                for x in pr.get("note", []):
                    st.caption("ℹ️ " + x)
                if pr.get("book_in_ritardo"):
                    st.markdown("**Book in ritardo (valore verificato):** " + "; ".join(
                        f"{c['esito']} a {c['miglior_quota']} su {c['bookmaker']} (valore atteso {c['ev_pct']:+.1f}%)"
                        for c in pr["book_in_ritardo"]))
                with st.expander("Lettura dei segnali, alternative e mercati da evitare"):
                    for x in pr["lettura_segnali"]:
                        st.write("• " + x)
                    if pr["alternative"]:
                        st.dataframe(tbl([{k: c_[k] for k in ("mercato", "esito", "prob_pct", "quota_fair", "quota_minima", "miglior_quota", "ev_pct", "punteggio")}
                                          for c_ in pr["alternative"]]), hide_index=True, width="stretch")
                    for x in pr["da_evitare"]:
                        st.write("⛔ " + x)
        if r is None:
            st.info("Solo analisi quantitativa: esegui 'Analizza e crea il pronostico' per il report completo.")
        else:
            st.success(r.verdetto_sintetico)
            st.subheader("Pronostico principale")
            show_pick(r.pronostico_principale, main=True)
            st.subheader("Alternative")
            for p in r.pronostici_alternativi:
                show_pick(p)
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Rischi e segnali contrari**")
                for x in r.rischi_e_segnali_contrari:
                    st.write("⚠️ " + x)
            with c2:
                st.markdown("**Mercati da evitare**")
                for x in r.mercati_da_evitare:
                    st.write("⛔ " + x)
            st.caption("Affidabilita' dati: " + r.affidabilita_dati)
        md = to_markdown(res)
        d1, d2 = st.columns(2)
        d1.download_button("⬇️ Scarica report (Markdown)", md, file_name="pronostico.md", width="stretch")
        d2.download_button("⬇️ Scarica dati completi (JSON)", json.dumps(res.to_dict(), ensure_ascii=False, indent=1, default=str),
                           file_name="analisi.json", width="stretch")

    with tabs[1]:
        m = q["modello"]
        g = m["gol_attesi_consenso_cu"]
        c = st.columns(5)
        c[0].metric("Gol attesi casa", g["casa"])
        c[1].metric("Gol attesi ospite", g["ospite"])
        c[2].metric("Gol totali attesi", g["totale"])
        c[3].metric("Linea AH equa", m["linea_AH_equa"])
        c[4].metric("Total line equa", m["total_line_equa"])
        if res.report:
            st.markdown("**Money line** — " + res.report.lettura_money_line)
            st.markdown("**Handicap asiatico (quota vs spread)** — " + res.report.lettura_handicap_asiatico)
            st.markdown("**Total line (quota vs linea)** — " + res.report.lettura_total_line)
            st.markdown("**Spread vs total** — " + res.report.correlazione_spread_total)
        two = q.get("analisi_due_tempi")
        if two:
            st.markdown("**⏱ Analisi a due tempi (screenshot precedente → screenshot finale)**")
            c2 = st.columns(2)
            c2[0].metric("Gol attesi: prima / ultima finestra",
                         f"{two['movimento_prima_della_finestra']['gol_totali']:+.2f} / {two['movimento_finestra_finale']['gol_totali']:+.2f}")
            c2[1].metric("Supremazia casa: prima / ultima finestra",
                         f"{two['movimento_prima_della_finestra']['supremazia']:+.2f} / {two['movimento_finestra_finale']['supremazia']:+.2f}")
            for x in two["inversioni"]:
                st.error("⚠️ " + x)
            for x in two["note"]:
                st.info(x)
        eq = q.get("equilibrio_e_correlazioni")
        if eq:
            st.markdown("**⚖️ Equilibrio delle quote e correlazioni (criterio principale)**")
            for line in eq["sintesi"]:
                st.write("• " + line)
            for line in eq["correlazioni"]:
                st.caption(line)
        st.markdown("**Lettura automatica spread/total**")
        for line in q["correlazione_spread_total"]["lettura"]:
            st.write("• " + line)
        ev = q.get("evoluzione_op_cu") or {}
        if ev:
            st.markdown("**Evoluzione apertura → attuale (probabilita' di consenso)**")
            rows = [{"mercato": k, "OP": v["op"], "CU": v["cu"], "Δ": v.get("delta_pp", v.get("delta"))} for k, v in ev.items()]
            st.dataframe(tbl(rows), hide_index=True, width="stretch")
        st.markdown("**Dettaglio per bookmaker**")
        rows = []
        for b in q["per_bookmaker"]:
            for k, mm in b["mercati"].items():
                rows.append({
                    "book": b["bookmaker"], "cat.": b["categoria"], "mercato": k,
                    "linea OP": mm.get("linea_op"), "linea CU": mm.get("linea_cu"),
                    "quote OP": mm.get("quote_op"), "quote CU": mm.get("quote_cu"),
                    "payout OP": mm.get("payout_op_pct"), "payout CU": mm.get("payout_cu_pct"),
                    "Δ payout": mm.get("delta_payout_pp"), "Pt": mm.get("points_ABS"), "Pay": mm.get("payout_ABS"),
                    "denaro su": mm.get("direzione_denaro") or mm.get("esito_che_prende_denaro"),
                    "lettura": mm.get("lettura") or (f"Δ prob 1/X/2 (pp): {mm.get('delta_prob_pp')}" if "delta_prob_pp" in mm else ""),
                })
        st.dataframe(tbl(rows), hide_index=True, width="stretch")
        ga = [{"book": b["bookmaker"], **{f"{w} {k}": v for w in ("op", "cu") for k, v in b["gol_attesi"][w].items()},
               "Δ supremazia": b["gol_attesi"]["delta_supremazia"], "Δ totale": b["gol_attesi"]["delta_totale"]}
              for b in q["per_bookmaker"] if b.get("gol_attesi")]
        if ga:
            st.markdown("**Gol attesi impliciti per bookmaker (da spread + total)**")
            st.dataframe(pd.DataFrame(ga), hide_index=True, width="stretch")

    with tabs[2]:
        f = q["flussi_denaro"]
        c = st.columns(4)
        c[0].metric("Direzione sharp/asiatica", f["direzione_sharp"], f"{f['asiatico_sharp_delta_supremazia']} gol" if f["asiatico_sharp_delta_supremazia"] is not None else None, delta_color="off")
        c[1].metric("Direzione europea (1X2)", f["direzione_europea_1X2"] or "n.d.")
        c[2].metric("Accordo book sharp", f"{f['accordo_book_sharp_pct']}%" if f["accordo_book_sharp_pct"] is not None else "n.d.")
        c[3].metric("Δ gol totali (sharp)", f["asiatico_sharp_delta_gol_totali"] if f["asiatico_sharp_delta_gol_totali"] is not None else "n.d.")
        if res.report:
            st.markdown(res.report.flussi_denaro_sharp_smart)
        st.markdown("**Segnali**")
        for s_ in f["segnali"]:
            st.write("• " + s_)
        st.markdown("**Smart money**")
        for s_ in f["smart_money"]:
            st.write("💡 " + s_)
        for s_ in f["allarmi_payout"]:
            st.warning(s_)
        for s_ in f["note_payout"]:
            st.write("• " + s_)
        st.markdown("**Points / Payout AsianBetSoccer aggregati**")
        st.json({"Points": f["points_ABS_per_mercato"], "Payout": f["payout_ABS_per_mercato"]}, expanded=False)

    with tabs[3]:
        cmp_ = q["comparazione_e_value"]
        if res.report:
            st.markdown(res.report.comparazione_bookmaker_value)
        st.caption(cmp_["nota"])
        st.markdown("**Value bet (quote sovrastimate dal book)**")
        if cmp_["value_bet_quote_sovrastimate"]:
            st.dataframe(tbl(cmp_["value_bet_quote_sovrastimate"]), hide_index=True, width="stretch")
        else:
            st.write("Nessuna quota sopra la soglia di value.")
        st.markdown("**Quote sottostimate / penalizzate (lato esposto del book)**")
        if cmp_["quote_sottostimate_penalizzate"]:
            st.dataframe(tbl(cmp_["quote_sottostimate_penalizzate"]), hide_index=True, width="stretch")
        else:
            st.write("Nessuna.")
        st.markdown("**Migliori quote per esito**")
        st.dataframe(tbl(cmp_["migliori_quote"]), hide_index=True, width="stretch")
        if cmp_["dispersione_1X2"]:
            st.markdown("**Dispersione quote 1X2 tra bookmaker**")
            st.dataframe(pd.DataFrame(cmp_["dispersione_1X2"]).T, width="stretch")

    with tabs[4]:
        tr = q.get("trend_abs")
        if not tr:
            st.info("Nessun dato 'Asian Conf Trend' nello screenshot.")
        else:
            if res.report and res.report.analisi_trend_abs:
                st.markdown(res.report.analisi_trend_abs)
            st.caption(f"{tr['nota']} Riferimento: {tr['riferimento']} ({tr['campione_riferimento']} partite).")
            st.markdown("**Storico ABS vs modello sulle quote**")
            st.dataframe(tbl(tr["confronto_con_modello"]), hide_index=True, width="stretch")
            for s_ in tr["segnali"]:
                st.write("• " + s_)
            if tr["acx_valutati"]:
                st.markdown("**Suggerimenti ACX valutati con il modello**")
                st.dataframe(tbl(tr["acx_valutati"]), hide_index=True, width="stretch")
            st.markdown("**Trend per bookmaker (%)**")
            st.dataframe(tbl(tr["per_bookmaker"]), hide_index=True, width="stretch")
            if tr["campioni_piccoli"]:
                st.warning("Campioni piccoli (poco affidabili): " + ", ".join(tr["campioni_piccoli"]))

    with tabs[5]:
        pm = q["probabilita_mercati"]
        c = st.columns(3)
        with c[0]:
            st.markdown("**1X2 / Doppia chance / Goal**")
            st.table(pd.DataFrame({
                "esito": ["1", "X", "2", "1X", "X2", "12", "Goal", "NoGoal"],
                "prob": [pct(pm["1X2"]["1"]), pct(pm["1X2"]["X"]), pct(pm["1X2"]["2"]), pct(pm["doppia_chance"]["1X"]),
                         pct(pm["doppia_chance"]["X2"]), pct(pm["doppia_chance"]["12"]), pct(pm["goal_nogoal"]["Goal"]),
                         pct(pm["goal_nogoal"]["NoGoal"])],
            }).set_index("esito"))
        with c[1]:
            st.markdown("**Under / Over FT**")
            st.table(pd.DataFrame([{"linea": k, "Over": pct(v["over"]), "Under": pct(v["under"])} for k, v in pm["under_over"].items()]).set_index("linea"))
            st.markdown("**Multigol**")
            st.table(pd.DataFrame([{"range": k, "prob": pct(v)} for k, v in pm["multigol"].items()]).set_index("range"))
        with c[2]:
            st.markdown("**Risultati esatti piu' probabili**")
            st.table(pd.DataFrame([{"risultato": x["risultato"], "prob": pct(x["prob"])} for x in pm["risultati_esatti_top"]]).set_index("risultato"))
            st.markdown("**Squadre over**")
            st.table(pd.DataFrame([{"esito": f"Casa over {k}", "prob": pct(v)} for k, v in pm["squadra_casa_over"].items()]
                                  + [{"esito": f"Ospite over {k}", "prob": pct(v)} for k, v in pm["squadra_ospite_over"].items()]).set_index("esito"))
        st.markdown("**Handicap asiatico (quote eque)**")
        st.dataframe(pd.DataFrame([{"linea casa": k, **v} for k, v in pm["handicap_asiatico_casa"].items()]), hide_index=True, width="stretch")

    with tabs[6]:
        pm, co = q["probabilita_mercati"], q["corner"]
        c = st.columns(2)
        with c[0]:
            st.subheader("Over 0.5 primo tempo")
            pt = pm["primo_tempo"]
            if pt:
                st.metric("Probabilita' Over 0.5 HT", pct(pt["over_0.5"]), f"quota fair {1 / pt['over_0.5']:.2f}", delta_color="off")
                st.write(f"Gol attesi 1T: {pt['gol_attesi']:.2f} · Over 1.5 HT {pct(pt['over_1.5'])} · "
                         f"Casa segna 1T {pct(pt['casa_segna'])} · Ospite segna 1T {pct(pt['ospite_segna'])}")
                st.write(f"1X2 primo tempo: 1 {pct(pt['1X2']['1'])} · X {pct(pt['1X2']['X'])} · 2 {pct(pt['1X2']['2'])}")
            else:
                st.info("Primo tempo gia' concluso.")
            st2 = pm["secondo_tempo"]
            st.write(f"Over 0.5 secondo tempo{' (altri gol)' if st2.get('nota') else ''}: {pct(st2['over_0.5'])}"
                     + (f" · Gol in entrambi i tempi: {pct(pm['gol_in_entrambi_i_tempi'])}" if pm.get("gol_in_entrambi_i_tempi") is not None else ""))
            if pm.get("gol_rimanenti") and q.get("live"):
                gr = pm["gol_rimanenti"]
                st.write(f"Gol ancora da segnare: attesi {gr['attesi']:.2f} · almeno 1 {pct(gr['almeno_1'])} · almeno 2 {pct(gr['almeno_2'])}")
            if res.report:
                st.markdown(res.report.analisi_over05_ht)
        with c[1]:
            st.subheader("Corner")
            ca = co["corner_attesi"]
            st.write(f"Corner attesi: casa **{ca['casa']:.1f}** · ospite **{ca['ospite']:.1f}** · totale **{ca['totale']:.1f}** "
                     + (f"(1T {ca['primo_tempo']:.1f}) " if ca.get("primo_tempo") is not None else "") + f"— fonte: {co['fonte']}")
            st.table(pd.DataFrame([{"linea": k, "Over": pct(v), "Under": pct(1 - v)} for k, v in co["totale_over"].items()]).set_index("linea"))
            st.write(f"Piu' corner: casa {pct(co['1X2_corner']['1'])} · pari {pct(co['1X2_corner']['X'])} · ospite {pct(co['1X2_corner']['2'])}")
            if res.report:
                st.markdown(res.report.analisi_corner)

    with tabs[7]:
        if res.report:
            st.markdown(res.report.analisi_statistica)
            st.divider()
        if res.research:
            with st.expander("Dossier completo della ricerca web", expanded=not res.report):
                st.markdown(res.research)
        else:
            st.info("Ricerca web non eseguita.")
        if res.sources:
            with st.expander(f"Fonti ({len(res.sources)})"):
                for s_ in res.sources:
                    st.markdown(f"- [{s_['titolo']}]({s_['url']})")

    with tabs[8]:
        st.json(res.snapshot.model_dump(), expanded=False)
        st.json(q, expanded=False)

st.divider()
st.caption("Strumento di analisi a scopo informativo: nessun pronostico e' garantito. Gioco vietato ai minori di 18 anni; "
           "gioca responsabilmente.")
