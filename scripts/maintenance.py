"""Yuki maintenance 0.6.3. No secrets and no model inference in inventory."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from contextlib import nullcontext
from app.memory import Archive, validate as validate_core, restore as restore_core

from app.paths import ROOT, VERSION, MEMORY, INVENTORY
from config.settings import KOKORO_PYTHON as KOKORO, MODEL, MODELS_URL, API_BASE
from agents import games_db
from contextlib import ExitStack, closing
import fcntl
def source_files(root):
    root=Path(root)
    names=(root/"SOURCE_FILES.txt").read_text(encoding="utf-8").splitlines()
    if not names or len(names)!=len(set(names)): raise ValueError("Manifest sorgenti non valido")
    for name in names:
        rel=safe_path(name)
        allowed_dirs={"app","agents","interfaces","config","database","scripts","tests","docs"}
        allowed_root={"VERSION","SOURCE_FILES.txt",".gitignore","README.md","LICENSE","ROADMAP.md","CHANGELOG.md","SECURITY.md","Leggimi 0.6.5.txt","Leggimi 0.7.0.txt","Leggimi 0.7.1.txt","Leggimi 0.7.2.txt","Leggimi 0.7.3.txt","Leggimi 0.7.4.txt","Leggimi 0.7.5.txt","Leggimi 0.7.6.txt","yuki_voice.py","yuki_control.py","yuki_tools.py","yuki_games.py","yuki_migrate.py"}
        if name not in {".github/workflows/tests.yml", "docs/screenshots/chat.png", "docs/screenshots/controlcenter.png", "docs/screenshots/voce.png"} and ((len(rel.parts)==1 and name not in allowed_root) or (len(rel.parts)>1 and (rel.parts[0] not in allowed_dirs or "local" in rel.parts or rel.suffix not in {".py",".js",".html",".css",".sql",".sh",".txt",".md",".swift",".mjs"} or SECRET_RE.search(rel.name)))):
            raise ValueError("Dati privati nel manifest sorgenti")
        p=root/rel
        if not p.is_file() or any((root.joinpath(*rel.parts[:i])).is_symlink() for i in range(1,len(rel.parts)+1)):
            raise ValueError(f"Sorgente mancante o link simbolico: {name}")
        yield p,rel

INVENTORY_FILES = ("inventario.txt", "inventario.json", "requirements-yuki.txt", "requirements-kokoro.txt")
DATA_DIRS = ("data",)
SECRET_RE = re.compile(r"(?:^|[_. -])(?:token|secret|secrets|credentials|password|passwd|key|keys|oauth)(?:[_. -]|$)", re.I)


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def command(args, timeout=30):
    try:
        # Never pass actual package index/download settings via args.
        result = subprocess.run([str(x) for x in args], capture_output=True,
                                text=True, timeout=timeout, check=True)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")


def python_info(executable):
    if not Path(executable).is_file():
        return {"available": False, "packages": []}
    version = command([executable, "-c", "import platform,sys; print(platform.python_version()); print(sys._base_executable); print(platform.machine())"])
    raw = command([executable, "-m", "pip", "--disable-pip-version-check", "list", "--format=json"])
    packages=[]
    if raw is not None:
        try:
            records=json.loads(raw)
            for record in records:
                name,ver=record["name"],record["version"]
                if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*",name) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.+!_-]*",ver):
                    raise ValueError("Nome/versione non standard")
                packages.append({"name":name,"version":ver})
        except (ValueError,TypeError,KeyError):
            packages=[]
    lines=version.splitlines() if version else []
    return {"available":bool(lines), "version":lines[0] if lines else None,
            "base_executable":lines[1] if len(lines)>1 else None,
            "architecture":lines[2] if len(lines)>2 else None,
            "packages":sorted(packages,key=lambda x:x["name"].lower()),
            "packages_captured":bool(packages)}


def app_info(name):
    for base in (Path("/Applications"),Path.home()/"Applications"):
        file=base/f"{name}.app/Contents/Info.plist"
        if file.is_file():
            try:
                with file.open("rb") as f: info=plistlib.load(f)
                return {"found":True,"version":info.get("CFBundleShortVersionString"),
                        "build":info.get("CFBundleVersion")}
            except (OSError,ValueError,plistlib.InvalidFileException):
                pass
    return {"found":False}


def model_ids():
    # Local read-only endpoint, no authorization headers or prompt.
    try:
        with urllib.request.urlopen(MODELS_URL,timeout=3) as f:
            data=json.loads(f.read(256000))
        return [v["id"] for v in data.get("data",[]) if isinstance(v.get("id"),str)]
    except (OSError,ValueError,TypeError,AttributeError):
        return None


def inventory(out):
    out.mkdir(parents=True,exist_ok=False)
    yuki=python_info(Path(sys.executable))
    kokoro=python_info(KOKORO)
    brew=shutil.which("brew") or ("/opt/homebrew/bin/brew" if Path("/opt/homebrew/bin/brew").is_file() else None)
    formulas={}
    if brew:
        for name in ("python@3.12","espeak-ng","macmon"):
            formulas[name]=command([brew,"list","--versions",name])
    hf_home=Path(os.environ.get("HF_HOME",str(Path.home()/".cache/huggingface")))
    hf_hub=Path(os.environ.get("HF_HUB_CACHE",str(hf_home/"hub")))
    info={"schema":1,"release":VERSION,"created":now(),
          "system":{"os":platform.system(),"macos":platform.mac_ver()[0],"architecture":platform.machine()},
          "python":{"yuki":yuki,"kokoro":kokoro},
          "homebrew":{"version":command([brew,"--version"]) if brew else None,"formulas":formulas},
          "apps":{"Bionic":app_info("Bionic"),"LM Studio":app_info("LM Studio")},
          "tinyasr_cli_exists":bool(shutil.which("tinyasr")),
          "local_api":{"url":API_BASE,"expected_model":MODEL,"reported_models":model_ids()},
          "cache":{"kokoro_standard_cache_exists":(hf_hub/"models--hexgrad--Kokoro-82M").is_dir()},
          "notes":["No environment variables, credentials, email or file contents scanned.",
                    "GGUF filename/hash, Bionic settings and TinyASR model cache require separate confirmation."]}
    for name,obj in (("yuki",yuki),("kokoro",kokoro)):
        if obj["packages"]:
            pins="".join(f"{p['name']}=={p['version']}\n" for p in obj["packages"] if p["name"].lower()!="pip")
            (out/f"requirements-{name}.txt").write_text(pins,encoding="utf-8")
    write_json(out/"inventario.json",info)
    lines=["YUKI "+VERSION+" - INVENTARIO LOCALE", "Data UTC: "+info["created"],
           "Sistema: "+str(info["system"]), "Homebrew: "+str(info["homebrew"]),
           "Applicazioni: "+str(info["apps"]), "TinyASR CLI: "+str(info["tinyasr_cli_exists"]),
           "API locale: "+str(info["local_api"]), "Cache Kokoro: "+str(info["cache"])]
    for name,obj in (("Yuki",yuki),("Kokoro",kokoro)):
        lines += ["",f"{name}: Python {obj.get('version')}, architettura {obj.get('architecture')}",
                  f"Pacchetti rilevati: {len(obj['packages'])}"]
        lines += [f"{p['name']}=={p['version']}" for p in obj["packages"]]
    lines += ["","Da confermare: nome file GGUF, quantizzazione, contesto, TTL e posizione cache TinyASR.",
              "Questo report contiene versioni e ID modelli locali, non credenziali. Verificalo prima di condividerlo."]
    (out/"inventario.txt").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("Inventario:",out)
    if not (yuki["packages_captured"] and kokoro["packages_captured"]):
        print("ATTENZIONE: almeno un ambiente non è stato rilevato completamente. Non usare l'installer.")
    else:
        print("Versioni rilevate per entrambi gli ambienti.")
    print("Inventario privato: controllalo prima di condividerlo.")


def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()


def selected(root, include_data, inv, data_only=False):
    if not data_only:
        yield from source_files(root)
    if inv:
        if (root/"data/inventory").exists() and inv.resolve()!=(root/"data/inventory").resolve(): raise ValueError("Inventario alternativo e inventario locale entrambi presenti")
        if not include_data: raise ValueError("Inventario privato: richiede backup dati")
        for name in INVENTORY_FILES:
            p=inv/name
            if p.is_file() and not p.is_symlink() and inv.resolve()!=(root/"data/inventory").resolve():
                yield p,PurePosixPath("data/inventory")/name
    if include_data:
        for name in DATA_DIRS:
            base=root/name
            if not base.is_dir() or base.is_symlink(): continue
            for directory,subdirs,files in os.walk(base,followlinks=False):
                subdirs[:]=sorted(x for x in subdirs if not x.startswith(".") and x not in ("audio-temp","logs") and not SECRET_RE.search(x) and not (Path(directory)/x).is_symlink())
                for filename in sorted(files):
                    p=Path(directory)/filename
                    if p.is_symlink() or filename.startswith(".") or SECRET_RE.search(filename) or filename.lower().endswith(("-wal","-shm","-journal",".pem",".p12",".key",".env",".yuki-tmp",".wav")):
                        continue
                    if not p.is_file(): continue
                    yield p,PurePosixPath(p.relative_to(root).as_posix())


def copy_coherent(source,dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    if source.suffix.lower() in (".db",".sqlite",".sqlite3"):
        # SQLite's own backup API includes committed WAL data.
        with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)) as src:
            with closing(sqlite3.connect(dest)) as target:
                src.backup(target)
                if target.execute("PRAGMA quick_check").fetchone()[0]!="ok":
                    raise RuntimeError(f"Database non integro: {source.name}")
    else:
        shutil.copy2(source,dest)


def verified_tree(root):
    memory=root/"data/memory"
    if not memory.exists() and (root/"data/db").exists(): memory=root/"data"
    path=memory/"db/yuki_core.db"
    if not path.is_file():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        validate_core(db)
        if db.execute("SELECT 1 FROM turns WHERE state='open'").fetchone():
            raise ValueError("Turno aperto nel backup")
        copies=0
        for sid,date,digest,policy,state in db.execute("""SELECT s.id,s.local_date,c.digest,c.policy,c.state
                FROM sessions s JOIN copies c ON c.session=s.id"""):
            stamp=dt.datetime.fromisoformat(date)
            p=memory/"originali"/stamp.strftime("%Y")/stamp.strftime("%m")/(stamp.strftime("%Y-%m-%d_%H-%M-%S_")+sid+".txt")
            if policy=="removed":
                if p.exists(): raise ValueError("TXT revocato presente")
                continue
            if policy!="keep" or state!="ok" or not p.is_file() or sha(p)!=digest:
                raise ValueError("Copia TXT non coerente")
            copies+=1
        return {"schema":db.execute("PRAGMA user_version").fetchone()[0],
                "sessions":db.execute("SELECT count(*) FROM sessions").fetchone()[0],
                "turns":db.execute("SELECT count(*) FROM turns").fetchone()[0],
                "records":db.execute("SELECT count(*) FROM records").fetchone()[0],
                "revisions":db.execute("SELECT count(*) FROM revisions").fetchone()[0],"txt":copies}

def core_lock(memory):
    """Lock cooperativo senza riparare o modificare la memoria sorgente."""
    from contextlib import contextmanager
    @contextmanager
    def guard():
        if not (memory/"db/yuki_core.db").is_file():
            if (memory/"originali").exists() and any((memory/"originali").rglob("*.txt")):
                raise ValueError("Originali TXT presenti senza database")
            yield
            return
        lock=memory/"db/.memory.lock"
        fd=os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            yield
        finally: os.close(fd)
    return guard()

def backup(out, root=ROOT, include_data=False, inv=None, data_only=False):
    if out.exists(): raise FileExistsError(out)
    if data_only: include_data=True
    if inv and not include_data: raise ValueError("Inventario escluso dai backup di codice")
    with ExitStack() as stack:
        if include_data:
            stack.enter_context(core_lock(root/"data/memory"))
            if (root/"data/games"/games_db.DB_NAME).exists():
                stack.enter_context(games_db.lock(root/"data/games"))
        _backup(out,root,include_data,inv,data_only)

def _backup(out, root=ROOT, include_data=False, inv=None, data_only=False):
    if out.exists(): raise FileExistsError(out)
    out.parent.mkdir(parents=True,exist_ok=True)
    if include_data:
        print("ATTENZIONE: backup non cifrato di dati personali; chiudi Yuki durante il backup.")
    with tempfile.TemporaryDirectory(prefix="yuki-backup-") as tmp:
        stage=Path(tmp); files=[]
        for src,rel in selected(root,include_data,inv,data_only):
            dest=stage/rel
            copy_coherent(src,dest)
            files.append({"path":str(rel),"size":dest.stat().st_size,"sha256":sha(dest)})
        if not files: raise ValueError("Nessun file da salvare")
        core_info=verified_tree(stage) if include_data else None
        games_info=games_db.verify(stage/"data/games") if (stage/"data/games"/games_db.DB_NAME).exists() else None
        if include_data and (root/"data/memory/db/yuki_core.db").exists() and core_info is None:
            raise ValueError("Archivio core escluso dal backup")
        if include_data and (root/"data/games"/games_db.DB_NAME).exists() and games_info is None:
            raise ValueError("Archivio giochi escluso dal backup")
        manifest={"schema":1,"version":VERSION,"created":now(),"include_data":include_data,"data_only":data_only,"core":core_info,"games":games_info,"files":files}
        write_json(stage/"manifest.json",manifest)
        # Write to an adjacent temp file, verify before atomic publish.
        fd,name=tempfile.mkstemp(prefix=".yuki-",suffix=".zip",dir=out.parent)
        os.close(fd); temp=Path(name)
        try:
            with zipfile.ZipFile(temp,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=5) as z:
                z.write(stage/"manifest.json","manifest.json")
                for f in files: z.write(stage/f["path"],f["path"])
            verify_archive(temp)
            # Exclusive destination; never overwrite another archive.
            os.link(temp,out)
        finally:
            temp.unlink(missing_ok=True)
    print(f"Backup verificato: {out} ({len(files)} file)")


def safe_path(name):
    p=PurePosixPath(name)
    if p.is_absolute() or not p.parts or any(x in (".","..") for x in p.parts) or "\\" in name or ":" in name or str(p)!=name:
        raise ValueError("Percorso archivio non sicuro")
    return p


def check_zip(z):
    names=z.namelist()
    if len(names)!=len(set(names)) or "manifest.json" not in names:
        raise ValueError("Archivio non valido")
    if len(names)>100000: raise ValueError("Troppi elementi")
    for item in z.infolist():
        safe_path(item.filename)
        if item.is_dir() or ((item.external_attr>>16)&0o170000)==0o120000:
            raise ValueError("Elemento non ammesso")
    if z.getinfo("manifest.json").file_size>20_000_000: raise ValueError("Manifest troppo grande")
    manifest=json.loads(z.read("manifest.json"))
    if manifest.get("schema")!=1: raise ValueError("Schema manifest non compatibile")
    entries=manifest["files"]
    paths=[v["path"] for v in entries]
    if len(paths)!=len(set(paths)) or set(names)!=set(paths)|{"manifest.json"} or "manifest.json" in paths:
        raise ValueError("Manifest e archivio non corrispondono")
    for e in entries:
        name=e["path"]; safe_path(name)
        if z.getinfo(name).file_size!=e["size"]: raise ValueError(f"Dimensione errata: {name}")
        h=hashlib.sha256()
        with z.open(name) as f:
            for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
        if h.hexdigest()!=e["sha256"]: raise ValueError(f"Checksum errato: {name}")
    return manifest


def verify_archive(path):
    with zipfile.ZipFile(path) as z: manifest=check_zip(z)
    return manifest


def restore(archive,dest):
    if dest.exists() or dest.is_symlink(): raise FileExistsError("Destinazione esistente: usa una cartella nuova.")
    dest.parent.mkdir(parents=True,exist_ok=True)
    # Reserve destination exclusively. On failure remove only this new tree.
    dest.mkdir(mode=0o700)
    try:
        with zipfile.ZipFile(archive) as z:
            manifest=check_zip(z)
            for e in manifest["files"]:
                rel=safe_path(e["path"]); target=dest/rel
                target.parent.mkdir(parents=True,exist_ok=True)
                with z.open(e["path"]) as src,target.open("xb") as out:
                    shutil.copyfileobj(src,out)
                if sha(target)!=e["sha256"]: raise ValueError("Verifica ripristino fallita")
            (dest/"manifest.json").write_bytes(z.read("manifest.json"))
            for p in (dest/"data",dest/"data/memory",dest/"data/games"):
                if p.is_dir(): p.chmod(0o700)
            if (dest/"data").exists():
                for p in (dest/"data").rglob("*"): p.chmod(0o700 if p.is_dir() else 0o600)
            actual=verified_tree(dest)
            if actual != manifest.get("core") and (actual is not None or manifest.get("core") is not None):
                raise ValueError("Conteggi archivio core non coerenti")
            actual_games=games_db.verify(dest/"data/games") if (dest/"data/games"/games_db.DB_NAME).exists() else None
            if manifest.get("version")==VERSION and actual_games!=manifest.get("games"): raise ValueError("Conteggi giochi non coerenti")
    except BaseException:
        shutil.rmtree(dest)
        raise
    print(f"Ripristino verificato in: {dest}. Nessuna installazione o esecuzione effettuata.")


def verify_local(root=ROOT):
    for p,rel in source_files(root):
        if p.suffix==".py": compile(p.read_text(encoding="utf-8"),str(p),"exec")
    # Read-only checks; never start Qwen or Sara.
    print("Sintassi moduli: OK")
    for name in (".venv/bin/python",".venv/bin/tinyasr"):
        print(name, "OK" if (root/name).is_file() else "ASSENTE")
    print("Kokoro python:", "OK" if KOKORO.is_file() else "ASSENTE")
    print("Modelli API locale:",model_ids())


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=f"Manutenzione Yukikoe {VERSION}")
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("inventory"); p.add_argument("--out",type=Path,default=INVENTORY)
    p=sub.add_parser("backup"); p.add_argument("--out",type=Path,default=ROOT.parent/("Yuki_backup_"+dt.datetime.now().strftime("%Y%m%d_%H%M%S")+".zip")); p.add_argument("--inventory",type=Path,default=None); p.add_argument("--include-data",action="store_true"); p.add_argument("--data-only",action="store_true")
    p=sub.add_parser("restore"); p.add_argument("archive",type=Path); p.add_argument("destination",type=Path)
    p=sub.add_parser("verify"); p.add_argument("archive",type=Path,nargs="?")
    p=sub.add_parser("snapshot");p.add_argument("destination",type=Path)
    p=sub.add_parser("restore-snapshot");p.add_argument("snapshot",type=Path);p.add_argument("destination",type=Path)
    args=parser.parse_args()
    try:
        if args.action=="snapshot":
            with Archive(MEMORY) as a:
                a.snapshot(args.destination.expanduser().absolute())
                a.db.execute("INSERT OR REPLACE INTO preferences VALUES('last_backup',?)",(now(),))
            print("Snapshot memoria verificato.")
        elif args.action=="restore-snapshot":
            restore_core(args.snapshot.expanduser(),args.destination.expanduser())
            print("Archivio ripristinato in nuova cartella dati.")
        elif args.action=="inventory": inventory(args.out.expanduser().resolve())
        elif args.action=="backup":
            if args.include_data and args.data_only: raise ValueError("Scegli --include-data oppure --data-only")
            backup(args.out.expanduser().resolve(),include_data=args.include_data,inv=args.inventory.expanduser().resolve() if args.inventory else None,data_only=args.data_only)
        elif args.action=="restore": restore(args.archive.expanduser().resolve(),args.destination.expanduser().absolute())
        elif args.archive: print("Archivio integro:",verify_archive(args.archive.expanduser().resolve())["version"])
        else: verify_local()
    except Exception as e:
        print("Errore:",e,file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":
    sys.exit(main())
