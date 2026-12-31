"""Yuki 0.6.3.2, standalone storage core. Single writer, macOS / Linux."""
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4, UUID
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import sqlite3
import unicodedata

VERSION = "0.6.3.2"
SCHEMA = 3
SUPPORTED_SCHEMAS = (1, 2, 3)
APP = 1498762057
ATTACHMENT_DDL = """CREATE TABLE attachments(
 id TEXT PRIMARY KEY, message TEXT NOT NULL REFERENCES messages ON DELETE CASCADE,
 name TEXT NOT NULL, mime TEXT NOT NULL CHECK(mime IN ('image/png','image/jpeg')),
 width INTEGER NOT NULL CHECK(width BETWEEN 1 AND 2048),
 height INTEGER NOT NULL CHECK(height BETWEEN 1 AND 2048),
 sha256 TEXT NOT NULL CHECK(length(sha256)=64),
 data BLOB NOT NULL CHECK(length(data) BETWEEN 1 AND 4194304), UNIQUE(message));"""
DOCUMENT_ATTACHMENT_DDL = """CREATE TABLE attachments(
 id TEXT PRIMARY KEY, message TEXT NOT NULL REFERENCES messages ON DELETE CASCADE,
 name TEXT NOT NULL, mime TEXT NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
 sha256 TEXT NOT NULL CHECK(length(sha256)=64), data BLOB NOT NULL,
 CHECK((mime IN ('image/png','image/jpeg') AND width BETWEEN 1 AND 2048
        AND height BETWEEN 1 AND 2048 AND length(data) BETWEEN 1 AND 4194304)
       OR (mime IN ('application/pdf','application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','text/csv','text/plain','text/markdown',
        'application/json') AND width=0 AND height=0 AND length(data) BETWEEN 1 AND 10485760)),
 UNIQUE(message));"""
DDL = """
CREATE TABLE sessions(
 id TEXT PRIMARY KEY, title TEXT NOT NULL, project TEXT NOT NULL,
 created TEXT NOT NULL, local_date TEXT NOT NULL, closed TEXT,
 important INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL DEFAULT 1);
CREATE TABLE turns(
 id TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions ON DELETE CASCADE,
 seq INTEGER NOT NULL, op TEXT UNIQUE NOT NULL, channel TEXT NOT NULL,
 route TEXT NOT NULL, model TEXT, provider TEXT, started TEXT NOT NULL, ended TEXT,
 state TEXT NOT NULL CHECK(state IN ('open','complete','interrupted','error','truncated')),
 audio TEXT DEFAULT 'unknown', meta TEXT NOT NULL DEFAULT '{}', UNIQUE(session,seq));
CREATE UNIQUE INDEX one_open ON turns(session) WHERE state='open';
CREATE TABLE messages(
 id TEXT PRIMARY KEY, turn TEXT NOT NULL REFERENCES turns ON DELETE CASCADE,
 seq INTEGER NOT NULL, role TEXT NOT NULL, body TEXT NOT NULL, created TEXT NOT NULL,
 UNIQUE(turn,seq));
CREATE TABLE copies(
 session TEXT PRIMARY KEY REFERENCES sessions ON DELETE CASCADE,
 written INTEGER DEFAULT 0, digest TEXT, target TEXT, state TEXT DEFAULT 'pending',
 error TEXT, policy TEXT NOT NULL DEFAULT 'keep');
CREATE TABLE records(
 id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('fact','preference','decision','note')),
 subject TEXT NOT NULL, property TEXT NOT NULL, project TEXT NOT NULL);
CREATE TABLE revisions(
 record TEXT NOT NULL REFERENCES records ON DELETE CASCADE, seq INTEGER NOT NULL,
 value TEXT NOT NULL, reason TEXT NOT NULL, alternatives TEXT NOT NULL,
 source TEXT REFERENCES messages ON DELETE SET NULL, origin TEXT NOT NULL,
 confirmed_by TEXT NOT NULL, since TEXT NOT NULL, until TEXT, PRIMARY KEY(record,seq));
CREATE UNIQUE INDEX one_current ON revisions(record) WHERE until IS NULL;
CREATE INDEX evidence ON revisions(source);
CREATE INDEX topics ON records(project,subject,property);
CREATE INDEX dates ON sessions(created);
CREATE TABLE excluded_turns(turn TEXT PRIMARY KEY REFERENCES turns ON DELETE CASCADE);
CREATE TABLE changes(at TEXT, action TEXT, entity TEXT);
CREATE TABLE preferences(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE migrations(version INTEGER PRIMARY KEY, applied TEXT NOT NULL);
""" + DOCUMENT_ATTACHMENT_DDL

def now():
    return datetime.now(timezone.utc).isoformat()

def uid():
    return str(uuid4())

def norm(s):
    return unicodedata.normalize("NFC",s).casefold()

def digest(b):
    return hashlib.sha256(b).hexdigest()

def private_dir(p):
    if p.is_symlink():
        raise ValueError("Directory simbolica")
    p.mkdir(mode=0o700,exist_ok=True)
    if p.stat().st_uid != os.getuid(): raise PermissionError("Directory non di proprietà")
    if p.stat().st_mode & 0o077: p.chmod(0o700)
    return p

def sync_dir(p):
    fd=os.open(p,os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def confirm(flag):
    if flag is not True:
        raise PermissionError("Conferma esplicita necessaria")

class Archive:
    """Pass the application data directory. Use from one owner thread only."""
    def __init__(self,root,*,initialize=False):
        self.root=Path(root).absolute()
        private_dir(self.root)
        self.folder=private_dir(self.root/'db')
        self.originals=private_dir(self.root/'originali')
        self.path=self.folder/'yuki_core.db'
        self.lock=os.open(self.folder/'.memory.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        self.db=None
        try:
            fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            fresh=not self.path.exists()
            if fresh:
                if not initialize or any(self.originals.iterdir()):
                    raise FileNotFoundError("Archivio assente. Verificare percorso o recuperare backup.")
                os.close(os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
            if self.path.is_symlink() or not self.path.is_file():
                raise ValueError("Percorso DB non valido")
            if self.path.stat().st_uid!=os.getuid(): raise PermissionError("Database non di proprietà")
            if self.path.stat().st_mode & 0o077: self.path.chmod(0o600)
            db=self.db=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,isolation_level=None)
            db.row_factory=sqlite3.Row
            db.create_function('normalize_text',1,norm,deterministic=True)
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA secure_delete=ON")
            if fresh:
                db.executescript("BEGIN IMMEDIATE;"+DDL+f"PRAGMA application_id={APP}; PRAGMA user_version={SCHEMA};")
                db.execute("INSERT INTO migrations VALUES(?,?)",(SCHEMA,now()))
                db.commit()
            version=db.execute("pragma user_version").fetchone()[0]
            if db.execute("pragma application_id").fetchone()[0]!=APP or version not in SUPPORTED_SCHEMAS:
                raise ValueError("Archivio non riconosciuto o versione incompatibile")
            self.check()
            if version == 1:
                # Additive, transactional; no changes to existing rows or TXT digests.
                with self.tx():
                    db.execute(ATTACHMENT_DDL)
                    db.execute("INSERT INTO migrations VALUES(?,?)",(2,now()))
                    db.execute("PRAGMA user_version=2")
                version=2
            if version == 2:
                with self.tx():
                    db.execute("ALTER TABLE attachments RENAME TO attachments_v2")
                    db.execute(DOCUMENT_ATTACHMENT_DDL)
                    db.execute("INSERT INTO attachments SELECT * FROM attachments_v2")
                    db.execute("DROP TABLE attachments_v2")
                    db.execute("INSERT INTO migrations VALUES(?,?)",(3,now()))
                    db.execute("PRAGMA user_version=3")
            db.execute("SELECT id,message,name,mime,width,height,sha256,data FROM attachments LIMIT 0")
            with self.tx():
                for row in self.rows("SELECT DISTINCT session FROM turns WHERE state='open'"):
                    self.touch(row['session'])
                db.execute("UPDATE turns SET state='interrupted',ended=? WHERE state='open'",(now(),))
            self.repair()
        except BaseException:
            self.close()
            raise

    def close(self):
        try:
            if self.db is not None:
                self.db.close()
                self.db=None
        finally:
            if self.lock is not None:
                os.close(self.lock)
                self.lock=None

    def __enter__(self):
        return self

    def __exit__(self,*args):
        self.close()

    def check(self):
        if self.db.execute("PRAGMA integrity_check").fetchone()[0]!='ok' or self.db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Verifica archivio fallita")

    @contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def rows(self,sql,*params):
        return [dict(r) for r in self.db.execute(sql,params)]

    def one(self,sql,*params):
        row=self.db.execute(sql,params).fetchone()
        if row is None:
            raise KeyError("Elemento assente")
        return dict(row)

    def default(self,mode=None):
        if mode is not None:
            if mode not in ('temporary','archive'):
                raise ValueError(mode)
            self.db.execute("INSERT OR REPLACE INTO preferences VALUES('mode',?)",(mode,))
        r=self.rows("SELECT value FROM preferences WHERE key='mode'")
        return r[0]['value'] if r else 'temporary'

    def new(self,title,project=''):
        sid=uid()
        with self.tx():
            self.db.execute("INSERT INTO sessions(id,title,project,created,local_date) VALUES(?,?,?,?,?)",
                            (sid,title,project,now(),datetime.now().astimezone().isoformat()))
            self.db.execute("INSERT INTO copies(session) VALUES(?)",(sid,))
        self.sync(sid)
        return sid

    def touch(self,sid):
        self.db.execute("UPDATE sessions SET rev=rev+1 WHERE id=?",(sid,))
        self.db.execute("UPDATE copies SET state='pending' WHERE session=? AND policy='keep'",(sid,))

    def session(self,sid):
        return self.one("SELECT s.*,c.state,c.policy,c.error,c.written FROM sessions s JOIN copies c ON s.id=c.session WHERE s.id=?",sid)

    def configure(self,sid,*,closed=None,important=None):
        with self.tx():
            s=self.session(sid)
            if s['policy']!='keep':
                raise ValueError("Ripristinare la copia prima di modificare")
            if closed and self.rows("SELECT 1 FROM turns WHERE session=? AND state='open'",sid):
                raise ValueError("Turno aperto")
            self.db.execute("UPDATE sessions SET important=?,closed=? WHERE id=?",
                (s['important'] if important is None else int(bool(important)),
                 s['closed'] if closed is None else now() if closed else None,sid))
            self.touch(sid)
        self.sync(sid)

    def begin(self,sid,question,*,operation=None,channel='text',route='qwen',model=None,provider='local',defer=False,attachments=()):
        op=operation or uid()
        if channel not in ('voice','text') or route in ('tts','control'):
            raise ValueError('Canale o strumento non archiviabile')
        if not question.strip():
            raise ValueError("Domanda vuota")
        with self.tx():
            s=self.session(sid)
            prior=self.rows("SELECT t.*,m.body FROM turns t JOIN messages m ON m.turn=t.id AND m.seq=1 WHERE op=?",op)
            if prior:
                r=prior[0]
                if (r['session'],r['body'],r['route'],r['channel'],r['model'],r['provider'])!=(sid,question,route,channel,model,provider):
                    raise ValueError("ID operazione già usato con dati diversi")
                existing=self.rows("SELECT a.name,a.mime,a.sha256 FROM attachments a JOIN messages m ON m.id=a.message WHERE m.turn=?",r['id'])
                requested=[{"name":a.name,"mime":a.mime,"sha256":a.sha256} for a in attachments]
                if existing!=requested: raise ValueError("ID operazione già usato con allegato diverso")
                return r['id']
            if s['closed'] or s['policy']!='keep':
                raise ValueError("Sessione chiusa o copia rimossa")
            tid=uid()
            seq=self.one("SELECT coalesce(max(seq),0)+1 n FROM turns WHERE session=?",sid)['n']
            self.db.execute("INSERT INTO turns(id,session,seq,op,channel,route,model,provider,started,state) VALUES(?,?,?,?,?,?,?,?,?,'open')",
                            (tid,sid,seq,op,channel,route,model,provider,now()))
            message=uid()
            self.db.execute("INSERT INTO messages VALUES(?,?,1,'user',?,?)",(message,tid,question,now()))
            for a in attachments:
                self.db.execute("INSERT INTO attachments VALUES(?,?,?,?,?,?,?,?)",
                    (uid(),message,a.name,a.mime,a.width,a.height,a.sha256,a.data))
            self.touch(sid)
        if not defer: self.sync(sid)
        return tid

    def save(self,tid,answer,*,state='complete',meta=None,defer=False):
        """Pass the entire accumulated text for each draft (state=open)."""
        if state=='complete' and not answer.strip():
            raise ValueError("Risposta vuota")
        metadata=json.dumps(meta or {},ensure_ascii=False,allow_nan=False)
        with self.tx():
            t=self.one("SELECT * FROM turns WHERE id=?",tid)
            old=self.rows("SELECT body FROM messages WHERE turn=? AND seq=2",tid)
            if t['state']!='open':
                if t['state']==state and (old[0]['body'] if old else '')==answer:
                    return
                raise ValueError("Turno già terminato")
            if old and not answer.startswith(old[0]['body']):
                raise ValueError("Bozza non progressiva")
            if answer:
                self.db.execute("""INSERT INTO messages VALUES(?,?,2,?,?,?)
                   ON CONFLICT(turn,seq) DO UPDATE SET body=excluded.body""",
                   (uid(),tid,'tool' if t['route']=='calculator' else 'assistant',answer,now()))
            self.db.execute("UPDATE turns SET state=?,ended=?,meta=? WHERE id=?",
                            (state,None if state=='open' else now(),metadata,tid))
            self.touch(t['session'])
        if state!='open' and not defer:
            self.sync(t['session'])

    def audio(self,tid,status):
        if status not in ('played','error','muted','interrupted'):
            raise ValueError(status)
        if not self.db.execute("UPDATE turns SET audio=? WHERE id=?",(status,tid)).rowcount:
            raise KeyError(tid)

    def transcript(self,sid):
        return self.rows("""SELECT m.*,t.seq turn_no,t.state,t.route,t.channel,t.model,t.provider
        FROM turns t JOIN messages m ON m.turn=t.id WHERE t.session=? AND EXISTS(SELECT 1 FROM copies WHERE session=t.session AND policy!='erase') ORDER BY t.seq,m.seq""",sid)

    def image_metadata(self,message):
        return self.rows("""SELECT id,name,mime,width,height,sha256,length(data) bytes
            FROM attachments WHERE message=?""",message)

    def image(self,sid,aid):
        row=self.one("""SELECT a.mime,a.data,a.sha256 FROM attachments a
            JOIN messages m ON m.id=a.message JOIN turns t ON t.id=m.turn
            JOIN copies c ON c.session=t.session
            WHERE t.session=? AND a.id=? AND c.policy='keep' AND t.state!='open'""",sid,aid)
        if digest(row["data"])!=row["sha256"]: raise ValueError("Allegato non integro.")
        return row["mime"],row["data"]

    def file(self,sid):
        s=self.session(sid)
        stamp=datetime.fromisoformat(s['local_date'])
        p=private_dir(private_dir(self.originals/stamp.strftime('%Y'))/stamp.strftime('%m'))
        return p/(stamp.strftime('%Y-%m-%d_%H-%M-%S_')+str(UUID(sid))+'.txt')

    def user_label(self):
        row=self.db.execute("SELECT value FROM preferences WHERE key='user_label'").fetchone()
        return row[0] if row else 'Utente'

    def render(self,sid):
        s=self.session(sid)
        if s['policy']=='erase':
            raise PermissionError("Cancellazione in corso")
        header={k:s[k] for k in ('id','title','project','created','local_date','closed','important','rev')}
        out=bytearray(b'YUKI TXT v1\n')
        out.extend((json.dumps(header,ensure_ascii=False)+'\n').encode())
        for row in self.transcript(sid):
            body=row.pop('body').encode()
            row['bytes']=len(body)
            if row['role']=='user':
                attachments=self.image_metadata(row['id'])
                if attachments: row['attachments']=attachments
            who={'user':self.user_label(),'assistant':'Yuki','tool':'Strumento'}[row['role']]
            out.extend((who+' '+json.dumps(row,ensure_ascii=False)+'\n').encode())
            out.extend(body+b'\n')
        return bytes(out)

    def _replace(self,p,data):
        tmp=p.with_suffix('.yuki-tmp')
        if tmp.is_symlink():
            raise ValueError("File temporaneo simbolico")
        tmp.unlink(missing_ok=True)
        with os.fdopen(os.open(tmp,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,p)
        sync_dir(p.parent)

    def sync(self,sid):
        c=self.one("SELECT * FROM copies WHERE session=?",sid)
        if c['policy']=='removed':
            return 'removed'
        try:
            p=self.file(sid)
            if p.is_symlink():
                raise ValueError("Percorso simbolico")
            actual=digest(p.read_bytes()) if p.exists() else None
            if c['policy'] in ('drop','erase'):
                if actual is not None and actual not in (c['digest'],c['target']):
                    raise ValueError("Copia modificata")
                p.unlink(missing_ok=True)
                p.with_suffix('.yuki-tmp').unlink(missing_ok=True)
                sync_dir(p.parent)
                with self.tx():
                    if c['policy']=='erase':
                        self.db.execute("DELETE FROM sessions WHERE id=?",(sid,))
                    else:
                        self.db.execute("UPDATE copies SET policy='removed',state='removed',digest=NULL,target=NULL,error=NULL WHERE session=?",(sid,))
                return 'removed'
            data=self.render(sid)
            expected=digest(data)
            if actual!=expected:
                if actual is not None and actual not in (c['digest'],c['target']):
                    raise ValueError("Copia modificata")
                # Record the observed baseline and the next acceptable digest before replacing.
                self.db.execute("UPDATE copies SET digest=?,target=?,state='pending' WHERE session=?",(actual,expected,sid))
                self._replace(p,data)
            p.with_suffix('.yuki-tmp').unlink(missing_ok=True)
            if digest(p.read_bytes())!=expected:
                raise OSError("Verifica TXT fallita")
            self.db.execute("""UPDATE copies SET written=(SELECT rev FROM sessions WHERE id=?),
                digest=?,target=NULL,state='ok',error=NULL WHERE session=?""",(sid,expected,sid))
            return 'ok'
        except (OSError,ValueError) as e:
            status='conflict' if isinstance(e,ValueError) else 'pending'
            self.db.execute("UPDATE copies SET state=?,error=? WHERE session=?",(status,type(e).__name__,sid))
            return status

    def repair(self,full=False):
        sql="SELECT session FROM copies WHERE policy!='removed'"
        if not full:
            sql+=" AND state IN ('pending','conflict')"
        return {r['session']:self.sync(r['session']) for r in self.rows(sql)}

    def remove(self,sid,*,erase=False,confirmed=False,backup=None):
        confirm(confirmed)
        with self.tx():
            s=self.session(sid)
            if not erase:
                self.check()
                if s['state']!='ok' or not backup:
                    raise ValueError("Prima verificare TXT e backup")
                src=Path(backup).absolute()/'snapshot.db'
                if hash_file(src)!=(src.parent/'sha256.txt').read_text().strip():
                    raise ValueError("Backup alterato")
                other=sqlite3.connect(src.as_uri()+'?mode=ro&immutable=1',uri=True)
                try:
                    validate(other)
                    if not other.execute("SELECT 1 FROM copies WHERE session=? AND digest=? AND state='ok'",
                                         (sid,digest(self.render(sid)))).fetchone():
                        raise ValueError("Backup obsoleto")
                finally:
                    other.close()
            if not s['closed'] or (s['important'] and not erase):
                raise ValueError("Chiudere la sessione o togliere la protezione")
            if s['policy']=='removed' and erase and self.file(sid).exists():
                raise ValueError("File inatteso dopo la rimozione")
            if s['policy'] in ('drop','erase'):
                raise ValueError("Rimozione già richiesta")
            if erase and self.rows("""SELECT 1 FROM revisions r JOIN messages m ON m.id=r.source
                JOIN turns t ON t.id=m.turn WHERE t.session=? LIMIT 1""",sid):
                raise ValueError("Gestire prima i ricordi collegati")
            self.db.execute("UPDATE copies SET policy=?,state='pending' WHERE session=?",('erase' if erase else 'drop',sid))
            self.db.execute("INSERT INTO changes VALUES(?,?,?)",(now(),'erase' if erase else 'drop',sid))
        return self.sync(sid)

    def regenerate(self,sid,*,confirmed=False):
        confirm(confirmed)
        if not self.db.execute("UPDATE copies SET policy='keep',state='pending' WHERE session=? AND policy='removed'",(sid,)).rowcount:
            raise ValueError("Nessuna copia rimossa")
        return self.sync(sid)

    def remember(self,kind,subject,prop,value,*,project='',confirmed=False,**details):
        confirm(confirmed)
        if not subject.strip() or not prop.strip():
            raise ValueError("Indicare soggetto e proprietà")
        rid=uid()
        with self.tx():
            if kind!='note' and self.rows("""SELECT 1 FROM records WHERE kind=? AND
                normalize_text(subject)=? AND normalize_text(property)=? AND normalize_text(project)=?""",
                kind,norm(subject.strip()),norm(prop.strip()),norm(project.strip())):
                raise ValueError("Voce già presente, usare revise")
            self.db.execute("INSERT INTO records VALUES(?,?,?,?,?)",
                            (rid,kind,subject.strip(),prop.strip(),project.strip()))
            self._revision(rid,value,**details)
        return rid

    def revise(self,rid,value,*,confirmed=False,**details):
        confirm(confirmed)
        with self.tx():
            self._revision(rid,value,**details)

    def _revision(self,rid,value,*,source=None,reason='',alternatives=''):
        kind=self.one("SELECT kind FROM records WHERE id=?",rid)['kind']
        if not value.strip() or (kind=='decision' and not reason.strip()):
            raise ValueError("Valore o motivazione assente")
        origin='manual'
        if source is not None:
            origin=self.one("""SELECT m.role FROM messages m JOIN turns t ON t.id=m.turn
                JOIN copies c ON c.session=t.session WHERE m.id=? AND c.policy!='erase'
                AND (m.role='user' OR t.state='complete')""",source)['role']
        stamp=now()
        seq=self.one("SELECT coalesce(max(seq),0)+1 n FROM revisions WHERE record=?",rid)['n']
        self.db.execute("UPDATE revisions SET until=? WHERE record=? AND until IS NULL",(stamp,rid))
        self.db.execute("INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?,?,NULL)",
                        (rid,seq,value,reason,alternatives,source,origin,self.user_label(),stamp))
        self.db.execute("INSERT INTO changes VALUES(?,?,?)",(stamp,'confirm',rid))

    def history(self,rid):
        return self.rows("SELECT * FROM revisions WHERE record=? ORDER BY seq",rid)

    def forget(self,rid,*,confirmed=False):
        confirm(confirmed)
        with self.tx():
            sources=[r['source'] for r in self.history(rid) if r['source']]
            self.db.execute("""INSERT OR IGNORE INTO excluded_turns
                SELECT m.turn FROM messages m JOIN revisions r ON r.source=m.id WHERE r.record=?""",(rid,))
            if not self.db.execute("DELETE FROM records WHERE id=?",(rid,)).rowcount:
                raise KeyError(rid)
            self.db.execute("INSERT INTO changes VALUES(?,?,?)",(now(),'forget',rid))
        return sources

    def recall(self,query='',*,project=None,at=None,limit=5,offset=0):
        """Confirmed entries only. at is a UTC timestamp produced by now()."""
        when=at or now()
        return self.rows("""SELECT r.*,v.* FROM records r JOIN revisions v ON v.record=r.id
          WHERE v.since<=? AND (v.until IS NULL OR v.until>?) AND (? IS NULL OR r.project=?)
          AND instr(normalize_text(r.subject||' '||r.property||' '||v.value||' '||v.reason||' '||v.alternatives),?)
          ORDER BY CASE r.kind WHEN 'decision' THEN 1 WHEN 'note' THEN 2 ELSE 0 END,
          v.since DESC,r.id LIMIT ? OFFSET ?""",when,when,project,project,norm(query),*page(limit,offset))

    def search(self,query='',*,day=None,project=None,limit=25,offset=0):
        """Manual lookup. day means local date of session start, YYYY-MM-DD."""
        return self.rows("""SELECT s.id session,s.title,s.project,s.local_date,t.seq turn_no,t.state,m.*
          FROM sessions s JOIN copies c ON c.session=s.id JOIN turns t ON t.session=s.id
          JOIN messages m ON m.turn=t.id WHERE c.policy!='erase'
          AND (? IS NULL OR substr(s.local_date,1,10)=?) AND (? IS NULL OR s.project=?)
          AND instr(normalize_text(m.body),?) ORDER BY s.created DESC,s.id,t.seq,m.seq
          LIMIT ? OFFSET ?""",day,day,project,project,norm(query),*page(limit,offset))

    def export(self,sid,destination):
        write_new(Path(destination),self.render(sid))

    def snapshot(self,destination):
        """New private directory, self-contained SQLite backup including all message text."""
        if self.rows("SELECT 1 FROM turns WHERE state='open'"):
            raise ValueError("Attendere la fine della risposta")
        self.check()
        if set(self.repair(full=True).values())-{'ok','removed'}:
            raise ValueError("Risolvere i problemi TXT prima del backup")
        dest=Path(destination).absolute()
        dest.mkdir(mode=0o700)
        tmp=dest/'snapshot.partial'
        write_new(tmp,b'')
        db=sqlite3.connect(tmp)
        try:
            self.db.backup(db)
            validate(db)
        finally:
            db.close()
        os.replace(tmp,dest/'snapshot.db')
        sync_dir(dest)
        write_new(dest/'sha256.txt',(hash_file(dest/'snapshot.db')+'\n').encode())
        sync_dir(dest)

def page(limit,offset):
    if not 1<=limit<=100 or offset<0:
        raise ValueError("Pagina non valida")
    return limit,offset

def write_new(path,data):
    with os.fdopen(os.open(path,os.O_EXCL|os.O_WRONLY|os.O_CREAT,0o600),'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())

def hash_file(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):
            h.update(chunk)
    return h.hexdigest()

def validate(db):
    if (db.execute("pragma application_id").fetchone()[0]!=APP or
        db.execute("pragma user_version").fetchone()[0] not in SUPPORTED_SCHEMAS or
        db.execute("pragma integrity_check").fetchone()[0]!='ok' or
        db.execute("pragma foreign_key_check").fetchone()):
        raise ValueError("Backup non valido")
    if db.execute("PRAGMA user_version").fetchone()[0]in (2,3):
        for data,expected in db.execute("SELECT data,sha256 FROM attachments"):
            if digest(data)!=expected:
                raise ValueError("Allegato non integro nel backup")

def restore(snapshot,destination):
    """Only restore trusted snapshots created by this module, to a new directory."""
    src=Path(snapshot).absolute()/'snapshot.db'
    dest=Path(destination).absolute()
    expected=(src.parent/'sha256.txt').read_text().strip()
    if hash_file(src)!=expected:
        raise ValueError("Impronta backup errata")
    db=sqlite3.connect(src.as_uri()+'?mode=ro&immutable=1',uri=True)
    try:
        validate(db)
        dest.mkdir(mode=0o700)
        target=private_dir(dest/'db')/'yuki_core.db'
        write_new(target,b'')
        import shutil
        shutil.copyfile(src,target)
        if hash_file(target)!=expected:
            raise ValueError("Copia incompleta")
        with Archive(dest) as a:
            if set(a.repair(full=True).values())-{'ok'}:
                raise ValueError("Ripristino TXT incompleto")
            for row in db.execute("SELECT session,digest FROM copies WHERE policy='keep'"):
                if hash_file(a.file(row[0]))!=row[1]:
                    raise ValueError("TXT diverso dall'originale")
            a.check()
    finally:
        db.close()

class Conversation:
    """One context. Discard on switch. No disk calls for temporary mode."""
    def __init__(self,archive=None,title='Conversazione',project='',sid=None):
        self.archive=archive
        self.title=title
        self.project=project
        self.sid=sid
        self.ram=[]
        self.active=True
        if sid is not None:
            if archive is None:
                raise ValueError("Sessione privata")
            s=archive.session(sid)
            if s['closed'] or s['policy']!='keep':
                raise ValueError("Sessione non disponibile")

    def exchange(self,question,answer,**options):
        if not self.active:
            raise ValueError("Contesto terminato")
        if self.archive is None:
            self.ram.append((question,answer))
            del self.ram[:-50]
            return 'temporary'
        if self.sid is None:
            self.sid=self.archive.new(self.title,self.project)
        tid=self.archive.begin(self.sid,question,**options)
        self.archive.save(tid,answer)
        return self.archive.session(self.sid)['state']

    def recent(self,count=5):
        if not 1<=count<=50:
            raise ValueError(count)
        if self.archive is None or not self.active or self.sid is None:
            return self.ram[-count:]
        rows=self.archive.rows("""SELECT q.body question,a.body answer FROM turns t
            JOIN messages q ON q.turn=t.id AND q.seq=1 JOIN messages a ON a.turn=t.id AND a.seq=2
            JOIN copies c ON c.session=t.session WHERE t.session=? AND t.state='complete'
            AND c.policy!='erase' AND NOT EXISTS(SELECT 1 FROM excluded_turns x WHERE x.turn=t.id) ORDER BY t.seq DESC LIMIT ?""",self.sid,count)
        return [(r['question'],r['answer']) for r in reversed(rows)]

    def close(self):
        self.ram.clear()
        if self.active and self.sid is not None:
            self.archive.configure(self.sid,closed=True)
        self.active=False

def read_txt(path):
    """Read one original independently of SQLite. Return header and messages."""
    with Path(path).open('rb') as f:
        if f.readline()!=b'YUKI TXT v1\n':
            raise ValueError("Formato sconosciuto")
        header=json.loads(f.readline())
        UUID(header['id'])
        messages=[]
        for line in f:
            label,raw=line.split(b' ',1)
            row=json.loads(raw)
            # v1 legacy had a private user label; the JSON role is authoritative.
            if row['role']=='user':
                if not label or any(c<32 for c in label) or not label.decode('utf-8').isprintable(): raise ValueError('Autore non valido')
            elif {'assistant':b'Yuki','tool':b'Strumento'}.get(row['role'])!=label:
                raise ValueError("Autore incoerente")
            size=row.pop('bytes')
            if type(size)!=int or not 0<=size<=os.fstat(f.fileno()).st_size-f.tell()-1:
                raise ValueError("Lunghezza non valida")
            row['body']=f.read(size).decode()
            if f.read(1)!=b'\n':
                raise ValueError("Messaggio incompleto")
            messages.append(row)
        return header,messages
