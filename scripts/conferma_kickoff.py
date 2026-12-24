"""Conferma al calcio d'inizio (senza stato): gira alle :00, :15, :30, :45.
Trova le partite che iniziano in questo quarto d'ora (tabella Next Game + tabella Live per quelle appena partite),
rilegge la pagina Odds comparison and stats (tutti i book, quote di apertura e di chiusura) e ripete il pronostico a regole.
Stampa solo le partite con pronostico a fiducia media o alta (le altre sono contate in fondo).
Uso: python scripts/conferma_kickoff.py [minuti_prima=10] [minuti_dopo=5]"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from abs_analyzer.config import Settings
from abs_analyzer.engine import analyze
from abs_analyzer.scanner import bet365_in_ritardo, contro_movimento, lettura_spread_total, movimenti, quota_sbobet, under_bloccato
from abs_analyzer.notify import invia_ntfy, testo_giocata
from abs_analyzer.schemas import MatchSnapshot
from abs_analyzer.scraper import fetch_comparison, fetch_live, fetch_table, live_matches, next_matches, parse_comparison

now = datetime.now(timezone.utc)
PRIMA = int(sys.argv[1]) if len(sys.argv) > 1 else 10
DOPO = int(sys.argv[2]) if len(sys.argv) > 2 else 5
QUOTA_MIN = float(sys.argv[3]) if len(sys.argv) > 3 else 1.40  # soglia quota: sotto non si conferma
lo, hi = now - timedelta(minutes=PRIMA), now + timedelta(minutes=DOPO)

cands: dict[str, dict] = {}
days = {0} | ({1} if hi.date() != now.date() else set())
for d in sorted(days):
    try:
        for m in next_matches(fetch_table("sbobet", d)):
            try:
                ko = datetime.fromisoformat(m["kickoff"].replace("Z", "+00:00"))
            except ValueError:
                continue
            if lo <= ko <= hi:
                cands.setdefault(m["id"], {**m, "fonte": "next"})
    except Exception as e:
        print("tabella Next Game non disponibile:", e)
try:
    for m in live_matches(fetch_live("sbobet")):
        if m["minuto"] is not None and m["minuto"] <= PRIMA:
            cands.setdefault(m["id"], {**m, "fonte": f"live {m['minuto']}'"})
except Exception as e:
    print("tabella Live non disponibile:", e)

rank = {"alta": 0, "media": 1, "bassa": 2}
out, scarse, errori, bassa_quota, b365, bloccate = [], 0, 0, [], [], []
for cid, m in cands.items():
    try:
        data = parse_comparison(fetch_comparison(cid))
        a = analyze(MatchSnapshot.model_validate(data), Settings())
    except Exception as e:
        errori += 1
        continue
    pr = a["pronostico_regole"]
    mov = movimenti(data)
    mtxt = mov["testo"] if mov else "movimenti n.d."
    lt = lettura_spread_total(data)
    if lt and lt["testo"]:
        mtxt += " | " + lt["testo"]
    for c in bet365_in_ritardo(pr):
        if contro_movimento(c["esito"], mov) or under_bloccato(c["esito"], lt):
            bloccate.append(f"{m['partita']} {c['esito']} @{c['quota']} ({mtxt})")
            continue
        b365.append(dict(m, **c, mov=mtxt, sbobet=quota_sbobet(data, c["esito"]) or "Sbobet n.d."))
    p = pr.get("pronostico_principale")
    if not p or p.get("fiducia") not in ("media", "alta"):
        scarse += 1
        continue
    q_eff = p.get("miglior_quota") or p.get("quota_minima") or 0
    if q_eff < QUOTA_MIN:
        bassa_quota.append(f"{m['partita']} {p['esito']} @{q_eff}")
        continue
    if contro_movimento(p["esito"], mov) or under_bloccato(p["esito"], lt):
        bloccate.append(f"{m['partita']} {p['esito']} ({mtxt})")
        continue
    sig = " | ".join(x for x in pr["lettura_segnali"] if "book indipendenti" in x or "steam" in x.lower())
    out.append(dict(m, mov=mtxt, sbobet=quota_sbobet(data, p["esito"]) or "Sbobet n.d.", esito=p["esito"], prob=p["prob_pct"], fair=p["quota_fair"], minima=p.get("quota_minima"),
                    quota=p.get("miglior_quota"), fiducia=p["fiducia"], stake=p["stake_unita"], sg=pr["segnale_gol"],
                    sr=pr["segnale_risultato"], segnali=sig,
                    ritardo=[(c["esito"], c["miglior_quota"], c["bookmaker"], c["ev_pct"]) for c in pr.get("book_in_ritardo", [])][:2]))
out.sort(key=lambda x: (rank[x["fiducia"]], -abs(x["sg"]) - abs(x["sr"])))
ita = now.astimezone(ZoneInfo("Europe/Rome")).strftime("%H:%M")
print(f"Conferma al via {ita} (ora italiana): {len(cands)} partite in partenza controllate su tutti i book, "
      f"{len(b365)} giocate BET365 IN RITARDO (verificate), {len(out)} conferme informative (fiducia media/alta, quota >= {QUOTA_MIN}), {scarse} senza conferma, "
      f"{len(bassa_quota)} scartate per quota bassa, {len(bloccate)} bloccate, {errori} errori")
if bassa_quota:
    print("    scartate per quota sotto", QUOTA_MIN, ":", "; ".join(bassa_quota))
if bloccate:
    print("    bloccate (contro il movimento concorde di spread e 1X2, o Under con favorito netto e linea gol bassa):", "; ".join(bloccate))
b365.sort(key=lambda x: -x["ev"])
for x in b365:
    print(f"[BET365 IN RITARDO] {x['campionato']} | {x['partita']} ({x['fonte']}) -> {x['esito']} @{x['quota']} su Bet365 "
          f"| {x['sbobet']} | quota equa {x['fair']} EV {x['ev']:+.1f}% prob {x['prob']}% | stake {x['stake']}u")
    print(f"    movimenti: {x['mov']}")
# notifica parallela ntfy: solo le giocate Bet365 che passano tutti i controlli alle quote di chiusura
for x in b365:
    # su ntfy solo le partite non ancora iniziate: a partita in corso la quota pre-partita non c'e' piu'
    if str(x.get("fonte", "")).startswith("live"):
        print(f"    ntfy {x['partita']}: non inviata (partita gia' iniziata, {x['fonte']})")
        continue
    try:  # orario d'inizio della partita (ora italiana), non quello dell'esecuzione
        ko = datetime.fromisoformat(x["kickoff"].replace("Z", "+00:00"))
        ko_ita = ko.astimezone(ZoneInfo("Europe/Rome")).strftime("%H:%M")
    except (KeyError, ValueError, AttributeError):
        ko, ko_ita = None, ita
    if ko is not None and datetime.now(timezone.utc) > ko + timedelta(minutes=1):
        print(f"    ntfy {x['partita']}: non inviata (partita gia' iniziata alle {ko_ita})")
        continue
    titolo, corpo = testo_giocata(dict(x, ora_ita=ko_ita))
    print(f"    ntfy {x['partita']}: {invia_ntfy(titolo, corpo, tags=['soccer', 'white_check_mark'])}")
gia = {(x["partita"], x["esito"]) for x in b365}
out = [x for x in out if (x["partita"], x["esito"]) not in gia]
for x in out:
    print(f"[INFORMATIVA] {x['campionato']} | {x['partita']} ({x['fonte']}) -> {x['esito']} {x['prob']}% fair {x['fair']} "
          f"min {x['minima']} miglior quota {x['quota']} | {x['sbobet']} | fiducia {x['fiducia']} {x['stake']}u")
    print(f"    movimenti: {x['mov']}")
    print(f"    segnale gol {x['sg']:+.2f} risultato {x['sr']:+.2f} | {x['segnali']}")
    if x["ritardo"]:
        print("    book in ritardo:", x["ritardo"])
