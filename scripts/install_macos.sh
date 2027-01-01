#!/bin/bash
# Yuki 0.6.5 - safe bootstrap from a captured inventory. Never touches existing venvs.
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
MODE="${1:---check}"
if [[ "$MODE" != "--check" && "$MODE" != "--install" ]]; then
  echo "Uso: bash scripts/install_macos.sh --check | --install"; exit 2
fi
if [[ "$(uname -s)" != "Darwin" ]]; then echo "Questo installer è per macOS."; exit 1; fi
INVENTORY="${YUKI_INVENTORY:-$ROOT/data/inventory}"
if [[ ! -f "$INVENTORY/inventario.json" ]]; then echo "Inventario privato assente: $INVENTORY"; exit 1; fi
PY="${YUKI_BASE_PYTHON:-/opt/homebrew/bin/python3.12}"
if [[ ! -x "$PY" ]]; then
  echo "Python base non trovato: $PY. Installa la versione rilevata nell'inventario sul Mac nuovo."
  exit 1
fi
"$PY" - "$ROOT" "$INVENTORY" "$MODE" <<'PY'
import json, os, platform, re, shutil, subprocess, sys
from pathlib import Path
root,inv,mode=Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3]
data=json.loads((inv/"inventario.json").read_text())
if data.get("schema")!=1 or data.get("release") not in ("0.6.1","0.6.2","0.6.2.1","0.6.2.2","0.6.2.3","0.6.3","0.6.3.2","0.6.4","0.6.5","0.7.0","0.7.1","0.7.2","0.7.3","0.7.4","0.7.5"):
    raise SystemExit("Inventario incompatibile.")
if platform.machine()!=data["system"]["architecture"]:
    raise SystemExit("Architettura diversa; occorre una procedura adattata.")
for name in ("yuki","kokoro"):
    obj=data["python"][name]
    if not obj["packages_captured"] or obj["version"]!=platform.python_version():
        raise SystemExit(f"Python {name} deve essere {obj.get('version')}; trovato {platform.python_version()}.")
    path=inv/f"requirements-{name}.txt"
    pins=path.read_text().splitlines()
    expected=[p["name"]+"=="+p["version"] for p in obj["packages"] if p["name"].lower()!="pip"]
    if not pins or pins!=expected or any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*==[a-zA-Z0-9][a-zA-Z0-9.+!_-]*",p) for p in pins):
        raise SystemExit(f"File pin incompleto o modificato: {path.name}")
brew=shutil.which("brew") or "/opt/homebrew/bin/brew"
if not Path(brew).is_file():
    raise SystemExit("Homebrew non trovato. Installa i prerequisiti manualmente.")
for formula in ("espeak-ng",):
    if subprocess.run([brew,"list","--versions",formula],capture_output=True).returncode:
        raise SystemExit(f"Prerequisito mancante: {formula}. Installalo tramite Homebrew.")
targets=((root/".venv",inv/"requirements-yuki.txt"),(Path.home()/"KokoroTest/.venv",inv/"requirements-kokoro.txt"))
new_targets=[]
for target,pins in targets:
    if target.is_symlink(): raise SystemExit(f"Link non ammesso: {target}")
    if target.exists():
        py=target/"bin/python"
        if not py.is_file(): raise SystemExit(f"Ambiente esistente non valido: {target}")
        installed=json.loads(subprocess.check_output([str(py),"-m","pip","list","--format=json"]))
        actual={x["name"].lower().replace("_","-"):x["version"] for x in installed}
        if any(actual.get(n.lower().replace("_","-"))!=v for n,v in (p.split("==") for p in pins.read_text().splitlines())):
            raise SystemExit(f"Ambiente già esistente con versioni diverse: {target}. Non lo modifico.")
        print(f"Ambiente già esistente e compatibile; conservato: {target}")
    else: new_targets.append((target,pins))
print("Controlli prerequisiti e versioni: OK.")
print("Bionic, modello GGUF, cache TinyASR/Kokoro e permessi microfono richiedono verifica separata.")
if mode=="--check":
    print("Modalità controllo: non è stato installato nulla.")
    raise SystemExit(0)
made=[]
try:
    for target,pins in new_targets:
        target.parent.mkdir(parents=True,exist_ok=True)
        target.mkdir()
        made.append(target)
        subprocess.run([sys.executable,"-m","venv",str(target)],check=True)
        subprocess.run([str(target/"bin/python"),"-m","pip","install","--disable-pip-version-check","-r",str(pins)],check=True)
        subprocess.run([str(target/"bin/python"),"-m","pip","check"],check=True)
except BaseException:
    for target in made:
        shutil.rmtree(target,ignore_errors=True)
    raise
print("Ambienti Python creati. Verifica modelli, Bionic e audio prima dell'avvio.")
print("OCR 0.7.4 opzionale: compilare localmente il helper Swift, vedi docs/INSTALL.md.")
PY
