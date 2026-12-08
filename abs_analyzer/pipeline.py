"""Orchestrazione completa: immagine -> dati -> analisi quantitativa -> ricerca -> pronostico."""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from .config import Settings
from .engine import analyze
from .schemas import MatchSnapshot, PredictionReport


@dataclass
class AnalysisResult:
    snapshot: MatchSnapshot
    quant: dict
    research: str = ""
    research_stats: dict = field(default_factory=dict)
    sources: list = field(default_factory=list)
    report: Optional[PredictionReport] = None
    created_at: str = field(default_factory=lambda: dt.datetime.now().isoformat(timespec="seconds"))

    def to_dict(self) -> dict:
        return {
            "created_at": self.created_at,
            "snapshot": self.snapshot.model_dump(),
            "quant": self.quant,
            "research": self.research,
            "research_stats": self.research_stats,
            "sources": self.sources,
            "report": self.report.model_dump() if self.report else None,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "AnalysisResult":
        return cls(
            snapshot=MatchSnapshot.model_validate(d["snapshot"]),
            quant=d["quant"], research=d.get("research", ""), research_stats=d.get("research_stats", {}),
            sources=d.get("sources", []),
            report=PredictionReport.model_validate(d["report"]) if d.get("report") else None,
            created_at=d.get("created_at", ""),
        )


def run_full(
    images: list[tuple[bytes, str]],
    settings: Optional[Settings] = None,
    api_key: Optional[str] = None,
    do_research: bool = True,
    user_notes: str = "",
    snapshot: Optional[MatchSnapshot] = None,
    previous_images: Optional[list[tuple[bytes, str]]] = None,
    previous: Optional[MatchSnapshot] = None,
    progress: Optional[Callable[[str], None]] = None,
) -> AnalysisResult:
    from . import llm  # import ritardato: il motore quantitativo funziona anche senza SDK configurato

    settings = settings or Settings()
    say = progress or (lambda _m: None)
    client = llm.make_client(api_key)
    if snapshot is None:
        say("Lettura della stringa asiatica dall'immagine...")
        snapshot = llm.extract_snapshot(client, images, settings, hint=user_notes)
    research, stats, sources = "", {}, []
    if do_research:
        say("Ricerca web: quote, statistiche, forma, infortuni, corner...")
        research, stats, sources = llm.research_match(client, snapshot, settings, progress=say)
    say("Analisi quantitativa (Poisson, flussi, value)...")
    if previous is None and previous_images:
        say("Lettura dello screenshot precedente (analisi a due tempi)...")
        previous = llm.extract_snapshot(client, previous_images, settings, hint=user_notes)
    quant = analyze(snapshot, settings, stats, previous=previous)
    if "errore" in quant:
        return AnalysisResult(snapshot, quant, research, stats, sources)
    say("Elaborazione del pronostico...")
    report = llm.synthesize(client, snapshot, quant, research, settings, user_notes)
    return AnalysisResult(snapshot, quant, research, stats, sources, report)


def save_history(result: AnalysisResult, directory: str | Path) -> Path:
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "_", f"{result.snapshot.home_team}_{result.snapshot.away_team}").strip("_")
    path = d / f"{dt.datetime.now():%Y%m%d_%H%M%S}_{slug[:60]}.json"
    path.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return path


def list_history(directory: str | Path) -> list[Path]:
    d = Path(directory)
    return sorted(d.glob("*.json"), reverse=True) if d.exists() else []
