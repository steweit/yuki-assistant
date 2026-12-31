"""Apple Vision OCR via a locally compiled helper; no disk or network transport."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from app.paths import ROOT

HELPER = ROOT / "scripts" / "apple_vision_ocr"
MAX_PAGES = 4
MAX_TEXT = 12000
TIMEOUT = 15
_GATE = threading.Lock()
LANGUAGES = {"auto":"ja-JP,it-IT,en-US", "ja":"ja-JP", "it":"it-IT", "en":"en-US"}

@dataclass(frozen=True)
class OCRPage:
    page: int
    status: str
    text: str = ""

def available():
    return sys.platform == "darwin" and HELPER.is_file() and not HELPER.is_symlink() and os.access(HELPER, os.X_OK)

def command(text):
    """Return language for the explicit OCR command, or None."""
    parts = text.strip().lower().split()
    if parts == ["/ocr"]:
        return "auto"
    if len(parts) == 2 and parts[0] == "/ocr" and parts[1] in LANGUAGES:
        return parts[1]
    return None

def recognize(data, *, pages=(), language="auto"):
    """Bounded, serial OCR. pages=() denotes a normalized image."""
    pages = tuple(pages)
    expected = pages or (0,)
    def failed(status):
        return tuple(OCRPage(p,status) for p in expected)
    if language not in LANGUAGES or len(pages)>MAX_PAGES or len(set(pages))!=len(pages) or any(type(p)!=int or not 1<=p<=30 for p in pages):
        raise ValueError("Parametri OCR non validi.")
    if not isinstance(data,bytes) or not 1<=len(data)<= (10 if pages else 4)*1024**2:
        raise ValueError("Dati OCR non validi.")
    if not available():
        return failed("unavailable")
    if not _GATE.acquire(blocking=False):
        return failed("busy")
    try:
        try:
            p = subprocess.run([str(HELPER),"pdf" if pages else "image",LANGUAGES[language],",".join(map(str,expected))],
                               input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                               timeout=TIMEOUT,check=True)
            if len(p.stdout)>160000:
                return failed("error")
            obj=json.loads(p.stdout)
            rows=obj["pages"]
            if not isinstance(rows,list) or len(rows)!=len(expected):
                return failed("error")
            out=[]; remaining=MAX_TEXT
            for number,row in zip(expected,rows):
                if type(row["page"])!=int or row["page"]!=number or row["status"] not in ("ok","empty","error","limit") or not isinstance(row["text"],str):
                    return failed("error")
                t=row["text"]; status=row["status"]
                if len(t)>remaining:
                    t=t[:remaining];status="limit"
                remaining-=len(t)
                if status in ("empty","error") and t:
                    return failed("error")
                if status=="ok" and not t.strip():
                    return failed("error")
                out.append(OCRPage(number,status,t))
            return tuple(out)
        except subprocess.TimeoutExpired:
            return failed("timeout")
        except (OSError,ValueError,TypeError,KeyError,subprocess.CalledProcessError):
            return failed("error")
    finally:
        _GATE.release()

def explanation(status):
    return {"unavailable":"OCR Apple Vision non disponibile: compila il componente nativo su macOS.",
            "busy":"OCR già in uso.", "timeout":"Tempo massimo OCR superato (15 secondi).",
            "error":"Estrazione OCR non riuscita.", "empty":"OCR: nessun testo riconosciuto.",
            "limit":"OCR parziale: limite di estrazione raggiunto."}.get(status,"")

def enrich_document(document, language="auto"):
    """Keep native text, append labelled OCR pages within the existing 16k budget."""
    from dataclasses import replace
    if not document.ocr_pages:
        return document
    remaining=16000-len(document.text)
    if remaining < 64:
        return replace(document,truncated=True,ocr_issue="OCR non eseguito: budget testo esaurito.")
    selected=document.ocr_pages[:MAX_PAGES]
    results=recognize(document.data,pages=selected,language=language)
    chunks=[document.text]; done=[]; unresolved=list(document.ocr_pages); issues=[]
    truncated=document.truncated or len(document.ocr_pages)>MAX_PAGES
    for item in results:
        if item.text:
            part=f"\n[Pagina {item.page} — OCR Apple Vision]\n{item.text}\n"
            if len(part)>remaining:
                truncated=True
            if remaining>len(f"\n[Pagina {item.page} — OCR Apple Vision]\n"):
                chunks.append(part[:remaining])
                done.append(item.page)
                if item.status=="ok" and len(part)<=remaining:
                    unresolved.remove(item.page)
            remaining=max(0,remaining-len(part))
        if item.status=="limit":
            truncated=True
        if item.status!="ok":
            message=explanation(item.status)
            if message and message not in issues:
                issues.append(message)
    return replace(document,text="".join(chunks),ocr_pages=tuple(unresolved),
                   ocr_completed=tuple(done),ocr_issue=" ".join(issues),truncated=truncated)
