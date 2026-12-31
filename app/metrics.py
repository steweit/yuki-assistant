"""Extra local system metrics; no privileged commands and no network access."""
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

def number(value, lower=0, upper=10**16):
    return float(value) if type(value) in (int,float) and math.isfinite(value) and lower<=value<=upper else None

def estimate_tokens(chars):
    """Explicit heuristic, not Qwen tokenizer. Does not include template overhead."""
    if type(chars) is not int or chars<0:return None
    return (chars+3)//4

def parse_processes(raw, root_pid):
    """RSS from ps in KiB. Aggregate without exporting command lines or PIDs."""
    if not raw:return None
    entries={}
    for line in raw.decode("utf-8","replace").splitlines():
        m=re.match(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(.+?)\s*$",line)
        if m:
            pid,ppid,rss=map(int,m.groups()[:3])
            entries[pid]=(ppid,rss*1024,Path(m.group(4)).name.lower())
    if not entries:return None
    owned={root_pid}
    while True:
        extra={pid for pid,(ppid,_,_) in entries.items() if ppid in owned}
        if extra.issubset(owned):break
        owned.update(extra)
    model=[];bionic=[];yuki=[];children=[]
    for pid,(ppid,rss,cmd) in entries.items():
        if pid==root_pid:yuki.append(rss)
        elif pid in owned:
            if cmd not in {"ps","vm_stat","ioreg","sysctl","macmon"}:children.append(rss)
        elif cmd=="llama-server" or cmd.startswith("llama-server-"):model.append(rss)
        elif cmd=="bionic" or cmd.startswith("bionic helper"):bionic.append(rss)
    return {"llama":sum(model) if model else None,"llama_count":len(model),
        "bionic":sum(bionic) if bionic else None,"bionic_count":len(bionic),
        "yuki":sum(yuki) if yuki else None,"children":sum(children) if root_pid in entries else None,
        "children_count":len(children),"basis":"ps RSS (KiB × 1024); somme non uniche, pagine condivise possibili"}

def parse_macmon(raw):
    """Read known fields only; tolerate older versions and unavailable sensors."""
    if not raw:return None
    doc=None
    for line in raw.decode("utf-8","replace").splitlines():
        try:
            v=json.loads(line)
            if isinstance(v,dict):doc=v
        except ValueError:pass
    if not doc:return None
    temp=doc.get("temp") if isinstance(doc.get("temp"),dict) else {}
    mem=doc.get("memory") if isinstance(doc.get("memory"),dict) else {}
    def sensor(x):return number(x,1,150)
    def power(x):return number(x,0,2000)
    return {"cpu_temp":sensor(temp.get("cpu_temp_avg")),"gpu_temp":sensor(temp.get("gpu_temp_avg")),
        "cpu_power":power(doc.get("cpu_power")),"gpu_power":power(doc.get("gpu_power")),
        "ane_power":power(doc.get("ane_power")),"chip_power":power(doc.get("chip_power",doc.get("all_power"))),
        "system_power":power(doc.get("sys_power")),
        "pressure_percent":number(mem.get("pressure_percent"),0,100),
        "pressure_level":{0:"normal",1:"warning",2:"critical"}.get(mem.get("pressure_level")) if type(mem.get("pressure_level")) is int else None,
        "ram_usage":number(mem.get("ram_usage")),"swap_total":number(mem.get("swap_total")),"swap_usage":number(mem.get("swap_usage")),
        "source":"macmon"}

def command(args,timeout):
    try:return subprocess.check_output(args,stderr=subprocess.DEVNULL,timeout=timeout)
    except (OSError,subprocess.SubprocessError):return None

class Extras:
    def __init__(self,system):
        self.system=system
        self.last_proc=0
        self.last_sensors=0
        self.processes=None
        self.sensors=None
        self.sensors_at=None
        self.macmon=(shutil.which("macmon") or ("/opt/homebrew/bin/macmon" if Path("/opt/homebrew/bin/macmon").is_file() else None)) if system=="Darwin" else None
        self.sensor_status="pronto" if self.macmon else "non installato" if system=="Darwin" else "non disponibile"
    def read(self):
        now=time.monotonic()
        if not self.last_proc or now-self.last_proc>=4:
            self.last_proc=now
            ps="/bin/ps" if self.system=="Darwin" else shutil.which("ps")
            self.processes=parse_processes(command([ps,"-axo","pid=,ppid=,rss=,comm="],1.5),os.getpid()) if ps else None
        if self.macmon and (not self.last_sensors or now-self.last_sensors>=8):
            self.last_sensors=now
            self.sensors=parse_macmon(command([self.macmon,"pipe","-s","1","-i","1000"],4))
            self.sensors_at=time.time() if self.sensors else None
            self.sensor_status="disponibile" if self.sensors else "campione non disponibile"
        return {"processes":self.processes,"sensors":self.sensors,"sensor_status":self.sensor_status,"sensors_at":self.sensors_at}
