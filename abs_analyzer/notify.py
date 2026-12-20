"""Notifiche parallele tramite ntfy (app ntfy sul telefono).

Configurazione da variabili d'ambiente (mai nel repository, che e' pubblico):
  NTFY_TOPIC   argomento a cui e' iscritta l'app (se manca, nessun invio)
  NTFY_SERVER  server ntfy (predefinito https://ntfy.sh)
"""
from __future__ import annotations

import json
import os
import urllib.request


def invia_ntfy(titolo: str, messaggio: str, tags: list[str] | None = None, priorita: int = 4,
               topic: str | None = None, server: str | None = None, timeout: float = 15) -> str:
    """Pubblica una notifica; restituisce "inviata", "non configurato" oppure "errore: ..."."""
    topic = topic or os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        return "non configurato"
    server = (server or os.environ.get("NTFY_SERVER") or "https://ntfy.sh").rstrip("/")
    body = json.dumps({"topic": topic, "title": titolo[:250], "message": messaggio[:3500],
                       "priority": priorita, "tags": tags or []}).encode()
    req = urllib.request.Request(server + "/", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return "inviata" if 200 <= r.status < 300 else f"errore: HTTP {r.status}"
    except Exception as e:  # la notifica parallela non deve mai bloccare la conferma
        return f"errore: {e}"


def quota_minima(fair: float) -> float:
    """Quota sotto la quale la giocata non ha piu' valore: quota equa + 1.5% (soglia del valore verificato)."""
    return round(fair * 1.015 + 0.004, 2)


def testo_giocata(x: dict) -> tuple[str, str]:
    """Titolo e corpo della notifica ntfy per una giocata Bet365 confermata alla chiusura."""
    titolo = f"ABS {x.get('ora_ita', '')} {x['partita']}".strip()
    righe = [f"{x['esito']} @{x['quota']} su Bet365",
             f"{x.get('sbobet') or 'Sbobet n.d.'} | quota equa {x['fair']} | EV {x['ev']:+.1f}% | prob {x['prob']}%",
             f"Stake {x.get('stake', 1.0)}u | {x.get('campionato', '')}"]
    righe.append(f"Gioca solo se trovi almeno @{quota_minima(x['fair'])} (sotto non c'e' piu' valore)")
    if x.get("mov"):
        righe.append(f"Movimenti: {x['mov']}")
    righe.append("Confermata alle quote di chiusura: passa tutti i controlli.")
    if x.get("id"):
        righe.append(f"rif: {x['id']}")
    return titolo, "\n".join(righe)
