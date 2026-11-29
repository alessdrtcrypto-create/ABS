"""CLI: python -m abs_analyzer analizza immagine.png [altre.png] [--no-ricerca] [--out report.md]"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import Settings
from .engine import analyze
from .pipeline import AnalysisResult, run_full, save_history
from .report import to_markdown
from .schemas import MatchSnapshot


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="abs_analyzer", description="Analisi stringhe asiatiche AsianBetSoccer")
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analizza", help="Analisi completa da uno o piu' screenshot")
    a.add_argument("immagini", nargs="+")
    a.add_argument("--no-ricerca", action="store_true", help="Salta la ricerca web")
    a.add_argument("--note", default="", help="Note/indicazioni per l'analisi")
    a.add_argument("--out", help="File Markdown di output")

    q = sub.add_parser("quant", help="Solo motore quantitativo da un JSON di dati (nessuna chiamata AI)")
    q.add_argument("json_file")

    args = ap.parse_args(argv)
    settings = Settings()

    if args.cmd == "quant":
        snap = MatchSnapshot.model_validate_json(Path(args.json_file).read_text(encoding="utf-8"))
        print(json.dumps(analyze(snap, settings), ensure_ascii=False, indent=1))
        return 0

    from .llm import load_image

    images = [load_image(p) for p in args.immagini]
    res: AnalysisResult = run_full(images, settings, do_research=not args.no_ricerca, user_notes=args.note,
                                   progress=lambda m: print(f"> {m}", file=sys.stderr))
    md = to_markdown(res)
    path = save_history(res, settings.history_dir)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
    print(md)
    print(f"\n(storico salvato in {path})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
