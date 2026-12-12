"""Ricontrollo a ridosso: scarica la pagina Odds comparison and stats (tutti i book) e fa l'analisi a due tempi
contro il primo confronto salvato in data/auto/<chiave>_*.json.
Uso: python scripts/ricontrollo.py "Nome squadra" chiave"""
import glob, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
name, key = sys.argv[1], sys.argv[2]
prev = sorted(glob.glob(str(ROOT / f"data/auto/{key}_*.json")))
out = ROOT / f"data/auto/{key}_{time.strftime('%H%M')}.json"
import json
ids_f = ROOT / "data/auto/ids.json"
ids = json.loads(ids_f.read_text()) if ids_f.exists() else {}
cmd = [sys.executable, "-m", "abs_analyzer", "confronto", name, "--salva", str(out)] + (["--prima", prev[0]] if prev else [])
if key in ids:
    cmd += ["--id", ids[key]]
sys.exit(subprocess.run(cmd, cwd=ROOT).returncode)
