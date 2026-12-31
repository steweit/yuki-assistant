"""Yukikoe Control Center: local-only telemetry, no third-party dependencies."""
import argparse
import collections
import copy
import ctypes
import hmac
import json
import math
import os
import platform
import plistlib
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.request
import ssl
from app.lan import prepare_lan, add_lan_arguments
from app.metrics import Extras, estimate_tokens
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app.paths import ROOT as PROJECT_ROOT, VERSION, GAMES
from config.settings import MODEL, MODELS_URL
from app.speech import DEFAULTS, settings as validate_speech_settings
ROOT=PROJECT_ROOT/"interfaces/web/control"
PORT = 8765
ASSETS = {"/": ("index.html", "text/html; charset=utf-8"),
          "/ui.css": ("ui.css", "text/css; charset=utf-8"),
          "/ui.js": ("ui.js", "application/javascript; charset=utf-8"),
          "/guide.js": ("guide.js", "application/javascript; charset=utf-8")}
VOICES = ("sara", "alice", "silenziosa")
PHASES = ("idle", "starting", "listening", "transcribing", "routing", "generating", "speaking", "done", "stopped", "error")

def stamp():
    return time.time()

def valid_count(v):
    return type(v) is int and 0 <= v <= 100_000_000

def short(text, limit=1200):
    return str(text or "")[:limit]

# Live telemetry is intentionally separate from conversation history and exports.
# Only known numeric fields and fixed enums are copied; no free-form strings or IDs.
METRIC_NUMBERS = (
    "transcription_s", "first_text_s", "llm_s", "first_audio_s", "tts_s",
    "audio_s", "total_s", "characters", "tokens", "prompt_tokens", "total_tokens",
    "prompt_estimate", "tokens_estimate", "tokens_per_s", "tokens_estimate_per_s",
    "chars_per_s", "chunks", "parts_generated", "parts_queued", "parts",
    "first_chunk_s", "games_s", "calc_s", "web_s", "web_sources_count",
)
ROUTES = ("qwen", "calculator", "tts", "time", "web", "games", "ocr")
RESULTS = ("running", "ok", "error", "cancelled")

def metric_number(value):
    return value is None or (type(value) in (int, float) and 0 <= value <= 10**16 and math.isfinite(value))

def live_metrics(record):
    if record is None:
        return None
    result = {key: record.get(key) if metric_number(record.get(key)) else None
              for key in METRIC_NUMBERS}
    result.update(
        route=record.get("route") if record.get("route") in ROUTES else None,
        result=record.get("result") if record.get("result") in RESULTS else "error",
        temporary=bool(record.get("temporary")),
        web_inference=record.get("web_inference") is True,
        speech=record.get("speech") is True,
    )
    return result

def is_inference(record):
    return bool(record and (record.get("route") == "qwen" or record.get("web_inference")))

def count_tokens(totals, record):
    if not is_inference(record) or record.get("llm_s") is None:
        return
    reported=estimated=0
    for direction,key,estimate in (("input","prompt_tokens","prompt_estimate"),("output","tokens","tokens_estimate")):
        if record[key] is not None:
            totals["reported_"+direction]+=record[key];reported+=1
        elif record[estimate] is not None:
            totals["estimated_"+direction]+=record[estimate];estimated+=1
    totals["reported_requests"]+=int(reported==2)
    totals["estimated_requests"]+=int(estimated>0)

class ControlState:
    def __init__(self, integrated=True):
        self.lock = threading.RLock()
        self.integrated = integrated
        self.started = stamp()
        self.token = secrets.token_urlsafe(32)
        self.llm_clock = None
        self.access = {"mode":"local","network":None,"client":None}
        self.phase = "starting" if integrated else "stopped"
        self.voice = "sara"
        self.active_voice = None
        self.sara = False
        self.speech_config = copy.deepcopy(DEFAULTS)
        self.speech_test = None
        self.privacy = False  # no prompt/answer collection until deliberately enabled
        self.current = None
        self.memory = {"mode":"unavailable","status":"unavailable"}
        self.recent = collections.deque(maxlen=12)
        self.events = collections.deque(maxlen=40)
        self.samples = collections.deque(maxlen=90)
        self.hardware = {"cpu": None, "memory": None, "gpu": None, "gpu_source": None, "pressure": None, "swap": None}
        self.api = {"ok": None, "models": [], "checked": None}
        self.counts = {"requests": 0, "qwen": 0, "calculator": 0, "tts": 0, "time": 0, "web": 0, "games": 0, "ocr": 0, "errors": 0}
        self.web = {"provider":None,"auto":False,"time_online":False}
        self.token_totals={"reported_input":0,"reported_output":0,"estimated_input":0,"estimated_output":0,"reported_requests":0,"estimated_requests":0}
        # No per-request temporary history: at most the last numeric result and
        # last inference result, plus aggregates (all process-local).
        self.last_metrics = None
        self.last_model_metrics = None
        self.temporary_token_totals = dict.fromkeys(self.token_totals, 0)
        self.log("Sistema", "Sessione vocale avviata" if integrated else "Monitor indipendente avviato")

    def speech_settings(self):
        with self.lock: return copy.deepcopy(self.speech_config)

    def choose_speech(self,value):
        if not self.integrated: raise ValueError("Voce non disponibile")
        checked=validate_speech_settings(value)
        with self.lock: self.speech_config=checked

    def memory_status(self, info):
        with self.lock:
            self.memory = dict(info)
            # Session.publish() also runs during a turn. In temporary mode it
            # must not erase the active numerical measurement on each publish.
            # Fail closed if a mode change occurs unexpectedly during a turn.
            if info.get("mode") == "temporary" and self.current and not self.current.get("temporary"):
                self.current["temporary"] = True
                self.current["prompt"] = self.current["answer"] = ""
                self.current["capture"] = False

    def log(self, component, message, level="info"):
        with self.lock:
            if (self.memory.get("mode") == "temporary" or (self.current and self.current.get("temporary"))) and component in ("Yuki","Qwen","Audio"):
                return
            self.events.appendleft({"at": stamp(), "component": component, "message": short(message, 220), "level": level})

    def set_phase(self, phase):
        if phase not in PHASES:
            raise ValueError("fase")
        with self.lock:
            self.phase = phase

    def choose_voice(self, voice):
        if voice not in VOICES or not self.integrated:
            raise ValueError("Voce non disponibile")
        with self.lock:
            if self.voice != voice:
                self.voice = voice
                self.log("Audio", "Voce richiesta: " + voice)

    def preferred_voice(self):
        with self.lock:
            return self.voice

    def set_sara(self, ready):
        with self.lock:
            if self.sara != bool(ready):
                self.sara = bool(ready)
                self.log("Kokoro", "Processo residente" if ready else "Processo non residente")

    def enable_history(self, enabled):
        if type(enabled) is not bool:
            raise ValueError("Valore non valido")
        with self.lock:
            self.privacy = enabled
            if not enabled:
                for record in list(self.recent) + ([self.current] if self.current else []):
                    record["prompt"] = record["answer"] = ""
                    record["capture"] = False
            self.log("Privacy", "Testi nuove richieste visibili" if enabled else "Testi nascosti e rimossi dal monitor")

    def clear_history(self):
        with self.lock:
            self.recent.clear()
            self.last_metrics = self.last_model_metrics = None
            if self.current:
                self.current["prompt"] = self.current["answer"] = ""
                self.current["capture"] = False

    def begin(self, prompt, source, voice, transcription_s=0.0):
        with self.lock:
            self.active_voice = voice
            self.phase = "routing"
            temporary = self.memory.get("mode") == "temporary"
            capture = self.privacy and not temporary
            self.llm_clock = None
            self.current = {"at": stamp() if not temporary else None,
                            "source": source if not temporary else None, "route": None, "voice": voice,
                            "temporary": temporary,
                            "prompt": short(prompt) if capture else "", "answer": "", "capture": capture,
                            "transcription_s": transcription_s if source == "voice" else None,
                            "first_text_s": None, "llm_s": None, "first_audio_s": None, "tts_s": None,
                            "audio_s": None, "total_s": None, "characters": 0, "tokens": None,
                            "prompt_tokens": None, "total_tokens": None, "prompt_estimate": None, "tokens_estimate": None,
                            "tokens_per_s": None, "tokens_estimate_per_s": None, "chars_per_s": None, "chunks": 0,
                            "parts_generated": None, "parts_queued": None,
                            "speech": False, "result": "running", "parts": None}

    def update(self, **fields):
        with self.lock:
            if self.current is not None:
                # The only callers of update() report timings or numeric
                # counters; constrain private turns even if a future caller
                # accidentally supplies a transcript or arbitrary object.
                if self.current.get("temporary"):
                    fields = {k:v for k,v in fields.items()
                              if (k in METRIC_NUMBERS and metric_number(v))
                              or (k == "speech" and type(v) is bool)}
                self.current.update(fields)

    def web_status(self, provider, auto, time_online):
        with self.lock:
            self.web = {"provider":provider,"auto":bool(auto),"time_online":bool(time_online)}

    def web_generating(self):
        with self.lock:
            self.phase = "generating"
            if self.current:
                self.llm_clock = time.perf_counter()
                self.current["web_inference"] = True

    def route(self, route):
        with self.lock:
            if self.memory.get("mode") == "temporary":
                self.phase = "generating" if route == "qwen" else "routing"
            if self.current:
                self.current["route"] = route
                self.llm_clock = time.perf_counter() if route == "qwen" else None
                self.phase = "generating" if route == "qwen" else "routing"
                self.log("Yuki", {"qwen": "Richiesta a Qwen", "calculator": "Calcolo Python", "tts": "Test vocale", "time":"Ora e fuso orario", "web":"Ricerca Internet", "games":"Catalogo videogiochi SQLite", "ocr":"OCR locale Apple Vision"}[route])

    def delta(self, content):
        with self.lock:
            if self.current:
                self.current["characters"] += len(content)
                self.current["chunks"] += 1
                if self.current["route"] == "qwen" or self.current.get("web_inference"):
                    self.current["tokens_estimate"] = estimate_tokens(self.current["characters"])
                    if self.llm_clock:
                        elapsed=time.perf_counter()-self.llm_clock
                        if elapsed>0:
                            self.current["chars_per_s"]=self.current["characters"]/elapsed
                            self.current["tokens_estimate_per_s"]=self.current["tokens_estimate"]/elapsed
                if self.current["capture"] and not self.current.get("temporary"):
                    self.current["answer"] = short(self.current["answer"] + content)

    def usage(self, usage, elapsed=None):
        if not isinstance(usage, dict):
            return
        with self.lock:
            if self.current:
                if valid_count(usage.get("completion_tokens")):
                    self.current["tokens"] = usage["completion_tokens"]
                if valid_count(usage.get("prompt_tokens")):
                    self.current["prompt_tokens"] = usage["prompt_tokens"]
                if valid_count(usage.get("total_tokens")):
                    self.current["total_tokens"] = usage["total_tokens"]

    def llm_done(self, elapsed, first):
        with self.lock:
            if self.memory.get("mode") == "temporary":
                self.phase = "speaking" if self.active_voice != "silenziosa" else "done"
            if self.current:
                c = self.current
                c["llm_s"], c["first_text_s"] = elapsed, first
                if elapsed > 0:
                    c["chars_per_s"] = c["characters"] / elapsed
                    c["tokens_estimate_per_s"] = c["tokens_estimate"]/elapsed if c["tokens_estimate"] is not None else None
                    if c["tokens"] is not None:
                        c["tokens_per_s"] = c["tokens"] / elapsed
                self.phase = "speaking" if c["voice"] != "silenziosa" else "done"

    def audio_started(self, elapsed):
        with self.lock:
            if self.current and self.current["first_audio_s"] is None:
                self.current.update(first_audio_s=elapsed, speech=True)

    def finish(self, elapsed, result="ok"):
        with self.lock:
            if self.current:
                c = self.current
                c.update(total_s=elapsed, result=result, speech=False)
                measured = live_metrics(c)
                self.last_metrics = measured
                if is_inference(c) and (c["llm_s"] is not None or c["characters"] > 0):
                    self.last_model_metrics = measured
                if c.get("temporary"):
                    count_tokens(self.temporary_token_totals, c)
                else:
                    self.counts["requests"] += 1
                    if c["route"] in self.counts:
                        self.counts[c["route"]] += 1
                    if result == "error":
                        self.counts["errors"] += 1
                    count_tokens(self.token_totals, c)
                    self.recent.appendleft(c)
                self.current = None
            self.llm_clock = None
            self.active_voice = None
            self.phase = "idle"

    def snapshot(self):
        with self.lock:
            return copy.deepcopy({"version": VERSION, "integrated": self.integrated, "phase": self.phase,
                "started": self.started, "now": stamp(), "voice": self.voice, "active_voice": self.active_voice,
                "sara": self.sara, "speech_config":self.speech_config, "speech_test_available": self.speech_test is not None, "history_enabled": self.privacy, "memory": self.memory,
                "current": self.current if self.current and not self.current.get("temporary") else None,
                "telemetry": {"active": live_metrics(self.current), "last": self.last_metrics,
                              "model": self.last_model_metrics,
                              "token_totals": {k:v+self.temporary_token_totals[k] for k,v in self.token_totals.items()}},
                "recent": list(self.recent), "events": list(self.events), "samples": list(self.samples),
                "hardware": self.hardware, "api": self.api, "counts": self.counts, "token_totals":self.token_totals,
                "machine": {"os": platform.system(), "release": platform.mac_ver()[0] or platform.release(),
                            "arch": platform.machine(), "cores": os.cpu_count()},
                "games": {"present": (GAMES/"yuki_games.db").is_file()}, "web": self.web, "expected_model": MODEL, "csrf": self.token, "access":self.access,
                "tinyasr": bool(shutil.which("tinyasr")), "kokoro_python": (Path.home()/"KokoroTest/.venv/bin/python").is_file()})

def run_command(args, timeout=1.8):
    try:
        return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None

def parse_vm_stat(raw, total):
    """Resident/non-free RAM estimate including caches; not Activity Monitor app memory."""
    if not raw or not total:
        return None
    s = raw.decode("utf-8", errors="replace")
    page = re.search(r"page size of (\d+) bytes", s)
    fields = {k: int(v) for k,v in re.findall(r"^([^:\n]+):\s+(\d+)\.", s, re.M)}
    if not page or "Pages free" not in fields:
        return None
    free = (fields["Pages free"] + fields.get("Pages speculative", 0)) * int(page.group(1))
    used = max(0, min(total, total-free))
    return {"total": total, "used": used, "available": total-used, "percent": used/total*100,
            "basis": "RAM non libera incl. cache (stima da vm_stat)",
            "wired": fields.get("Pages wired down")*int(page.group(1)) if "Pages wired down" in fields else None,
            "compressed": fields.get("Pages occupied by compressor")*int(page.group(1)) if "Pages occupied by compressor" in fields else None,
            "file_backed": fields.get("File-backed pages")*int(page.group(1)) if "File-backed pages" in fields else None}

def parse_swap_fields(raw):
    """Parse sysctl's human-readable sizes, including zero and optional B suffix."""
    if not raw:
        return None, None
    s = raw.decode("utf-8", "replace")
    def field(name):
        m = re.search(r"\b"+name+r"\s*=\s*([0-9]+(?:[.,][0-9]+)?)\s*([KMGT]?)(?:i?B)?(?=\s|$)", s, re.I)
        if not m:
            return None
        value=float(m.group(1).replace(",", "."))*1024**{"":0,"K":1,"M":2,"G":3,"T":4}[m.group(2).upper()]
        return value if math.isfinite(value) else None
    used,total=field("used"),field("total")
    if used is not None and total is not None and used>total:
        return None,None
    return used,total

def parse_swap(raw):
    return parse_swap_fields(raw)[0]

def choose_swap(sensor, used, total, source):
    """Prefer a complete macmon pair from the same observation; fallback to OS."""
    m_used,m_total=sensor.get("swap_usage"),sensor.get("swap_total")
    if m_used is not None and m_total is not None and 0<=m_used<=m_total:
        return m_used,m_total,"macmon"
    if used is not None:
        return used,total,source
    if m_used is not None and m_total is None:
        return m_used,None,"macmon"
    if total is not None:
        return None,total,source
    if m_total is not None:
        return None,m_total,"macmon"
    return None,None,None

def parse_gpu(raw):
    if not raw:
        return None, None
    try:
        data = plistlib.loads(raw)
    except Exception:
        return None, None
    candidates = []
    def visit(x):
        if isinstance(x, dict):
            ps = x.get("PerformanceStatistics")
            if isinstance(ps, dict):
                for key in ("Device Utilization %", "GPU Activity(%)", "GPU Activity (%)"):
                    v = ps.get(key)
                    if type(v) in (float,int) and 0 <= v <= 100:
                        candidates.append((float(v), "IOAccelerator / " + key))
                        break
            for v in x.values():
                if isinstance(v, (list,dict)):
                    visit(v)
        elif isinstance(x,list):
            for v in x:
                visit(v)
    visit(data)
    # Multiple devices cannot be represented as one aggregate.
    return candidates[0] if len(candidates)==1 else (None,None)

class Hardware:
    def __init__(self):
        self.system = platform.system()
        self.total = None
        self.ticks = None
        self.last_extra = 0
        self.last_gpu = 0
        self.gpu_at = None
        self.extra = Extras(self.system)
        self.gpu = self.gpu_source = self.pressure = self.swap = None
        self.swap_total=None
        if self.system == "Darwin":
            try:
                self.total = int(run_command(["/usr/sbin/sysctl","-n","hw.memsize"]) or 0)
            except ValueError:
                pass

    def cpu_ticks(self):
        try:
            if self.system == "Darwin":
                lib = ctypes.CDLL(None)
                lib.mach_host_self.restype = ctypes.c_uint
                lib.host_statistics.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_uint)]
                host = lib.mach_host_self()
                try:
                    values = (ctypes.c_int*4)()
                    n = ctypes.c_uint(4)
                    if lib.host_statistics(host, 3, values, ctypes.byref(n)) != 0 or n.value != 4:
                        return None
                    unsigned = [x & 0xffffffff for x in values]
                    return unsigned[0]+unsigned[1]+unsigned[3], unsigned[2]
                finally:
                    try:
                        lib.mach_port_deallocate(ctypes.c_uint.in_dll(lib,"mach_task_self_").value, host)
                    except (ValueError,AttributeError):
                        pass
            if self.system == "Linux":
                x = [int(v) for v in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
                idle = x[3]+x[4]
                return sum(x)-idle,idle
        except (OSError, AttributeError, ValueError, IndexError):
            return None

    def read(self):
        cpu = None
        t = self.cpu_ticks()
        if t and self.ticks:
            active,idle = t[0]-self.ticks[0], t[1]-self.ticks[1]
            if active>=0 and idle>=0 and active+idle>0:
                cpu = active/(active+idle)*100
        self.ticks = t
        memory = None
        if self.system == "Darwin":
            memory = parse_vm_stat(run_command(["/usr/bin/vm_stat"]),self.total)
            if time.monotonic()-self.last_gpu>=3 or not self.last_gpu:
                self.last_gpu=time.monotonic()
                self.gpu,self.gpu_source = parse_gpu(run_command(["/usr/sbin/ioreg","-a","-r","-c","IOAccelerator"],2))
                self.gpu_at=stamp()
            if time.monotonic()-self.last_extra>=8 or not self.last_extra:
                self.last_extra = time.monotonic()
                raw = run_command(["/usr/sbin/sysctl","-n","kern.memorystatus_vm_pressure_level"])
                self.pressure = {b"1":"normal",b"2":"warning",b"4":"critical"}.get(raw.strip() if raw else None)
                self.swap,self.swap_total = parse_swap_fields(run_command(["/usr/sbin/sysctl","-n","vm.swapusage"]))
        elif self.system=="Linux":
            try:
                info={k:int(v)*1024 for k,v in re.findall(r"^(\w+):\s+(\d+) kB",Path("/proc/meminfo").read_text(),re.M)}
                total=info["MemTotal"]; available=info["MemAvailable"]
                memory={"total":total,"available":available,"used":total-available,"percent":(total-available)/total*100,"basis":"Linux: totale meno MemAvailable"}
                self.swap_total=info.get("SwapTotal")
                self.swap=self.swap_total-info["SwapFree"] if self.swap_total is not None and "SwapFree" in info else None
            except (OSError,KeyError,ValueError):
                pass
        extra=self.extra.read()
        sensor=extra["sensors"] or {}
        pressure=sensor.get("pressure_level") or self.pressure
        swap,swap_total,swap_source=choose_swap(sensor,self.swap,self.swap_total,"sysctl vm.swapusage" if self.system=="Darwin" else "/proc/meminfo")
        return {"cpu":cpu,"memory":memory,"gpu":self.gpu,"gpu_source":self.gpu_source,"gpu_at":self.gpu_at,
            "pressure":pressure,"pressure_percent":sensor.get("pressure_percent"),"swap":swap,"swap_total":swap_total,"swap_source":swap_source,**extra}

def probe_api():
    try:
        # Only GET /models. Does not send inference or load a model.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(MODELS_URL, timeout=1.4) as f:
            data = json.loads(f.read(256_000))
        if not isinstance(data.get("data"),list):
            raise ValueError("Unexpected response")
        models = [short(x.get("id"),100) for x in data["data"] if isinstance(x,dict) and x.get("id")][:50]
        return {"ok":True,"models":models,"checked":stamp()}
    except Exception:
        return {"ok":False,"models":[],"checked":stamp()}

class Sampler:
    def __init__(self,state):
        self.state=state
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.loop,daemon=True,name="Yuki telemetry")
    def loop(self):
        hardware=Hardware()
        last_api=0
        while not self.stop.is_set():
            try:
                data=hardware.read()
                with self.state.lock:
                    self.state.hardware=data
                    self.state.samples.append({"at":stamp(),"cpu":data["cpu"],
                        "memory":data["memory"]["percent"] if data["memory"] else None,"gpu":data["gpu"],
                        "gpu_at":data.get("gpu_at"),"cpu_temp":(data.get("sensors") or {}).get("cpu_temp"),
                        "gpu_temp":(data.get("sensors") or {}).get("gpu_temp"),"chip_power":(data.get("sensors") or {}).get("chip_power")})
                if time.monotonic()-last_api>=10 or not last_api:
                    last_api=time.monotonic()
                    result=probe_api()
                    with self.state.lock:
                        if result["ok"] != self.state.api["ok"]:
                            self.state.log("Bionic", "API raggiungibile" if result["ok"] else "API non raggiungibile",
                                           "info" if result["ok"] else "warn")
                        self.state.api=result
            except Exception:
                self.state.log("Monitor", "Campione hardware non disponibile", "warn")
            self.stop.wait(2)
    def start(self):
        self.thread.start()
    def close(self):
        self.stop.set()
        self.thread.join(timeout=3)

class Server(ThreadingHTTPServer):
    daemon_threads=True
    allow_reuse_address=True
    def __init__(self,address,handler,lan=None):
        self.lan=lan
        self.slots=threading.BoundedSemaphore(24)
        super().__init__(address,handler)
    def verify_request(self,request,client_address):
        return self.lan is None or self.lan.permits(client_address[0])
    def process_request(self,request,client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request,client_address)
        except BaseException:
            self.slots.release()
            raise
    def process_request_thread(self,request,client_address):
        try:
            request.settimeout(8)
            if self.lan:
                # The TLS handshake happens in a bounded worker, not the accept loop.
                request=self.lan.context.wrap_socket(request,server_side=True)
            super().process_request_thread(request,client_address)
        except (OSError,ssl.SSLError):
            self.shutdown_request(request)
        finally:
            self.slots.release()

class Monitor:
    def __init__(self,state,port=PORT,lan=None):
        self.state=state
        self.lan=lan
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def _valid_host(self):
                allowed=(f"{lan.host}:{self.server.server_port}",) if lan else (f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}")
                return self.headers.get("Host") in allowed
            def _authorized(self):
                if not self._valid_host():
                    self._json(403,{"error":"Host non consentito"})
                    return False
                if lan and not hmac.compare_digest(self.headers.get("Authorization","").encode("utf-8"),lan.authorization):
                    self._send(401,b'Autenticazione richiesta.',"text/plain; charset=utf-8",
                               {"WWW-Authenticate":'Basic realm="Yuki LAN", charset="UTF-8"'})
                    return False
                return True
            def _send(self,status,raw,ctype,extra=None):
                self.send_response(status)
                self.send_header("Content-Type",ctype)
                self.send_header("Content-Length",str(len(raw)))
                self.send_header("Cache-Control","no-store")
                self.send_header("X-Content-Type-Options","nosniff")
                self.send_header("X-Frame-Options","DENY")
                self.send_header("Referrer-Policy","no-referrer")
                self.send_header("Cross-Origin-Resource-Policy","same-origin")
                if extra:
                    for key,value in extra.items(): self.send_header(key,value)
                self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except (BrokenPipeError,ConnectionResetError):
                    pass
            def _json(self,status,data):
                self._send(status,json.dumps(data,ensure_ascii=False,allow_nan=False).encode(), "application/json; charset=utf-8")
            def do_GET(self):
                if not self._authorized():
                    return
                if self.path=="/api/state":
                    return self._json(200,state.snapshot())
                if self.path in ASSETS:
                    name,ctype=ASSETS[self.path]
                    try:
                        return self._send(200,(ROOT/name).read_bytes(),ctype)
                    except OSError:
                        return self._json(503,{"error":"File interfaccia mancante"})
                return self._json(404,{"error":"Non trovato"})
            def do_POST(self):
                if not self._authorized():
                    return
                origin=self.headers.get("Origin")
                expected=("https://" if lan else "http://")+str(self.headers.get("Host"))
                if origin!=expected or not hmac.compare_digest(self.headers.get("X-Yuki-CSRF","").encode("utf-8"),state.token.encode("ascii")):
                    return self._json(403,{"error":"Richiesta non autorizzata"})
                if self.path!="/api/control":
                    return self._json(404,{"error":"Non trovato"})
                try:
                    n=int(self.headers.get("Content-Length","0"))
                    if not 0<n<=2048 or self.headers.get("Content-Type","").split(";")[0]!="application/json":
                        raise ValueError()
                    self.connection.settimeout(3)
                    data=json.loads(self.rfile.read(n))
                    if not isinstance(data,dict):
                        raise ValueError()
                    action=data.get("action")
                    if action=="voice":
                        state.choose_voice(data.get("value"))
                    elif action=="speech_config":
                        state.choose_speech(data.get("value"))
                    elif action=="speech_test":
                        if not state.integrated or not state.speech_test: raise ValueError()
                        try: wav=state.speech_test(data.get("value"))
                        except Exception: return self._json(409,{"error":"Prova non disponibile: Yuki occupata o voce non preparata."})
                        return self._send(200,wav,"audio/wav")
                    elif action=="history":
                        state.enable_history(data.get("value"))
                    elif action=="clear":
                        state.clear_history()
                    else:
                        raise ValueError()
                    return self._json(200,{"ok":True})
                except (ValueError,TypeError,OSError):
                    return self._json(400,{"error":"Comando non valido o non disponibile"})
        self.server=Server((lan.host if lan else "127.0.0.1",port),Handler,lan)
        with state.lock:
            state.access={"mode":"lan" if lan else "local", "network":str(lan.network) if lan else None,
                          "client":str(lan.client) if lan and lan.client else None}
        self.sampler=Sampler(state)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True,name="Yuki HTTP")
    @property
    def url(self): return f"https://{self.lan.host}:{self.server.server_port}" if self.lan else f"http://127.0.0.1:{self.server.server_port}"
    def start(self):
        self.sampler.start()
        self.thread.start()
    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.sampler.close()
        self.thread.join(timeout=2)

def main():
    parser=argparse.ArgumentParser(description=f"Yukikoe Control Center {VERSION} (monitor indipendente)")
    parser.add_argument("--port",type=int,default=PORT)
    add_lan_arguments(parser)
    args=parser.parse_args()
    if args.client and not args.lan: parser.error("--client richiede --lan")
    state=ControlState(integrated=False)
    try:
        lan=prepare_lan(args.lan,args.client) if args.lan else None
        monitor=Monitor(state,args.port,lan)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:
        print(f"Impossibile avviare: {e}. Nessun server LAN avviato.")
        return 1
    monitor.start()
    print("Yukikoe Control Center (solo monitor hardware/API):",monitor.url)
    if lan:lan.announce(monitor.url)
    else:print("Apri l'indirizzo in Safari.")
    print("Ctrl+C per uscire.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        monitor.close()
    return 0

if __name__=="__main__":
    raise SystemExit(main())
