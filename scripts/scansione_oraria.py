"""Scansione periodica (ogni ora alle :50): legge la tabella Next Game (Sbobet), prende TUTTE le partite che iniziano
entro i prossimi 60 minuti (fino alle :50 dell'ora successiva), le verifica sulla pagina Odds comparison and stats (tutti i book) e segnala solo quelle nuove.
Stato delle partite gia' segnalate in data/auto/segnalate.json."""
import json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from abs_analyzer.config import Settings
from abs_analyzer.engine import analyze
from abs_analyzer.scanner import bet365_in_ritardo, contro_movimento, lettura_spread_total, movimenti, quota_sbobet, under_bloccato, scan
from abs_analyzer.schemas import MatchSnapshot
from abs_analyzer.scraper import fetch_comparison, fetch_table, match_ids, parse_comparison

now = datetime.now(timezone.utc)
WINDOW_MIN = int(sys.argv[1]) if len(sys.argv) > 1 else 60
QUOTA_MIN = float(sys.argv[3]) if len(sys.argv) > 3 else 1.40  # soglia quota: sotto non si segnala
state_f = ROOT / "data/auto/segnalate.json"
state = json.loads(state_f.read_text()) if state_f.exists() else {}
tables = [fetch_table("sbobet", 0)]
if (now + timedelta(minutes=WINDOW_MIN)).date() != now.date():  # la finestra supera la mezzanotte (UTC)
    try:
        tables.append(fetch_table("sbobet", 1))
    except Exception as e:
        print("tabella del giorno dopo non disponibile:", e)
ids, cands = {}, []
for js in tables:
    ids.update(match_ids(js))
    for r in scan(js, now=now):
        if "errore" in r:
            continue
        ko = datetime.fromisoformat(r["kickoff_utc"].replace("Z", "+00:00"))
        if now < ko <= now + timedelta(minutes=WINDOW_MIN):
            cands.append(r)
cands.sort(key=lambda r: -r.get("punteggio", 0))
cands = cands[:int(sys.argv[2]) if len(sys.argv) > 2 else 80]
out, b365, bloccate = [], [], []
for r in cands:
    cid = ids.get(r["partita"])
    if not cid:
        continue
    try:
        data = parse_comparison(fetch_comparison(cid))
        a = analyze(MatchSnapshot.model_validate(data), Settings())
    except Exception as e:
        print("errore confronto", r["partita"], e)
        continue
    pr = a["pronostico_regole"]
    ko_it = datetime.fromisoformat(r["kickoff_utc"].replace("Z", "+00:00")).astimezone(ZoneInfo("Europe/Rome")).strftime("%H:%M")
    mov = movimenti(data)
    mtxt = mov["testo"] if mov else "movimenti n.d."
    lt = lettura_spread_total(data)
    if lt and lt["testo"]:
        mtxt += " | " + lt["testo"]
    for c in bet365_in_ritardo(pr):
        if contro_movimento(c["esito"], mov) or under_bloccato(c["esito"], lt):
            bloccate.append(f"{r['partita']} {c['esito']} @{c['quota']} ({mtxt})")
            continue
        b365.append(dict(c, mov=mtxt, partita=r["partita"], campionato=r["campionato"], ora_ita=ko_it,
                         sbobet=quota_sbobet(data, c["esito"]) or "Sbobet n.d."))
    m = pr.get("pronostico_principale")
    if not m:
        continue
    q_eff = m.get("miglior_quota") or m.get("quota_minima") or 0
    if q_eff < QUOTA_MIN:
        print(f"scartata per quota bassa: {r['partita']} {m['esito']} @{q_eff}")
        continue
    if contro_movimento(m["esito"], mov) or under_bloccato(m["esito"], lt):
        bloccate.append(f"{r['partita']} {m['esito']} ({mtxt})")
        continue
    sig = " | ".join(x for x in pr["lettura_segnali"] if "book indipendenti" in x)
    key = r["partita"]
    out.append(dict(partita=key, mov=mtxt, sbobet=quota_sbobet(data, m["esito"]) or "Sbobet n.d.", campionato=r["campionato"], ora_ita=ko_it, esito=m["esito"], prob=m["prob_pct"],
                    minima=m.get("quota_minima"), fiducia=m["fiducia"], stake=m["stake_unita"], segnali=sig,
                    sg=pr["segnale_gol"], sr=pr["segnale_risultato"], nuova=key not in state,
                    alternative=[(c["esito"], c["prob_pct"], c["quota_fair"]) for c in pr["alternative"][:2]],
                    book_in_ritardo=[(c["esito"], c["miglior_quota"], c["bookmaker"], c["ev_pct"]) for c in pr.get("book_in_ritardo", [])]))
    (ROOT / "data/auto").mkdir(parents=True, exist_ok=True)
    slug = "".join(ch for ch in key.lower().replace(" - ", "_").replace(" ", "") if ch.isalnum() or ch == "_")[:40]
    ids_f = ROOT / "data/auto/ids.json"
    idmap = json.loads(ids_f.read_text()) if ids_f.exists() else {}
    idmap[slug] = cid
    ids_f.write_text(json.dumps(idmap, indent=1))
    (ROOT / f"data/auto/{slug}_{now.strftime('%H%M')}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
rank = {"alta": 0, "media": 1, "bassa": 2}
out.sort(key=lambda x: (rank.get(x["fiducia"], 3), -abs(x["sg"]) - abs(x["sr"])))
print(f"Scansione {now:%H:%M} UTC: {len(cands)} partite verificate su tutti i book, "
      f"{len(b365)} con BET365 IN RITARDO (giocata verificata, da riconfermare al via)")
b365.sort(key=lambda x: (x["ora_ita"], -x["ev"]))
for x in b365:
    print(f"[BET365 IN RITARDO] {x['ora_ita']} {x['campionato']} | {x['partita']} -> {x['esito']} @{x['quota']} su Bet365 "
          f"| {x['sbobet']} | quota equa {x['fair']} EV {x['ev']:+.1f}% prob {x['prob']}% | stake {x['stake']}u")
    print(f"    movimenti: {x['mov']}")
if bloccate:
    print("Bloccate (contro il movimento concorde di spread e 1X2, o Under con favorito netto e linea gol bassa):", "; ".join(bloccate))
print("Conferme informative (valore da verificare: giocale solo se trovi almeno la quota minima):")
gia = {(x["partita"], x["esito"]) for x in b365}
for x in [y for y in out if (y["partita"], y["esito"]) not in gia]:
    tag = "NUOVA" if x["nuova"] else "gia' segnalata"
    print(f"[{tag}] {x['ora_ita']} {x['campionato']} | {x['partita']} -> {x['esito']} {x['prob']}% min {x['minima']} | {x['sbobet']} | fiducia {x['fiducia']} {x['stake']}u")
    print(f"    movimenti: {x['mov']}")
    print(f"    segnale gol {x['sg']:+.2f} risultato {x['sr']:+.2f} | {x['segnali']}")
    if x["alternative"]: print("    alternative:", x["alternative"])
    if x["book_in_ritardo"]: print("    book in ritardo:", x["book_in_ritardo"])
for x in out:
    if x["fiducia"] in ("media", "alta"):
        state.setdefault(x["partita"], now.isoformat())
state_f.write_text(json.dumps(state, ensure_ascii=False, indent=1))
