import io
import json
import sys
import types
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import app.metrics as m
import interfaces.control as c
import app.lan as lan

class Tests(unittest.TestCase):
    def test_process_groups(self):
        raw=b"""10 1 100 /opt/bin/python
11 10 200 /opt/bin/Python
12 10 30 /bin/ps
20 1 300 /Applications/Bionic.app/Contents/MacOS/Bionic
21 20 400 /Applications/Bionic.app/Contents/MacOS/llama-server
22 20 50 /Applications/Bionic.app/Contents/Frameworks/Bionic Helper (GPU)
30 1 900 /usr/bin/python
"""
        data=m.parse_processes(raw,10)
        self.assertEqual(data["llama"],400*1024)
        self.assertEqual(data["bionic"],350*1024)
        self.assertEqual(data["yuki"],100*1024)
        self.assertEqual(data["children"],200*1024)
        self.assertIsNone(m.parse_processes(b"",10))
    def test_sensor_validation(self):
        data={"temp":{"cpu_temp_avg":51.5,"gpu_temp_avg":41},"memory":{"pressure_level":0,"pressure_percent":27,"ram_usage":123},"cpu_power":2.5,"gpu_power":4,"chip_power":8,"sys_power":12}
        x=m.parse_macmon(json.dumps(data).encode());self.assertEqual(x["cpu_temp"],51.5);self.assertEqual(x["pressure_level"],"normal");self.assertEqual(x["chip_power"],8)
        bad=m.parse_macmon(b'{"temp":{"cpu_temp_avg":0,"gpu_temp_avg":"x"},"cpu_power":-2}')
        self.assertIsNone(bad["cpu_temp"]);self.assertIsNone(bad["cpu_power"])
        self.assertIsNone(m.parse_macmon(b"error"))
    def test_swap_macmon_and_fallback(self):
        for used,total in [(0,0),(0,1024**3),(400*1024**2,1024**3)]:
            data=m.parse_macmon(json.dumps({"memory":{"swap_usage":used,"swap_total":total}}).encode())
            self.assertEqual(c.choose_swap(data,100,200,"sysctl"),(used,total,"macmon"))
        self.assertEqual(c.choose_swap({"swap_usage":None,"swap_total":1024},100,512,"sysctl"),(100,512,"sysctl"))
        self.assertEqual(c.choose_swap({"swap_usage":None,"swap_total":1024},None,None,"sysctl"),(None,1024,"macmon"))
        self.assertEqual(c.choose_swap({"swap_usage":900,"swap_total":100},None,None,"sysctl"),(None,100,"macmon"))
        self.assertEqual(c.choose_swap({},None,None,"sysctl"),(None,None,None))
        self.assertEqual(c.parse_swap_fields(b"total = 1024.00M used = 400.70M free = 623.30M"),(400.70*1024**2,1024**3))
        self.assertEqual(c.parse_swap_fields(b"total = 1 GiB used = 0 B"),(0,1024**3))
        self.assertEqual(c.parse_swap_fields(b"total = 0M used = 0.0M"),(0,0))
        self.assertEqual(c.parse_swap_fields(b"unavailable"),(None,None))
        self.assertEqual(c.parse_swap_fields(b"total = 1M used = 2M"),(None,None))
    def test_hardware_uses_swap_from_macmon_when_sysctl_missing(self):
        h=c.Hardware()
        h.system="Darwin";h.total=18*1024**3
        sensors=m.parse_macmon(b'{"memory":{"swap_total":1073741824,"swap_usage":420000000}}')
        with patch.object(h,"cpu_ticks",return_value=None),patch.object(c,"run_command",return_value=None),patch.object(h.extra,"read",return_value={"sensors":sensors,"sensor_status":"disponibile"}):
            result=h.read()
        self.assertEqual(result["swap"],420000000)
        self.assertEqual(result["swap_total"],1073741824)
        self.assertEqual(result["swap_source"],"macmon")
    def test_estimates_and_reported_totals(self):
        s=c.ControlState();s.begin("secret","voice","sara");s.route("qwen");s.update(prompt_estimate=100);s.delta("abcdefgh")
        s.llm_done(2,.2);self.assertEqual(s.current["tokens_estimate"],2);self.assertIsNone(s.current["tokens"]);s.finish(4)
        self.assertEqual(s.token_totals["estimated_output"],2)
        s.begin("secret","text","sara");s.route("qwen");s.update(prompt_estimate=100);s.delta("abcdefgh");s.usage({"completion_tokens":3,"prompt_tokens":97,"total_tokens":100});s.llm_done(1,.1);s.finish(2)
        self.assertEqual(s.token_totals["reported_output"],3);self.assertEqual(s.token_totals["reported_input"],97)
        self.assertEqual(s.token_totals["estimated_output"],2);self.assertEqual(s.recent[0]["total_tokens"],100)
        self.assertFalse(s.recent[0]["prompt"]);self.assertFalse(s.recent[0]["answer"])
        self.assertEqual(m.estimate_tokens(9),3)
    def test_lan_cert_reuse(self):
        self.assertEqual(lan.CERT_HOME.name,".yuki_lan_0621")
    def test_request_usage_and_explicit_rejection(self):
        with patch.dict(sys.modules,{"sounddevice":types.ModuleType("sounddevice")}):
            import interfaces.voice as v
        v.REQUEST_USAGE=True
        class Resp(io.BytesIO):
            headers={"Content-Type":"text/event-stream"}
        raw=b'data: {"choices":[{"delta":{"content":"Test."},"finish_reason":"stop"}]}\ndata: [DONE]\n'
        called=[]
        def open_req(req,timeout):
            called.append(json.loads(req.data))
            if len(called)==1:raise HTTPError(req.full_url,400,"bad",{},io.BytesIO(b'{"error":"unsupported stream_options"}'))
            return Resp(raw)
        s=c.ControlState();s.begin("test","text","silenziosa");s.route("qwen")
        with patch.object(v.urllib.request,"urlopen",side_effect=open_req):
            self.assertEqual("".join(v.stream_yuki("test",s)),"Test.")
        self.assertEqual(called[0]["stream_options"],{"include_usage":True})
        self.assertNotIn("stream_options",called[1]);self.assertFalse(v.REQUEST_USAGE)
        self.assertIsNotNone(s.current["prompt_estimate"])
        v.REQUEST_USAGE=True
        with patch.object(v.urllib.request,"urlopen",side_effect=HTTPError("http://x",400,"bad",{},io.BytesIO(b"invalid model"))) as f:
            with self.assertRaises(HTTPError):list(v.stream_yuki("test",s))
            self.assertEqual(f.call_count,1)

if __name__=="__main__":unittest.main(verbosity=2)
