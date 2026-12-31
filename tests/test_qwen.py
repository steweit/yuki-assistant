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
if __name__=="__main__":unittest.main()
