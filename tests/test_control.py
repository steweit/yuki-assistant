import io
import json
import plistlib
import sys
import types
import unittest
import urllib.request
from urllib.error import HTTPError
from unittest.mock import patch
import interfaces.control as m

class Tests(unittest.TestCase):
    def test_metrics_and_privacy(self):
        s=m.ControlState()
        s.begin("secret question","text","sara")
        s.route("qwen");s.delta("secret answer");s.audio_started(.8);s.usage({"completion_tokens":12,"prompt_tokens":10})
        s.llm_done(2,.2);s.finish(4)
        d=s.snapshot();r=d["recent"][0]
        self.assertEqual((r["prompt"],r["answer"]),("",""))
        self.assertEqual(r["tokens_per_s"],6)
        self.assertEqual(r["first_audio_s"],.8)
        self.assertEqual(r["characters"],13)
        s.enable_history(True);s.begin("visible","voice","alice",.3);s.route("calculator");s.delta("answer");s.finish(2)
        self.assertEqual(s.snapshot()["recent"][0]["prompt"],"visible")
        s.enable_history(False)
        self.assertTrue(all(not r["prompt"] and not r["answer"] for r in s.snapshot()["recent"]))
        self.assertEqual(s.snapshot()["counts"]["requests"],2)
        s.clear_history();self.assertEqual(s.snapshot()["recent"],[])
    def test_temporary_live_metrics_not_history(self):
        s=m.ControlState()
        s.memory_status({"mode":"archive"})
        s.enable_history(True)
        s.begin("archived","text","silenziosa");s.route("qwen")
        s.delta("public fixture");s.usage({"completion_tokens":4,"prompt_tokens":6})
        s.llm_done(2,.2);s.finish(2)
        s.memory_status({"mode":"temporary"})
        s.begin("PRIVATE_PROMPT","voice","sara",.3)
        s.route("qwen");s.delta("PRIVATE_ANSWER")
        s.update(prompt="PRIVATE_PROMPT",answer="PRIVATE_ANSWER",extra="PRIVATE_OTHER",
                 prompt_estimate=11,first_text_s=.4,tts_s=10**1000)
        s.log("Qwen","PRIVATE_LOG")
        s.memory_status({"mode":"temporary","status":"ready"})
        d=s.snapshot()
        self.assertIsNone(d["current"])
        self.assertEqual(len(d["recent"]),1)
        self.assertTrue(d["telemetry"]["active"]["temporary"])
        self.assertEqual(d["telemetry"]["active"]["characters"],14)
        self.assertIsNone(d["telemetry"]["active"]["tts_s"])
        self.assertNotIn("PRIVATE_",json.dumps(d))
        self.assertGreaterEqual(d["telemetry"]["active"]["tokens_estimate_per_s"],0)
        s.usage({"completion_tokens":12,"prompt_tokens":10,"total_tokens":22})
        s.llm_done(2,.4);s.audio_started(.8);s.finish(3)
        d=s.snapshot()
        self.assertIsNone(d["telemetry"]["active"])
        last=d["telemetry"]["last"]
        self.assertEqual(last["tokens_per_s"],6)
        self.assertEqual(last["first_audio_s"],.8)
        self.assertEqual(last["total_tokens"],22)
        self.assertIsNone(d["telemetry"]["active"])
        self.assertEqual(d["counts"]["requests"],1)
        self.assertEqual(d["token_totals"]["reported_output"],4)
        self.assertEqual(d["telemetry"]["token_totals"]["reported_output"],16)
        self.assertEqual(d["telemetry"]["token_totals"]["reported_input"],16)
        self.assertEqual(len(d["recent"]),1)
        self.assertNotIn("PRIVATE_",json.dumps(d))
        # A deterministic answer must not replace the last inference rate.
        s.begin("another private request","text","silenziosa");s.route("games")
        s.delta("PRIVATE_GAMES");s.update(games_s=.1);s.finish(.2)
        d=s.snapshot()
        self.assertEqual(d["telemetry"]["last"]["route"],"games")
        self.assertEqual(d["telemetry"]["model"]["tokens"],12)
        self.assertEqual(d["counts"]["games"],0)
        self.assertEqual(d["telemetry"]["token_totals"]["reported_output"],16)
        self.assertNotIn("PRIVATE_",json.dumps(d))
        s.clear_history()
        self.assertIsNone(s.snapshot()["telemetry"]["last"])
        self.assertIsNone(s.snapshot()["telemetry"]["model"])

    def test_temporary_estimates_and_fail_closed(self):
        s=m.ControlState();s.enable_history(True)
        s.memory_status({"mode":"archive"});s.begin("PRIVATE_PROMPT","text","silenziosa")
        s.route("qwen");s.delta("PRIVATE_ANSWER")
        s.memory_status({"mode":"temporary"})
        s.update(prompt_estimate=8);s.llm_done(2,.1);s.finish(2)
        d=s.snapshot()
        self.assertNotIn("PRIVATE_",json.dumps(d))
        self.assertEqual(d["recent"],[])
        self.assertEqual(d["telemetry"]["last"]["tokens_estimate"],4)
        self.assertIsNone(d["telemetry"]["last"]["tokens_per_s"])
        self.assertEqual(d["telemetry"]["last"]["tokens_estimate_per_s"],2)
        self.assertEqual(d["telemetry"]["token_totals"]["estimated_input"],8)
        self.assertEqual(d["telemetry"]["token_totals"]["estimated_output"],4)
        self.assertEqual(d["token_totals"]["estimated_output"],0)
        s.begin("private","text","silenziosa");s.route("web");s.web_generating()
        s.delta("test");s.usage({"completion_tokens":5,"prompt_tokens":9});s.llm_done(1,.1);s.finish(1)
        self.assertTrue(s.snapshot()["telemetry"]["model"]["web_inference"])
        self.assertEqual(s.snapshot()["telemetry"]["token_totals"]["reported_output"],5)
        s.begin("private","text","silenziosa");s.route("qwen");s.delta("test");s.finish(.1,"cancelled")
        self.assertEqual(s.snapshot()["telemetry"]["token_totals"]["reported_output"],5)

    def test_no_invented_tokens(self):
        s=m.ControlState();s.begin("test","text","silenziosa");s.route("qwen");s.delta("abc");s.usage({"completion_tokens":True});s.llm_done(1,.1)
        self.assertIsNone(s.snapshot()["current"]["tokens_per_s"])
        self.assertEqual(s.snapshot()["current"]["chars_per_s"],3)
    def test_bounded_and_clear_mid_turn(self):
        s=m.ControlState();s.enable_history(True);s.begin("private","text","sara");s.delta("x"*5000)
        self.assertEqual(len(s.snapshot()["current"]["answer"]),1200)
        s.clear_history();s.delta("never");self.assertEqual(s.snapshot()["current"]["answer"],"")
        for _ in range(20):
            s.begin("x","text","sara");s.finish(1)
        self.assertEqual(len(s.snapshot()["recent"]),12)
    def test_voice(self):
        s=m.ControlState();s.choose_voice("alice");self.assertEqual(s.preferred_voice(),"alice")
        with self.assertRaises(ValueError):s.choose_voice("bash")
        with self.assertRaises(ValueError):m.ControlState(False).choose_voice("sara")
    def test_macos_parsers(self):
        vm=b"Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 100.\nPages speculative: 20.\n"
        self.assertEqual(m.parse_vm_stat(vm,16384*1000)["used"],16384*880)
        self.assertEqual(m.parse_swap(b"total = 2048.00M used = 50.00M free = 1998.00M"),50*1024**2)
        self.assertEqual(m.parse_gpu(plistlib.dumps([{"PerformanceStatistics":{"Device Utilization %":24}}]))[0],24)
        self.assertEqual(m.parse_gpu(plistlib.dumps([])),(None,None))
        self.assertEqual(m.parse_gpu(plistlib.dumps([{"PerformanceStatistics":{"Device Utilization %":24}},{"PerformanceStatistics":{"Device Utilization %":33}}])),(None,None))
        self.assertIsNone(m.parse_vm_stat(b"invalid",1000))
    def test_http_and_security(self):
        s=m.ControlState()
        server=m.Monitor(s,0)
        with patch.object(server.sampler,"start"),patch.object(server.sampler,"close"):
            server.start()
            try:
                for path in ("/","/ui.js","/ui.css","/guide.js","/api/state"):
                    with urllib.request.urlopen(server.url+path) as r:self.assertEqual(r.status,200)
                with self.assertRaises(HTTPError) as e:
                    urllib.request.urlopen(urllib.request.Request(server.url+"/api/state",headers={"Host":"evil.example"}))
                self.assertEqual(e.exception.code,403)
                with self.assertRaises(HTTPError) as e:urllib.request.urlopen(server.url+"/../foo")
                self.assertEqual(e.exception.code,404)
                def post(action,value,origin,csrf):
                    return urllib.request.urlopen(urllib.request.Request(server.url+"/api/control",method="POST",
                        data=json.dumps({"action":action,"value":value}).encode(),
                        headers={"Origin":origin,"X-Yuki-CSRF":csrf,"Content-Type":"application/json"}))
                with self.assertRaises(HTTPError) as e:post("voice","alice","http://evil.example",s.token)
                self.assertEqual(e.exception.code,403)
                with self.assertRaises(HTTPError) as e:post("voice","alice",server.url,"wrong")
                self.assertEqual(e.exception.code,403)
                with post("voice","alice",server.url,s.token) as r:self.assertEqual(r.status,200)
                self.assertEqual(s.preferred_voice(),"alice")
                with self.assertRaises(HTTPError) as e:post("exec","ls",server.url,s.token)
                self.assertEqual(e.exception.code,400)
            finally:server.close()
    def test_stream_and_instrumentation(self):
        # Mock only the sound module and HTTP; no microphone, model or audio is started.
        with patch.dict(sys.modules,{"sounddevice":types.ModuleType("sounddevice")}):
            import interfaces.voice as v
        class Response(io.BytesIO):
            headers={"Content-Type":"text/event-stream"}
        raw=b'data: {"choices":[{"delta":{"content":"Ciao"}}]}\n\ndata: {"choices":[{"delta":{"content":" UtenteTest."},"finish_reason":"stop"}]}\n\ndata: {"choices":[],"usage":{"completion_tokens":3}}\n\ndata: [DONE]\n'
        s=m.ControlState();s.enable_history(True);s.begin("ciao","text","silenziosa");s.route("qwen")
        with patch.object(v.urllib.request,"urlopen",return_value=Response(raw)):
            worker=v.SaraWorker(s)
            self.assertEqual(v.answer_stream("ciao","silenziosa",worker,0),"Ciao UtenteTest.")
        c=s.snapshot()["current"];self.assertEqual(c["tokens"],3);self.assertEqual(c["answer"],"Ciao UtenteTest.");self.assertIsNotNone(c["llm_s"])
        s.finish(1)
        self.assertEqual(s.snapshot()["counts"]["qwen"],1)

if __name__=="__main__":unittest.main(verbosity=2)
