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
    a.add_argument("--prima", nargs="+", help="Screenshot precedente/i della stessa partita (analisi a due tempi)")

    q = sub.add_parser("quant", help="Solo motore quantitativo da un JSON di dati (nessuna chiamata AI)")
    q.add_argument("json_file")
    pk = sub.add_parser("pronostico", help="Pronostico a regole leggibile da un JSON di dati (nessuna chiamata AI)")
    pk.add_argument("json_file")
    pk.add_argument("--prima", help="JSON dello screenshot precedente della stessa partita (analisi a due tempi)")

    r = sub.add_parser("registro", help="Registro giocate: aggiungi, chiudi, riepilogo")
    rs = r.add_subparsers(dest="azione", required=True)
    ra = rs.add_parser("aggiungi")
    ra.add_argument("--partita", required=True)
    ra.add_argument("--mercato", required=True)
    ra.add_argument("--esito", required=True)
    ra.add_argument("--quota", type=float, required=True)
    ra.add_argument("--stake", type=float, default=1.0)
    ra.add_argument("--bookmaker")
    ra.add_argument("--campionato")
    ra.add_argument("--prob", type=float, help="Probabilita' del modello in %%")
    ra.add_argument("--fiducia", choices=["alta", "media", "bassa"])
    ra.add_argument("--simulata", action="store_true", help="Pronostico monitorato senza soldi reali")
    ra.add_argument("--note")
    rc = rs.add_parser("chiudi", help="Inserisce risultato e/o quota di chiusura")
    rc.add_argument("id")
    rc.add_argument("--risultato", choices=["vinta", "persa", "rimborsata", "mezza vinta", "mezza persa", "in attesa"])
    rc.add_argument("--chiusura", type=float, help="Quota di chiusura dello stesso esito")
    rs.add_parser("elenco")
    rp = rs.add_parser("riepilogo")
    rp.add_argument("--vista", choices=["reali", "simulate", "tutte"], default="tutte")

    args = ap.parse_args(argv)
    settings = Settings()

    if args.cmd == "registro":
        from .tracker import Bet, Registro, summary

        reg = Registro(settings.registry_path)
        if args.azione == "aggiungi":
            b = reg.add(Bet(partita=args.partita, campionato=args.campionato, mercato=args.mercato,
                            esito_giocato=args.esito, quota=args.quota, stake=args.stake, bookmaker=args.bookmaker,
                            prob_modello_pct=args.prob, fiducia=args.fiducia, simulata=args.simulata, note=args.note))
            print(f"Giocata registrata con id {b.id}")
        elif args.azione == "chiudi":
            b = reg.update(args.id, risultato=args.risultato, quota_chiusura=args.chiusura)
            print(f"Aggiornata {b.id}: {b.risultato}, chiusura {b.quota_chiusura}")
        elif args.azione == "elenco":
            for b in reg.bets:
                print(f"{b.id}  {'[SIM] ' if b.simulata else ''}{b.data}  {b.partita}  {b.esito_giocato} @ {b.quota}  {b.stake}u  -> {b.risultato}"
                      f"{'' if b.quota_chiusura is None else f'  (chiusura {b.quota_chiusura})'}")
        else:
            bets = {"reali": [b for b in reg.bets if not b.simulata], "simulate": [b for b in reg.bets if b.simulata],
                    "tutte": reg.bets}[args.vista]
            s = summary(bets)
            s.pop("andamento")
            print(json.dumps(s, ensure_ascii=False, indent=1))
        return 0

    if args.cmd == "pronostico":
        snap = MatchSnapshot.model_validate_json(Path(args.json_file).read_text(encoding="utf-8"))
        prev = MatchSnapshot.model_validate_json(Path(args.prima).read_text(encoding="utf-8")) if args.prima else None
        a = analyze(snap, settings, previous=prev)
        pr = a["pronostico_regole"]
        two = a.get("analisi_due_tempi")
        if two:
            print("ANALISI A DUE TEMPI: prima", two["movimento_prima_della_finestra"], "| ultima finestra",
                  two["movimento_finestra_finale"])
            for x in two["inversioni"] + two["note"]:
                print("  ! " + x)
        m = pr["pronostico_principale"]
        print(f"{a['partita']}  (segnale gol {pr['segnale_gol']:+.2f}, risultato {pr['segnale_risultato']:+.2f})")
        for x in pr["lettura_segnali"]:
            print("  - " + x)
        if m:
            print(f"\nPRONOSTICO: {m['mercato']} - {m['esito']} | {m['prob_pct']}% | equa {m['quota_fair']} | minima {m['quota_minima']} | "
                  f"fiducia {m['fiducia']} | stake {m['stake_unita']:g}u")
            print(f"  >> {m.get('tipo', '')} [valore: {m.get('valore', '-')}]")
            for x in m["motivi"]:
                print("  * " + x)
        print("\nAlternative:")
        for c in pr["alternative"]:
            print(f"  - {c['esito']} {c['prob_pct']}% (equa {c['quota_fair']})")
        if pr.get("book_in_ritardo"):
            print("Book in ritardo (valore verificato):")
            for c in pr["book_in_ritardo"]:
                print(f"  - {c['esito']} a {c['miglior_quota']} su {c['bookmaker']} (EV {c['ev_pct']:+.1f}%)")
        print("Note:")
        for x in pr.get("note", []):
            print("  - " + x)
        print("Da evitare:")
        for x in pr["da_evitare"]:
            print("  - " + x)
        if pr["value_bet"]:
            print("Value bet:", pr["value_bet"])
        return 0

    if args.cmd == "quant":
        snap = MatchSnapshot.model_validate_json(Path(args.json_file).read_text(encoding="utf-8"))
        print(json.dumps(analyze(snap, settings), ensure_ascii=False, indent=1))
        return 0

    from .llm import load_image

    images = [load_image(p) for p in args.immagini]
    prev_imgs = [load_image(p) for p in args.prima] if args.prima else None
    res: AnalysisResult = run_full(images, settings, do_research=not args.no_ricerca, user_notes=args.note,
                                   previous_images=prev_imgs,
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
