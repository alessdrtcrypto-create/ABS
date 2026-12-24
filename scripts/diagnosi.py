"""Risponde a "non arrivano segnali: non ci sono partite buone o si e' inceppato qualcosa?".
Sola lettura: usa data/quote50 (rilevazione oraria :52) e data/registro.json, non manda notifiche.
Attenzione: un segnale non confermato puo' essere sparito prima del via OPPURE perso (notifica non inviata):
per distinguerli serve ricontrollare le quote di chiusura. ntfy conserva i messaggi solo circa 12 ore.
Uso: python scripts/diagnosi.py [ore=24]"""
import gzip
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from abs_analyzer.scanner import contro_movimento, lettura_spread_total, movimenti, under_bloccato  # noqa: E402

ORE = float(sys.argv[1]) if len(sys.argv) > 1 else 24
ROMA = ZoneInfo("Europe/Rome")
now = datetime.now(timezone.utc)
da = now - timedelta(hours=ORE)


def dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def ita(t: datetime) -> str:
    return t.astimezone(ROMA).strftime("%d/%m %H:%M")


ultime, giri = {}, []
for f in sorted((ROOT / "data/quote50").glob("*.jsonl.gz"))[-int(ORE // 24 + 3):]:
    with gzip.open(f, "rt", encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if "errore" in r:
                continue
            giri.append(dt(r["ts"]))
            if da <= dt(r["kickoff"]) and dt(r["ts"]) <= now:
                ultime[r["id"]] = r

reg = json.loads((ROOT / "data/registro.json").read_text(encoding="utf-8"))
reg = reg if isinstance(reg, list) else reg["giocate"]
confermate = {x["note"].split("rif=")[1].split()[0] for x in reg if "rif=" in (x.get("note") or "")}

print(f"Ultime {ORE:g} ore: {len(ultime)} partite rilevate. Ultima quota salvata: "
      f"{ita(max(giri)) if giri else 'nessuna'} (ora italiana; di notte senza partite non si salva nulla)")
n = 0
for r in sorted(ultime.values(), key=lambda r: r["kickoff"]):
    dati = {"quotes": r["quote"]}
    mov, lt = movimenti(dati), lettura_spread_total(dati)
    for esito, quota, book, ev in r.get("ritardo") or []:
        if book.lower() != "bet365" or ev <= 0:
            continue
        n += 1
        if r["id"] in confermate:
            stato = "partita presente nel registro"
        elif contro_movimento(esito, mov) or under_bloccato(esito, lt):
            stato = "bloccata dalle regole"
        elif dt(r["kickoff"]) > now:
            stato = "in attesa di conferma al via"
        else:
            stato = "NON confermata (sparita o persa: ricontrollare)"
        print(f"  {ita(dt(r['kickoff']))} {r['partita']}: {esito} @{quota} (EV {ev:+.1f}%) -> {stato}")
print(f"Segnali Bet365 alla rilevazione oraria: {n}")
