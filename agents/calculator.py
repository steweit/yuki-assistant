"""Small deterministic Italian calculator, no eval, network or LLM."""
import ast
import re
from dataclasses import dataclass
from fractions import Fraction


class CalcError(ValueError):
    pass


@dataclass
class Result:
    answer: str
    detail: str


ONES = "zero uno due tre quattro cinque sei sette otto nove dieci undici dodici tredici quattordici quindici sedici diciassette diciotto diciannove".split()
TENS = {20:"venti",30:"trenta",40:"quaranta",50:"cinquanta",60:"sessanta",70:"settanta",80:"ottanta",90:"novanta"}
WORDS = {w:i for i,w in enumerate(ONES)}
for n, w in TENS.items():
    WORDS[w] = n
    for j in range(1,10):
        WORDS[(w[:-1] if j in (1,8) else w)+ONES[j]] = n+j
for w,n in list(WORDS.items()):
    if w.endswith("tre"):
        WORDS[w[:-3]+"tré"] = n
BASES = dict(WORDS)
for h in range(1,10):
    head = ("" if h==1 else ONES[h])+"cento"
    WORDS[head] = h*100
    for rest,n in BASES.items():
        if n>0 and rest not in ("un","una"):
            WORDS[(head[:-1] if rest.startswith("ott") else head)+rest] = 100*h+n
WORDS["mille"] = 1000
BASES = dict(WORDS)
ORDINAL = {"seconda":"2","terza":"3","quarta":"4","quinta":"5","sesta":"6","settima":"7","ottava":"8","nona":"9","decima":"10","secondo":"2","terzo":"3","quarto":"4","quinto":"5","sesto":"6","settimo":"7","ottavo":"8","nono":"9","decimo":"10"}


def word_number(w):
    if w in WORDS:
        return WORDS[w]
    if w.startswith("mille") and w[5:] in BASES and 0<BASES[w[5:]]<1000:
        return 1000+BASES[w[5:]]
    if "mila" in w:
        a,b = w.split("mila",1)
        if a in BASES and 2<=BASES[a]<1000 and (not b or b in BASES and BASES[b]<1000):
            return 1000*BASES[a]+(BASES[b] if b else 0)
    return None


def normalize(s):
    s=s.lower().replace("’","'").replace("−","-").replace("×","*").replace("÷","/").replace("–","-")
    s=re.sub(r"\b(elevat[oa] (?:alla|al|a))\s+(\w+)\b",lambda m:m[1]+" "+ORDINAL.get(m[2],m[2]),s)
    # Only complete numeric words, not substrings of ordinary prose.
    s=re.sub(r"\b[a-zàèéìòù]+\b",lambda m:str(word_number(m[0])) if word_number(m[0]) is not None else m[0],s)
    s=re.sub(r"\b(\d+)\s+virgola\s+((?:\d+\s+)*\d+)\b",lambda m:m[1]+","+re.sub(r"\s+","",m[2]),s)
    return re.sub(r"\s+"," ",s).strip()


# 'per cento' must be replaced before converting 'cento' to 100;
# a spoken multiplication 'per 100' is never silently interpreted as percent.
def prepare(s):
    s=re.sub(r"\bper\s+cento\b(?=\s+di\b)|\bpercento\b","%",s,flags=re.I)
    if re.match(r"\s*(?:aumenta|diminuisci|riduci)\b",s,re.I):
        s=re.sub(r"\bper\s+cento\b","%",s,flags=re.I)
    return normalize(s)


NUMBER = r"(?:\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[,.]\d+)?)"


def number(s):
    if not re.fullmatch(r"[+-]?"+NUMBER,s):
        raise CalcError("Numero non riconosciuto.")
    if len(s)>60:
        raise CalcError("Numero troppo lungo.")
    if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+(?:,\d+)?",s):
        s=s.replace(".","")
    return Fraction(s.replace(",","."))


def format_value(x):
    """Exact decimal when terminating; otherwise explicitly approximate."""
    sign="-" if x<0 else ""
    x=abs(x)
    n,d=x.numerator,x.denominator
    whole,rem=divmod(n,d)
    digits=[]
    for _ in range(12):
        if not rem: break
        digit,rem=divmod(rem*10,d)
        digits.append(str(digit))
    if not rem:
        return sign+str(whole)+(","+"".join(digits) if digits else ""),False
    # Round to 12 decimal places, using integer arithmetic, never binary floats.
    scale=10**12
    a,b=divmod(n*scale,d)
    if 2*b>=d: a+=1
    w,f=divmod(a,scale)
    return sign+str(w)+(","+f"{f:012}".rstrip("0") if f else ""),True


def display(x):
    v,approx=format_value(x)
    return ("circa " if approx else "")+v


def checked(x):
    if x.numerator.bit_length()>4096 or x.denominator.bit_length()>4096:
        raise CalcError("Risultato troppo grande per questa calcolatrice.")
    return x


def expression(s):
    s=s.strip()
    if len(s)>500: raise CalcError("Calcolo troppo lungo.")
    replacements=[
        (r"\b(?:apri|aperta)\s+parentesi\b","("),
        (r"\b(?:chiudi|chiusa)\s+parentesi\b",")"),
        (r"\b(?:elevat[oa] (?:alla|al|a)|alla potenza di)\b","**"),
        (r"\b(?:moltiplicat[oa] per|per)\b","*"),
        (r"\b(?:divis[oa] per|diviso)\b","/"),
        (r"\bpi[uù]\b","+"),(r"\bmeno\b","-"),
        (r"(?<=\d)\s*x\s*(?=\d)","*"),
    ]
    for pattern,value in replacements:
        s=re.sub(pattern,value,s)
    s=s.replace("^","**").strip()
    if not re.fullmatch(r"[\d.,+*/()\s-]+",s) or "//" in s:
        raise CalcError("Espressione non riconosciuta. Usa numeri, parentesi e operatori.")
    values={}
    def substitute(m):
        key="n"+str(len(values))
        values[key]=number(m[0])
        return key
    parsed=re.sub(NUMBER,substitute,s)
    try: tree=ast.parse(parsed.strip(),mode="eval")
    except (SyntaxError,ValueError) as exc: raise CalcError("Espressione ambigua o incompleta.") from exc
    if sum(1 for _ in ast.walk(tree))>180:
        raise CalcError("Espressione troppo complessa.")
    def compute(node):
        if isinstance(node,ast.Name) and node.id in values: return values[node.id]
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
            v=compute(node.operand)
            return v if isinstance(node.op,ast.UAdd) else -v
        if isinstance(node,ast.BinOp):
            a,b=compute(node.left),compute(node.right)
            if isinstance(node.op,ast.Add): return checked(a+b)
            if isinstance(node.op,ast.Sub): return checked(a-b)
            if isinstance(node.op,ast.Mult): return checked(a*b)
            if isinstance(node.op,ast.Div): return checked(a/b)
            if isinstance(node.op,ast.Pow):
                if b.denominator!=1 or abs(b)>100:
                    raise CalcError("Sono supportati solo esponenti interi tra -100 e 100.")
                # Limit the work before exponentiation, not only after.
                if max(a.numerator.bit_length(),a.denominator.bit_length())*abs(b)>4096:
                    raise CalcError("Potenza troppo grande.")
                return checked(a**int(b))
        raise CalcError("Operazione non supportata.")
    return compute(tree.body),s


def list_values(s):
    # Italian decimal commas have no surrounding whitespace; list separators
    # must be comma+space, semicolon, or the conjunction 'e'.
    s=s.strip()
    items=re.split(r",\s+|\s+e\s+|;\s*",s)
    if len(items)<2 or len(items)>100:
        raise CalcError("Separa almeno due valori con virgola e spazio, oppure punto e virgola.")
    values=[number(item.strip()) for item in items]
    return values


def strip_question(t):
    t=t.strip(" ?!.")
    t=re.sub(r"^(?:per favore[, ]+|mi (?:dici|calcoli)\s+)", "", t)
    t=re.sub(r"^(?:quanto (?:fa|fanno|vale|viene|è|e')|calcola|calcolami|calcolatrice)\b[\s?:!,.;]+","",t)
    t=re.sub(r"[\s,.;:!?]+(?:quanto (?:fa|fanno|vale|viene|è)|per favore)$","",t)
    return t.strip(" ?!.")


class Calculator:
    def __init__(self):
        self.last_values=None

    def route(self, text):
        force=text.strip().lower().startswith("/calc")
        raw=text.strip()[5:].strip() if force else text.strip()
        t=prepare(raw).strip(" ?!.")
        expr=strip_question(t)
        bare=bool(re.fullmatch(r"[\d.,+*/()\s^-]+",expr) and re.search(r"[+*/^-]",expr))
        verbal=bool(re.fullmatch(r"(?:\d|[.,() +*/^-]|\b(?:pi[uù]|meno|per|diviso|divisa|moltiplicato|moltiplicata|elevato|elevata|al|alla|a|x|apri|chiudi|parentesi)\b)+",expr) and re.search(r"\b(?:pi[uù]|meno|per|diviso|moltiplicato|elevato)\b",expr))
        same=bool(re.search(r"\b(?:stessi valori|stessi numeri|stessi dati|precedenti valori|di questi valori)\b",t))
        # Avoid routing ordinary requests such as "quanto fa caldo" or
        # "fammi la media recensioni" unless numeric intent is evident.
        numeric=bool(re.search(r"(?<!\w)\d+(?!\w)",t))
        list_intent=bool(re.search(r"\b(?:somma|sommi|sommo|sommassi|somassi|sommare|addiziona|media|in totale|totale|massimo|minimo|quanto fanno)\b",t) and (numeric or same) and (same or re.search(r",\s+|[;:]|\b(?:dati|numeri|valori)\b|\b[\d.,]+\s+e\s+[\d.,]+",t)))
        explicit_math=bool(numeric and (re.search(r"\b(?:quanto (?:fa|fanno|viene)|calcol[ai]|calcolami|somma|sommi|sommo|sommassi|somassi|sommare|addiziona|sottraessi|togliessi|aggiungessi|dividi|moltiplica|sottrai|aggiungi|aumenta|diminuisci|riduci|radice|logaritmo)\b",t) or ("%" in t and re.search(r"\bquanto\b",t))))
        if not (force or bare or verbal or list_intent or explicit_math):
            return None
        try:
            return self.calculate(t,expr,list_intent,same)
        except ZeroDivisionError:
            return Result("Non si può dividere per zero.","Richiesta matematica: divisione per zero.")
        except (CalcError,ValueError,OverflowError,RecursionError) as exc:
            detail=str(exc) if isinstance(exc,CalcError) else "Espressione non valida."
            return Result("Non riesco a interpretare il calcolo. "+(detail if detail.startswith(("Hai indicato","Non ho ancora","Separa")) else "Riformula la richiesta."),"Calcolatrice: "+detail)

    def calculate(self,t,expr,list_intent,same):
        # Remove only a known closing question, not arbitrary text or operands.
        tail = r"[\s,.;:!?]+(?:quanto(?:\s+mi)?\s+(?:fa|fanno|vale|viene|è|rimane|rimangono|rimarrebbe|rimarrebbero|ribarrebbe|resta|resterebbe|verrebbe)(?:\s+(?:in totale|la somma|il totale))?|in totale|qual è (?:la media|il totale))\s*$"
        sequential = re.fullmatch(
            r"(?:se\s+)?(?:somma|sommo|sommi|sommassi|somassi|sommare|addiziona)\s+(.+?)\s+(?:e\s+(?:poi\s+)?|poi\s+)(togliessi|togli|tolgo|sottrai|sottraessi|sottraggo|aggiungi|aggiungessi|aggiungo|moltiplica per|moltiplicassi per|dividi per|dividessi per)\s+(.+)",
            re.sub(tail,"",t).strip(" .")
        )
        if sequential:
            body, verb, operand = sequential.groups()
            self.last_values=None
            vals=list_values(body)
            extra=number(operand.strip())
            subtotal=sum(vals,Fraction(0))
            op="-" if verb.startswith(("togl","sottr")) else "+" if verb.startswith("aggiung") else "*" if verb.startswith("moltiplic") else "/"
            value=checked({"-":lambda:subtotal-extra,"+":lambda:subtotal+extra,"*":lambda:subtotal*extra,"/":lambda:subtotal/extra}[op]())
            return Result(f"Il risultato è {display(value)}.",f"({' + '.join(display(v) for v in vals)}) {op} {display(extra)}")
        if list_intent:
            operation="media" if re.search(r"\bmedia\b",t) else "massimo" if re.search(r"\bmassimo\b",t) else "minimo" if re.search(r"\bminimo\b",t) else "somma"
            if same:
                if self.last_values is None: raise CalcError("Non ho ancora una lista precedente in questa sessione.")
                # Do not silently ignore new values when a reference is present.
                if re.search(r"\d",t): raise CalcError("Specifica soltanto la lista precedente oppure tutti i nuovi valori.")
                vals=self.last_values
            else:
                self.last_values=None
                m=re.search(r"^(?:ho|ci sono|ecco)\s+(?:(\d+)\s+|(?:i\s+)?seguenti\s+|(?:questi|dei)\s+)?(?:dati|valori|numeri)\s*[: ,.-]*\s*(.*)",t)
                count=None
                if m:
                    count=int(m[1]) if m[1] else None
                    body=m[2]
                else:
                    body=re.sub(r"^(?:fammi|fai|calcola|calcolami|qual è)\s+(?:la |il )?","",expr)
                    body=re.sub(r"^(?:se\s+)?(?:la |il )?(?:somma|sommo|sommi|sommassi|somassi|sommare|addiziona|media|totale|massimo|minimo)\s*(?:dei (?:dati|valori|numeri)\s*[: ]?|di\s+|tra\s+)?","",body)
                body=re.sub(tail,"",body).strip(" .")
                vals=list_values(body)
                if count is not None and count!=len(vals): raise CalcError(f"Hai indicato {count} valori, ma ne ho riconosciuti {len(vals)}.")
                self.last_values=vals
            value={"somma":lambda:sum(vals,Fraction(0)),"media":lambda:sum(vals,Fraction(0))/len(vals),"massimo":lambda:max(vals),"minimo":lambda:min(vals)}[operation]()
            title={"somma":"Il totale","media":"La media","massimo":"Il massimo","minimo":"Il minimo"}[operation]
            return Result(f"{title} è {display(value)}.",f"{operation} di [{'; '.join(display(v) for v in vals)}]")
        n=r"([+-]?"+NUMBER+r")"
        m=re.fullmatch(r"(?:il\s+)?"+n+r"\s*%\s+di\s+"+n,expr)
        if m:
            p,x=map(number,m.groups()); value=x*p/100
            return Result(f"Il risultato è {display(value)}.",f"{display(p)}% di {display(x)}")
        m=re.fullmatch(r"(aumenta|diminuisci|riduci)\s+"+n+r"\s+del\s+"+n+r"\s*%",expr)
        if m:
            op,x,p=m.groups(); x,p=number(x),number(p)
            value=x*(1+p/100 if op=="aumenta" else 1-p/100)
            return Result(f"Il risultato è {display(value)}.",f"{op} {display(x)} del {display(p)}%")
        m=re.fullmatch(r"(dividi|moltiplica|sottrai|aggiungi)\s+"+n+r"\s+(per|da|a)\s+"+n,expr)
        if m:
            op,a,prep,b=m.groups(); a,b=number(a),number(b)
            if (op,prep) in (("dividi","per"),("moltiplica","per"),("sottrai","da"),("aggiungi","a")):
                symbol={"dividi":"/","moltiplica":"*","sottrai":"-","aggiungi":"+"}[op]
                if op in ("sottrai","aggiungi"): a,b=b,a
                value={"/":lambda:a/b,"*":lambda:a*b,"-":lambda:a-b,"+":lambda:a+b}[symbol]()
                return Result(f"Il risultato è {display(value)}.",f"{display(a)} {symbol} {display(b)}")
        value,detail=expression(expr)
        return Result(f"Il risultato è {display(value)}.",detail)
