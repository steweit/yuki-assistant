import json,sys,types,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.modules.setdefault("sounddevice",types.ModuleType("sounddevice"))
import interfaces.voice as v
from app.session import Session
class Payload(unittest.TestCase):
    def test_template(self):
        class Captured(Exception):pass
        def grab(req,**kwargs):
            self.messages=json.loads(req.data)["messages"]
            raise Captured
        with tempfile.TemporaryDirectory() as d,patch.object(v.urllib.request,"urlopen",side_effect=grab):
            s=Session(Path(d)/"data",initial="archive")
            try:
                s.call(s.db.remember,"fact","ComputerTest","RAM","16 GB",confirmed=True)
                for i,q in enumerate(["Ricordi mica che ComputerTest ho io?","Ti ricordi se io ho un ComputerTest?","La capitale della Svezia.","Quanta RAM ha il mio ComputerTest?"]):
                    if i==3:s.switch("temporary")
                    s.begin(q,"text","qwen",v.MODEL)
                    with self.assertRaises(Captured):list(v.stream_yuki(q,session=s))
                    m=self.messages
                    self.assertEqual([x["role"] for x in m],["system"]+["user","assistant"]*(i if i<3 else 0)+["user"])
                    self.assertNotIn("16 GB",m[0]["content"])
                    self.assertEqual("16 GB" in m[-1]["content"],i<2)
                    self.assertIn(q,m[-1]["content"])
                    s.complete(q,"Risposta di prova")
                    s.finish("muted")
            finally:s.close()
    def test_general_prompt_restored(self):
        class Captured(Exception): pass
        def grab(req,**kwargs):
            system=json.loads(req.data)["messages"][0]["content"]
            self.assertNotIn("Non dichiarare che l'utente possiede o non possiede un videogioco",system)
            self.assertNotIn("catalogo SQLite",system)
            self.assertNotIn("/giochi cerca TITOLO",system)
            raise Captured
        with patch.object(v.urllib.request,"urlopen",side_effect=grab):
            for profile in (None,"rapid","balanced","deep"):
                with self.assertRaises(Captured):
                    list(v.stream_yuki("Ho un titolo non riconosciuto?",profile=profile))

    def test_image_payload_local_only_and_no_estimated_input(self):
        from app.attachments import parse_images
        from tests.test_attachments import image_obj
        from types import SimpleNamespace
        import base64
        images=parse_images([image_obj()])
        seen=[]
        class Captured(Exception):pass
        def grab(req,**kw):
            seen.append(json.loads(req.data))
            self.assertEqual(req.full_url,"http://localhost:1235/v1/chat/completions")
            raise Captured
        control=SimpleNamespace(update=lambda **kwargs: self.fail("No vision token estimate"))
        with patch.object(v,"API_URL","http://localhost:1235/v1/chat/completions"),patch.object(
                v.urllib.request,"build_opener",return_value=SimpleNamespace(open=grab)):
            with self.assertRaises(Captured):
                list(v.stream_yuki("Descrivi",control=control,attachments=images))
        messages=seen[0]["messages"]
        self.assertEqual([m["role"] for m in messages],["system","user"])
        content=messages[-1]["content"]
        self.assertEqual(content[0]["text"],"Descrivi")
        self.assertEqual(base64.b64decode(content[1]["image_url"]["url"].split(",",1)[1]),images[0].data)
        with patch.object(v,"API_URL","https://example.com"):
            with self.assertRaises(ValueError):list(v.stream_yuki("q",attachments=images))
if __name__=="__main__":unittest.main()
