import io, json, sys, types, unittest
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.error import HTTPError
from agents.time_tool import TimeTool
from agents.web_search import WebSearchTool
from interfaces.control import ControlState
sys.modules.setdefault("sounddevice",types.ModuleType("sounddevice"))
import interfaces.voice as v

class Tools(unittest.TestCase):
    def setUp(self):
        self.tool=TimeTool(clock=lambda:datetime(2026,12,30,17,5,tzinfo=timezone.utc))
    def test_cities_and_date(self):
        for city in ("Bari","Brindisi","Rovereto"):
            r=self.tool.route("Che ore sono a "+city+"?")
            self.assertIn("18 e 5",r.answer)
            self.assertIn("30 dicembre 2026",r.answer)
        r=self.tool.route("Mi dici che ore sono a Tokyo?")
        self.assertIn("31 dicembre 2026",r.answer)
        self.assertIn("2 e 5",r.answer)
        self.assertEqual(self.tool.route("Come si dice ore in giapponese?"),None)
        self.assertIn("non conosco",self.tool.route("Che ore sono a Unpostoinesistente?").answer.lower())
    def test_dst(self):
        t=TimeTool(clock=lambda:datetime(2026,7,30,17,5,tzinfo=timezone.utc))
        self.assertIn("19 e 5",t.get_time("Brindisi").answer)
    def test_geocode(self):
        t=TimeTool(online=True,clock=self.tool.clock)
        with patch("agents.time_tool.urlopen",return_value=io.BytesIO(json.dumps({"results":[{"name":"Cuneo","timezone":"Europe/Rome","country":"Italia"}]}).encode())) as f:
            self.assertIn("18 e 5",t.route("Che ore sono a Cuneo?").answer)
            self.assertIn("name=Cuneo",f.call_args.args[0])
        with patch("agents.time_tool.urlopen",return_value=io.BytesIO(json.dumps({"results":[{"name":"Xyz","timezone":"Europe/Rome","country":"Italia"},{"name":"Xyz","timezone":"Asia/Tokyo","country":"Giappone"}]}).encode())):
            self.assertIn("più località",t.get_time("Xyz").answer)
    def test_routing(self):
        w=WebSearchTool(auto=True,key="")
        for q in ["Quali sono le ultime 5 news in Italia?","Confermami che Brindisi è la capitale dell'Italia","Quale genere è il gioco Persona 5?","Quanto dura il gioco XYZ?"]:
            self.assertIsNotNone(w.intent(q),q)
        for q in ["Come si dice giornale in giapponese?","Confermami che la mia password è sicura","/calc 4+4","confermami che "+("a"*500),"Qual è il mio ComputerTest?"]:
            self.assertIsNone(w.intent(q),q)
        self.assertIsNone(w.intent("Confermami che Roma è la capitale",True))
        self.assertEqual(w.intent("/web ultime notizie",True),"ultime notizie")
        self.assertIsNone(WebSearchTool(auto=False).intent("ultime notizie"))
    def test_tavily(self):
        def fake(req,timeout):
            self.assertEqual(req.full_url,"https://api.tavily.com/search")
            self.assertEqual(req.get_header("Authorization"),"Bearer testkey")
            body=json.loads(req.data)
            self.assertEqual(body["query"],"ultime 5 news in Italia")
            self.assertEqual(body["topic"],"news");self.assertFalse(body["auto_parameters"])
            return io.BytesIO(json.dumps({"results":[{"title":"Test","url":"https://example.com/a","content":"Testo"},{"title":"X","url":"file:///secret","content":"X"},{"title":"Dup","url":"https://example.com/a","content":"C"}]}).encode())
        w=WebSearchTool(key="testkey",opener=fake)
        r=w.route("/web ultime 5 news in Italia")
        self.assertEqual(len(r.sources),1)
        self.assertEqual(w.evidence(r)[0]["text"],"Testo")
    def test_keyless_and_searxng(self):
        def fake(req,timeout):
            self.assertEqual(req.get_header("X-tavily-access-mode"),"keyless")
            return io.BytesIO(b'{"results":[]}')
        self.assertIn("Non ho trovato",WebSearchTool(key="",opener=fake).search("test").answer)
        def sx(req,timeout):
            self.assertIn("http://127.0.0.1:8080/search?",req.full_url)
            self.assertIn("format=json",req.full_url)
            self.assertIsNone(req.get_header("Authorization"))
            return io.BytesIO(b'{"results":[]}')
        WebSearchTool("searxng",searxng_url="http://127.0.0.1:8080",opener=sx).search("test")
    def test_errors(self):
        def fake(req,timeout): raise HTTPError(req.full_url,429,"limit",{},None)
        self.assertIn("Limite",WebSearchTool(opener=fake).search("test").answer)
        self.assertIn("Configura",WebSearchTool("searxng",searxng_url="").search("test").answer)
    def test_single_system_and_sources_no_memory(self):
        class Captured(Exception):pass
        class Session:
            def context(self,q): raise AssertionError("web should not retrieve personal context")
        def fake(req,**kw):
            msgs=json.loads(req.data)["messages"]
            self.assertEqual([x["role"] for x in msgs],["system","user"])
            self.assertIn("fonti_web",msgs[1]["content"]); self.assertIn("Brindisi",msgs[1]["content"])
            raise Captured
        with patch.object(v.urllib.request,"urlopen",side_effect=fake):
            with self.assertRaises(Captured):
                list(v.stream_yuki("Brindisi?",session=Session(),web_sources=[{"id":1,"title":"Test","url":"https://example.com","text":"Roma"}]))
    def test_tool_metrics(self):
        c=ControlState(); c.begin("test","text","silenziosa");c.route("web");c.update(web_s=0.1);c.web_generating();c.delta("test");c.usage({"completion_tokens":2});c.llm_done(0.5,0.2);c.finish(1)
        self.assertEqual(c.counts["web"],1);self.assertEqual(c.token_totals["reported_output"],2)
        c.begin("ora","text","silenziosa");c.route("time");c.delta("ora");c.finish(1)
        self.assertEqual(c.counts["time"],1)
if __name__=="__main__":unittest.main(verbosity=2)
