"""Registro delle giocate: risultati, ROI, CLV e verifica statistica del vantaggio."""
from __future__ import annotations

import math

import pandas as pd
import streamlit as st

from abs_analyzer.config import Settings
from abs_analyzer.tracker import ESITI, Bet, Registro, clv_pct, ev_pct, profit, summary

st.set_page_config(page_title="Registro giocate - ABS Analyzer", page_icon="📒", layout="wide")
REG_PATH = Settings().registry_path
reg = Registro(REG_PATH)

st.title("📒 Registro giocate")
st.caption("Registra ogni giocata con la quota presa e, a partita iniziata, la **quota di chiusura** dello stesso esito. "
           "Il CLV (quanto batti la chiusura) e' l'indicatore piu' rapido per capire se il metodo ha un vantaggio reale.")

# ------------------------------------------------------------ nuova giocata
with st.expander("➕ Nuova giocata manuale", expanded=not reg.bets):
    with st.form("nuova"):
        c = st.columns(4)
        partita = c[0].text_input("Partita *")
        campionato = c[1].text_input("Campionato")
        mercato = c[2].text_input("Mercato *", placeholder="Multigol, 1X2, Under/Over...")
        esito = c[3].text_input("Esito giocato *", placeholder="Multigol 1-4")
        c = st.columns(5)
        quota = c[0].number_input("Quota presa *", min_value=1.01, value=1.90, step=0.01)
        stake = c[1].number_input("Stake (unita') *", min_value=0.1, value=1.0, step=0.5)
        book = c[2].text_input("Bookmaker")
        prob = c[3].number_input("Prob. modello % (facoltativa)", min_value=0.0, max_value=100.0, value=0.0, step=0.5)
        fid = c[4].selectbox("Fiducia", ["", "alta", "media", "bassa"])
        c = st.columns(2)
        data = c[0].date_input("Data")
        sim = c[1].checkbox("Simulata (test senza soldi reali)")
        if st.form_submit_button("Salva giocata"):
            if not (partita and mercato and esito):
                st.error("Compila i campi obbligatori (*).")
            else:
                reg.add(Bet(data=data.isoformat(), partita=partita, campionato=campionato or None, mercato=mercato,
                            esito_giocato=esito, bookmaker=book or None, quota=quota, stake=stake,
                            prob_modello_pct=prob or None, fiducia=fid or None, simulata=sim))
                st.rerun()

if not reg.bets:
    st.info("Nessuna giocata registrata. Puoi aggiungerle qui o dalla scheda Pronostico con '➕ Aggiungi al registro giocate'.")
    st.stop()

# ------------------------------------------------------------ riepilogo
vista = st.radio("Riepilogo di", ["Giocate reali", "Giocate simulate (test)", "Tutte"], horizontal=True)
sel = {"Giocate reali": [b for b in reg.bets if not b.simulata],
       "Giocate simulate (test)": [b for b in reg.bets if b.simulata],
       "Tutte": reg.bets}[vista]
s = summary(sel)
st.subheader("Riepilogo")
c = st.columns(6)
c[0].metric("Giocate chiuse", s["giocate"], f"{s['in_attesa']} in attesa", delta_color="off")
c[1].metric("Profitto", f"{s['profitto_u']:+.2f} u")
c[2].metric("ROI", "-" if s["roi_pct"] is None else f"{s['roi_pct']:+.2f}%")
c[3].metric("Vinte", "-" if s["percentuale_vinte"] is None else f"{s['percentuale_vinte']}%",
            None if s["vinte_attese_modello"] is None else f"attese dal modello: {s['vinte_attese_modello']}", delta_color="off")
c[4].metric("CLV medio", "-" if s["clv_medio_pct"] is None else f"{s['clv_medio_pct']:+.2f}%",
            None if s["clv_battuto_pct"] is None else f"chiusura battuta nel {s['clv_battuto_pct']}%", delta_color="off")
c[5].metric("Drawdown massimo", f"{s['drawdown_max_u']:.2f} u")
for line in s["verdetto"]:
    st.info(line)

# ------------------------------------------------------------ tabella modificabile
st.subheader("Giocate")
st.caption("Modifica direttamente risultato e quota di chiusura, poi premi 'Salva modifiche'. Per eliminare una riga selezionala e usa il cestino.")
cols = list(Bet.model_fields.keys())
df = pd.DataFrame([b.model_dump() for b in reg.bets], columns=cols)
df["profitto_u"] = [profit(b) for b in reg.bets]
df["clv_%"] = [None if clv_pct(b) is None else round(clv_pct(b), 2) for b in reg.bets]
df["ev_modello_%"] = [None if ev_pct(b) is None else round(ev_pct(b), 2) for b in reg.bets]
edited = st.data_editor(
    df, num_rows="dynamic", width="stretch", hide_index=True, key="reg_editor",
    disabled=["id", "profitto_u", "clv_%", "ev_modello_%"],
    column_config={
        "risultato": st.column_config.SelectboxColumn("risultato", options=ESITI, required=True),
        "fiducia": st.column_config.SelectboxColumn("fiducia", options=["alta", "media", "bassa"]),
        "quota": st.column_config.NumberColumn("quota", min_value=1.01, format="%.2f"),
        "quota_chiusura": st.column_config.NumberColumn("quota_chiusura", min_value=1.01, format="%.2f"),
    },
)


def _clean(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else v


if st.button("💾 Salva modifiche", type="primary"):
    try:
        bets = []
        for rec in edited[cols].to_dict(orient="records"):
            rec = {k: _clean(v) for k, v in rec.items()}
            if not rec.get("partita"):
                continue
            if not rec.get("id"):
                rec.pop("id", None)
            rec["data"] = str(rec.get("data") or pd.Timestamp.today().date())
            bets.append(Bet.model_validate(rec))
        reg.replace_all(bets)
        st.success("Registro salvato.")
        st.rerun()
    except Exception as e:  # noqa: BLE001
        st.error(f"Dati non validi: {e}")

# ------------------------------------------------------------ andamento e dettagli
if s["andamento"]:
    st.subheader("Andamento del saldo (unita')")
    st.dataframe(pd.DataFrame(s["andamento"]), hide_index=True, width="stretch")

tabs = st.tabs(["Per mercato", "Per fiducia", "Per campionato", "Per bookmaker"])
for t, key in zip(tabs, ["per_mercato", "per_fiducia", "per_campionato", "per_bookmaker"]):
    with t:
        if s[key]:
            st.dataframe(pd.DataFrame(s[key]).T, width="stretch")
        else:
            st.write("Nessuna giocata chiusa.")

st.download_button("⬇️ Esporta registro (CSV)", df.to_csv(index=False).encode("utf-8"), file_name="registro_giocate.csv")
st.caption("Regola d'oro: stake fissi (1-2% della cassa per unita'), nessun aumento per recuperare le perdite. "
           "Gioco vietato ai minori; numero verde gratuito gioco d'azzardo (ISS): 800 558 822.")
