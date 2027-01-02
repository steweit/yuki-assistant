"""Integration tests with real SQLite/TXT and HTTP, simulated engine/audio only."""
import ipaddress,base64,json,tempfile,threading,unittest,socket,urllib.request,urllib.error,uuid
from pathlib import Path
from types import SimpleNamespace
from interfaces.chat import ChatServer,allowed,hash_password,valid_auth
from interfaces.control import ControlState
from app.session import Session
from agents.time_tool import TimeTool
from agents.web_search import WebSearchTool

class TestChat(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.owner=Session(Path(self.temp.name)/"data",ControlState())
        audio=self.owner.db.root/"audio-temp";audio.mkdir()
        def fake_audio(text,path,cancel=None):
            assert isinstance(path,str)
            Path(path).write_bytes(b"RIFFfakeWAVE")
        self.sara=SimpleNamespace(control=self.owner.control,audio_root=audio,generate=fake_audio,close=lambda:None)
        self.seen=[]
        self.seen_images=[]
        def engine(q,**kw):
            self.seen_images.append(kw.get("attachments",()))
            self.seen.append((q,kw["profile"],kw["reasoning"],kw["session"].context(q)))
            kw["info"]["usage"]={"prompt_tokens":15,"completion_tokens":4,"total_tokens":19}
            yield "Risposta ";yield "di prova."
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        self.base=f"http://127.0.0.1:{port}";self.gate=threading.Lock()
        self.server=ChatServer(self.owner,self.sara,self.gate,engine,WebSearchTool(),TimeTool(),port=port)
        self.server.start()
        self.token=self.get("/api/bootstrap")["token"]
    def tearDown(self):
        self.server.close();self.owner.close();self.temp.cleanup()
    def get(self,path):
        with urllib.request.urlopen(self.base+path) as r:return json.load(r)
    def post(self,path,obj,token=True,stream=False):
        h={"Content-Type":"application/json","Origin":self.base}
        if token:h["X-Yuki-Token"]=self.token
        req=urllib.request.Request(self.base+path,data=json.dumps(obj).encode(),headers=h)
        with urllib.request.urlopen(req) as r:
            return [json.loads(l) for l in r] if stream else json.load(r)
    def send(self,q,**kw):
        data={"message":q,"temporary":True,"profile":"balanced","reasoning":False,"voice":"silenziosa","request_id":str(uuid.uuid4()),**kw}
        return self.post("/api/send",data,stream=True)
    def test_temporary(self):
        db=self.owner.db
        self.owner.control.enable_history(True)
        self.owner.call(db.remember,"fact","ComputerTest","RAM","16 GB",confirmed=True)
        before=self.owner.call(db.rows,"SELECT * FROM sessions")
        ev=self.send("Che ComputerTest ho?",profile="deep",reasoning=True,voice="sara")
        self.assertEqual(ev[-1]["type"],"done",ev)
        self.assertEqual(self.seen[-1][1:3],("deep",True))
        self.assertEqual(self.seen[-1][3][1][0]["value"],"16 GB")
        self.assertEqual(self.owner.call(db.rows,"SELECT * FROM sessions"),before)
        self.assertEqual(self.owner.call(db.rows,"SELECT * FROM turns"),[])
        self.assertEqual(list(db.root.rglob("*.txt")),[])
        self.assertTrue(any(x["type"]=="audio" for x in ev))
        d=self.owner.control.snapshot()
        self.assertEqual(d["counts"]["requests"],0)
        self.assertEqual(d["recent"],[])
        self.assertNotIn("Che ComputerTest ho?",json.dumps(d))
        self.assertNotIn("Risposta di prova.",json.dumps(d))
        self.assertIsNone(d["current"])
        self.assertTrue(d["telemetry"]["last"]["temporary"])
        self.assertEqual(d["telemetry"]["last"]["tokens"],4)
        self.assertEqual(d["telemetry"]["last"]["prompt_tokens"],15)
        self.assertGreater(d["telemetry"]["last"]["tokens_per_s"],0)
        self.assertEqual(d["token_totals"]["reported_output"],0)
        self.assertEqual(d["telemetry"]["token_totals"]["reported_output"],4)
    def test_archive(self):
        ev=self.send("Una conversazione di prova",temporary=False)
        self.assertEqual(ev[-1]["type"],"done",ev)
        sid=ev[0]["id"]
        self.assertEqual(self.get("/api/sessions")[0]["title"],"Una conversazione di prova")
        self.assertEqual(self.get("/api/history?id="+sid)["messages"][1]["body"],"Risposta di prova.")
        self.assertTrue(list(self.owner.db.root.rglob("*.txt")))
        self.post("/api/rename",{"session":sid,"title":"Titolo nuovo"})
        self.assertEqual(self.get("/api/sessions")[0]["title"],"Titolo nuovo")
        ev=self.send("Secondo messaggio",temporary=False,session=sid)
        self.assertEqual(ev[-1]["type"],"done",ev)
        self.assertEqual(len(self.get("/api/history?id="+sid)["messages"]),4)
        self.assertEqual(self.seen[-1][3][0][-1]["content"],"Risposta di prova.")
    def test_search_archive_scope_unicode_and_focus(self):
        one=self.send("Caffè e Straße [test] 日本語",temporary=False)[0]["id"]
        two=self.send("Altro caffè",temporary=False)[0]["id"]
        self.send("Caffè PRIVATE_ONLY")
        r=self.post("/api/search",{"query":"CAFFE\u0300"})
        self.assertEqual({x["session"] for x in r["results"]},{one,two})
        self.assertNotIn("PRIVATE_ONLY",json.dumps(r))
        self.assertTrue(all("body" not in x for x in r["results"]))
        for query in ("STRASSE","[test]","日本語"):
            result=self.post("/api/search",{"query":query,"session":one})["results"]
            self.assertEqual(len(result),1)
            self.assertEqual(result[0]["session"],one)
            self.assertTrue(result[0]["snippet"])
        hit=self.post("/api/search",{"query":"Risposta","session":two})["results"][0]
        self.assertEqual(hit["role"],"assistant")
        focused=self.get("/api/history?id="+two+"&focus="+hit["message"])
        self.assertTrue(focused["focused"])
        self.assertIn(hit["message"],[x["id"] for x in focused["messages"]])
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.get("/api/history?id="+one+"&focus="+hit["message"])
        self.assertEqual(e.exception.code,400)
        for obj in ({"query":""},{"query":"a","offset":-1},{"query":"x"*201},{"query":"x","offset":True}):
            with self.assertRaises(urllib.error.HTTPError) as e:self.post("/api/search",obj)
            self.assertEqual(e.exception.code,400)
        with self.assertRaises(urllib.error.HTTPError) as e:self.post("/api/search",{"query":"caffè"},token=False)
        self.assertEqual(e.exception.code,403)

    def test_search_older_than_latest_and_pagination(self):
        db=self.owner.db
        def fixture():
            sid=db.new("Archive")
            for i in range(108):
                tid=db.begin(sid,"needle old" if i==0 else "needle "+str(i),defer=True)
                db.save(tid,"reply",defer=True)
            db.configure(sid,closed=True)
            return sid
        sid=self.owner.call(fixture)
        first=self.post("/api/search",{"query":"needle","session":sid})
        self.assertEqual(len(first["results"]),30);self.assertTrue(first["more"])
        second=self.post("/api/search",{"query":"needle","session":sid,"offset":30})
        self.assertNotEqual(first["results"][0]["message"],second["results"][0]["message"])
        old=first["results"][0]["message"]
        self.assertNotIn(old,[x["id"] for x in self.get("/api/history?id="+sid)["messages"]])
        self.assertIn(old,[x["id"] for x in self.get("/api/history?id="+sid+"&focus="+old)["messages"]])

    def test_delete_closed_archive_and_txt(self):
        sid=self.send("DELETE_FIXTURE",temporary=False)[0]["id"]
        keep=self.send("KEEP_FIXTURE",temporary=False)[0]["id"]
        db=self.owner.db
        path=self.owner.call(db.file,sid)
        self.assertTrue(path.exists())
        for obj,token,code in (({"session":sid},True,400),({"session":sid,"confirmed":"true"},True,400),({"session":sid,"confirmed":True},False,403)):
            with self.assertRaises(urllib.error.HTTPError) as e:self.post("/api/delete",obj,token=token)
            self.assertEqual(e.exception.code,code)
        with self.gate:
            with self.assertRaises(urllib.error.HTTPError) as e:self.post("/api/delete",{"session":sid,"confirmed":True})
            self.assertEqual(e.exception.code,409)
        self.assertTrue(path.exists())
        self.assertTrue(self.post("/api/delete",{"session":sid,"confirmed":True})["ok"])
        self.assertFalse(path.exists())
        self.assertEqual([x["id"] for x in self.get("/api/sessions")],[keep])
        self.assertEqual(self.post("/api/search",{"query":"DELETE_FIXTURE"})["results"],[])
        self.assertFalse(self.owner.call(db.rows,"SELECT * FROM turns WHERE session=?",sid))
        self.assertTrue(self.owner.call(db.file,keep).exists())
        self.assertEqual(self.owner.control.snapshot()["recent"],[])

    def test_delete_protected_connected_active_conflict(self):
        db=self.owner.db
        important=self.send("Protected fixture",temporary=False)[0]["id"]
        self.owner.call(db.configure,important,important=True)
        linked=self.send("Linked fixture",temporary=False)[0]["id"]
        source=self.get("/api/history?id="+linked)["messages"][0]["id"]
        self.owner.call(db.remember,"fact","fixture","value","sample",source=source,confirmed=True)
        conflict=self.send("Conflict fixture",temporary=False)[0]["id"]
        conflict_path=self.owner.call(db.file,conflict)
        conflict_path.write_text("external edit")
        self.owner.new("Terminal fixture")
        active=self.owner.sid
        for sid,part in ((important,"protetta"),(linked,"ricordi collegati"),(conflict,"TXT"),(active,"Terminale")):
            with self.assertRaises(urllib.error.HTTPError) as e:self.post("/api/delete",{"session":sid,"confirmed":True})
            self.assertEqual(e.exception.code,400)
            self.assertIn(part,json.load(e.exception)["error"])
            self.assertEqual(self.owner.call(db.session,sid)["policy"],"keep")
        self.assertEqual(conflict_path.read_text(),"external edit")
        self.assertTrue(self.owner.call(db.file,linked).exists())

    def test_vision_temporary_and_route(self):
        from tests.test_attachments import image_obj
        db=self.owner.db
        self.owner.control.enable_history(True)
        before=self.owner.call(db.rows,"SELECT * FROM sessions")
        ev=self.send("cerca online il colore di questa immagine",attachments=[image_obj()])
        self.assertEqual(ev[-1]["type"],"done",ev)
        self.assertEqual(ev[0]["route"],"qwen")
        self.assertEqual(len(self.seen_images[-1]),1)
        self.assertEqual(self.owner.call(db.rows,"SELECT * FROM sessions"),before)
        self.assertEqual(self.owner.call(db.rows,"SELECT * FROM attachments"),[])
        self.assertFalse(list(db.root.rglob("*.txt")))
        self.assertNotIn("fixture.png",json.dumps(self.owner.control.snapshot()))
        ev=self.send("",attachments=[image_obj()])
        self.assertEqual(ev[-1]["type"],"done")
        self.assertEqual(self.seen[-1][0],"Descrivi l'immagine allegata.")

    def test_vision_archive_history_download_and_delete(self):
        import hashlib
        from tests.test_attachments import image_obj
        ev=self.send("archived vision",temporary=False,attachments=[image_obj()])
        self.assertEqual(ev[-1]["type"],"done",ev)
        sid=ev[0]["id"]
        h=self.get("/api/history?id="+sid)
        meta=h["messages"][0]["attachments"][0]
        self.assertNotIn("data",meta)
        self.assertEqual(meta["mime"],"image/png")
        aid=meta["id"]
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.post("/api/attachment",{"session":sid,"attachment":aid},token=False)
        self.assertEqual(e.exception.code,403)
        other=self.send("other",temporary=False)[0]["id"]
        for wrong in (other,str(uuid.uuid4())):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.post("/api/attachment",{"session":wrong,"attachment":aid})
            self.assertEqual(e.exception.code,404)
        request=urllib.request.Request(self.base+"/api/attachment",
          data=json.dumps({"session":sid,"attachment":aid}).encode(),
          headers={"Content-Type":"application/json","Origin":self.base,"X-Yuki-Token":self.token})
        with urllib.request.urlopen(request) as r:
            self.assertEqual(r.headers["Content-Type"],"image/png")
            self.assertEqual(r.headers["Cache-Control"],"no-store")
            self.assertEqual(hashlib.sha256(r.read()).hexdigest(),meta["sha256"])
        path=self.owner.call(self.owner.db.file,sid)
        self.assertIn(aid,path.read_text())
        self.send("followup",temporary=False,session=sid)
        self.assertEqual(self.seen_images[-1],()) # no silent re-transmission
        self.assertTrue(self.post("/api/delete",{"session":sid,"confirmed":True})["ok"])
        self.assertFalse(path.exists())
        self.assertEqual(self.owner.call(self.owner.db.rows,"SELECT * FROM attachments"),[])
        with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(request)
        self.assertEqual(e.exception.code,404)

    def test_vision_invalid_remote_and_busy(self):
        from tests.test_attachments import image_obj
        from unittest.mock import patch
        db=self.owner.db
        for kwargs in ({"attachments":[{**image_obj(),"data":"invalid!"}]},
                       {"attachments":[image_obj(),image_obj()]}):
            with self.assertRaises(urllib.error.HTTPError) as e:self.send("q",temporary=False,**kwargs)
            self.assertEqual(e.exception.code,400)
        with patch("interfaces.chat.API_URL","https://example.com/v1/chat/completions"):
            with self.assertRaises(urllib.error.HTTPError) as e:self.send("q",attachments=[image_obj()])
            self.assertEqual(e.exception.code,400)
        with self.gate:
            with self.assertRaises(urllib.error.HTTPError) as e:self.send("q",attachments=[image_obj()])
            self.assertEqual(e.exception.code,409)
        self.assertEqual(self.owner.call(db.rows,"SELECT * FROM sessions"),[])
        self.assertEqual(self.seen,[])

    def test_games_without_inference(self):
        # Compatibility mode preserves the direct 0.7.6 router.
        self.server.service.tool_calling=False
        import csv
        from agents.games_db import HEADER, initial_import
        from agents.games_tool import GamesTool
        root=Path(self.temp.name)/"games"
        src=root.parent/"games.csv"
        with src.open("w",encoding="utf-8",newline="") as f:
            csv.writer(f).writerows([HEADER,["1","000123","PS2","Synthetic Title","Synthetic Title","RPG","JP"]])
        initial_import(root,src)
        self.server.service.games=GamesTool(root)
        ev=self.send("Ce l'ho Synthetic Title?",temporary=False,reasoning=True)
        self.assertEqual(ev[0]["route"],"games")
        self.assertEqual(ev[-1]["state"],"complete")
        self.assertEqual(self.seen,[])
        self.assertEqual(self.owner.control.counts["games"],1)
        self.assertEqual(self.owner.control.token_totals["reported_requests"],0)
        self.assertIn("ce l'hai",self.get("/api/history?id="+ev[0]["id"])["messages"][1]["body"].lower())
        ev=self.send("/giochi aiuto")
        self.assertEqual(ev[0]["route"],"games")
        self.assertEqual(self.owner.control.counts["games"],1)
        ev=self.send("Quali sono tutte le piattaforme su cui ho i giochi?")
        self.assertEqual(ev[0]["route"],"games")
        self.assertEqual(ev[-1]["state"],"complete")
        self.assertEqual(self.seen,[])
        for q in ("O Synthetic Title.","Oh il gioco Synthetic Title.","Ho il gioco Synthetic Title?","Tra i miei giochi c'è Synthetic Title?",
                  "Possiedo il gioco Synthetic Title?","Tra i miei giochi c'è inesistente?"):
            ev=self.send(q)
            self.assertEqual(ev[0]["route"],"games",q)
            self.assertEqual(ev[-1]["state"],"complete",q)
            self.assertEqual(self.seen,[])
        self.server.service.games=GamesTool(root/"absent")
        ev=self.send("/giochi statistiche",temporary=False)
        self.assertEqual(ev[-1]["state"],"error")
        self.assertEqual(self.owner.control.counts["errors"],1)
        self.assertEqual(self.seen,[])

    def test_native_games_chat_and_general(self):
        import csv,io
        from unittest.mock import patch
        from agents.games_db import HEADER, initial_import
        from agents.games_tool import GamesTool
        from interfaces import voice
        root=Path(self.temp.name)/"games"
        src=root.parent/"native.csv"
        with src.open("w",encoding="utf-8",newline="") as f:
            csv.writer(f).writerows([HEADER,["1","000123","PS1","Synthetic Title (no box)","Synthetic Title (no box)","RPG","JP"]])
        initial_import(root,src)
        service=self.server.service
        service.games=GamesTool(root);service.tool_calling=True;service.stream=voice.stream_yuki
        calls=[{"type":"function","id":"1","function":{"name":"games_query","arguments":json.dumps({"action":"search","query":"Synthetic Title","fields":["language"]})}}]
        def response(msg,reason):
            return io.BytesIO(json.dumps({"choices":[{"message":msg,"finish_reason":reason}],"usage":{"total_tokens":12}}).encode())
        with patch.object(voice,"open_local",side_effect=[
            response({"content":"","tool_calls":calls},"tool_calls"),
            response({"content":"Ciao."},"stop")
        ]) as m:
            ev=self.send("Quali lingue risultano per la mia copia di Synthetic Title?",temporary=False)
            text="".join(e.get("text","") for e in ev if e["type"]=="delta")
            self.assertIn("1 edizione",text);self.assertIn("JP",text)
            self.assertIn("no box",text)
            self.assertEqual(ev[-1]["state"],"complete")
            self.assertEqual(m.call_count,1)
            sid=ev[0]["id"]
            self.assertIn("000123",self.get("/api/history?id="+sid)["messages"][1]["body"])
            ev=self.send("Ciao")
            self.assertEqual("".join(e.get("text","") for e in ev if e["type"]=="delta"),"Ciao.")
            ev=self.send("/giochi statistiche")
            self.assertEqual(ev[0]["route"],"games")
            self.assertEqual(m.call_count,2)

    def test_stop_audio_preserves_text(self):
        started=threading.Event()
        rid=str(uuid.uuid4())
        old=self.server.service.audio
        def wait_audio(text,voice,cancel,send):
            from interfaces.chat import Cancelled
            started.set()
            for _ in range(300):
                if cancel.is_set(): raise Cancelled()
                threading.Event().wait(.01)
            self.fail("Audio non interrotto")
        self.server.service.audio=wait_audio
        result=[]
        t=threading.Thread(target=lambda:result.extend(self.send("Prova audio",temporary=False,voice="sara",request_id=rid)))
        t.start()
        self.assertTrue(started.wait(5))
        self.assertTrue(self.post("/api/stop-audio",{"request_id":rid})["stopped"])
        t.join(5);self.assertFalse(t.is_alive())
        self.assertEqual(result[-1]["state"],"complete")
        self.assertIn("Risposta di prova.",self.get("/api/history?id="+result[0]["id"])["messages"][1]["body"])
        self.server.service.audio=old
        self.assertEqual(self.send("Nuova domanda")[-1]["state"],"complete")

    def test_tts_direct(self):
        ev=self.send("/tts [en]Steam[/en]",voice="sara")
        self.assertEqual(ev[0]["route"],"tts")
        self.assertEqual(ev[-1]["state"],"complete")
        self.assertEqual(self.seen,[])

    def test_routes_security(self):
        ev=self.send("/time Tokyo")
        self.assertEqual(ev[0]["route"],"time")
        self.assertEqual(ev[-1]["type"],"done",ev)
        ev=self.send("15 per 35")
        self.assertEqual(ev[0]["route"],"calculator")
        self.assertIn("525",str(ev))
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.post("/api/rename",{},token=False)
        self.assertEqual(e.exception.code,403)
        with self.gate:
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.send("test")
            self.assertEqual(e.exception.code,409)
        self.assertEqual(allowed("192.168.1.100",None),"deny")
        lan=SimpleNamespace(host="192.168.1.112",network=ipaddress.IPv4Network("192.168.1.0/24"),permits=lambda ip:True)
        self.assertEqual(allowed("192.168.1.112",lan),"local")
        self.assertEqual(allowed("192.168.1.100",lan),"lan")
        self.assertEqual(allowed("192.168.2.100",lan),"deny")
        self.assertEqual(allowed("8.8.8.8",lan),"deny")
        salt=b"1234567890123456";cred={"user":"yuki","salt":salt.hex(),"hash":hash_password("testpass",salt)}
        self.assertTrue(valid_auth("Basic "+base64.b64encode(b"yuki:testpass").decode(),cred))
        self.assertFalse(valid_auth("Basic "+base64.b64encode(b"yuki:wrong").decode(),cred))

if __name__=="__main__":unittest.main()
