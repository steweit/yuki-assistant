"""Deterministic, local, read-only collection queries. Never invoke an LLM."""
from dataclasses import dataclass
from pathlib import Path
import re
import sqlite3
from agents import games_db as db
from app.paths import GAMES
from agents import games_metadata as metadata
from config.settings import games_review_path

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
/giochi info TITOLO
/giochi serie NOME
/giochi lista PS2
/giochi genere RPG
/giochi lingua giapponese
/giochi mancanti genere
/giochi mancanti lingua
Aggiungi " | PS2-J" per una piattaforma esatta, oppure " | PS2" per la famiglia PS2. Per altre pagine aggiungi " | pagina 2".
Comandi vocali consigliati: "Ho il gioco TITOLO?", "Possiedo il gioco TITOLO?", "Tra i miei giochi c'è TITOLO?". Puoi anche chiedere: "Possiedo Final Fantasy 10?", "Tra i miei giochi c'è Final Fantasy X?", "Quanti giochi ho per PS2?", "Elencami i miei giochi di ruolo"."""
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

def natural_question(t):
    t=t.strip().replace("’","'").rstrip(".?!").strip()
    t=re.sub(r"^(?:quello che ti sto chiedendo [èe] (?:se\s+)?|(?:vorrei sapere|voglio sapere|ti chiedo|mi dici|mi sai dire|mi puoi dire|puoi dirmi|sai dirmi|dimmi) (?:se\s+)?)", "", t, flags=re.I)
    return re.sub(r"^io\s+(?=(?:ho|o|possiedo)\b)", "", t, flags=re.I)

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
        m=re.fullmatch(r"(statistiche|stats|piattaforme|console|cerca|codice|id|info|serie|lista|genere|lingua|mancanti)(?:\s+(.+))?",body,re.I)
        if m:
            mode=db.norm(m[1]);q=(m[2] or "").strip()
            if mode=="lista" and q and not platform: platform=q;q=""
            return ({"stats":"statistiche","console":"piattaforme"}.get(mode,mode),q,platform,page)
        return ("cerca",body,platform,page)
    if t.startswith("/"): return None
    t=natural_question(t)
    # Three stable possession commands, evaluated before any other routing.
    # O/Oh are transcription variants of Ho, not new intent categories.
    fixed=re.fullmatch(r"(?:ho|o|oh|possiedo)\s+il\s+(?:video)?gioco\s+(.+)|tra\s+i\s+miei\s+giochi\s+c[' ]?[èe]\s+(.+)",t,re.I)
    if fixed:
        q,p=split_platform(fixed[1] or fixed[2])
        return ("cerca",q.strip(' "'),p,1)
    if re.fullmatch(r"(?:quanti|quante) (?:video)?giochi (?:ho|possiedo)(?: in (?:tutto|totale))?",t,re.I):
        return ("total","",None,1)
    if re.fullmatch(r"(?:suddividi|raggruppa|elencami) (?:i miei|i) giochi per (?:console|piattaforma)",t,re.I):
        return ("statistiche","",None,1)
    # Specific personal series requests; no inference from arbitrary titles.
    m=re.fullmatch(r"(?:quali giochi della serie|elencami i miei giochi della serie) (.+?) (?:ho|possiedo)(?: (.+))?",t,re.I)
    if m:
        q,p=split_platform(m[1]+(" "+m[2] if m[2] else ""))
        if q: return ("serie",q,p,1)
    m=re.fullmatch(r"(quali|quanti) (.+?) (?:ho|possiedo)(?: (.+))?",t,re.I)
    if m:
        q,p=split_platform(m[2]+(" "+m[3] if m[3] else ""))
        if db.norm(q) in GENRES or db.norm(q) in ("rpg","jrpg","fps"):
            return ("genere" if m[1].casefold()=="quali" else "genre_count",q,p,1)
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
                return ("genre_count",genre,p,1)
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
    m=re.fullmatch(r"(?:ce l'ho già|ce l'ho|ce lo ho|possiedo|ho (?:il gioco|il videogioco|già)|o (?:il gioco|il videogioco))\s+(.+)",t,re.I)
    if not m: m=re.fullmatch(r"(?:il gioco )?(.+?)\s*[,]?\s+(?:ce l'ho|lo possiedo)",t,re.I)
    if not m: m=re.fullmatch(r"(?:ho|c'è)\s+(.+?)\s+(?:nella mia collezione|nel mio catalogo)",t,re.I)
    if not m: m=re.fullmatch(r"che genere (?:è|ha) (?:il gioco )?(.+?)\s+(?:nella mia collezione|nel mio catalogo)",t,re.I)
    if not m: m=re.fullmatch(r"(?:tra (?:i )?miei (?:video)?giochi|nella mia collezione|nel mio catalogo)\s+c[' ]?[èe]\s+(.+)",t,re.I)
    if m:
        title=re.sub(r"^(?:già\s+)?(?:il (?:video)?gioco\s+)?","",m[1],flags=re.I)
        q,p=split_platform(title);return ("cerca",q.strip(' "'),p,1)
    m=re.fullmatch(r"(?:ho|o)\s+(.+)",t,re.I)
    if m:
        q,p=split_platform(m[1])
        if p and q: return ("cerca",q.strip(' "'),p,1)
    # Explicit personal catalogue questions not understood by the parser:
    # report the limitation instead of generating imaginary collection data.
    if personal and collection and re.search(r"\b(?:quali|quanti|quante|elencami|elenca|mostrami|lista|elenco|cerca|consigliami|che|quale|tutte|tutti)\b",t,re.I) and not re.match(r"^(?:come|perché|perche)\b",t,re.I):
        return ("unsupported","",None,1)
    return None

# Known equivalents only, no genre taxonomy or inference of audio/text.
LANG_NAMES = {"giapponese": {"japanese", "giapponese"}, "inglese": {"english", "inglese"},
              "italiano": {"italian", "italiano"}, "francese": {"french", "francese"},
              "tedesco": {"german", "tedesco"}, "spagnolo": {"spanish", "spagnolo"}}

def language_keys(values):
    # Only explicit language labels/codes. An ambiguous sentence (e.g. "not
    # Japanese") is not interpreted as evidence that Japanese is available.
    parts=[part.strip() for value in values for part in re.split(r"[,;/|+\-]",db.norm(value))]
    vocabulary=set().union(*(codes | LANG_NAMES[name] for name,codes in LANGUAGES.items()))
    if not parts or any(part not in vocabulary for part in parts):
        return set()
    return set().union(*(codes for name,codes in LANGUAGES.items()
                         if set(parts).intersection(codes | LANG_NAMES[name])))

def genre_keys(values):
    labels = set()
    for value in values:
        for label in re.split(r"[,;/|]", db.norm(value)):
            label = label.strip()
            if not label: continue
            label = GENRES.get(label,label)
            labels.add(label)
            for known in set(GENRES.values()) | {"jrpg","fps"}:
                if re.search(r"(?<!\w)"+re.escape(known)+r"(?!\w)",label):
                    labels.add(known)
            if (re.search(r"(?<![a-z])(?:j|a|s|t)?rpg(?![a-z])",label)
                    or re.search(r"\brole[ -]playing\b",label)):
                labels.add("rpg")
    return labels

def describe(r, snapshot=None, detailed=False, pending=False):
    title=r["title_en"] or r["title_ja"] or "Titolo non registrato"
    if r["title_ja"] and db.norm(r["title_ja"])!=db.norm(title): title+=" / "+r["title_ja"]
    genre=r["legacy_genre"] or "non registrato"
    lang=r["legacy_languages"] or "non registrate"
    lines=[f'ID {r["id"]} · {title} · {r["platform"]} · codice {r["code"]}',
           f'Genere: {genre}; lingue: {lang}. (originali non verificati)']
    if snapshot and snapshot.status=="ready":
        fields=snapshot.effective.get(r["id"],{})
        keys=metadata.FIELDS if detailed else SUMMARY_FIELDS
        for key in keys:
            if key in fields:
                v=fields[key]
                lines.append(f"{metadata.FIELDS[key]}: {v.text} (approvato: {v.source}).")
        if detailed and not fields:
            lines.append("Nessun metadato approvato disponibile.")
        if pending:
            hypotheses=snapshot.pending.get(r["id"],{})
            if hypotheses:
                lines.append("IPOTESI NON CONFERMATA — non utilizzata nei filtri:")
                lines.extend(f"{metadata.FIELDS[k]}: {v.text} ({v.source})." for k,v in hypotheses.items())
    return "\n".join(lines)

def list_answer(records,count,page,heading,snapshot=None,detailed=False,pending=False):
    if count==0: answer=heading+" Nessuna voce corrispondente."
    elif not records: answer=heading+f" {count} "+("voce" if count==1 else "voci")+", ma la pagina richiesta è vuota."
    else:
        suffix=f"\nMostrati {len(records)} di {count} (pagina {page})."
        if page*PAGE_SIZE<count: suffix+=' Aggiungi "| pagina '+str(page+1)+'" al comando /giochi.'
        answer=heading+"\n\n"+"\n\n".join(describe(r,snapshot,detailed,pending) for r in records)+suffix
    return answer

SUMMARY_FIELDS = ("genre", "language", "franchise")

def with_notice(answer, notice):
    return answer+("\n"+notice if notice else "")

def singular_speech(record, snapshot):
    title = record["title_en"] or record["title_ja"] or "Il gioco"
    title = " ".join(title.split())
    platform = " ".join(record["platform"].split())
    genre = snapshot.get(record["id"], "genre")
    if genre:
        genre_text = " ".join(genre.text.split())
        qualifier = "Genere approvato"
    else:
        genre_text = " ".join((record["legacy_genre"] or "").split())
        qualifier = "Genere dai dati originali, non verificato"
    # Keep speech concise, even for unusually long free-text genre fields.
    extra = f" {qualifier}: {genre_text}." if genre_text and len(genre_text) <= 160 else ""
    return f"Sì, hai {title} per {platform}.{extra} Il dettaglio è sullo schermo."

_DEFAULT=object()

class GamesTool:
    def __init__(self,root=GAMES,*,review_path=_DEFAULT):
        self.root=Path(root)
        # Custom fixture/archive roots never accidentally inherit the personal review.
        self.review_path=(games_review_path() if self.root==Path(GAMES) else None) if review_path is _DEFAULT else review_path

    def snapshot(self, *, pending=False):
        return metadata.load(self.root,self.review_path,include_pending=pending)

    def intent(self,text):
        request=parse(text)
        if request is not None: return request
        # Bare Ho/O questions route only with evidence from the local library.
        # The ASR may omit H and append a full stop.
        if len(text)>1000 or "\n" in text or text.strip().startswith("/"): return None
        t=natural_question(text)
        m=re.fullmatch(r"(?:ho|o|che genere (?:è|ha) (?:il gioco )?|in che lingua (?:è|ho) (?:il gioco )?)\s+(.+)",t,re.I)
        if m and len(m[1])<=160:
            q,p=split_platform(m[1])
            try:
                filters=platform_filter(p) if p else {}
                def match(aliases=None):
                    r=db.search(self.root,q,"best",limit=1,extra_aliases=aliases,**filters)
                    return r["count"] and (r["mode"] in ("exact","equivalent") or len(db.norm_title(q))>=4)
                if match() or (self.review_path is not None and match(self.snapshot().aliases())):
                    return ("cerca",q,p,1)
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
                summary=f"Hai giochi su {len(platforms)} "+("piattaforma o etichetta" if len(platforms)==1 else "piattaforme o etichette")+" del catalogo."
                answer=summary if mode=="platform_count" else summary+"\n"+", ".join(p["platform"] for p in platforms)+"."
                return Result(answer,"Piattaforme SQLite",speech=summary+(" L'elenco è sullo schermo." if mode=="piattaforme" else ""))
            if mode=="total":
                count=db.stats(self.root)["owned"]
                return Result(f"Hai {count} "+("voce" if count==1 else "voci")+" nel catalogo (edizioni possedute).","Conteggio SQLite",speech=f"Hai {count} "+("gioco" if count==1 else "giochi")+" nel catalogo.")
            if mode=="statistiche" and not platform:
                s=db.stats(self.root)
                lines=[f"Hai {s['owned']} "+("voce posseduta" if s["owned"]==1 else "voci possedute")+" nel catalogo (edizioni, non titoli unici)."]
                lines.extend(f"{p['platform']}: {p['count']}" for p in s["platforms"])
                lines.append(f"Genere mancante: {s['missing_genre']}; lingue mancanti: {s['missing_languages']} (dati originali).")
                return Result("\n".join(lines),"Statistiche SQLite",speech=f"Hai {s['owned']} giochi nel catalogo. Il dettaglio delle piattaforme è sullo schermo.")
            if mode in ("cerca","codice","id","info"):
                if not q: raise ValueError("Specifica titolo, codice o ID.")
                if mode=="id" and not re.fullmatch(r"[1-9][0-9]{0,17}",q): raise ValueError("ID non valido.")
                snap=self.snapshot(pending=mode in ("id","info"))
                kind={"cerca":"best","info":"best","codice":"code","id":"id"}[mode]
                aliases=snap.aliases()
                r=db.search(self.root,q,kind,**filters,limit=PAGE_SIZE,offset=(page-1)*PAGE_SIZE,extra_aliases=aliases)
                exact=bool(r["count"]) and r["mode"] in ("exact","equivalent","code","id")
                h=(f"CE L'HAI — {r['count']} "+("edizione corrispondente." if r["count"]==1 else "edizioni corrispondenti.")) if exact else f"Possibili corrispondenze: {r['count']}. Titolo non identificato con certezza." if r["count"] else "NON RISULTA nel catalogo per questa ricerca. Verifica titolo, codice o piattaforma."
                if r["mode"]=="fuzzy":
                    h="Possibili corrispondenze: "+str(r["count"])+". Titolo simile, non confermato. Intendevi uno di questi giochi?"
                unique=exact and r["count"]==1
                if mode=="info" and r["count"] and not unique:
                    h+=" Specifica l'ID con /giochi id NUMERO."
                answer=list_answer(r["records"],r["count"],page,h,snap,unique,unique and mode in ("id","info")) if r["count"] else h
                notice=snap.notice_for(([row["id"] for row in r["records"]], None if unique else SUMMARY_FIELDS))
                speech=singular_speech(r["records"][0],snap) if unique and r["records"] else (
                    h+" Il dettaglio è sullo schermo." if r["count"] else h)
                if exact and r["count"]>1 and r["records"]:
                    platforms=r["platform_counts"]
                    labels=[p if n==1 else f"{p} ({n} edizioni)" for p,n in platforms.items()]
                    label="; ".join(labels)
                    heading=f"Sì, hai {q}." if mode in ("cerca","info") else "Sì, ci sono edizioni corrispondenti."
                    speech=f"{heading} {r['count']} edizioni su {len(platforms)} "+("piattaforma" if len(platforms)==1 else "piattaforme o varianti")+f": {label}. Le singole versioni sono sullo schermo."
                if r["mode"]=="fuzzy" and r["count"]==1 and r["records"]:
                    candidate=r["records"][0]
                    speech=f"Intendevi {candidate['title_en'] or candidate['title_ja']} per {candidate['platform']}? Il titolo non è confermato."
                if snap.notice:  # Archive-level fallback remains audible.
                    speech+=" "+snap.notice
                return Result(with_notice(answer,notice),"Ricerca SQLite",speech=speech)
            if mode not in ("lista","count","statistiche","genere","genre_count","lingua","language_count","mancanti","serie"):
                raise ValueError("Comando non riconosciuto.")
            with db.connect(self.root) as con:
                sql="SELECT v.* FROM v_owned v JOIN collection_items i ON i.id=v.id WHERE 1=1"; params=[]
                if "family" in filters: sql+=" AND v.family=?";params.append(filters["family"])
                if "platform" in filters:
                    p=con.execute("SELECT platform_id FROM platform_aliases WHERE alias_norm=?",(db.norm(filters["platform"]),)).fetchone()
                    if not p: raise ValueError("Piattaforma non disponibile.")
                    sql+=" AND i.platform_id=?";params.append(p[0])
                rows=[dict(r) for r in con.execute(sql+" ORDER BY v.id",params)]
            snap=self.snapshot() if mode in ("lista","genere","genre_count","lingua","language_count","serie") else metadata.Snapshot("disabled")
            breakdown=""
            candidate_ids=[row["id"] for row in rows]
            filter_fields=()
            if mode in ("genere","genre_count"):
                filter_fields=("genre",)
                if not q: raise ValueError("Specifica il genere.")
                key=GENRES.get(db.norm(q),db.norm(q))
                selected=[]; approved=legacy=0
                for r in rows:
                    val=snap.get(r["id"],"genre")
                    if val:
                        if key in genre_keys(val.values):
                            selected.append(r); approved+=1
                    elif key in db.norm(r["legacy_genre"]):
                        selected.append(r); legacy+=1
                rows=selected
                if snap.status!="disabled":
                    breakdown=f" Approvati: {approved}; originali non verificati: {legacy}."
            if mode in ("lingua","language_count"):
                filter_fields=("language",)
                key=db.norm(q); tokens=LANGUAGES.get(key)
                if not tokens:
                    tokens=next((v for v in LANGUAGES.values() if key in v),None)
                if not tokens: raise ValueError("Lingua non riconosciuta. Usa italiano, inglese, giapponese, francese, tedesco o spagnolo.")
                selected=[]; approved=legacy=0
                for r in rows:
                    val=snap.get(r["id"],"language")
                    known=language_keys(val.values) if val else set()
                    if known:
                        if tokens.intersection(known):
                            selected.append(r); approved+=1
                    elif tokens.intersection(re.findall(r"[a-z]+",db.norm(r["legacy_languages"]))):
                        selected.append(r); legacy+=1
                rows=selected
                if snap.status!="disabled":
                    breakdown=f" Approvati: {approved}; originali non verificati: {legacy}. Ambito testo/audio non dedotto."
            if mode=="serie":
                filter_fields=("franchise",)
                if not q: raise ValueError("Specifica il nome della serie.")
                if snap.status!="ready":
                    return Result("Serie non verificabile: archivio metadati non disponibile o non configurato.","Serie SQLite",False)
                coverage=sum(snap.get(r["id"],"franchise") is not None for r in rows)
                total=len(rows)
                rows=[r for r in rows if (v:=snap.get(r["id"],"franchise")) and db.norm(q) in {db.norm(x) for x in v.values}]
                breakdown=f" Copertura franchise approvato: {coverage}/{total}; elenco potenzialmente incompleto."
            if mode=="mancanti":
                key={"genere":"legacy_genre","lingua":"legacy_languages","lingue":"legacy_languages"}.get(db.norm(q))
                if not key: raise ValueError("Usa /giochi mancanti genere oppure /giochi mancanti lingua.")
                rows=[r for r in rows if not (r[key] or "").strip()]
                breakdown=" Mancanti nei dati originali."
            count=len(rows); label=f" per {platform}" if platform else ""
            heading=f"{count} "+("voce posseduta" if count==1 else "voci possedute")+label+(f" con filtro {q}" if q else "")+"."+breakdown
            selection=(candidate_ids,filter_fields)
            if mode in ("count","statistiche","genre_count","language_count"):
                notice=snap.notice_for(selection)
                return Result(with_notice(heading,notice),"Conteggio SQLite",speech=heading+(" "+snap.notice if snap.notice else ""))
            visible=rows[(page-1)*PAGE_SIZE:page*PAGE_SIZE]
            notice=snap.notice_for(selection,([row["id"] for row in visible],SUMMARY_FIELDS))
            speech=heading+" L’elenco è sullo schermo." if count else heading
            if snap.notice:
                speech+=" "+snap.notice
            return Result(with_notice(list_answer(visible,count,page,heading,snap),notice),"Elenco SQLite",speech=speech)
        except FileNotFoundError: return Result("Archivio videogiochi non disponibile sul Mac. Nessuna risposta inventata.","Database assente",False)
        except ValueError as e: return Result(str(e),"Richiesta non valida",False)
        except (OSError,sqlite3.Error): return Result("Archivio videogiochi non leggibile. Verifica con python yuki_games.py verify.","Errore SQLite",False)
