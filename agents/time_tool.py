"""Orario esatto da zoneinfo; geocoding opzionale, solo nome della città."""
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
import json
import re
import sys
import unicodedata
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

@dataclass(frozen=True)
class Result:
    answer: str
    detail: str

MONTHS = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()
def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c)).strip()

GROUPS = {
    "Europe/Rome": "Italia|Italy|Roma|Rome|Milano|Milan|Torino|Napoli|Firenze|Bologna|Venezia|Palermo|Genova|Trento|Rovereto|Bari|Brindisi|Lecce|Taranto|Foggia|Barletta|Andria|Trani|Bolzano|Verona|Padova|Trieste|Udine|Brescia|Bergamo|Como|Varese|Modena|Parma|Reggio Emilia|Ferrara|Rimini|Ravenna|Pisa|Lucca|Livorno|Siena|Arezzo|Perugia|Ancona|Pescara|L'Aquila|Campobasso|Potenza|Matera|Salerno|Caserta|Avellino|Benevento|Cosenza|Catanzaro|Crotone|Reggio Calabria|Catania|Messina|Siracusa|Trapani|Agrigento|Ragusa|Cagliari|Sassari|Olbia|Nuoro|Aosta|Vicenza|Treviso|Mantova|Cremona|Pavia|Novara|Asti|Alessandria|Savona|Imperia|La Spezia|Piacenza",
    "Asia/Tokyo": "Tokyo|Tokio|Toyko|Giappone|Japan|Kyoto|Osaka|Nagasaki|Sendai|Sapporo|Fukuoka|Hiroshima|Nara|Kobe|Yokohama|Nagoya|Okinawa|Kanazawa|Kamakura|Nikko|Kumamoto|Hakodate|Naha",
    "Europe/London":"Londra|London|Regno Unito|Edimburgo|Manchester", "Europe/Paris":"Parigi|Paris|Francia|Lione|Marsiglia",
    "Europe/Berlin":"Berlino|Berlin|Germania|Monaco di Baviera|Amburgo",
    "Europe/Madrid":"Madrid|Barcellona|Barcelona|Valencia|Siviglia",
    "Europe/Lisbon":"Lisbona|Lisbon|Porto", "Europe/Zurich":"Zurigo|Zurich|Ginevra|Berna|Svizzera",
    "Europe/Vienna":"Vienna|Austria", "Europe/Brussels":"Bruxelles|Brussels|Belgio",
    "Europe/Amsterdam":"Amsterdam|Rotterdam", "Europe/Prague":"Praga|Prague",
    "Europe/Warsaw":"Varsavia|Warsaw", "Europe/Helsinki":"Helsinki", "Europe/Stockholm":"Stoccolma|Stockholm",
    "Europe/Oslo":"Oslo", "Europe/Copenhagen":"Copenaghen|Copenhagen", "Europe/Dublin":"Dublino|Dublin",
    "Europe/Athens":"Atene|Athens", "Europe/Istanbul":"Istanbul", "Europe/Moscow":"Mosca|Moscow",
    "Europe/Budapest":"Budapest|Ungheria", "Asia/Seoul":"Seoul|Seul|Busan|Corea del Sud",
    "Asia/Shanghai":"Pechino|Beijing|Shanghai|Cina", "Asia/Hong_Kong":"Hong Kong", "Asia/Taipei":"Taipei|Taiwan",
    "Asia/Singapore":"Singapore", "Asia/Bangkok":"Bangkok|Thailandia", "Asia/Dubai":"Dubai|Abu Dhabi",
    "Asia/Kolkata":"Delhi|Nuova Delhi|Mumbai|India", "Asia/Kathmandu":"Kathmandu|Katmandu|Nepal",
    "Australia/Sydney":"Sydney", "Australia/Melbourne":"Melbourne", "Pacific/Auckland":"Auckland",
    "America/New_York":"New York|Boston|Miami|Washington DC", "America/Toronto":"Toronto",
    "America/Chicago":"Chicago", "America/Denver":"Denver", "America/Los_Angeles":"Los Angeles|San Francisco|Seattle",
    "America/Mexico_City":"Città del Messico", "America/Sao_Paulo":"San Paolo|São Paulo",
    "America/Argentina/Buenos_Aires":"Buenos Aires", "Africa/Cairo":"Cairo|Il Cairo", "UTC":"UTC|GMT",
}
ALIASES = {norm(city): (zone, city) for zone, cities in GROUPS.items() for city in cities.split("|")}
# Canonical speech for common aliases.
ALIASES.update({k:("Asia/Tokyo","Tokyo") for k in ("tokio","toyko")})
ROUTE = re.compile(r"^(?:(?:mi (?:dici|diresti)|sai|dimmi|per favore)\s+)?(?:che ore (?:sono|fa|fanno)|che ora è|qual è l['’]orario|qual è l['’]ora|che data è|che giorno è|qual è la data)(?:\s+(?:adesso|ora|oggi|attualmente))?(?:\s+(?:a|ad|in|nel|nella|negli|al)\s+(.+?))?(?:\s+(?:adesso|ora|oggi|attualmente))?[?!. ]*$",re.I)

class TimeTool:
    def __init__(self, online=False, clock=None):
        self.online = online
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    @lru_cache(maxsize=128)
    def geocode(self, name, country=""):
        # Only a short city name, never the entire request or memory.
        url = "https://geocoding-api.open-meteo.com/v1/search?" + urlencode({"name":name,"count":10,"language":"it","format":"json"})
        with urlopen(url, timeout=5) as response:
            data=json.loads(response.read(500_001))
        rows=[r for r in data.get("results",[]) if isinstance(r,dict) and r.get("timezone") and norm(r.get("name",""))==norm(name)]
        if country:
            rows=[r for r in rows if norm(r.get("country",""))==norm(country) or norm(r.get("country_code",""))==norm(country)]
        if not rows: return None
        zones={r["timezone"] for r in rows}
        if len(zones)>1:
            return ("", ", ".join(dict.fromkeys(r.get("name","")+" ("+r.get("country","?")+")" for r in rows))[:250])
        r=rows[0]
        return r["timezone"], r.get("name",name)

    def get_time(self, query=""):
        query=query.strip()
        if not query:
            dt=self.clock().astimezone()
            label="qui"
            zone=str(dt.tzinfo)
        else:
            entry=ALIASES.get(norm(query))
            if not entry:
                try:
                    if "/" not in query: raise ValueError()
                    ZoneInfo(query)
                    entry=(query,query.split("/")[-1].replace("_"," "))
                except (ValueError,ZoneInfoNotFoundError):
                    if self.online and len(query)<=90 and re.fullmatch(r"[\wÀ-ÿ'’ ,.-]+",query):
                        city,_,country=query.partition(",")
                        try: entry=self.geocode(city.strip(),country.strip())
                        except (OSError,ValueError,TypeError,KeyError): return Result("Non riesco a consultare il servizio dei fusi orari.","geocoding non disponibile")
            if not entry:
                return Result(f"Non conosco il fuso orario di {query}. Specifica una città o un fuso IANA.", "fuso sconosciuto")
            zone,label=entry
            if not zone: return Result(f"Ci sono più località possibili: {label}. Specifica la città seguita da una virgola e dal paese.", "località ambigua")
            try: dt=self.clock().astimezone(ZoneInfo(zone))
            except (ValueError,ZoneInfoNotFoundError): return Result("Fuso orario non disponibile sul sistema.", "zoneinfo mancante")
        hour,minute=dt.hour,dt.minute
        hours = "è l'una" if hour==1 else ("è mezzanotte" if hour==0 else f"sono le {hour}")
        time_text=hours+(f" e {minute}" if minute else " in punto")
        date=f"{dt.day} {MONTHS[dt.month-1]} {dt.year}"
        prefix="Qui" if not query else ("In" if norm(query) in {"italia","giappone","japan","italy","cina","india","svizzera","thailandia","francia","germania","nepal","austria","ungheria"} else "A")+" "+label
        return Result(f"{prefix} {time_text} del {date}.", f"tz={zone} local={dt.isoformat(timespec='seconds')}")

    def route(self,text):
        s=text.strip()
        if s.lower()=="/time": return self.get_time()
        if s.lower().startswith("/time "): return self.get_time(s[6:].strip())
        m=ROUTE.fullmatch(s)
        return self.get_time((m.group(1) or "").strip(" ?.!,") ) if m else None

if __name__=="__main__":
    print(TimeTool(online="--online" in sys.argv).get_time(" ".join(a for a in sys.argv[1:] if a!="--online")).answer)
