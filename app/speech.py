"""Language routing and validated per-session speech settings; no network or LLM."""
import re
import math

VOICES = {"it": ("if_sara", "im_nicola"), "en": ("af_heart", "bf_emma"),
          "ja": ("jf_alpha", "jf_gongitsune", "jm_kumo")}
DEFAULTS = {k: {"voice": v[0], "speed": 1.0} for k,v in VOICES.items()}
LANG_CODES = {"it":"i","en":"a","ja":"j"}
def language_code(lang,voice):
    return "b" if lang=="en" and voice.startswith("b") else LANG_CODES[lang]
def settings(value):
    if not isinstance(value,dict) or set(value)!=set(VOICES): raise ValueError("Configurazione voce non valida")
    result={}
    for lang,opts in value.items():
        if not isinstance(opts,dict) or set(opts)!={"voice","speed"} or opts["voice"] not in VOICES[lang]: raise ValueError("Voce non valida")
        speed=opts["speed"]
        if type(speed) not in (int,float) or not math.isfinite(speed) or not 0.65<=speed<=1.35: raise ValueError("Velocità non valida")
        result[lang]={"voice":opts["voice"],"speed":float(speed)}
    return result

CJK=r"\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\u3005-\u3007\u31f0-\u31ff\uff66-\uff9f\U00020000-\U0002fa1f"
JAPANESE=re.compile(r"["+CJK+r"]+["+CJK+r"、。！？・「」『』ー]*")
TAG=re.compile(r"\[(en|it|ja)\](.*?)\[/\1\]",re.I|re.S)
WORD=re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+(?:['’][A-Za-zÀ-ÖØ-öø-ÿ]+)?")
# High-confidence English terms, plus markers for clauses. This is intentionally
# conservative; ambiguous names and words can be forced with language tags.
EN=set("""steam switch playstation xbox gameboy gamecube gamegear rockstar
 microsoft apple windows linux macbook github chatgpt openai control center
 browser streaming reasoning token prompt software hardware cloud gaming game games
 download upload backup online offline password username server network keyboard
 mouse controller final fantasy dragon quest legend zelda resident evil silent hill
 metal gear solid dark souls trails sky star ocean kingdom hearts last story
 persona remake reload birth sleep dream drop distance world adventure action
 english hello goodbye good morning night thank thanks please welcome today
 tomorrow yesterday newspaper book books school teacher student house home water
 coffee food cat dog time date name language hello world how what where when
 why which who you your yours we our ours they their them he she it its this
 that these those are were have has had will would could should do does did
 not no yes can cannot with from into out about for and or the of on in
 my me is a an to be been being was very much many more most less small big
 great nice new old first second third ready stop start search results
 unknown synthetic title test deluxe edition editions""".split())
# Ambiguous short tokens are not sufficient for a switch in mixed text.
AMBIG=set("a an in on no me my it is test persona final action quest title note time".split())
IT=set("""il lo la i gli le un uno una del della dello dei delle degli al alla
 alle ai agli nel nella nei nelle per da di che e ed è sono sei siamo essere
 ho hai ha hanno aveva come cosa quando dove perché perché quale quali quanto
 quanti quante questo questa questi queste quello quella quelli quelle mio mia
 tuoi tue tuo tua loro noi voi io tu lui lei non sì si ma anche oppure se
 su con tra fra qui qua oggi domani ieri buona buon giorno grazie ciao
 significa significato italiano inglese giapponese parola parole frase frasi
 giochi gioco console piattaforma piattaforme possedute posseduto edizione
 edizioni catalogo ricerca risultati risultato trovato trovati visualizzare
 elenco pagina testo voce risposta sintetica esempio usare usa modalità
 scegli disponibile dati codice genere lingue lingua registrato mancanti
 leggi lettura caratteri carattere cinese traduzione tradurre nome si
 trova molto molto bene più meno sono posso puoi può voglio vuoi
 mac gioco fare farti fatto faremo quello funziona sara yuki roma italia tokyo""".split())
def _latin(text, dictionary=None):
    words=list(WORD.finditer(text))
    if not words: return [("it",text)] if text.strip() else []
    flags=[]
    for m in words:
        w=m.group().casefold()
        # Dictionary evidence is used for capitalised words only, not for all
        # vocabulary that overlaps with Italian.
        known=w in EN and w not in AMBIG and w not in IT
        proper=bool(dictionary is not None and m.group()[0].isupper() and len(w)>=4 and w not in IT and w in dictionary)
        flags.append(known or proper)
    italian=sum(m.group().casefold() in IT for m in words)
    anchors=sum(m.group().casefold() in EN and m.group().casefold() not in IT|AMBIG for m in words)
    # Whole English sentence, unless strong Italian evidence.
    if len(words)>=3 and anchors>=2 and italian==0: return [("en",text)]
    # Resolve a title's ambiguous first word only beside an English anchor.
    for i in range(len(words)-1):
        if flags[i+1] and words[i].group().casefold() in {"final","action","test","quest","title","persona"} and not text[words[i].end():words[i+1].start()].strip():
            flags[i]=True
    # Include ambiguous connectors only between adjacent English words.
    for i in range(1,len(words)-1):
        if flags[i-1] and flags[i+1] and words[i].group().casefold() in EN: flags[i]=True
    out=[]; pos=0
    for i,m in enumerate(words):
        if not flags[i]: continue
        if pos<m.start(): out.append(("it",text[pos:m.start()]))
        out.append(("en",m.group()));pos=m.end()
        if i+1<len(words) and flags[i+1] and not text[pos:words[i+1].start()].strip():
            out.append(("en",text[pos:words[i+1].start()]));pos=words[i+1].start()
    if pos<len(text): out.append(("it",text[pos:]))
    return out or [("it",text)]

def _automatic(text,dictionary):
    pos=0; out=[]
    for match in JAPANESE.finditer(text):
        out.extend(_latin(text[pos:match.start()],dictionary))
        out.append(("ja",match.group()));pos=match.end()
    out.extend(_latin(text[pos:],dictionary))
    return out

def segments(text,dictionary=None):
    # Explicit tags are useful for short words, homographs, and language exercises.
    # Japanese script defaults to Japanese, not Chinese, in this assistant.
    pos=0; pieces=[]
    for match in TAG.finditer(text):
        pieces.extend(_automatic(text[pos:match.start()],dictionary))
        pieces.append((match[1].lower(),match[2]));pos=match.end()
    pieces.extend(_automatic(text[pos:],dictionary))
    merged=[]
    for lang,s in pieces:
        if not s: continue
        if not re.search(r"\w",s) and merged:
            old,t=merged.pop();merged.append((old,t+s))
        elif merged and merged[-1][0]==lang:
            old,t=merged.pop();merged.append((old,t+s))
        elif s.strip(): merged.append((lang,s))
    return [(lang,s.strip()) for lang,s in merged if re.search(r"\w",s)]
