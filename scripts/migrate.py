"""One-time, non-destructive copy of the pre-0.6.5 private data."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import stat
import sqlite3
from contextlib import closing
import tempfile
from app.paths import ROOT
from agents import games_db
from scripts.maintenance import core_lock, copy_coherent, verified_tree, INVENTORY_FILES

def tree_copy(src, dst):
    if not src.exists() and not src.is_symlink(): return
    if src.is_symlink() or not src.is_dir(): raise ValueError(f"Cartella non valida: {src}")
    dst.mkdir(mode=0o700,parents=True,exist_ok=True)
    for p in sorted(src.iterdir()):
        if p.is_symlink(): raise ValueError(f"Link simbolico non ammesso: {p}")
        if p.is_dir(): tree_copy(p,dst/p.name)
        elif stat.S_ISREG(p.stat().st_mode):
            # Preserve the exact bytes (including extra notes and photos).
            shutil.copyfile(p,dst/p.name)
            (dst/p.name).chmod(0o600)
        else: raise ValueError(f"File speciale non ammesso: {p}")

def migrate(legacy, root=ROOT, games=None, apply=False, allow_empty_memory=False, inventory=None):
    legacy=Path(legacy).expanduser().resolve()
    root=Path(root).resolve()
    if not legacy.is_dir() or legacy==root or root.is_relative_to(legacy) or legacy.is_relative_to(root):
        raise ValueError("Usa due directory distinte, non annidate")
    if (root/"data").exists() or (root/"data").is_symlink():
        raise FileExistsError("data/ esiste già nella nuova installazione. Non sovrascrivo: scegli una nuova cartella.")
    source=legacy/"data"
    if source.is_symlink() or (source/"db").is_symlink() or (source/"originali").is_symlink():
        raise ValueError("Percorso memoria simbolico")
    core=source/"db/yuki_core.db"
    if core.is_symlink(): raise ValueError("DB simbolico")
    has_memory=core.is_file()
    if not has_memory:
        if (source/"originali").exists() and any((source/"originali").iterdir()):
            raise ValueError("Originali presenti ma DB memoria assente")
        if not allow_empty_memory: raise FileNotFoundError("DB memoria assente: controlla --legacy; --allow-empty-memory solo se non hai mai usato l'archivio")
    if games is None and (source/"games"/games_db.DB_NAME).exists(): games=source/"games"
    if games is not None:
        games=Path(games).expanduser().resolve()
        if not (games/games_db.DB_NAME).is_file() or (games/games_db.DB_NAME).is_symlink(): raise FileNotFoundError("Specifica la cartella data/games contenente yuki_games.db")
    if inventory is None:
        dirs=[legacy/n for n in ("inventario_0.6.4","inventario_0.6.3.2","inventario_0.6.3","inventario_0.6.2.3","inventario_0.6.2.2","inventario_0.6.2.1","inventario_0.6.2","inventario_0.6.1","inventario")]
        inventory=next((x for x in dirs if (x/"inventario.json").is_file()),None)
    if inventory is not None:
        inventory=Path(inventory).expanduser().resolve()
        if not (inventory/"inventario.json").is_file(): raise FileNotFoundError("Inventario assente")
    # Stage and validate even during preview; nothing ever published in dry run.
    with ExitStack() as stack:
        if has_memory: stack.enter_context(core_lock(source))
        if games is not None: stack.enter_context(games_db.lock(games))
        with tempfile.TemporaryDirectory(prefix=".yuki-migrate-",dir=root) as temp:
            stage=Path(temp); data=stage/"data"; data.mkdir(mode=0o700)
            if has_memory:
                mem=data/"memory"
                copy_coherent(core,mem/"db/yuki_core.db")
                tree_copy(source/"originali",mem/"originali")
            if games is not None:
                dst=data/"games"
                copy_coherent(games/games_db.DB_NAME,dst/games_db.DB_NAME)
                for n in ("sources","media"): tree_copy(games/n,dst/n)
            if inventory is not None:
                for n in INVENTORY_FILES:
                    p=inventory/n
                    if p.is_symlink(): raise ValueError("Inventario con link simbolici")
                    if p.is_file():
                        (data/"inventory").mkdir(mode=0o700,exist_ok=True)
                        shutil.copyfile(p,data/"inventory"/n)
            # Known extra user directories are kept separately, never mistaken for source.
            copied=[]
            for n in ("note","import","docs"):
                if (legacy/n).exists():
                    tree_copy(legacy/n,data/"legacy"/n); copied.append(n)
            for p in data.rglob("*"):
                p.chmod(0o700 if p.is_dir() else 0o600)
            result={"memory":verified_tree(stage),"games":games_db.verify(data/"games") if games is not None else None,
                    "inventory":inventory is not None,"extras_copied":copied,"applied":apply}
            if has_memory:
                # The old display label belongs to private data, not public source.
                # Original TXT bytes remain unchanged; copy only the label into new DB preferences.
                label=None
                for path in sorted((data/"memory/originali").rglob("*.txt")):
                    with path.open("rb") as f:
                        if f.readline()!=b"YUKI TXT v1\n": continue
                        f.readline()
                        for line in f:
                            raw_label,raw=line.split(b" ",1)
                            row=json.loads(raw)
                            if row["role"]=="user":
                                label=raw_label.decode("utf-8")
                                break
                            f.seek(row["bytes"]+1,1)
                    if label: break
                if label:
                    with closing(sqlite3.connect(data/"memory/db/yuki_core.db")) as db:
                        db.execute("INSERT OR REPLACE INTO preferences VALUES('user_label',?)",(label,))
                        db.commit()
            if apply:
                target=root/"data"
                if target.exists() or target.is_symlink(): raise FileExistsError("data/ comparsa durante la migrazione")
                data.rename(target)
            return result

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description="Migrazione Yuki 0.6.4 → 0.6.5; chiudi Yuki e DB Browser")
    p.add_argument("--legacy",required=True,type=Path,help="Vecchia directory Yuki")
    p.add_argument("--games",type=Path,help="Cartella data/games già importata, se separata")
    p.add_argument("--inventory",type=Path)
    p.add_argument("--allow-empty-memory",action="store_true")
    g=p.add_mutually_exclusive_group(required=True);g.add_argument("--dry-run",action="store_true");g.add_argument("--apply",action="store_true")
    args=p.parse_args()
    try:
        result=migrate(args.legacy,games=args.games,apply=args.apply,allow_empty_memory=args.allow_empty_memory,inventory=args.inventory)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        print("Migrazione verificata; sorgenti originali conservati." if args.apply else "Anteprima verificata; nessun dato pubblicato nella nuova installazione.")
        print("File sconosciuti o altre cartelle rimangono nella vecchia installazione. Non cancellarla.")
    except (OSError,ValueError,RuntimeError,KeyError,games_db.sqlite3.Error) as e:
        print("Migrazione interrotta:",e);return 1
    return 0
if __name__=="__main__": raise SystemExit(main())
