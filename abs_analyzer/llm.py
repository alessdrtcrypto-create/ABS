"""Chiamate a Claude: estrazione dati dall'immagine, ricerca web, sintesi del pronostico."""
from __future__ import annotations

import base64
import datetime as dt
import json
import mimetypes
import re
from pathlib import Path
from typing import Callable, Optional

import anthropic

from . import prompts
from .config import Settings
from .schemas import MatchSnapshot, PredictionReport

FALLBACK_BETA = "server-side-fallback-2026-07-01"
Progress = Optional[Callable[[str], None]]


class AnalysisError(RuntimeError):
    pass


def make_client(api_key: Optional[str] = None) -> anthropic.Anthropic:
    # Senza api_key esplicita l'SDK usa ANTHROPIC_API_KEY / profilo `ant auth login`
    return anthropic.Anthropic(api_key=api_key, max_retries=3) if api_key else anthropic.Anthropic(max_retries=3)


def _image_block(data: bytes, media_type: str) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                         "data": base64.standard_b64encode(data).decode("ascii")}}


def load_image(path: str | Path) -> tuple[bytes, str]:
    p = Path(path)
    mt = mimetypes.guess_type(p.name)[0] or "image/png"
    if mt not in ("image/png", "image/jpeg", "image/gif", "image/webp"):
        raise AnalysisError(f"Formato immagine non supportato: {mt}")
    return p.read_bytes(), mt


def _check(msg) -> None:
    if msg.stop_reason == "refusal":
        cat = getattr(getattr(msg, "stop_details", None), "category", None)
        raise AnalysisError(f"Il modello ha rifiutato la richiesta (categoria: {cat}).")
    if msg.stop_reason == "max_tokens":
        raise AnalysisError("Risposta troncata (max_tokens). Riprova o riduci il numero di immagini.")


# ------------------------------------------------------------------ 1) estrazione

def extract_snapshot(client: anthropic.Anthropic, images: list[tuple[bytes, str]], settings: Settings,
                     hint: str = "") -> MatchSnapshot:
    content: list[dict] = [_image_block(d, mt) for d, mt in images]
    text = prompts.EXTRACTION_USER + (f"\nIndicazioni dell'utente: {hint}" if hint else "")
    content.append({"type": "text", "text": text})
    with client.beta.messages.stream(
        model=settings.model,
        max_tokens=32000,
        betas=[FALLBACK_BETA],
        fallbacks="default",
        system=prompts.EXTRACTION_SYSTEM,
        output_config={"effort": settings.effort_extraction},
        output_format=MatchSnapshot,
        messages=[{"role": "user", "content": content}],
    ) as stream:
        msg = stream.get_final_message()
    _check(msg)
    snap = msg.parsed_output
    if snap is None:
        raise AnalysisError("Impossibile leggere i dati dall'immagine.")
    return snap


# ------------------------------------------------------------------ 2) ricerca web

_JSON_BLOCK = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)


def parse_research_stats(text: str) -> dict:
    blocks = _JSON_BLOCK.findall(text or "")
    for b in reversed(blocks):
        try:
            return json.loads(b)
        except json.JSONDecodeError:
            continue
    return {}


def research_match(client: anthropic.Anthropic, snap: MatchSnapshot, settings: Settings,
                   progress: Progress = None) -> tuple[str, dict, list[dict]]:
    """Ritorna (dossier_markdown, statistiche_strutturate, fonti)."""
    system = prompts.RESEARCH_SYSTEM.format(today=dt.date.today().isoformat())
    user = prompts.RESEARCH_USER.format(
        home=snap.home_team, away=snap.away_team, league=snap.league or "n.d.",
        kickoff=snap.kickoff or "n.d.",
        books=", ".join(sorted({q.bookmaker for q in snap.quotes})),
        notes="",
    )
    messages: list[dict] = [{"role": "user", "content": user}]
    tools = [{"type": "web_search_20260209", "name": "web_search", "max_uses": settings.web_search_max_uses}]
    text_parts: list[str] = []
    sources: dict[str, str] = {}
    for _ in range(6):  # gestione pause_turn
        with client.beta.messages.stream(
            model=settings.model,
            max_tokens=32000,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            system=system,
            tools=tools,
            output_config={"effort": settings.effort_research},
            messages=messages,
        ) as stream:
            msg = stream.get_final_message()
        for block in msg.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "web_search_tool_result":
                if isinstance(block.content, list):
                    for r in block.content:
                        url = getattr(r, "url", None)
                        if url:
                            sources[url] = getattr(r, "title", url)
                if progress:
                    progress(f"ricerca web: {len(sources)} fonti consultate")
        if msg.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": msg.content})
            continue
        _check(msg)
        break
    dossier = "".join(text_parts).strip()
    return dossier, parse_research_stats(dossier), [{"url": u, "titolo": t} for u, t in sources.items()]


# ------------------------------------------------------------------ 3) sintesi

def synthesize(client: anthropic.Anthropic, snap: MatchSnapshot, quant: dict, research: str,
               settings: Settings, user_notes: str = "") -> PredictionReport:
    # alleggerisce il JSON quantitativo (l'elenco completo delle quote e' ridondante)
    q = json.loads(json.dumps(quant, default=str))
    q.get("comparazione_e_value", {}).pop("tutte_le_quote", None)
    user = prompts.SYNTHESIS_USER.format(
        snapshot=snap.model_dump_json(indent=1),
        quant=json.dumps(q, ensure_ascii=False, indent=1),
        research=research or "(ricerca web non eseguita)",
        user_notes=user_notes or "(nessuna)",
    )
    with client.beta.messages.stream(
        model=settings.model,
        max_tokens=64000,
        betas=[FALLBACK_BETA],
        fallbacks="default",
        system=prompts.SYNTHESIS_SYSTEM,
        output_config={"effort": settings.effort_synthesis},
        output_format=PredictionReport,
        messages=[{"role": "user", "content": user}],
    ) as stream:
        msg = stream.get_final_message()
    _check(msg)
    rep = msg.parsed_output
    if rep is None:
        raise AnalysisError("Il modello non ha prodotto un report valido.")
    return rep
