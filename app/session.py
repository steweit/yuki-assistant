"""Orchestrates local archive; SQLite is owned exclusively by one worker."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import re
import time
from app.memory import Archive, Conversation, norm

from app.paths import ROOT, DATA as PRIVATE_ROOT, MEMORY as DATA

def confirm(prompt):
    return input(prompt + " Digita SI per confermare: ").strip() == "SI"

class Session:
    def __init__(self, path=DATA, control=None, initial=None):
        if Path(path)==DATA:
            if PRIVATE_ROOT.is_symlink(): raise ValueError("Directory dati simbolica")
            PRIVATE_ROOT.mkdir(mode=0o700,exist_ok=True)
            if PRIVATE_ROOT.stat().st_mode & 0o077: PRIVATE_ROOT.chmod(0o700)
        self.control = control
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="Yuki archivio")
        self.sid = None
        self.ram = []
        self.turn = None
        self.draft_future = None
        self.last_draft = 0
        self.completed = False
        self.closed = False
        self.mode = "temporary"
        try:
            self.db = self.pool.submit(Archive, path, initialize=True).result()
            default = self.call(self.db.default)
            self.mode = initial or default
            self.publish()
        except BaseException:
            if hasattr(self, "db"):
                self.call(self.db.close)
            self.pool.shutdown(wait=True)
            raise

    def call(self, func, *args, **kwargs):
        return self.pool.submit(func, *args, **kwargs).result()

    def summary(self):
        a = self.db
        counts = a.one("""SELECT count(*) sessions,
                    coalesce(sum(state='pending'),0) pending,
                    coalesce(sum(state='conflict'),0) conflicts,
                    coalesce(sum(policy='removed'),0) removed
                    FROM copies WHERE policy!='erase'""")
        # Pending deletion and conflicts are also operational issues.
        counts.update(a.one("""SELECT coalesce(sum(state='pending'),0) pending,
            coalesce(sum(state='conflict'),0) conflicts FROM copies"""))
        counts["records"] = a.one("SELECT count(*) n FROM records")["n"]
        counts["decisions"] = a.one("SELECT count(*) n FROM records WHERE kind='decision'")["n"]
        counts["turns"] = a.one("""SELECT count(*) n FROM turns t JOIN copies c
            ON c.session=t.session WHERE c.policy!='erase'""")["n"]
        counts["last_backup"] = self.db.rows("SELECT value FROM preferences WHERE key='last_backup'")
        counts["last_backup"] = counts["last_backup"][0]["value"] if counts["last_backup"] else None
        counts["status"] = a.session(self.sid)["state"] if self.sid else "ready"
        return counts

    def publish(self):
        if self.control:
            try:
                status = self.call(self.summary)
                status.update(mode=self.mode, active=bool(self.sid))
                self.control.memory_status(status)
            except Exception:
                self.control.memory_status({"mode": self.mode, "status": "error"})

    def switch(self, mode, sid=None):
        if self.turn:
            raise ValueError("Richiesta ancora attiva")
        if sid:
            row = self.call(self.db.session, sid)
            if row["policy"] != "keep":
                raise ValueError("Sessione non disponibile")
        if self.sid:
            self.call(self.db.configure, self.sid, closed=True)
        self.sid = None
        self.ram.clear()
        if self.control:
            self.control.clear_history()
        self.mode = mode
        if sid:
            self.call(self.db.configure, sid, closed=False)
            self.sid = sid
        self.publish()

    def new(self, title, project=""):
        self.switch("archive")
        self.sid = self.call(self.db.new, title, project)
        self.publish()

    def begin(self, question, channel, route, model, attachments=()):
        self.completed = False
        self.last_draft = time.monotonic()
        if self.mode == "archive":
            if self.sid is None:
                self.sid = self.call(self.db.new, "Conversazione")
            self.turn = self.call(self.db.begin, self.sid, question, channel=channel,
                                  route=route, model=model, defer=True, attachments=attachments)
            # Report confirmed DB commit and pending copy before starting worker export.
            self.publish()
            self.draft_future = self.pool.submit(self.db.sync, self.sid)
        else:
            self.turn = "private"

    def draft(self, answer):
        if self.mode != "archive" or not self.turn or self.completed:
            return
        if time.monotonic()-self.last_draft < 2:
            return
        if self.draft_future and not self.draft_future.done():
            return
        if self.draft_future:
            self.draft_future.result()
        self.last_draft = time.monotonic()
        self.draft_future = self.pool.submit(self.db.save, self.turn, answer, state="open")

    def complete(self, question, answer, state="complete", meta=None):
        if self.completed or not self.turn:
            return
        if self.mode == "archive":
            if self.draft_future:
                self.draft_future.result()
            self.call(self.db.save, self.turn, answer, state=state, meta=meta, defer=True)
            self.publish()
            self.draft_future = self.pool.submit(self.db.sync, self.sid)
        elif state == "complete":
            self.ram.append((question, answer))
            del self.ram[:-5]
        self.completed = True

    def finish(self, audio="unknown"):
        try:
            if self.turn and self.mode == "archive":
                if self.draft_future:
                    self.draft_future.result()
                if not self.completed:
                    # Preserve the last committed partial answer if generation failed.
                    def interrupted():
                        old = self.db.rows("SELECT body FROM messages WHERE turn=? AND seq=2", self.turn)
                        self.db.save(self.turn, old[0]["body"] if old else "", state="interrupted")
                    self.call(interrupted)
                if audio != "unknown":
                    self.call(self.db.audio, self.turn, audio)
                status=self.call(self.db.session,self.sid)["state"]
                if status in ("pending","conflict"):
                    print("Archivio SQLite salvato; copia TXT "+status+". Usa /stato e /ripara.")
        finally:
            self.turn = None
            self.draft_future = None
            self.completed = False
            self.publish()

    def context(self, question):
        # Keep a bounded context independent of archive lifetime.
        pairs = self.ram if self.mode == "temporary" else (
            self.call(lambda: Conversation(self.db, sid=self.sid).recent(5)) if self.sid else [])
        history = []
        remaining = 6000
        for q,a in reversed(pairs):
            size = len(q)+len(a)
            if size > remaining:
                break
            history[0:0] = [{"role":"user","content":q},{"role":"assistant","content":a}]
            remaining -= size
        evidence = []
        if self.mode == "archive":
            def related():
                # Match meaningful subject or property terms; confirmed only.
                stop={"che","quale","quanto","quanta","quali","come","cosa","sono","della","delle","dello","dati","miei","mio","mia","del","dei","per","hai","una","uno","con","nel","nella","puoi","vorrei","dimmi"}
                terms=list(dict.fromkeys(w for w in re.findall(r"\w+",norm(question)) if len(w)>=3 and w not in stop))[:16]
                if not terms: return []
                project=self.db.session(self.sid)["project"] if self.sid else ""
                score="+".join("CASE WHEN instr(normalize_text(r.subject||' '||r.property),?)>0 THEN 1 ELSE 0 END" for _ in terms)
                candidates=self.db.rows(f"""SELECT * FROM (
                  SELECT r.*,v.*,({score}) score FROM records r JOIN revisions v ON v.record=r.id
                  WHERE v.until IS NULL AND (r.project='' OR r.project=?)
                ) WHERE score>0 ORDER BY score DESC,since DESC,id LIMIT 5""",*terms,project)
                result=[]; chars=0
                for r in candidates:
                    item = {k:r[k] for k in ("kind","subject","property","value","reason","since","origin","source","id")}
                    n=len(json.dumps(item,ensure_ascii=False))
                    if chars+n>2500: continue
                    result.append(item);chars+=n
                return result
            evidence = self.call(related)
        return history, evidence

    def command(self, text):
        cmd,_,arg = text.partition(" ")
        cmd=cmd.lower(); arg=arg.strip()
        if cmd not in {"/nuova","/archivio","/temporanea","/chiudi","/riprendi","/sessioni","/importante",
                       "/cerca","/leggi","/ricorda","/decisione","/ricordi","/storico",
                       "/correggi","/dimentica","/stato","/default","/ripara","/esporta",
                       "/elimina","/rimuovi-txt","/rigenera","/aiuto"}:
            return False
        if cmd=="/aiuto":
            print("Sessioni: /nuova titolo | progetto, /archivio, /temporanea, /chiudi, /riprendi ID, /sessioni, /importante")
            print("Memoria: /ricorda tipo | soggetto | proprietà | valore, /decisione soggetto | proprietà | valore | motivo | alternative")
            print("Ricerca: /cerca testo, /leggi ID, /ricordi [testo], /storico ID, /correggi ID | valore | motivo, /dimentica ID")
            print("Archivio: /stato, /default archive|temporary, /ripara, /esporta ID, /elimina ID, /rimuovi-txt ID | percorso-snapshot, /rigenera ID")
        elif cmd=="/archivio": self.switch("archive")
        elif cmd=="/temporanea": self.switch("temporary")
        elif cmd=="/chiudi": self.switch(self.call(self.db.default))
        elif cmd=="/nuova":
            title,_,project=arg.partition("|")
            self.new(title.strip() or "Conversazione",project.strip())
        elif cmd=="/default":
            if arg not in ("temporary","archive"): print("Attuale:", self.call(self.db.default))
            elif confirm("Modificare la modalità predefinita?"):
                self.call(self.db.default,arg)
                print("Preferenza aggiornata; valida dalla prossima sessione.")
        elif cmd=="/stato": print(json.dumps({"mode":self.mode,**self.call(self.summary)},ensure_ascii=False,indent=2))
        elif cmd=="/riprendi":
            if self.mode=="temporary":
                print("Usa /archivio prima di riprendere una sessione salvata.")
            else:
                self.switch("archive",arg)
                print("Contesto ripreso: fino a 5 turni recenti, massimo 6000 caratteri.")
        elif self.mode=="temporary":
            print("Comando archivio disabilitato in modalità temporanea. Usa /nuova per un contesto archiviato.")
        elif cmd=="/sessioni":
            for r in self.call(self.db.rows,"""SELECT s.id,s.title,s.project,s.local_date,s.closed FROM sessions s JOIN copies c ON c.session=s.id WHERE c.policy='keep' ORDER BY s.created DESC LIMIT 50"""):
                print(r["id"],r["local_date"][:10],r["title"],r["project"],"chiusa" if r["closed"] else "aperta")
        elif cmd=="/importante":
            if not self.sid: raise ValueError("Nessuna sessione attiva")
            self.call(self.db.configure,self.sid,important=(arg!="no"))
        elif cmd=="/cerca":
            parts=[p.strip() for p in arg.split("|")]
            if len(parts)>4:raise ValueError("Sintassi /cerca testo | AAAA-MM-GG | progetto | offset")
            parts+=[""]*(4-len(parts))
            query,day,project,offset=parts
            if day:
                from datetime import date
                date.fromisoformat(day)
            for r in self.call(self.db.search,query,day=day or None,project=project or None,offset=int(offset or "0")):
                print(r["session"],r["local_date"][:10],r["title"],r["role"],r["body"][:250])
        elif cmd=="/leggi":
            for r in self.call(self.db.transcript,arg): print(r["id"]+" "+r["role"]+": "+r["body"])
        elif cmd=="/ricordi":
            for r in self.call(self.db.recall,arg,limit=50):print(r["id"],r["kind"],r["subject"],r["property"],"=",r["value"],"Fonte:",r["source"] or r["origin"])
        elif cmd=="/storico":
            for r in self.call(self.db.history,arg): print(json.dumps(r,ensure_ascii=False))
        elif cmd in ("/ricorda","/decisione","/correggi"):
            parts=[p.strip() for p in arg.split("|")]
            if cmd=="/ricorda" and len(parts)==4:
                kind,subject,prop,value=parts; reason=""; alternatives=""
                if kind not in ("fact","preference","note"):raise ValueError("Tipo: fact, preference o note")
            elif cmd=="/decisione" and len(parts) in (4,5):
                subject,prop,value,reason=parts[:4];kind="decision";alternatives=parts[4] if len(parts)==5 else ""
            elif cmd=="/correggi" and len(parts) in (2,3):
                rid,value=parts[:2];reason=parts[2] if len(parts)==3 else ""
                old=self.call(self.db.history,rid)
                if not old:raise ValueError("Ricordo assente")
                print("Prima:",old[-1]["value"],"Dopo:",value)
                if confirm("Registrare revisione?"):
                    self.call(self.db.revise,rid,value,reason=reason,confirmed=True)
                self.publish();return True
            else:raise ValueError("Sintassi: /aiuto")
            print("Proposta:",kind,subject,prop,value,reason,alternatives)
            # Manual source is explicit. Never infer confirmation from model output.
            source=input("ID messaggio fonte (Invio = inserimento manuale): ").strip() or None
            if confirm("Salvare ricordo?"):
                project=self.call(self.db.session,self.sid)["project"] if self.sid else ""
                rid=self.call(self.db.remember,kind,subject,prop,value,project=project,reason=reason,alternatives=alternatives,source=source,confirmed=True)
                print("Registrato:",rid)
        elif cmd=="/dimentica":
            rows=self.call(self.db.history,arg)
            for r in rows: print(r["value"],r["since"])
            if rows and confirm("Rimuovere tutte le revisioni? La cronologia originale e i backup restano."):
                self.call(self.db.forget,arg,confirmed=True)
        elif cmd=="/ripara": print(self.call(self.db.repair,True))
        elif cmd=="/esporta":
            from uuid import uuid4
            name=self.db.root/"export"
            if name.is_symlink():raise ValueError("Directory simbolica")
            name.mkdir(mode=0o700,exist_ok=True)
            path=name/(str(uuid4())+".txt")
            self.call(self.db.export,arg,path)
            print("Esportato:",path)
        elif cmd=="/rigenera":
            if confirm("Rigenerare il TXT dal DB?"): print(self.call(self.db.regenerate,arg,confirmed=True))
        elif cmd in ("/elimina","/rimuovi-txt"):
            sid,_,backup=arg.partition("|");sid=sid.strip()
            if sid==self.sid:raise ValueError("Chiudere prima la sessione")
            row=self.call(self.db.session,sid)
            print(row["title"],row["local_date"],sid)
            erase=cmd=="/elimina"
            if confirm("Eliminare intera sessione DB e TXT? Le copie esterne restano." if erase else "Rimuovere solo TXT? SQLite resta."):
                print(self.call(self.db.remove,sid,erase=erase,backup=backup.strip() or None,confirmed=True))
        self.publish()
        return True

    def close(self):
        if self.closed: return
        self.closed = True
        try:
            if self.turn: self.finish("interrupted")
            if self.sid: self.call(self.db.configure,self.sid,closed=True)
        finally:
            self.ram.clear()
            try: self.call(self.db.close)
            finally: self.pool.shutdown(wait=True)
