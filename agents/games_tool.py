"""Deterministic, local, read-only collection queries. Never invoke an LLM."""
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
from agents import games_db as db
from app.paths import GAMES

@dataclass(frozen=True)
class Result:
    answer: str
    detail: str
    ok: bool = True
    speech: str | None = None

HELP = """Catalogo videogiochi (sola lettura).
/giochi statistiche
/giochi piattaforme
/giochi cerca TITOLO
/giochi codice CODICE
/giochi id NUMERO
/giochi lista PS2
/giochi genere RPG
/giochi lingua giapponese
/giochi mancanti genere
/giochi mancanti lingua
Aggiungi " | PS2-J" per una piattaforma esatta, oppure " | PS2" per la famiglia PS2. Per altre pagine aggiungi " | pagina 2".
Puoi anche chiedere: "Ce l'ho Final Fantasy X?", "Quanti giochi ho per PS2?", "Elencami i miei giochi di ruolo"."""
FAMILIES = {"ps1":"ps1","playstation 1":"ps1","ps2":"ps2","playstation 2":"ps2",
            "ps3":"ps3","playstation 3":"ps3","ps4":"ps4","playstation 4":"ps4",
            "psp":"psp","psvita":"psvita","ps vita":"psvita","switch":"switch",
            "nintendo switch":"switch","switch 2":"switch2","switch2":"switch2",
            "pc":"pc","wii":"wii","gameboy":"gameboy","game boy":"gameboy",
            "gamegear":"gamegear","game gear":"gamegear","xbox360":"xbox360","xbox 360":"xbox360"}
PLATFORMS = {db.norm(k):k for k in (*db.PLATFORMS,*db.ALIASES)}
PLATFORM_PATTERN = "|".join(re.escape(x) for x in sorted(set(FAMILIES)|set(PLATFORMS),key=len,reverse=True))
LANGUAGES = {"giapponese":{"jp","ja","jpn"},"inglese":{"en","eng"},"italiano":{"it","ita"},
             "francese":{"fr","fra","fre"},"tedesco":{"de","ger","deu"},"spagnolo":{"es","spa"}}
GENRES = {"di ruolo":"rpg","ruolo":"rpg","giochi di ruolo":"rpg","visual novel":"visual novel",
          "strategici":"strategy","strategia":"strategy","azione":"action","avventura":"adventure",
          "simulazione":"simulation","picchiaduro":"fighting","sparatutto":"shooter","rompicapo":"puzzle"}
PAGE_SIZE = 8

def platform_filter(value):
    key=db.norm(value)
    if key in FAMILIES: return {"family":FAMILIES[key]}
    if key in PLATFORMS: return {"platform":PLATFORMS[key]}
    raise ValueError("Piattaforma non riconosciuta. Usa ad esempio PS2, PS2-J, Steam o Switch 2.")

def split_platform(text):
    m=re.search(r"\s+(?:per|su|sulla|sul|della|del|di)\s+(?:(?:la|il|lo)\s+)?("+PLATFORM_PATTERN+r")$",text,re.I)
    if m: return text[:m.start()].strip(),m[1]
    return text.strip(),None

def parse(text):
    """Return mode, query, platform, page; None means another tool owns the request."""
    t=text.strip().replace("’","'")
    if not t: return None
    if len(t)>1000 or "\n" in t:
        return ("invalid","",None,1) if re.match(r"^/(?:giochi|games)(?:\s|$)",t,re.I) else None
    t=t.rstrip("?!").strip()
    if re.match(r"^/(?:giochi|games)(?:\s|$)",t,re.I):
        parts=re.split(r"\s*\|\s*",re.sub(r"^/(?:giochi|games)\s*","",t,flags=re.I))
        body=parts[0]; platform=None; page=1
        for part in parts[1:]:
            m=re.fullmatch(r"pagina\s+([1-9][0-9]{0,3})",part,re.I)
            if m: page=int(m[1])
            elif platform is None: platform=part
            else: return ("invalid","",None,1)
        if not body or db.norm(body) in ("aiuto","help"): return ("help","",None,1)
        m=re.fullmatch(r"(statistiche|stats|piattaforme|console|cerca|codice|id|lista|genere|lingua|mancanti)(?:\s+(.+))?",body,re.I)
        if m:
            mode=db.norm(m[1]);q=(m[2] or "").strip()
            if mode=="lista" and q and not platform: platform=q;q=""
            return ({"stats":"statistiche","console":"piattaforme"}.get(mode,mode),q,platform,page)
        return ("cerca",body,platform,page)
    if t.startswith("/"): return None
    t=re.sub(r"^(?:mi dici|mi sai dire|mi puoi dire|puoi dirmi|sai dirmi|dimmi)\s+(?:se\s+)?","",t,flags=re.I)
    if re.fullmatch(r"(?:quanti|quante) (?:video)?giochi (?:ho|possiedo)(?: in (?:tutto|totale))?",t,re.I):
        return ("total","",None,1)
    if re.fullmatch(r"(?:suddividi|raggruppa|elencami) (?:i miei|i) giochi per (?:console|piattaforma)",t,re.I):
        return ("statistiche","",None,1)
    # Personal platform inventory: never ask the language model to guess.
    personal=bool(re.search(r"\b(?:ho|possiedo|possiedo già|miei|mie|mia|mio)\b",t,re.I))
    collection=bool(re.search(r"\b(?:(?:video)?gioc(?:o|hi)|collezione|catalogo|ludoteca)\b",t,re.I))
    platform_words=bool(re.search(r"\b(?:piattaform[ae]|console|consolle|sistemi)\b",t,re.I))
    if personal and collection and platform_words:
        title_question=re.fullmatch(r"(?:su|per|in) (?:quali|che) (?:piattaforme|console|consolle|sistemi) (?:ho|possiedo) (?:il (?:video)?gioco) (.+)",t,re.I)
        if title_question: return ("cerca",title_question[1],None,1)
        if re.search(r"\b(?:per|suddividi|raggruppa)\s+(?:ogni\s+)?(?:piattaform[ae]|console|consolle)\b",t,re.I) and re.search(r"\b(?:quanti|conteggio|numero|suddividi|raggruppa)\b",t,re.I):
            return ("statistiche","",None,1)
        generic_games=r"(?:(?:tutti|alcuni)\s+)?(?:(?:i|dei|miei)\s+)?(?:miei\s+)?(?:video)?giochi"
        inventory=r"(?:(?:ho|possiedo)\s+"+generic_games+r"|"+generic_games+r"\s+(?:che\s+)?(?:ho|possiedo))"
        if re.fullmatch(r"(?:(?:elencami|mostrami|fammi vedere|quali sono|quali|quante|lista|elenco)\s+)?(?:tutt[ei]\s+)?(?:(?:le|i)\s+)?(?:mie\s+|miei\s+)?(?:piattaforme|console|consolle|sistemi)\s+(?:(?:su cui|sulle quali|in cui|per cui|per le quali|dove|con cui|con)\s+"+inventory+r"|dei miei (?:video)?giochi|della mia (?:collezione|ludoteca)|del mio catalogo)",t,re.I) or re.fullmatch(r"(?:su|per|in) (?:quali|quante|che) (?:piattaforme|console|consolle|sistemi) "+inventory,t,re.I):
            mode="platform_count" if re.search(r"\bquante\b",t,re.I) else "piattaforme"
            return (mode,"",None,1)
    m=re.fullmatch(r"(?:quanti|quante) (?:video)?giochi (?:ho|possiedo) (.+)",t,re.I)
    if m:
        rest,p=split_platform(" "+m[1])
        if p and not rest: return ("count","",p,1)
        lang=re.fullmatch(r"in (.+)",rest,re.I)
        if lang and db.norm(lang[1]) in LANGUAGES: return ("language_count",lang[1],p,1)
        if rest:
            genre=re.sub(r"^(?:di genere|di)\s+","",rest,flags=re.I)
            if db.norm(rest) in GENRES or db.norm(genre) in GENRES or db.norm(genre) in ("rpg","jrpg","fps","visual novel"):
                return ("genre_count",rest,p,1)
    m=re.fullmatch(r"(?:quali|che) (?:video)?giochi (?:ho|possiedo)(?: (.+))?",t,re.I)
    if m:
        rest,p=split_platform(" "+(m[1] or ""))
        if not rest: return ("lista","",p,1)
    m=re.fullmatch(r"(?:elencami|mostrami|fammi vedere|quali sono) (?:tutti )?(?:(?:i miei|i|tutti i) )?(?:video)?giochi(?: (.+))?",t,re.I)
    if m:
        rest,p=split_platform(" "+(m[1] or ""))
        if p and not rest: return ("lista","",p,1)
        if db.norm(rest) in GENRES or db.norm(rest) in ("rpg","jrpg","fps"): return ("genere",rest,p,1)
        lang=re.fullmatch(r"in (.+)",rest,re.I)
        if lang and db.norm(lang[1]) in LANGUAGES: return ("lingua",lang[1],p,1)
        if not rest and "miei" in db.norm(t): return ("lista","",None,1)
    m=re.fullmatch(r"(?:ce l'ho già|ce l'ho|ce lo ho|possiedo|ho (?:il gioco|il videogioco|già))\s+(.+)",t,re.I)
    if not m: m=re.fullmatch(r"(?:il gioco )?(.+?)\s*[,]?\s+(?:ce l'ho|lo possiedo)",t,re.I)
    if not m: m=re.fullmatch(r"(?:ho|c'è)\s+(.+?)\s+(?:nella mia collezione|nel mio catalogo)",t,re.I)
    if not m: m=re.fullmatch(r"che genere (?:è|ha) (?:il gioco )?(.+?)\s+(?:nella mia collezione|nel mio catalogo)",t,re.I)
    if m:
        q,p=split_platform(m[1]);return ("cerca",q.strip(' "'),p,1)
    m=re.fullmatch(r"ho\s+(.+)",t,re.I)
    if m:
        q,p=split_platform(m[1])
        if p and q: return ("cerca",q.strip(' "'),p,1)
    # Explicit personal catalogue questions not understood by the parser:
    # report the limitation instead of generating imaginary collection data.
    if personal and collection and re.search(r"\b(?:quali|quanti|quante|elencami|elenca|mostrami|lista|elenco|cerca|consigliami|che|quale|tutte|tutti)\b",t,re.I) and not re.match(r"^(?:come|perché|perche)\b",t,re.I):
        return ("unsupported","",None,1)
    return None

def describe(r):
    title=r["title_en"]
    if r["title_ja"] and db.norm(r["title_ja"])!=db.norm(title): title+=" / "+r["title_ja"]
    genre=r["legacy_genre"] or "non registrato"
    lang=r["legacy_languages"] or "non registrate"
    return f'ID {r["id"]} · {title} · {r["platform"]} · codice {r["code"]}\nGenere: {genre}; lingue: {lang}.'

def list_answer(records,count,page,heading):
    if count==0: return heading+" Nessuna voce corrispondente."
    if not records: return heading+f" {count} voci, ma la pagina richiesta è vuota."
    suffix=f"\nMostrati {len(records)} di {count} (pagina {page})."
    if page*PAGE_SIZE<count: suffix+=' Aggiungi "| pagina '+str(page+1)+'" al comando /giochi.'
    return heading+"\n\n"+"\n\n".join(describe(r) for r in records)+suffix+"\nGenere e lingue: dati importati, non verificati."

class GamesTool:
    def __init__(self,root=GAMES): self.root=Path(root)
    def intent(self,text):
        request=parse(text)
        if request is not None: return request
        # A bare question "Ho TITLE?" only routes when a known title matches exactly.
        m=re.fullmatch(r"(?:ho|che genere (?:è|ha) (?:il gioco )?|in che lingua (?:è|ho) (?:il gioco )?)\s+(.+?)\s*[?]?",text.strip(),re.I)
        if m and len(m[1])<=160:
            try:
                if db.search(self.root,m[1],"exact",limit=1)["count"] or (len(m[1])>=4 and db.search(self.root,m[1],"partial",limit=1)["count"]): return ("cerca",m[1],None,1)
            except (OSError,ValueError,sqlite3.Error): pass
        return None
    def route(self,text):
        request=self.intent(text)
        if request is None: return None
        return self.execute(request)
    def execute(self,request):
        mode,q,platform,page=request
        try:
            if mode=="help": return Result(HELP,"Guida catalogo",speech="La guida del catalogo è sullo schermo.")
            if mode=="invalid": raise ValueError("Comando non valido. Usa /giochi aiuto.")
            filters=platform_filter(platform) if platform else {}
            if mode=="unsupported":
                return Result("Non ho riconosciuto questa domanda sul tuo catalogo. Non posso inventare i dati. Usa /giochi aiuto o /giochi piattaforme.","Richiesta catalogo non riconosciuta",False)
            if mode in ("piattaforme","platform_count"):
                if q or platform or page!=1: raise ValueError("Usa /giochi piattaforme senza altri filtri.")
                platforms=db.stats(self.root)["platforms"]
                summary=f"Hai giochi su {len(platforms)} piattaforme o etichette del catalogo."
                answer=summary if mode=="platform_count" else summary+"\n"+", ".join(p["platform"] for p in platforms)+"."
                return Result(answer,"Piattaforme SQLite",speech=summary+(" L'elenco è sullo schermo." if mode=="piattaforme" else ""))
            if mode=="total":
                count=db.stats(self.root)["owned"]
                return Result(f"Hai {count} voci nel catalogo (edizioni possedute).","Conteggio SQLite",speech=f"Hai {count} giochi nel catalogo.")
            if mode=="statistiche" and not platform:
                s=db.stats(self.root)
                lines=[f"Hai {s['owned']} voci possedute nel catalogo (edizioni, non titoli unici)."]
                lines.extend(f"{p['platform']}: {p['count']}" for p in s["platforms"])
                lines.append(f"Genere mancante: {s['missing_genre']}; lingue mancanti: {s['missing_languages']}.")
                return Result("\n".join(lines),"Statistiche SQLite",speech=f"Hai {s['owned']} giochi nel catalogo. Il dettaglio delle piattaforme è sullo schermo.")
            if mode in ("cerca","codice","id"):
                if not q: raise ValueError("Specifica titolo, codice o ID.")
                if mode=="id" and not re.fullmatch(r"[1-9][0-9]{0,17}",q): raise ValueError("ID non valido.")
                kind={"cerca":"exact","codice":"code","id":"id"}[mode]
                r=db.search(self.root,q,kind,**filters,limit=PAGE_SIZE,offset=(page-1)*PAGE_SIZE)
                exact=bool(r["count"])
                if not exact and mode=="cerca":
                    r=db.search(self.root,q,"partial",**filters,limit=PAGE_SIZE,offset=(page-1)*PAGE_SIZE)
                h=f"CE L'HAI — {r['count']} edizioni corrispondenti." if exact else f"Possibili corrispondenze: {r['count']}. Titolo non identificato con certezza." if r["count"] else "NON RISULTA nel catalogo per questa ricerca. Verifica titolo, codice o piattaforma."
                return Result(list_answer(r["records"],r["count"],page,h) if r["count"] else h,"Ricerca SQLite",speech=h+" Il dettaglio è sullo schermo." if r["count"]>1 else None)
            if mode not in ("lista","count","statistiche","genere","genre_count","lingua","language_count","mancanti"):
                raise ValueError("Comando non riconosciuto.")
            with db.connect(self.root) as con:
                sql="SELECT v.* FROM v_owned v JOIN collection_items i ON i.id=v.id WHERE 1=1"; params=[]
                if "family" in filters: sql+=" AND v.family=?";params.append(filters["family"])
                if "platform" in filters:
                    p=con.execute("SELECT platform_id FROM platform_aliases WHERE alias_norm=?",(db.norm(filters["platform"]),)).fetchone()
                    if not p: raise ValueError("Piattaforma non disponibile.")
                    sql+=" AND i.platform_id=?";params.append(p[0])
                rows=[dict(r) for r in con.execute(sql+" ORDER BY v.id",params)]
            if mode in ("genere","genre_count"):
                if not q: raise ValueError("Specifica il genere.")
                key=GENRES.get(db.norm(q),db.norm(q))
                rows=[r for r in rows if key in db.norm(r["legacy_genre"])]
            if mode in ("lingua","language_count"):
                key=db.norm(q); tokens=LANGUAGES.get(key)
                if not tokens:
                    tokens=next((v for v in LANGUAGES.values() if key in v),None)
                if not tokens: raise ValueError("Lingua non riconosciuta. Usa italiano, inglese, giapponese, francese, tedesco o spagnolo.")
                rows=[r for r in rows if tokens.intersection(re.findall(r"[a-z]+",db.norm(r["legacy_languages"])))]
            if mode=="mancanti":
                key={"genere":"legacy_genre","lingua":"legacy_languages","lingue":"legacy_languages"}.get(db.norm(q))
                if not key: raise ValueError("Usa /giochi mancanti genere oppure /giochi mancanti lingua.")
                rows=[r for r in rows if not (r[key] or "").strip()]
            count=len(rows); label=f" per {platform}" if platform else ""
            heading=f"{count} voci possedute{label}"+(f" con filtro {q}" if q else "")+"."
            if mode in ("count","statistiche","genre_count","language_count"): return Result(heading,"Conteggio SQLite")
            return Result(list_answer(rows[(page-1)*PAGE_SIZE:page*PAGE_SIZE],count,page,heading),"Elenco SQLite",speech=heading+" L’elenco è sullo schermo." if count>1 else None)
        except FileNotFoundError: return Result("Archivio videogiochi non disponibile sul Mac. Nessuna risposta inventata.","Database assente",False)
        except ValueError as e: return Result(str(e),"Richiesta non valida",False)
        except (OSError,sqlite3.Error): return Result("Archivio videogiochi non leggibile. Verifica con python yuki_games.py verify.","Errore SQLite",False)
