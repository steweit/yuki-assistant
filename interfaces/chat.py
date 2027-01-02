"""Yukikoe Chat — same archive worker, inference and Sara as the terminal."""
import base64
import getpass
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import stat
import subprocess
import tempfile
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from uuid import UUID
from app.session import Session
from app.memory import norm
from app.attachments import parse_attachments, MAX_ATTACHMENT_ENCODED, local_endpoint, DocumentAttachment
from app import ocr, audio_input
from dataclasses import replace
from types import SimpleNamespace
from agents.calculator import Calculator
from agents.games_tool import GamesTool
from agents import games_query

from app.paths import ROOT as PROJECT_ROOT
from app.lan import PRIVATE, is_private
from config.settings import MODEL, API_URL, tool_calling_enabled
ROOT=PROJECT_ROOT/"interfaces/web/chat"
CONFIG=Path.home()/".yuki_chat"/"auth.json"
ASSETS={"/":("index.html","text/html; charset=utf-8"),"/chat.css":("chat.css","text/css; charset=utf-8"),"/chat.js":("chat.js","application/javascript; charset=utf-8"), **{"/"+name:(name,"application/javascript; charset=utf-8") for name in ("chat_voice.mjs","browser_audio_recorder.mjs","audio_dsp.mjs","audio_worklet.js")}}
PROFILES=("rapid","balanced","deep")
VOICES=("sara","alice","silenziosa")
MAX_BODY=100_000
MAX_SEND_BODY=MAX_BODY + MAX_ATTACHMENT_ENCODED + 4096

def hash_password(password,salt):
    return hashlib.pbkdf2_hmac("sha256",password.encode("utf-8"),salt,200_000).hex()

def credentials(path=CONFIG):
    path=Path(path)
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    st=path.parent.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:
        raise ValueError("Cartella credenziali Chat non sicura; servono permessi 700.")
    if not path.exists():
        print("Prima configurazione Yukikoe Chat LAN. Utente: yuki (password fissa, solo rete domestica).")
        password=getpass.getpass("Scegli password Yukikoe Chat (almeno 6 caratteri): ")
        if len(password)<6 or len(password)>128: raise ValueError("Lunghezza password non valida.")
        salt=secrets.token_bytes(16)
        with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w") as f:
            json.dump({"user":"yuki","salt":salt.hex(),"hash":hash_password(password,salt)},f)
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:
        raise ValueError("File credenziali Chat non sicuro; servono permessi 600.")
    obj=json.loads(path.read_text())
    if obj.get("user")!="yuki" or len(bytes.fromhex(obj["salt"]))!=16 or len(bytes.fromhex(obj["hash"]))!=32:
        raise ValueError("Credenziali Chat non valide.")
    return obj

def allowed(remote,lan):
    try: ip=ipaddress.IPv4Address(remote)
    except ValueError: return "deny"
    if ip.is_loopback or (lan and str(ip)==lan.host): return "local"
    if lan and is_private(ip) and ip in lan.network and lan.permits(str(ip)): return "lan"
    return "deny"

def valid_auth(header,cred):
    if not cred or not header.startswith("Basic ") or len(header)>300: return False
    try:
        user,password=base64.b64decode(header[6:],validate=True).decode("utf-8").split(":",1)
        return hmac.compare_digest(user.encode(),cred["user"].encode()) and hmac.compare_digest(hash_password(password,bytes.fromhex(cred["salt"])),cred["hash"])
    except (ValueError,TypeError,KeyError): return False

def sid_value(raw):
    if not isinstance(raw,str) or str(UUID(raw))!=raw: raise ValueError("ID sessione non valido")
    return raw

class BorrowedSession(Session):
    """Short-lived conversation facade; does not open or close the shared DB."""
    def __init__(self,owner,mode,sid=None,ram=None):
        self.db=owner.db
        self.pool=owner.pool
        self.control=None
        self.mode=mode
        self.sid=sid
        self.ram=ram or []
        self.turn=None
        self.draft_future=None
        self.last_draft=0
        self.completed=False
    def publish(self): pass
    def close(self): raise RuntimeError("Il database appartiene alla sessione principale.")
    def context(self,question):
        history,evidence=super().context(question)
        if self.mode=="temporary":
            # Confirmed global memories are read-only; never create records or turns.
            reader=BorrowedSession(self,"archive")
            _,evidence=Session.context(reader,question)
        return history,evidence

class Cancelled(Exception): pass

class ArchiveActionError(ValueError):
    pass

def snippet(body,query):
    # Map a Unicode-casefolded search offset back to the original NFC text.
    body=unicodedata.normalize("NFC",body)
    at=body.casefold().find(query)
    if at<0: return body[:240]
    start=0; pos=0
    for i,c in enumerate(body):
        if pos+len(c.casefold())>at:
            start=i;break
        pos+=len(c.casefold())
    left=max(0,start-75);right=min(len(body),start+max(150,len(query)+50))
    return ("…" if left else "")+body[left:right]+("…" if right<len(body) else "")


class ChatService:
    def __init__(self,owner,sara,gate,stream,web,time_tool,model):
        self.owner=owner; self.sara=sara; self.gate=gate; self.stream=stream
        self.web=web; self.time_tool=time_tool; self.model=model; self.games=GamesTool(); self.tool_calling=tool_calling_enabled()
        self.token=secrets.token_urlsafe(32)
        self.active={}; self.audio_cancel={}; self.active_lock=threading.Lock()
        self.closing=False

    def list_sessions(self):
        return self.owner.call(self.owner.db.rows,"""SELECT s.id,s.title,s.local_date,s.closed,s.important,
         coalesce((SELECT max(t.started) FROM turns t WHERE t.session=s.id),s.created) last
         FROM sessions s JOIN copies c ON c.session=s.id WHERE c.policy='keep'
         ORDER BY last DESC LIMIT 200""")

    def history(self,sid,focus=None):
        sid=sid_value(sid)
        if focus is not None: focus=sid_value(focus)
        db=self.owner.db
        def get():
            if db.session(sid)["policy"]!="keep": raise ValueError("Sessione non disponibile")
            select="""SELECT m.id,m.role,m.body,t.state,t.route FROM messages m
                JOIN turns t ON t.id=m.turn WHERE t.session=?"""
            def with_images(rows):
                for m in rows:
                    if m["role"]=="user":
                        images=db.image_metadata(m["id"])
                        if images: m["attachments"]=images
                return rows
            if focus:
                point=db.one("""SELECT t.seq turn_seq,m.seq msg_seq FROM messages m
                    JOIN turns t ON t.id=m.turn WHERE t.session=? AND m.id=?""",sid,focus)
                pair=(point["turn_seq"],point["msg_seq"])
                earlier=db.rows(select+" AND (t.seq,m.seq)<(?,?) ORDER BY t.seq DESC,m.seq DESC LIMIT 100",sid,*pair)
                later=db.rows(select+" AND (t.seq,m.seq)>=(?,?) ORDER BY t.seq,m.seq LIMIT 101",sid,*pair)
                return {"messages":with_images(list(reversed(earlier))+later),"limited":True,"focused":True}
            rows=db.rows(select+" ORDER BY t.seq DESC,m.seq DESC LIMIT 201",sid)
            return {"messages":with_images(list(reversed(rows[:200]))),"limited":len(rows)>200}
        return self.owner.call(get)

    def attachment(self,sid,aid):
        return self.owner.call(self.owner.db.image,sid_value(sid),sid_value(aid))

    def search(self,query,sid=None,offset=0):
        if not isinstance(query,str) or not 1<=len(query.strip())<=200:
            raise ArchiveActionError("Inserisci da 1 a 200 caratteri.")
        if type(offset) is not int or not 0<=offset<=1000000:
            raise ArchiveActionError("Pagina non valida.")
        if sid is not None: sid=sid_value(sid)
        needle=norm(query.strip())
        db=self.owner.db
        def get():
            if sid and db.session(sid)["policy"]!="keep":
                raise ArchiveActionError("Conversazione non disponibile.")
            rows=db.rows("""SELECT s.id session,s.title,s.local_date,m.id message,m.role,m.body
                FROM sessions s JOIN copies c ON c.session=s.id
                JOIN turns t ON t.session=s.id JOIN messages m ON m.turn=t.id
                WHERE c.policy='keep' AND t.state!='open'
                AND (? IS NULL OR s.id=?) AND instr(normalize_text(m.body),?)>0
                ORDER BY s.created DESC,s.id,t.seq,m.seq LIMIT 31 OFFSET ?""",sid,sid,needle,offset)
            more=len(rows)>30
            for r in rows[:30]: r["snippet"]=snippet(r.pop("body"),needle)
            return {"results":rows[:30],"more":more,"offset":offset}
        return self.owner.call(get)

    def delete(self,sid,confirmed):
        sid=sid_value(sid)
        if confirmed is not True: raise ArchiveActionError("Conferma esplicita necessaria.")
        if sid==self.owner.sid: raise ArchiveActionError("Sessione in uso nel Terminale: chiudila prima con /chiudi.")
        db=self.owner.db
        def erase():
            row=db.session(sid)
            if row["policy"]!="keep": raise ArchiveActionError("Conversazione non disponibile.")
            if not row["closed"]: raise ArchiveActionError("Chiudi prima la sessione dal Terminale.")
            if row["important"]: raise ArchiveActionError("Conversazione protetta. Rimuovi prima la protezione dal Terminale.")
            if db.rows("SELECT 1 FROM revisions r JOIN messages m ON m.id=r.source JOIN turns t ON t.id=m.turn WHERE t.session=? LIMIT 1",sid):
                raise ArchiveActionError("Gestisci prima i ricordi collegati nel Terminale.")
            if db.sync(sid)!="ok":
                raise ArchiveActionError("TXT non verificabile: risolvi il conflitto o usa /ripara prima di eliminare.")
            result=db.remove(sid,erase=True,confirmed=True)
            return result
        result=self.owner.call(erase)
        self.owner.publish()
        if result!="removed":
            raise ArchiveActionError("Eliminazione non completata: verifica /stato e /ripara nel Terminale. Non ripetere alla cieca.")
        if self.owner.control: self.owner.control.clear_history()
        return {"ok":True}

    def rename(self,sid,title):
        sid=sid_value(sid)
        title=str(title).strip()[:100]
        if not title: raise ValueError("Titolo vuoto")
        db=self.owner.db
        def change():
            with db.tx():
                if db.session(sid)["policy"]!="keep": raise ValueError("Sessione non disponibile")
                db.db.execute("UPDATE sessions SET title=? WHERE id=?",(title,sid))
                db.touch(sid)
            db.sync(sid)
        self.owner.call(change)

    def stop(self,rid):
        with self.active_lock:
            event=self.active.get(rid)
            if event: event.set()
            return event is not None

    def stop_audio(self,rid):
        with self.active_lock:
            event=self.audio_cancel.get(rid)
            if event: event.set()
            return event is not None

    def stop_all(self):
        with self.active_lock:
            self.closing=True
            for event in self.active.values(): event.set()

    @staticmethod
    def validate(obj):
        if not isinstance(obj,dict): raise ValueError("Richiesta non valida")
        q=obj.get("message","")
        if not isinstance(q,str) or len(q)>12000: raise ValueError("Testo non valido o troppo lungo (max 12000 caratteri)")
        images=parse_attachments(obj.get("attachments",[]))
        if images:
            local_endpoint(API_URL)
        if not q.strip():
            if not images: raise ValueError("Testo vuoto.")
            q="Analizza il documento allegato." if isinstance(images[0],DocumentAttachment) else "Descrivi l'immagine allegata."
        profile=obj.get("profile","balanced"); voice=obj.get("voice","silenziosa")
        temporary=obj.get("temporary",True); reasoning=obj.get("reasoning",False)
        if profile not in PROFILES or voice not in VOICES or type(temporary)!=bool or type(reasoning)!=bool: raise ValueError("Impostazioni non valide")
        rid=sid_value(obj.get("request_id"))
        sid=obj.get("session")
        if temporary and sid is not None: raise ValueError("Una sessione temporanea non può avere un ID archivio")
        if sid is not None: sid=sid_value(sid)
        ram=[]
        if temporary:
            prior=obj.get("history",[])
            if not isinstance(prior,list) or len(prior)>5: raise ValueError("Contesto temporaneo non valido")
            for pair in prior:
                if not isinstance(pair,list) or len(pair)!=2 or not all(isinstance(x,str) and len(x)<=12000 for x in pair): raise ValueError("Contesto temporaneo non valido")
                ram.append(tuple(pair))
        return q.strip(),profile,voice,temporary,reasoning,rid,sid,ram,images

    def generate(self,params,emit):
        q,profile,voice,temporary,reasoning,rid,sid,ram,images=params
        start=time.perf_counter(); first=None; answer=""; info={}; route="qwen"
        sources=None; state="error"; session=None; saved=False; audio_state="muted"
        cancel=threading.Event(); audio_cancel=threading.Event()
        class AudioCancel:
            def is_set(self): return cancel.is_set() or audio_cancel.is_set()
        with self.active_lock:
            if self.closing: raise Cancelled()
            if rid in self.active: raise ValueError("ID richiesta già attivo")
            self.active[rid]=cancel
            self.audio_cancel[rid]=audio_cancel
        control=self.sara.control
        def send(kind,**kwargs):
            if cancel.is_set(): raise Cancelled()
            emit({"type":kind,**kwargs})
        try:
            if sid and sid==self.owner.sid:
                raise ValueError("Sessione in uso nel Terminale. Chiudila lì prima di continuare qui.")
            if sid:
                row=self.owner.call(self.owner.db.session,sid)
                if row["policy"]!="keep": raise ValueError("Sessione non disponibile")
                self.owner.call(self.owner.db.configure,sid,closed=False)
            session=BorrowedSession(self.owner,"temporary" if temporary else "archive",sid,ram)
            # Private turns expose numeric telemetry only, never monitored text/history.
            if control:
                control.memory_status({"mode":session.mode,"status":"ready","active":bool(sid)})
                control.begin(q,"text",voice)
            ocr_language=ocr.command(q)
            is_ocr=ocr_language is not None
            is_tts=not images and q.lower().startswith("/tts ") and bool(q[5:].strip())
            games_request=None if images or is_tts or is_ocr or (self.tool_calling and not re.match(r"^\s*/(?:giochi|games)(?:\s|$)",q,re.I)) else self.games.intent(q)
            web_query=None if images or is_tts or is_ocr or games_request is not None else self.web.intent(q,temporary)
            result=None
            if is_ocr:
                route="ocr"
            elif is_tts:
                result=SimpleNamespace(answer=q[5:].strip())
                route="tts"
            elif games_request is not None: route="games"
            elif images: route="qwen"
            elif web_query is None:
                result=self.time_tool.route(q)
                if result is not None: route="time"
                else:
                    result=Calculator().route(q)
                    if result is not None: route="calculator"
            else: route="web"
            if not temporary and session.sid is None:
                session.sid=self.owner.call(self.owner.db.new,q[:70])
            session.begin(q,"text",route,self.model if route in ("web","qwen") else None,attachments=images)
            event={"id":session.sid,"route":route}
            if images and session.sid:
                db=self.owner.db
                def attachment_metadata():
                    message=db.one("SELECT id FROM messages WHERE turn=? AND seq=1",session.turn)
                    return db.image_metadata(message["id"])
                event["attachments"]=self.owner.call(attachment_metadata)
            send("session",**event)
            document=next((a for a in images if isinstance(a,DocumentAttachment)),None)
            if images: send("status",text="Analisi documento locale…" if document else "Analisi immagine locale…")
            if document and document.ocr_pages:
                send("status",text="OCR locale delle pagine scannerizzate…")
                document=ocr.enrich_document(document,ocr_language or "auto")
                images=(document,)
            elif images and document is None and (is_ocr or ocr.available()):
                send("status",text="OCR locale dell'immagine…")
                item,=ocr.recognize(images[0].data,language=ocr_language or "auto")
                if item.text:
                    images=(replace(images[0],ocr_text=item.text),)
                if is_ocr:
                    msg=item.text[:11000] or ocr.explanation(item.status)
                    if len(item.text)>11000: msg+="\n\nEstrazione mostrata solo in parte (limite risposta OCR)."
                    if item.text:
                        msg+="\n\nTrascrizione OCR Apple Vision: da verificare con l'immagine originale."
                        if item.status!="ok": msg+=" "+ocr.explanation(item.status)
                    result=SimpleNamespace(answer=msg)
            if is_ocr and not images:
                result=SimpleNamespace(answer="Allega un'immagine o un documento e invia /ocr. Puoi specificare /ocr ja, /ocr it o /ocr en.")
            if document:
                if not document.text.strip():
                    result=SimpleNamespace(answer="Non è stato possibile estrarre testo leggibile dal documento.")
                elif is_ocr:
                    result=SimpleNamespace(answer=document.text[:11000]+("\n\nEstrazione mostrata solo in parte (limite risposta OCR)." if len(document.text)>11000 else ""))
            if cancel.is_set(): raise Cancelled()
            if control: control.route(route)
            if route=="games":
                send("status",text="Ricerca nel catalogo locale…")
                t0=time.perf_counter()
                result=self.games.execute(games_request)
                if control: control.update(games_s=time.perf_counter()-t0)
            if route=="web":
                send("status",text="Ricerca Internet…")
                found=self.web.search(web_query)
                if found.sources:
                    sources=self.web.evidence(found)
                    if control: control.web_generating()
                else: result=found
            llm_start=time.perf_counter()
            tool_args={"tool_registry":games_query.registry(self.games)} if self.tool_calling and route=="qwen" and not images else {}
            gen=self.stream(web_query if sources else q,control=control,session=session,info=info,web_sources=sources,profile=profile,reasoning=reasoning,**({"attachments":images} if images else {}),**tool_args) if result is None else iter([result.answer])
            try:
                for delta in gen:
                    if cancel.is_set(): raise Cancelled()
                    if not delta: continue
                    if first is None:
                        first=time.perf_counter()
                        if control and result is None: control.update(first_text_s=first-llm_start)
                    if info.get("tool") and not answer:
                        send("status",text="Risultato verificato dal Game Engine…" if info.get("tool_ok") else "Richiesta al Game Engine non riuscita…")
                    answer+=delta
                    if control: control.delta(delta)
                    send("delta",text=delta)
                    session.draft(answer)
            finally:
                if hasattr(gen,"close"): gen.close()
            if not answer.strip(): raise RuntimeError("Risposta vuota")
            if document and document.notice:
                suffix="\n\n"+document.notice
                answer+=suffix
                send("delta",text=suffix)
            elapsed=time.perf_counter()-llm_start
            if control and result is None:
                # Some engines return usage only via info; updating is idempotent.
                control.usage(info.get("usage"))
                control.llm_done(elapsed,(first or llm_start)-llm_start)
            state="truncated" if info.get("finish_reason") in ("length","content_filter") else ("error" if (route=="web" and not sources) or (route=="games" and not result.ok) or info.get("tool_ok") is False else "complete")
            if sources:
                appendix="\n\nFonti consultate:\n"+"\n".join(f"{r['id']}. {r['title']} — {r['url']}" for r in sources)
                full=answer+appendix
                info["web_sources"]=[{"title":r["title"],"url":r["url"]} for r in sources]
                send("sources",sources=info["web_sources"])
            else: full=answer
            info["llm_s"]=elapsed if result is None else None
            info["first_text_s"]=(first-start) if first else None
            info["profile"]=profile;info["reasoning"]=reasoning
            tool_speech=info.pop("tool_speech",None)
            session.complete(q,full,state,info)
            saved=True
            send("metrics",elapsed=round(time.perf_counter()-start,2),first=round(first-start,2) if first else None,usage=info.get("usage"),state=state)
            if voice!="silenziosa":
                if control: control.set_phase("speaking")
                send("status",text="Preparazione audio…")
                try:
                    speech_text=tool_speech or getattr(result,"speech",None) or answer
                    self.audio(speech_text,voice,AudioCancel(),send)
                    audio_state="interrupted" if audio_cancel.is_set() else "unknown" # browser playback not confirmed by server
                except Cancelled:
                    if audio_cancel.is_set() and not cancel.is_set():
                        audio_state="interrupted"
                        send("warning",text="Audio interrotto; risposta conservata.")
                    else: raise
                except (BrokenPipeError,ConnectionResetError): raise
                except Exception:
                    audio_state="error"
                    send("warning",text="Audio non disponibile; il testo è stato conservato.")
        except (Cancelled,BrokenPipeError,ConnectionResetError,TimeoutError):
            if not saved: state="interrupted"
            audio_state="interrupted"
        except Exception as e:
            if not saved: state="error"
            # Detail only for intentional local validation; no provider secrets or stack traces.
            try: emit({"type":"error","text":str(e) if isinstance(e,ValueError) else "Richiesta non riuscita. Verifica Bionic, rete o archivio; con reasoning prova anche la modalità disattivata."})
            except OSError: pass
        finally:
            try:
                if session:
                    try:
                        if session.turn and not saved: session.complete(q,answer,state,info)
                        if session.turn: session.finish(audio_state)
                    finally:
                        if session.sid: self.owner.call(self.owner.db.configure,session.sid,closed=True)
                if saved and not cancel.is_set(): send("done",state=state)
            except (Cancelled,OSError): pass
            except Exception:
                try: emit({"type":"error","text":"Verifica il salvataggio dell’archivio con /stato."})
                except OSError: pass
            finally:
                if control:
                    control.finish(time.perf_counter()-start,"ok" if state=="complete" else "error")
                    self.owner.publish()
                with self.active_lock:
                    self.active.pop(rid,None)
                    self.audio_cancel.pop(rid,None)

    def audio(self,text,voice,cancel,send):
        # Serialize with terminal; reuse its resident Kokoro process. Stream WAV
        # chunks after text. Do not retain audio in either session mode.
        text=re.sub(r"[*`#]","",text)
        chunks=re.findall(r".{1,250}(?:\s+|$)|.{1,250}",text,re.S)
        with tempfile.TemporaryDirectory(prefix="speech-",dir=self.sara.audio_root) as tmp:
            for i,chunk in enumerate(chunks):
                if cancel.is_set(): raise Cancelled()
                path=Path(tmp)/f"{i:04d}.wav"
                if voice=="sara":
                    try:
                        generated=self.sara.generate(chunk.strip(),str(path),cancel=cancel)
                        if generated and generated.get("unavailable_languages"):
                            send("warning",text="Lingua Kokoro non disponibile: "+", ".join(generated["unavailable_languages"]))
                    except Exception:
                        self.sara.close()
                        if cancel.is_set(): raise Cancelled()
                        raise
                else:
                    aiff=Path(tmp)/f"{i:04d}.aiff"
                    subprocess.run(["say","-v","Alice","-r","175","-o",str(aiff),"--",chunk.strip()],check=True,timeout=45,capture_output=True)
                    subprocess.run(["afconvert","-f","WAVE","-d","LEI16",str(aiff),str(path)],check=True,timeout=15,capture_output=True)
                    aiff.unlink(missing_ok=True)
                if cancel.is_set(): raise Cancelled()
                if path.stat().st_size>8_000_000: raise ValueError("Blocco audio troppo grande")
                send("audio",data=base64.b64encode(path.read_bytes()).decode("ascii"))
                path.unlink(missing_ok=True)

class ChatServer:
    def __init__(self,owner,sara,gate,stream,web,time_tool,lan=None,port=8766,model=MODEL):
        self.service=ChatService(owner,sara,gate,stream,web,time_tool,model)
        self.lan=lan;self.port=port;self.servers=[];self.threads=[];self.cred=None

    def start(self):
        try:
            # Always offer loopback. LAN is HTTPS only, on the selected interface.
            self._bind("127.0.0.1",None)
            if self.lan:
                if not any(self.lan.network.subnet_of(n) for n in PRIVATE):
                    print("Yukikoe Chat: LAN non privata, accesso Chat solo locale.")
                else:
                    self.cred=credentials()
                    self._bind(self.lan.host,self.lan.context)
            print(f"Yukikoe Chat locale: http://127.0.0.1:{self.port}",flush=True)
            if len(self.servers)>1: print(f"Yukikoe Chat LAN HTTPS: https://{self.lan.host}:{self.port} (utente yuki, password configurata)",flush=True)
        except (OSError,ValueError,RuntimeError) as e:
            print("Avvio Chat non completo:",e,"Il Terminale resta disponibile.",flush=True)

    def _bind(self,host,tls):
        app=self
        class Handler(BaseHTTPRequestHandler):
            protocol_version="HTTP/1.0"
            def log_message(self,*a): pass
            def setup(self):
                super().setup()
                self.connection.settimeout(15)
            def headers_safe(self):
                self.send_header("Cache-Control","no-store")
                self.send_header("X-Content-Type-Options","nosniff")
                self.send_header("Referrer-Policy","no-referrer")
                self.send_header("X-Frame-Options","DENY")
                self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self' blob:; img-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            def send_data(self,status,body,content="application/json; charset=utf-8",auth=False,download=False):
                if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False).encode()
                self.send_response(status);self.headers_safe()
                if download:self.send_header("Content-Disposition","attachment")
                if auth:self.send_header("WWW-Authenticate",'Basic realm="Yuki Chat", charset="UTF-8"')
                self.send_header("Content-Type",content);self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
            def check(self,write=False):
                # Host must match socket binding; ignore proxy/forwarded headers.
                names={f"{host}:{app.port}"}
                if host=="127.0.0.1": names.add(f"localhost:{app.port}")
                actual=self.headers.get("Host","")
                if actual not in names:
                    self.send_data(403,{"error":"Host non autorizzato"});return False
                level=allowed(self.client_address[0],app.lan if tls else None)
                if level=="deny" or (level=="lan" and not tls):
                    self.send_data(403,{"error":"Rete non autorizzata"});return False
                if level=="lan" and not valid_auth(self.headers.get("Authorization",""),app.cred):
                    self.send_data(401,{"error":"Autenticazione richiesta"},auth=True);return False
                if write:
                    origin=("https://" if tls else "http://")+actual
                    if self.headers.get("Origin")!=origin or not hmac.compare_digest(self.headers.get("X-Yuki-Token",""),app.service.token):
                        self.send_data(403,{"error":"Origine o token non validi"});return False
                return True
            def do_GET(self):
                if not self.check():return
                p=urlsplit(self.path)
                try:
                    if p.path in ASSETS:
                        name,mime=ASSETS[p.path];self.send_data(200,(ROOT/name).read_bytes(),mime)
                    elif p.path=="/api/bootstrap":
                        self.send_data(200,{"token":app.service.token,"model":app.service.model,"sessions":app.service.list_sessions()})
                    elif p.path=="/api/sessions":self.send_data(200,app.service.list_sessions())
                    elif p.path=="/api/history":self.send_data(200,app.service.history(parse_qs(p.query).get("id",[""])[0],parse_qs(p.query).get("focus",[None])[0]))
                    else:self.send_data(404,{"error":"Non trovato"})
                except (ValueError,KeyError):self.send_data(400,{"error":"Sessione non disponibile"})
                except Exception:self.send_data(500,{"error":"Archivio non disponibile"})
            def do_POST(self):
                if not self.check(True):return
                path=urlsplit(self.path).path
                gated=path in ("/api/send","/api/rename","/api/delete","/api/attachment","/api/transcribe")
                if gated and not app.service.gate.acquire(blocking=False):
                    self.send_data(409,{"error":"Yuki è già occupata. Attendi il termine della richiesta."});return
                try:self.post_checked(path)
                finally:
                    if gated:app.service.gate.release()

            def transcribe_checked(self):
                # Raw canonical WAV (no base64, no client filenames/paths).
                # The shared gate is already held, including during upload.
                try:
                    lengths=self.headers.get_all("Content-Length",[])
                    types=self.headers.get_all("Content-Type",[])
                    if (len(lengths)!=1 or not re.fullmatch(r"[0-9]{1,8}",lengths[0])
                            or types!=["audio/wav"] or self.headers.get("Transfer-Encoding") is not None
                            or self.headers.get("Content-Encoding") is not None):
                        raise audio_input.AudioError(400,"Upload WAV non valido.")
                    size=int(lengths[0])
                    if size>audio_input.MAX_WAV_BYTES:
                        raise audio_input.AudioError(413,"Audio troppo grande (massimo 60 secondi).")
                    if size<44:
                        raise audio_input.AudioError(400,"Audio vuoto o incompleto.")
                    deadline=time.monotonic()+audio_input.UPLOAD_TIMEOUT
                    data=bytearray()
                    while len(data)<size:
                        left=deadline-time.monotonic()
                        if left<=0:
                            raise TimeoutError()
                        self.connection.settimeout(left)
                        chunk=self.rfile.read1(min(65536,size-len(data)))
                        if not chunk:
                            raise audio_input.AudioError(400,"Upload WAV incompleto.")
                        data.extend(chunk)
                    self.connection.settimeout(15)
                    if app.service.closing:
                        raise audio_input.AudioError(503,"Yukikoe in chiusura.")
                    # Standalone transcription never calls Session, Qwen, TTS or tools.
                    result=audio_input.transcribe(bytes(data),app.service.sara.audio_root)
                    self.send_data(200,result)
                except audio_input.AudioError as e:self.send_data(e.status,{"error":str(e)})
                except TimeoutError:
                    self.connection.settimeout(15)
                    self.send_data(408,{"error":"Tempo massimo upload audio superato."})
                except OSError:
                    # Client disconnected; finally in do_POST still releases the gate.
                    pass

            def post_checked(self,path):
                if path=="/api/transcribe":
                    return self.transcribe_checked()
                try:
                    size=int(self.headers.get("Content-Length","0"))
                    limit=MAX_SEND_BODY if path=="/api/send" else MAX_BODY
                    if not 0<size<=limit or self.headers.get("Content-Type","").split(";")[0]!="application/json":
                        raise ValueError()
                    raw=self.rfile.read(size)
                    if len(raw)!=size:raise ValueError()
                    obj=json.loads(raw)
                    del raw
                    if not isinstance(obj,dict):raise ValueError()
                except (ValueError,TypeError,TimeoutError):
                    self.send_data(400,{"error":"Richiesta non valida o troppo grande"});return
                if path in ("/api/stop","/api/stop-audio"):
                    try: stopped=(app.service.stop_audio if path=="/api/stop-audio" else app.service.stop)(sid_value(obj.get("request_id")))
                    except (ValueError,TypeError): self.send_data(400,{"error":"ID richiesta non valido"});return
                    self.send_data(200,{"stopped":stopped});return
                if path=="/api/search":
                    try:self.send_data(200,app.service.search(obj.get("query"),obj.get("session"),obj.get("offset",0)))
                    except ArchiveActionError as e:self.send_data(400,{"error":str(e)})
                    except (ValueError,TypeError,KeyError):self.send_data(400,{"error":"Ricerca non valida"})
                    except Exception:self.send_data(500,{"error":"Archivio non disponibile"})
                    return
                if path not in ("/api/send","/api/rename","/api/delete","/api/attachment"):
                    self.send_data(404,{"error":"Non trovato"});return
                try:
                    if path=="/api/attachment":
                        try:
                            mime,data=app.service.attachment(obj.get("session"),obj.get("attachment"))
                            self.send_data(200,data,mime,download=not mime.startswith("image/"))
                        except (ValueError,TypeError,KeyError):
                            self.send_data(404,{"error":"Allegato non disponibile"})
                        return
                    if path=="/api/delete":
                        try:self.send_data(200,app.service.delete(obj.get("session"),obj.get("confirmed")))
                        except ArchiveActionError as e:self.send_data(400,{"error":str(e)})
                        except (ValueError,TypeError,KeyError):self.send_data(400,{"error":"Conversazione non disponibile"})
                        except Exception:self.send_data(500,{"error":"Eliminazione non completata; verifica /stato nel Terminale."})
                        return
                    if path=="/api/rename":
                        app.service.rename(obj.get("session"),obj.get("title",""))
                        self.send_data(200,{"ok":True});return
                    try:params=app.service.validate(obj)
                    except (ValueError,TypeError) as e:
                        self.send_data(400,{"error":str(e) if isinstance(e,ValueError) else "Richiesta non valida"});return
                    del obj
                    self.send_response(200);self.headers_safe();self.send_header("Content-Type","application/x-ndjson; charset=utf-8");self.send_header("Connection","close");self.end_headers()
                    def emit(item):
                        self.wfile.write((json.dumps(item,ensure_ascii=False)+"\n").encode());self.wfile.flush()
                    app.service.generate(params,emit)
                except (ValueError,KeyError):self.send_data(400,{"error":"Richiesta o sessione non valida"})
                except (OSError,Cancelled):pass
        class Server(ThreadingHTTPServer):
            daemon_threads=False
            block_on_close=True
            allow_reuse_address=True
        srv=Server((host,self.port),Handler)
        try:
            if tls: srv.socket=tls.wrap_socket(srv.socket,server_side=True)
            thread=threading.Thread(target=srv.serve_forever,daemon=True,name="Yuki Chat")
            thread.start();self.servers.append(srv);self.threads.append(thread)
        except BaseException: srv.server_close();raise

    def close(self):
        self.service.stop_all()
        for srv in self.servers:srv.shutdown()
        for srv in self.servers:srv.server_close()
        for thread in self.threads:thread.join()
