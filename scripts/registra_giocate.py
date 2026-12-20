"""Registro automatico delle giocate Bet365 inviate su ntfy (track record reale del metodo).

1) Legge dal canale ntfy le notifiche delle ultime ore (il server le conserva 12 ore) e aggiunge al registro
   data/registro.json ogni giocata nuova, "in attesa" (la quota registrata e' quella di chiusura di Bet365).
2) Chiude le giocate in attesa con il risultato finale dalla lista delle partite giocate di www.asianbetsoccer.com
   (abbinamento esatto tramite il riferimento della pagina di confronto, "rif: ...").

Uso: NTFY_TOPIC=<canale> python scripts/registra_giocate.py [ore=13] [registro=data/registro.json]
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from abs_analyzer.scraper import _calls  # noqa: E402
from archivio_scarica import LAST1_ARGS, fetch_last  # noqa: E402
from backtest import esito_frazione  # noqa: E402

ESITO_DA_FRAZIONE = {1.0: "vinta", 0.5: "mezza vinta", 0.0: "rimborsata", -0.5: "mezza persa", -1.0: "persa"}


def leggi_ntfy(topic: str, ore: int, server: str = "https://ntfy.sh") -> list[dict]:
    url = f"{server.rstrip('/')}/{topic}/json?poll=1&since={ore}h"
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "abs-registro"}), timeout=30) as r:
        righe = r.read().decode("utf-8", errors="ignore").splitlines()
    return [m for m in (json.loads(x) for x in righe if x.strip()) if m.get("event") == "message"]


def interpreta(m: dict) -> dict | None:
    """Ricava la giocata da una notifica ntfy di conferma (formato di abs_analyzer.notify.testo_giocata)."""
    titolo, corpo = m.get("title") or "", m.get("message") or ""
    rif = re.search(r"^rif: (\w+)$", corpo, re.M)
    g = re.search(r"^(.+?) @([\d.]+) su Bet365$", corpo, re.M)
    if not titolo.startswith("ABS ") or not rif or not g:
        return None
    t = re.match(r"ABS (\d\d:\d\d) (.+)$", titolo)
    fair = re.search(r"quota equa ([\d.]+)", corpo)
    ev = re.search(r"EV ([+-][\d.]+)%", corpo)
    prob = re.search(r"prob ([\d.]+)%", corpo)
    camp = re.search(r"^Stake [\d.]+u \| (.*)$", corpo, re.M)
    sbo = re.search(r"^(Sbobet[^|]*?) \|", corpo, re.M)
    return {"rif": rif.group(1), "esito": g.group(1).strip(), "quota": float(g.group(2)),
            "ora_ita": t.group(1) if t else "", "partita": t.group(2) if t else titolo[4:],
            "fair": float(fair.group(1)) if fair else None, "ev": float(ev.group(1)) if ev else None,
            "prob": float(prob.group(1)) if prob else None, "campionato": camp.group(1).strip() if camp else "",
            "sbobet": sbo.group(1).strip() if sbo else "", "ts": m["time"]}


def bet_id(rif: str, esito: str) -> str:
    return hashlib.sha1(f"{rif}|{esito}".encode()).hexdigest()[:8]


def risultati(giorni: list[str]) -> dict:
    out = {}
    for d in giorni:
        try:
            for a in _calls(fetch_last(d), "getDatalast1"):
                r = dict(zip(LAST1_ARGS, a))
                out[str(r["curl"])] = r
        except Exception as e:
            print(f"lista partite giocate del {d} non disponibile: {e}")
    return out


def main():
    ore = int(sys.argv[1]) if len(sys.argv) > 1 else 13
    path = ROOT / (sys.argv[2] if len(sys.argv) > 2 else "data/registro.json")
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    reg = json.loads(path.read_text()) if path.exists() else []
    ids = {x["id"] for x in reg}
    nuove = 0
    if topic:
        for m in leggi_ntfy(topic, ore, os.environ.get("NTFY_SERVER") or "https://ntfy.sh"):
            g = interpreta(m)
            if not g:
                continue
            i = bet_id(g["rif"], g["esito"].replace(" (handicap asiatico)", ""))
            if i in ids:
                continue
            giorno = datetime.fromtimestamp(g["ts"], timezone.utc).strftime("%Y-%m-%d")
            asiatico = g["esito"].startswith(("Casa ", "Ospite "))
            reg.append({
                "id": i, "data": giorno, "partita": g["partita"], "campionato": g["campionato"],
                "mercato": "Handicap asiatico" if asiatico else "Under/Over",
                "esito_giocato": g["esito"] + (" (handicap asiatico)" if asiatico and "handicap" not in g["esito"] else ""),
                "bookmaker": "Bet365", "quota": g["quota"], "stake": 1.0, "prob_modello_pct": g["prob"],
                "quota_chiusura": g["quota"], "fiducia": "media", "risultato": "in attesa", "simulata": True,
                "note": (f"[NTFY BET365] {g['ora_ita']} ita, quota di chiusura Bet365, quota equa {g['fair']}, "
                         f"EV {g['ev']:+.1f}%, {g['sbobet']} | rif={g['rif']}" if g["ev"] is not None
                         else f"[NTFY BET365] {g['ora_ita']} ita | rif={g['rif']}"),
            })
            ids.add(i)
            nuove += 1
    else:
        print("NTFY_TOPIC non impostato: nessuna nuova giocata letta, chiudo solo quelle in attesa")
    # chiusura delle giocate in attesa registrate da ntfy
    attesa = [x for x in reg if x["risultato"] == "in attesa" and "rif=" in (x.get("note") or "")]
    chiuse = 0
    if attesa:
        giorni = sorted({d for x in attesa for d in (x["data"], (datetime.fromisoformat(x["data"]) - timedelta(days=1)).strftime("%Y-%m-%d"),
                                                     (datetime.fromisoformat(x["data"]) + timedelta(days=1)).strftime("%Y-%m-%d"))
                         if d <= datetime.now(timezone.utc).strftime("%Y-%m-%d")})
        res = risultati(giorni)
        for x in attesa:
            rif = x["note"].split("rif=")[1].split()[0]
            r = res.get(rif)
            if not r:
                continue
            try:
                gh, ga, ghh, gah = int(r["gh"]), int(r["ga"]), int(r["ghh"] or 0), int(r["gah"] or 0)
            except (TypeError, ValueError):
                continue
            f = esito_frazione(x["esito_giocato"].replace(" (handicap asiatico)", ""), gh, ga, ghh, gah)
            if f is None:
                continue
            x["risultato"] = ESITO_DA_FRAZIONE[f]
            x["note"] += f" | Risultato: {gh}-{ga} (1T {ghh}-{gah})"
            chiuse += 1
    path.write_text(json.dumps(reg, ensure_ascii=False, indent=1) + "\n")
    n_att = sum(1 for x in reg if x["risultato"] == "in attesa")
    print(f"registro giocate: {nuove} nuove da ntfy, {chiuse} chiuse con il risultato, {n_att} in attesa")


if __name__ == "__main__":
    main()
