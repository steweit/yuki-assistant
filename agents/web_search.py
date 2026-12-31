"""Search adapters; only current explicit or narrowly routed public queries leave the Mac."""
from dataclasses import dataclass
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

@dataclass(frozen=True)
class Source:
    title: str
    url: str
    content: str

@dataclass(frozen=True)
class Result:
    answer: str
    detail: str
    sources: tuple = ()
    query: str = ""

EXPLICIT=re.compile(r"^(?:/web(?:\s+|$)|(?:per favore[, ]+)?(?:cerca (?:su internet|online|sul web)|verifica (?:su internet|online)|controlla (?:su internet|online))(?:\s*[:;,]?\s+|$))",re.I)
AUTO=re.compile(r"^(?:(?:mi (?:dici|diresti)|dimmi|puoi dirmi)\s+)?(?:confermami (?:che|se)\b|(?:è|e') vero che\b|verifica (?:che|se)\b|(?:dimmi )?se (?:è vero|esiste)\b|(?:quali sono |dammi |elencami )?(?:le )?(?:ultime|ultimi)\s+(?:\d+\s+)?(?:notizie|news|aggiornamenti)\b|(?:quale|qual è il|di che|che) genere\b.*(?:gioco|videogioco|game)|quanto dura\b.*(?:gioco|videogioco|game)|(?:qual è|quanto costa|quali sono)\b.*(?:prezzo attuale|oggi|attualmente|ultima versione|ultime notizie)|(?:qual è|quale è|qual e') la capitale\b)",re.I)
PRIVATE=re.compile(r"\b(?:mio|mia|miei|mie|nostr[oaie]|password|credenziali|token segreto|codice fiscale|iban|api key|chiave api|conto corrente|bolletta|stipendio|email personale|mail personale|indirizzo di casa|ricordi|ricordati)\b|\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",re.I)
NEWS=re.compile(r"\b(?:notizie|news|ultimi aggiornamenti|ultime novità)\b",re.I)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class WebSearchTool:
    def __init__(self, provider="tavily", auto=False, key=None, searxng_url=None, opener=None):
        if provider not in ("tavily","searxng"): raise ValueError("provider non valido")
        self.provider=provider
        self.auto=auto
        self.key=key if key is not None else os.environ.get("TAVILY_API_KEY","")
        self.url=searxng_url if searxng_url is not None else os.environ.get("YUKI_SEARXNG_URL","")
        self.opener=opener or build_opener(NoRedirect()).open

    def intent(self,text,temporary=False):
        text=text.strip()
        explicit=EXPLICIT.match(text)
        if explicit: return text[explicit.end():].strip(" :;")
        if not self.auto or temporary or text.startswith("/") or len(text)>450 or len(text.splitlines())>7 or PRIVATE.search(text): return None
        if AUTO.search(text): return text
        return None

    def search(self,query):
        if not query or len(query)>450 or len(query.splitlines())>7:
            return Result("Indica una domanda di ricerca breve, senza incollare documenti.", "query non valida")
        try:
            if self.provider=="tavily":
                headers={"Content-Type":"application/json"}
                if self.key: headers["Authorization"]="Bearer "+self.key
                else: headers["X-Tavily-Access-Mode"]="keyless"
                payload={"query":query,"search_depth":"basic","max_results":6,"topic":"news" if NEWS.search(query) else "general","include_answer":False,"include_raw_content":False,"auto_parameters":False}
                if payload["topic"]=="news": payload["time_range"]="week"
                req=Request("https://api.tavily.com/search",data=json.dumps(payload).encode(),headers=headers,method="POST")
            else:
                u=urlsplit(self.url)
                if u.scheme not in ("http","https") or not u.hostname or u.username or u.password or u.query or u.fragment: return Result("Configura prima l'indirizzo del tuo server SearXNG.", "SearXNG non configurato")
                params={"q":query,"format":"json","language":"it","categories":"news" if NEWS.search(query) else "general"}
                if NEWS.search(query): params["time_range"]="week"
                req=Request(self.url.rstrip("/")+"/search?"+urlencode(params),headers={"Accept":"application/json"})
            with self.opener(req,timeout=12) as response:
                raw=response.read(1_000_001)
            if len(raw)>1_000_000: raise ValueError("risposta troppo grande")
            data=json.loads(raw)
            sources=[]; seen=set()
            for item in data.get("results",[]):
                if not isinstance(item,dict): continue
                title=re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(item.get("title") or "")).strip()[:250]
                url=str(item.get("url") or "").strip()[:1500]
                body=str(item.get("content") or "").strip()[:1100]
                published=item.get("published_date")
                if isinstance(published,str) and body: body="Data pubblicazione: "+published[:80]+"\n"+body
                if re.search(r"[\x00-\x20\x7f-\x9f]",url): continue
                u=urlsplit(url)
                if u.scheme not in ("https","http") or not u.hostname or u.username or u.password or not body or url in seen: continue
                seen.add(url); sources.append(Source(title or u.hostname,url,body))
                if len(sources)>=6: break
            if not sources: return Result("Non ho trovato fonti utilizzabili. Non posso verificare la risposta.",self.provider+": nessun risultato")
            return Result("",f"{self.provider}: {len(sources)} fonti",tuple(sources),query)
        except HTTPError as e:
            code=e.code
            if code in (401,403): msg="Accesso al servizio di ricerca negato. Controlla chiave o configurazione."
            elif code in (402,429,432,433): msg="Limite del servizio di ricerca raggiunto. Controlla i crediti o riprova più tardi."
            else: msg="Il servizio di ricerca ha restituito un errore."
            return Result(msg,f"{self.provider}: HTTP {code}")
        except (URLError,OSError,ValueError,TypeError,AttributeError):
            return Result("Ricerca Internet non disponibile. Non posso verificare la risposta.",self.provider+": errore rete o formato")

    def route(self,text,temporary=False):
        query=self.intent(text,temporary)
        return self.search(query) if query is not None else None

    @staticmethod
    def evidence(result):
        return [{"id":i,"title":s.title,"url":s.url,"text":s.content} for i,s in enumerate(result.sources,1)]
