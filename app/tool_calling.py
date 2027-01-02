"""Small reusable native tool registry; one call, no arbitrary code or SQL."""
from dataclasses import dataclass
import json
import urllib.request
from urllib.parse import urlsplit

@dataclass(frozen=True)
class ToolResult:
    answer: str
    speech: str
    ok: bool = True

ERROR = ToolResult("Non sono riuscita a interpretare la richiesta allo strumento. Riformulala indicando i dati da cercare.",
                   "Non sono riuscita a interpretare la richiesta. Riformulala.", False)

def _unique_pairs(pairs):
    out={}
    for k,v in pairs:
        if k in out: raise ValueError("duplicate key")
        out[k]=v
    return out

def _invalid_constant(_):
    raise ValueError("nonfinite JSON")

def validate(schema, obj):
    """Subset used by the registered tools; reject unknown keys and types."""
    if type(obj) is not dict or set(obj)-set(schema["properties"]) or set(schema.get("required",()))-set(obj):
        raise ValueError("Invalid arguments")
    for key,value in obj.items():
        p=schema["properties"][key]
        typ=p["type"]
        if typ=="string":
            if type(value) is not str or not value.strip() or len(value)>300 or "\x00" in value: raise ValueError("Invalid string")
            if "enum" in p and value not in p["enum"]: raise ValueError("Invalid enum")
        elif typ=="integer":
            if type(value) is not int or not p["minimum"]<=value<=p["maximum"]: raise ValueError("Invalid integer")
        elif typ=="array":
            if type(value) is not list or not 1<=len(value)<=p.get("maxItems",20): raise ValueError("Invalid array")
            if any(type(x) is not str or x not in p["items"]["enum"] for x in value) or len(set(value))!=len(value): raise ValueError("Invalid field")
        else: raise ValueError("Unsupported schema")
    return obj

class Registry:
    def __init__(self,instructions=""):
        self.instructions=instructions
        self._tools={}

    def add(self, name, description, properties, required, handler):
        if name in self._tools: raise ValueError("Duplicate tool")
        self._tools[name]=({"type":"function","function":{"name":name,"description":description,
            "parameters":{"type":"object","properties":properties,"required":list(required),"additionalProperties":False}}},handler)

    @property
    def schemas(self):
        return [s for s,_ in self._tools.values()]

    def dispatch(self, calls):
        """One well-formed call only. Model text is never used as SQL or a command."""
        try:
            if type(calls) is not list or len(calls)!=1: raise ValueError("Expected one call")
            call=calls[0]
            if type(call) is not dict or call.get("type")!="function": raise ValueError("Invalid tool")
            f=call["function"]; name=f["name"]
            schema,handler=self._tools[name]
            raw=f["arguments"]
            if type(raw) is not str or len(raw)>8192: raise ValueError("Invalid argument encoding")
            args=json.loads(raw,object_pairs_hook=_unique_pairs,parse_constant=_invalid_constant)
            validate(schema["function"]["parameters"],args)
            result=handler(args)
            if not isinstance(result,ToolResult): raise ValueError("Invalid result")
            return name,result
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            return "invalid",ERROR

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def open_local(request, timeout=120):
    u=urlsplit(request.full_url)
    if (u.scheme not in ("http","https") or u.hostname not in ("localhost","127.0.0.1","::1")
            or u.username or u.password or u.query or u.fragment):
        raise ValueError("Tool Calling disponibile soltanto con un endpoint locale.")
    return urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(request,timeout=timeout)
