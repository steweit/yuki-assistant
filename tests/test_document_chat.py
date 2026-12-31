"""Document ingress, extraction isolation, archive lifecycle and model payload."""
import base64
import hashlib
import io
import json
import sqlite3
import subprocess
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from app.attachments import parse_attachments, DOCUMENT_MIMES, MAX_ATTACHMENT_ENCODED
from app.memory import Archive, ATTACHMENT_DDL, now, validate, restore
from tests import test_chat
from tests.test_attachments import image_obj
from tests.test_document_tool import _make_pdf_bytes, _make_xlsx_bytes, _make_docx_bytes


def obj(name="fixture.txt",data=b"PRIVATE_DOCUMENT_FIXTURE",mime=None):
    return {"name":name,"mime":mime or DOCUMENT_MIMES[Path(name).suffix][0],
            "data":base64.b64encode(data).decode()}


class Documents(unittest.TestCase):
    def test_ingress_formats(self):
        for name,data in [("fixture.txt",b"fixture"),("fixture.csv",b"a,b\n1,2"),
                          ("fixture.md",b"# title\nbody"),("fixture.json",b'{"value":42}'),
                          ("fixture.pdf",_make_pdf_bytes(["fixture"])),
                          ("fixture.docx",_make_docx_bytes()),("fixture.xlsx",_make_xlsx_bytes())]:
            with self.subTest(name=name):
                a,=parse_attachments([obj(name,data)])
                self.assertTrue(a.text)
                self.assertEqual(a.data,data)
                self.assertEqual(a.width,0)
                self.assertEqual(a.sha256,hashlib.sha256(data).hexdigest())

    def test_invalid_and_timeout(self):
        for invalid in [obj("fixture.txt",b"\x00\x01"),obj("fixture.pdf",b"not pdf"),
                        obj("fixture.txt",_make_docx_bytes()),obj("fixture.txt",b""),
                        {**obj(),"name":"../fixture.txt"},
                        {**obj(),"mime":"text/html"},{**obj(),"data":"!"},
                        {**obj(),"data":"A"*(MAX_ATTACHMENT_ENCODED+1)}]:
            with self.assertRaises(ValueError):parse_attachments([invalid])
        with patch("subprocess.run",side_effect=subprocess.TimeoutExpired("worker",30)):
            with self.assertRaisesRegex(ValueError,"30 secondi"):parse_attachments([obj()])

    def test_bounds_and_empty(self):
        a,=parse_attachments([obj(data=b"x"*50000)])
        self.assertTrue(a.truncated)
        self.assertLessEqual(len(a.text),16000)
        empty,=parse_attachments([obj("empty.pdf",_make_pdf_bytes([""]))])
        self.assertFalse(empty.text)

    def test_v2_upgrade_preserves_image_and_txt(self):
        im,=parse_attachments([image_obj()])
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"data"
            with Archive(root,initialize=True) as db:
                sid=db.new("old")
                db.save(db.begin(sid,"old image",attachments=[im]),"ok")
                aid=db.one("SELECT id FROM attachments")["id"]
                before=db.file(sid).read_bytes()
                db.db.execute("ALTER TABLE attachments RENAME TO old")
                db.db.execute(ATTACHMENT_DDL)
                db.db.execute("INSERT INTO attachments SELECT * FROM old")
                db.db.execute("DROP TABLE old")
                db.db.execute("DELETE FROM migrations")
                db.db.execute("INSERT INTO migrations VALUES(2,?)",(now(),))
                db.db.execute("PRAGMA user_version=2")
                validate(db.db)
            with Archive(root) as db:
                self.assertEqual(db.file(sid).read_bytes(),before)
                self.assertEqual(db.image(sid,aid),(im.mime,im.data))
                self.assertEqual(db.db.execute("PRAGMA user_version").fetchone()[0],3)
                doc,=parse_attachments([obj()])
                tid=db.begin(sid,"new document",attachments=[doc])
                db.save(tid,"ok"); db.configure(sid,closed=True)
                aid=db.one("SELECT id FROM attachments WHERE mime='text/plain'")["id"]
                snap=Path(d)/"snapshot";db.snapshot(snap)
                restore(snap,Path(d)/"restored")
                with Archive(Path(d)/"restored") as restored:
                    self.assertEqual(restored.image(sid,aid),(doc.mime,doc.data))
                    self.assertEqual(restored.file(sid).read_bytes(),db.file(sid).read_bytes())
                db.db.execute("UPDATE attachments SET data=? WHERE id=?",(b"damaged",aid))
                with self.assertRaises(ValueError):validate(db.db)

    def test_payload_text_only_and_local(self):
        import sys,types
        sys.modules.setdefault("sounddevice",types.ModuleType("sounddevice"))
        from interfaces import voice
        doc,=parse_attachments([obj()])
        class Captured(Exception):pass
        def grab(req,**kw):
            m=json.loads(req.data)["messages"]
            self.assertEqual([x["role"] for x in m],["system","user"])
            content=json.loads(m[-1]["content"])
            self.assertIn("PRIVATE_DOCUMENT_FIXTURE",content["documento"]["testo"])
            self.assertNotIn(base64.b64encode(doc.data).decode(),req.data.decode())
            raise Captured
        with patch.object(voice,"API_URL","http://localhost:1235/v1/chat/completions"),patch.object(
                voice.urllib.request,"build_opener",return_value=SimpleNamespace(open=grab)):
            with self.assertRaises(Captured):
                list(voice.stream_yuki("Descrivi",attachments=(doc,)))
        with patch.object(voice,"API_URL","https://example.com"):
            with self.assertRaises(ValueError):list(voice.stream_yuki("q",attachments=(doc,)))


class DocumentChat(unittest.TestCase):
    setUp=test_chat.TestChat.setUp
    tearDown=test_chat.TestChat.tearDown
    get=test_chat.TestChat.get
    post=test_chat.TestChat.post
    send=test_chat.TestChat.send

    def test_archive_and_temporary(self):
        db=self.owner.db
        ev=self.send("cerca online",attachments=[obj()])
        self.assertEqual(ev[0]["route"],"qwen")
        self.assertEqual(ev[-1]["state"],"complete")
        self.assertEqual(self.owner.call(db.rows,"SELECT * FROM attachments"),[])
        self.assertEqual(self.owner.call(db.rows,"SELECT * FROM sessions"),[])
        self.assertNotIn("PRIVATE_DOCUMENT_FIXTURE",json.dumps(self.owner.control.snapshot()))
        ev=self.send("",temporary=False,attachments=[obj()])
        sid=ev[0]["id"]
        meta=self.get("/api/history?id="+sid)["messages"][0]["attachments"][0]
        self.assertNotIn("data",meta)
        req=urllib.request.Request(self.base+"/api/attachment",
            data=json.dumps({"session":sid,"attachment":meta["id"]}).encode(),
            headers={"Origin":self.base,"X-Yuki-Token":self.token,"Content-Type":"application/json"})
        with urllib.request.urlopen(req) as r:
            self.assertEqual(r.headers["Content-Disposition"],"attachment")
            self.assertEqual(r.read(),b"PRIVATE_DOCUMENT_FIXTURE")
        self.send("followup",temporary=False,session=sid)
        self.assertEqual(self.seen_images[-1],())
        self.post("/api/delete",{"session":sid,"confirmed":True})
        self.assertEqual(self.owner.call(db.rows,"SELECT * FROM attachments"),[])
        with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(req)

    def test_empty_pdf_bypasses_model(self):
        ev=self.send("",attachments=[obj("blank.pdf",_make_pdf_bytes([""]))])
        self.assertEqual(ev[-1]["state"],"complete")
        self.assertEqual(self.seen,[])
        self.assertIn("Non è stato possibile", "".join(e["text"] for e in ev if e["type"]=="delta"))
