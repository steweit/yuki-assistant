"""Private games archive, schema 1. No network, no LLM, standard library only."""
import csv, hashlib, io, json, os, re, sqlite3, tempfile, shutil, unicodedata, zipfile
from contextlib import contextmanager, closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from app.paths import ROOT as BASE, GAMES as DEFAULT_ROOT
SCHEMA=BASE/"database"/"games_schema_001.sql"
DB_NAME="yuki_games.db"
APP=1498762055
VERSION=1
HEADER=["","Codice","Console","Titolo inglese","Titolo giapponese","Genere","Lingue"]
PLATFORMS={
 "PSP":("psp","psp"),"PSVITA":("psvita","psvita"),"PS1":("ps1","ps1"),"PS1-J":("ps1_j","ps1"),
 "PS2":("ps2","ps2"),"PS2-J":("ps2_j","ps2"),"PS3":("ps3","ps3"),"PS4":("ps4","ps4"),
 "SWITCH":("switch","switch"),"SWITCH (ol)":("switch_ol","switch"),"SWITCH2":("switch2","switch2"),
 "EPIC (pc)":("epic_pc","pc"),"epic (pc)":("epic_pc","pc"),"STEAM (pc)":("steam_pc","pc"),
 "GOG (pc)":("gog_pc","pc"),"XBOX (pc)":("xbox_pc","pc"),"AMAZON":("amazon","unknown"),
 "XBOX360":("xbox360","xbox360"),"WII":("wii","wii"),"GAMEBOY":("gameboy","gameboy"),"GAMEGEAR":("gamegear","gamegear")}
ALIASES={"PlayStation 2":"ps2","PlayStation 1":"ps1","PlayStation 3":"ps3","PlayStation 4":"ps4",
 "PS Vita":"psvita","Switch 2":"switch2","Nintendo Switch":"switch","Epic":"epic_pc","Steam":"steam_pc",
 "GOG":"gog_pc","Game Gear":"gamegear","Game Boy":"gameboy","Xbox 360":"xbox360"}
def now():return datetime.now(timezone.utc).isoformat()
def norm(s):return " ".join(unicodedata.normalize("NFKC",s or "").casefold().split())
def norm_title(s):
    """Treat punctuation as word separators in title searches only.

    Keep word boundaries, numbers and meaningful symbols (e.g. C++, #2,
    A & B). In particular, do not concatenate words around punctuation.
    """
    return " ".join("".join(
        " " if unicodedata.category(c).startswith("P") and c not in "&#+@%*" else c
        for c in norm(s)
    ).split())
# Only canonical standalone chapter numbers in a limited range. I is
# ambiguous in prose; accept it only as a trailing chapter marker.
_ROMAN = {}
for _n in range(1,40):
    _v=_n; _r=""
    for _value,_symbol in ((10,"x"),(9,"ix"),(5,"v"),(4,"iv"),(1,"i")):
        _count,_v=divmod(_v,_value)
        _r+=_symbol*_count
    _ROMAN[_r]=str(_n)

def title_tokens(normalized):
    words=normalized.split()
    return tuple(_ROMAN[w] if w in _ROMAN and (w!="i" or (i==len(words)-1 and i>0))
                 else w for i,w in enumerate(words))

def numeric_signature(tokens):
    return tuple(n for word in tokens for n in re.findall(r"[0-9]+",word))

def compact_title(tokens):
    # Number boundaries are not removable: Episode 1 3 != Episode 13.
    return "".join("|"+w+"|" if re.search(r"[0-9]",w) else w for w in tokens)

def _spacing_equivalent(a,b):
    # Require one adjacent word join, not arbitrary resegmentation.
    if min(len(a),len(b))<2 or min(len("".join(a)),len("".join(b)))<10:
        return False
    if len(a)>len(b): a,b=b,a
    if len(b)!=len(a)+1: return False
    return any(a[:i]==b[:i] and a[i]==b[i]+b[i+1] and a[i+1:]==b[i+2:]
               and b[i].isalpha() and b[i+1].isalpha() for i in range(len(a)))

def _near_title(a,b):
    # Narrow ASR suggestion only: >=2 matching leading words, identical
    # chapter numbers, at most two character edits, never a possession proof.
    if min(len(a),len(b))<3 or a[:2]!=b[:2] or numeric_signature(a)!=numeric_signature(b):
        return False
    x,y=compact_title(a),compact_title(b)
    if min(len(x),len(y))<12 or max(len(x),len(y))>160 or abs(len(x)-len(y))>2 or x==y: return False
    if any(c in x or c in y for c in "&#+@%*"): return False
    prev=list(range(len(y)+1))
    for i,c in enumerate(x,1):
        row=[i]
        for j,d in enumerate(y,1):
            row.append(min(row[-1]+1,prev[j]+1,prev[j-1]+(c!=d)))
        if min(row)>2: return False
        prev=row
    return prev[-1]<=2

def sha(b):return hashlib.sha256(b).hexdigest()
def file_sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def checked_path(root,rel):
    """Reject absolute/noncanonical paths, traversal and symlinks."""
    p=PurePosixPath(rel)
    if not p.parts or p.is_absolute() or str(p)!=rel or any(x in (".","..") for x in p.parts) or "\\" in rel or ":" in rel:raise ValueError("Percorso non sicuro")
    cur=root
    for part in p.parts:
        cur=cur/part
        if cur.is_symlink():raise ValueError("Percorso simbolico non ammesso")
    return cur
def read_csv(raw):
    if len(raw)>50_000_000:raise ValueError("CSV troppo grande")
    r=csv.reader(io.StringIO(raw.decode("utf-8-sig"),newline=""),strict=True)
    if next(r,None)!=HEADER:raise ValueError("Intestazione inattesa: richieste le sette colonne originali")
    rows=[];ids=set(); labels={norm(k):v[0] for k,v in PLATFORMS.items()}
    for n,row in enumerate(r,1):
        if len(row)!=7 or any("\x00" in s for s in row):raise ValueError(f"Riga logica {n}: campi non validi")
        if not re.fullmatch(r"[1-9][0-9]*",row[0]) or len(row[0])>18:raise ValueError(f"Riga {n}: ID non valido")
        id_=int(row[0])
        if id_ in ids:raise ValueError(f"ID duplicato {id_}")
        ids.add(id_)
        if any(not x.strip() for x in row[1:5]):raise ValueError(f"ID {id_}: campo principale mancante")
        if norm(row[2]) not in labels:raise ValueError(f"Piattaforma non riconosciuta: {row[2]}")
        rows.append(tuple(row))
    if not rows:raise ValueError("CSV vuoto")
    return rows
@contextmanager
def lock(root):
    root.mkdir(parents=True,exist_ok=True,mode=0o700)
    if root.is_symlink() or not root.is_dir():raise ValueError("Directory giochi non valida")
    # Exclusive directory lock: portable across Mac / Windows; stale lock fails closed.
    p=root/".games-write.lock"
    try:p.mkdir(mode=0o700)
    except FileExistsError:raise RuntimeError("Archivio occupato o lock residuo; verifica prima di rimuoverlo")
    try:yield
    finally:p.rmdir()
@contextmanager
def connect(root,write=False):
    p=checked_path(root,DB_NAME)
    if not p.is_file():raise FileNotFoundError("Database videogiochi assente")
    with closing(sqlite3.connect(p.resolve().as_uri()+("?mode=rw" if write else "?mode=ro"),uri=True,timeout=5)) as db:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if not write:db.execute("PRAGMA query_only=ON")
        if db.execute("PRAGMA application_id").fetchone()[0]!=APP or db.execute("PRAGMA user_version").fetchone()[0]!=VERSION:raise ValueError("Schema DB videogiochi incompatibile")
        yield db
def seed_platforms(db):
    for label,(id_,family) in PLATFORMS.items():
        db.execute("INSERT OR IGNORE INTO platforms(id,label,family) VALUES(?,?,?)",(id_,label,family))
        db.execute("INSERT OR IGNORE INTO platform_aliases VALUES(?,?,?)",(norm(label),id_,label))
    for label,id_ in ALIASES.items():
        db.execute("INSERT OR IGNORE INTO platform_aliases VALUES(?,?,?)",(norm(label),id_,label))
def summarize(rows,raw):
    from collections import Counter
    return {"sha256":sha(raw),"rows":len(rows),"missing_genre":sum(not r[5].strip() for r in rows),
            "missing_languages":sum(not r[6].strip() for r in rows),
            "platforms":dict(Counter(r[2] for r in rows))}
def preview(root,csv_path):
    raw=Path(csv_path).read_bytes();rows=read_csv(raw);report=summarize(rows,raw)
    if checked_path(root,DB_NAME).exists():
        with connect(root) as db:
            if db.execute("SELECT 1 FROM import_batches WHERE sha256=?",(sha(raw),)).fetchone():
                report["action"]="identical";return report
            old={int(r[0]):tuple(r) for r in db.execute("SELECT personal_id_raw,code_raw,platform_raw,title_en_raw,title_ja_raw,genre_raw,languages_raw FROM import_rows WHERE batch_id=(SELECT max(id) FROM import_batches)")}
            new={int(r[0]):r for r in rows}
            report.update(action="review_required",added=sorted(new.keys()-old.keys()),missing=sorted(old.keys()-new.keys()),changed=sorted(k for k in old.keys()&new.keys() if old[k]!=new[k]))
    else:report["action"]="initial_import"
    return report
def verify(root):
    root=Path(root)
    with connect(root) as db:
        if [r[0] for r in db.execute("PRAGMA integrity_check")]!=["ok"] or db.execute("PRAGMA foreign_key_check").fetchone():raise ValueError("Integrità SQLite fallita")
        batches=db.execute("SELECT * FROM import_batches ORDER BY id").fetchall()
        if not batches:raise ValueError("Archivio senza importazioni")
        total_raw=0
        for b in batches:
            expected="sources/"+b["sha256"]+".csv"
            if b["relative_path"]!=expected:raise ValueError("Percorso origine inatteso")
            p=checked_path(root,expected);raw=p.read_bytes()
            if len(raw)!=b["byte_count"] or sha(raw)!=b["sha256"]:raise ValueError("Originale non coerente")
            rows=read_csv(raw)
            actual=[tuple(r) for r in db.execute("SELECT personal_id_raw,code_raw,platform_raw,title_en_raw,title_ja_raw,genre_raw,languages_raw FROM import_rows WHERE batch_id=? ORDER BY row_no",(b["id"],))]
            if rows!=actual or len(rows)!=b["row_count"]:raise ValueError("Righe originali non coerenti")
            total_raw+=len(rows)
        if db.execute("SELECT count(*) FROM collection_items").fetchone()[0]<len(read_csv(checked_path(root,batches[0]["relative_path"]).read_bytes())):raise ValueError("Record iniziali mancanti")
        for r in db.execute("SELECT i.*,r.personal_id_raw FROM collection_items i LEFT JOIN import_rows r ON r.batch_id=i.initial_batch_id AND r.row_no=i.initial_row_no"):
            if r["personal_id_raw"] is not None and int(r["personal_id_raw"])!=r["id"]:raise ValueError("Identità origine non coerente")
            if (norm(r["code"]),norm(r["title_en"]),norm(r["title_ja"]))!=(r["code_norm"],r["title_en_norm"],r["title_ja_norm"]):raise ValueError("Chiavi di ricerca incoerenti")
        if db.execute("SELECT 1 FROM import_rows r WHERE r.batch_id=(SELECT min(id) FROM import_batches) AND NOT EXISTS(SELECT 1 FROM collection_items i WHERE i.initial_batch_id=r.batch_id AND i.initial_row_no=r.row_no) LIMIT 1").fetchone():raise ValueError("Record iniziale non associato")
        for a in db.execute("SELECT * FROM item_assets"):
            if not a["relative_path"].startswith("media/items/"+str(a["item_id"])+"/"):raise ValueError("Percorso media inatteso")
            p=checked_path(root,a["relative_path"])
            if p.stat().st_size!=a["byte_count"] or file_sha(p)!=a["sha256"]:raise ValueError("Media non coerente")
        return {"schema":VERSION,"batches":len(batches),"raw_rows":total_raw,"owned":db.execute("SELECT count(*) FROM v_owned").fetchone()[0],"archived":db.execute("SELECT count(*) FROM v_collection WHERE state='archived'").fetchone()[0],"integrity":"ok"}
def initial_import(root,csv_path):
    root=Path(root);src=Path(csv_path);raw=src.read_bytes();rows=read_csv(raw);digest=sha(raw);stamp=now()
    with lock(root):
        if checked_path(root,DB_NAME).exists():
            with connect(root) as db:
                same=db.execute("SELECT 1 FROM import_batches WHERE sha256=?",(digest,)).fetchone()
            if same:return {"action":"identical",**verify(root)}
            raise ValueError("CSV differente: usa preview. Reimport con variazioni non ancora abilitato; DB invariato.")
        # Entire new archive validated before publishing the DB. Origin published first,
        # orphaned source may remain after crash and can be reused after hash verification.
        with tempfile.TemporaryDirectory(prefix=".games-stage-",dir=root) as td:
            stage=Path(td);rel="sources/"+digest+".csv";p=stage/rel;p.parent.mkdir();p.write_bytes(raw)
            with closing(sqlite3.connect(stage/DB_NAME)) as db:
                db.executescript(SCHEMA.read_text(encoding="utf-8"))
                with db:
                    seed_platforms(db)
                    db.execute("INSERT INTO import_batches VALUES(1,?,?,?,?,?,?)",(digest,src.name,rel,len(raw),len(rows),stamp))
                    for n,r in enumerate(rows,1):
                        id_,code,platform,en,ja,g,l=r
                        platform_id=db.execute("SELECT platform_id FROM platform_aliases WHERE alias_norm=?",(norm(platform),)).fetchone()[0]
                        db.execute("INSERT INTO import_rows VALUES(1,?,?,?,?,?,?,?,?)",(n,*r))
                        db.execute("""INSERT INTO collection_items(id,initial_batch_id,initial_row_no,platform_id,code,title_en,title_ja,code_norm,title_en_norm,title_ja_norm,created_at,updated_at)
                        VALUES(?,1,?,?,?,?,?,?,?,?,?,?)""",(int(id_),n,platform_id,code,en,ja,norm(code),norm(en),norm(ja),stamp,stamp))
                    db.execute("INSERT INTO audit_log(at,actor,action,batch_id,details_json) VALUES(?,'owner','initial_import',1,?)",(stamp,json.dumps({"rows":len(rows),"sha256":digest})))
            result=verify(stage)
            if result["owned"]!=len(rows):raise ValueError("Conteggio import non coerente")
            orig=checked_path(root,rel);orig.parent.mkdir(exist_ok=True,mode=0o700)
            if orig.exists():
                if not orig.is_file() or file_sha(orig)!=digest:raise ValueError("Origine già presente non coerente")
            else:
                p.chmod(0o600);os.link(p,orig) # same filesystem, exclusive destination
            dbfile=stage/DB_NAME;dbfile.chmod(0o600)
            os.link(dbfile,checked_path(root,DB_NAME)) # no overwrite even on race
        return {"action":"imported",**verify(root)}
def stats(root):
    with connect(root) as db:
        return {"owned":db.execute("SELECT count(*) FROM v_owned").fetchone()[0],
                "platforms":[dict(r) for r in db.execute("SELECT platform,count(*) AS count FROM v_owned GROUP BY platform ORDER BY count DESC,platform")],
                "families":[dict(r) for r in db.execute("SELECT family,count(*) AS count FROM v_owned GROUP BY family ORDER BY count DESC,family")],
                "missing_genre":db.execute("SELECT count(*) FROM v_owned WHERE trim(coalesce(legacy_genre,''))=''").fetchone()[0],
                "missing_languages":db.execute("SELECT count(*) FROM v_owned WHERE trim(coalesce(legacy_languages,''))=''").fetchone()[0],
                "digital_hints":db.execute("SELECT count(*) FROM v_owned WHERE medium_status='digital_hint'").fetchone()[0]}
def search(root,query,mode="exact",platform=None,family=None,limit=20,offset=0,*,extra_aliases=None):
    if mode not in ("exact","partial","best","code","id") or not 1<=limit<=100 or offset<0:raise ValueError("Parametri ricerca non validi")
    title_mode=mode in ("exact","partial","best")
    q=norm_title(query) if title_mode else norm(query)
    if not q:raise ValueError("Ricerca vuota")
    with connect(root) as db:
        sql="SELECT v.*,i.code_norm,i.title_en_norm,i.title_ja_norm FROM v_owned v JOIN collection_items i ON i.id=v.id WHERE 1=1";args=[]
        if platform:
            p=db.execute("SELECT platform_id FROM platform_aliases WHERE alias_norm=?",(norm(platform),)).fetchone()
            if not p:raise ValueError("Piattaforma sconosciuta")
            sql+=" AND i.platform_id=?";args.append(p[0])
        if family:
            if not db.execute("SELECT 1 FROM platforms WHERE family=?",(norm(family),)).fetchone():raise ValueError("Famiglia sconosciuta")
            sql+=" AND v.family=?";args.append(norm(family))
        aliases={}
        if title_mode:
            for r in db.execute("SELECT item_id,alias_norm FROM title_aliases"):aliases.setdefault(r[0],[]).append(r[1])
        found=[]; candidates=[]
        # Japanese text: substring; alphabetic queries use word boundaries (XII != XIII).
        jp=bool(re.search(r"[\u3040-\u30ff\u3400-\u9fff]",q))
        pattern=re.compile(r"(?<!\w)"+re.escape(q)+r"(?!\w)")
        for r in db.execute(sql+" ORDER BY v.id",args):
            d=dict(r)
            if title_mode:
                titles=[norm_title(t) for t in (d["title_en_norm"],d["title_ja_norm"],*aliases.get(d["id"],[]),*(extra_aliases or {}).get(d["id"],()))]
                if mode=="best":
                    candidates.append((d,titles))
                    continue
                ok=q in titles if mode=="exact" else any(q in t if jp else pattern.search(t) for t in titles)
            else:
                ok=str(d["id"])==q if mode=="id" else d["code_norm"]==q
            if ok:
                for k in ("code_norm","title_en_norm","title_ja_norm"):d.pop(k)
                found.append(d)
        if mode=="best":
            # Prefer literal normalized title, then conservative equivalence,
            # then partial matches, finally uncertain spelling suggestions.
            groups={"exact":[],"equivalent":[],"partial":[],"fuzzy":[]}
            qt=title_tokens(q)
            token_pattern=re.compile(r"(?<!\w)"+re.escape(" ".join(qt))+r"(?!\w)")
            groups["exact"]=[d for d,titles in candidates if q in titles]
            if not groups["exact"]:
                tokenized=[(d,titles,[title_tokens(t) for t in titles if t]) for d,titles in candidates]
                groups["equivalent"]=[d for d,_,ts in tokenized
                    if any(qt==t or (not jp and _spacing_equivalent(qt,t)) for t in ts)]
                if not groups["equivalent"]:
                    groups["partial"]=[d for d,titles,ts in tokenized
                        if any(q in t if jp else pattern.search(t) for t in titles) or
                        (not jp and any(token_pattern.search(" ".join(t)) for t in ts))]
                if not groups["equivalent"] and not groups["partial"] and not jp:
                    groups["fuzzy"]=[d for d,_,ts in tokenized if any(_near_title(qt,t) for t in ts)]
            # If a literal title exists, do not add approximate alternatives.
            mode=next((k for k in groups if groups[k]),"none")
            found=groups.get(mode,[])
            for d in found:
                for k in ("code_norm","title_en_norm","title_ja_norm"): d.pop(k)
        from collections import Counter
        return {"mode":mode,"count":len(found),"offset":offset,"more":offset+limit<len(found),
                "records":found[offset:offset+limit],
                "platform_counts":dict(Counter(r["platform"] for r in found))}
def export_original(root,out,batch=1):
    out=Path(out)
    with connect(root) as db:
        r=db.execute("SELECT relative_path,sha256 FROM import_batches WHERE id=?",(batch,)).fetchone()
        if not r:raise ValueError("Lotto assente")
        src=checked_path(root,r["relative_path"]);raw=src.read_bytes()
        if sha(raw)!=r["sha256"]:raise ValueError("Hash originale errato")
        with out.open("xb") as f:f.write(raw)
def export_catalog(root,out,include_archived=False):
    # Current values; legacy metadata remains explicitly labeled. Original 7-column CSV
    # is obtained with export-original. Never overwrite.
    with connect(root) as db,Path(out).open("x",encoding="utf-8",newline="") as f:
        w=csv.writer(f);w.writerow(["ID","Codice","Console","Titolo inglese","Titolo giapponese","Genere originale non verificato","Lingue originali non verificate","Stato"])
        view="v_collection" if include_archived else "v_owned"
        for r in db.execute("SELECT id,code,platform,title_en,title_ja,legacy_genre,legacy_languages,state FROM "+view+" ORDER BY id"):w.writerow(r)
def backup(root,out):
    root=Path(root);out=Path(out)
    if out.exists() or out.is_symlink():raise FileExistsError(out)
    with lock(root):
        verify(root)
        with tempfile.TemporaryDirectory(prefix=".games-backup-",dir=root) as td:
            stage=Path(td)
            with connect(root) as db,closing(sqlite3.connect(stage/DB_NAME)) as dest:
                db.backup(dest)
                known=[r[0] for r in db.execute("SELECT relative_path FROM import_batches")]+[r[0] for r in db.execute("SELECT relative_path FROM item_assets")]
            for rel in known:
                p=checked_path(root,rel);target=checked_path(stage,rel);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,target)
            summary=verify(stage);files={}
            for p in stage.rglob("*"):
                if p.is_file():files[p.relative_to(stage).as_posix()]=file_sha(p)
            manifest={"application_id":APP,"version":VERSION,"summary":summary,"files":files}
            with out.open("xb") as f:
                try:
                    with zipfile.ZipFile(f,"w",compression=zipfile.ZIP_DEFLATED) as z:
                        for rel in files:z.write(stage/rel,rel)
                        z.writestr("manifest.json",json.dumps(manifest,ensure_ascii=False))
                except BaseException:
                    f.close();out.unlink(missing_ok=True);raise
            out.chmod(0o600)
            return summary
def restore(archive,dest):
    dest=Path(dest)
    if dest.exists() or dest.is_symlink():raise FileExistsError("Destinazione deve essere nuova")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".games-restore-",dir=dest.parent) as td:
        stage=Path(td)/"games";stage.mkdir()
        with zipfile.ZipFile(archive) as z:
            names=z.namelist()
            if len(names)!=len(set(names)) or "manifest.json" not in names or len(names)>10000:raise ValueError("ZIP non valido")
            if z.getinfo("manifest.json").file_size>2_000_000:raise ValueError("Manifest grande")
            m=json.loads(z.read("manifest.json"))
            if m["application_id"]!=APP or m["version"]!=VERSION or set(names)!=(set(m["files"])|{"manifest.json"}):raise ValueError("Manifest non valido")
            if DB_NAME not in m["files"]:raise ValueError("DB assente nel backup")
            for rel,digest in m["files"].items():
                if rel!=DB_NAME and not rel.startswith(("sources/","media/items/")):raise ValueError("Percorso inatteso")
                p=checked_path(stage,rel);p.parent.mkdir(parents=True,exist_ok=True)
                with z.open(rel) as f,p.open("xb") as o:shutil.copyfileobj(f,o)
                if file_sha(p)!=digest:raise ValueError("Checksum backup non valido")
            summary=verify(stage)
            if summary!=m["summary"]:raise ValueError("Conteggi backup non coerenti")
        # reserve destination exclusively, then move validated files; on error remove only it
        dest.mkdir(mode=0o700)
        try:
            for p in stage.iterdir():shutil.move(str(p),str(dest/p.name))
        except BaseException:
            shutil.rmtree(dest);raise
        return summary
