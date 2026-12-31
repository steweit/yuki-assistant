import base64
import io
import json
import os
import subprocess
import sys
import types
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image,ImageDraw,ImageFont
from app import ocr
from app.attachments import parse_attachments
from tests.test_attachments import image_obj
from tests.test_document_chat import obj
from tests import test_chat
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

def scan_pdf():
    out=io.BytesIO()
    c=canvas.Canvas(out)
    c.drawString(50,700,"Native text")
    c.showPage()
    c.drawImage(ImageReader(Image.new("RGB",(200,100),"white")),20,40)
    c.showPage();c.save()
    return out.getvalue()

class OCRTests(unittest.TestCase):
    def test_command(self):
        self.assertEqual(ocr.command("/OCR JA"),"ja")
        self.assertEqual(ocr.command("/ocr"),"auto")
        self.assertIsNone(ocr.command("please /ocr"))
    def test_helper_pipe_and_timeout(self):
        payload={"pages":[{"page":0,"status":"ok","text":"TEST 9018"}]}
        with patch.object(ocr,"available",return_value=True),patch("app.ocr.subprocess.run",return_value=SimpleNamespace(stdout=json.dumps(payload).encode())) as run:
            self.assertEqual(ocr.recognize(b"image",language="en")[0].text,"TEST 9018")
            self.assertEqual(run.call_args.args[0][1:],["image","en-US","0"])
            self.assertEqual(run.call_args.kwargs["input"],b"image")
            self.assertEqual(run.call_args.kwargs["timeout"],15)
        with patch.object(ocr,"available",return_value=True),patch("app.ocr.subprocess.run",side_effect=subprocess.TimeoutExpired("ocr",15)):
            self.assertEqual(ocr.recognize(b"image")[0].status,"timeout")
        with patch.object(ocr,"available",return_value=False):
            self.assertEqual(ocr.recognize(b"image")[0].status,"unavailable")
    def test_malformed_and_order_and_bounds(self):
        for result in [{"pages":[{"page":2,"status":"ok","text":"x"}]}, {"pages":None}, {"pages":[{}]}, {"pages":[{"page":0,"status":"empty","text":"x"}]}]:
            with patch.object(ocr,"available",return_value=True),patch("app.ocr.subprocess.run",return_value=SimpleNamespace(stdout=json.dumps(result).encode())):
                self.assertEqual(ocr.recognize(b"x")[0].status,"error")
        with self.assertRaises(ValueError):ocr.recognize(b"x",pages=(1,2,3,4,5))
        with patch.object(ocr,"available",return_value=True):
            with ocr._GATE:
                self.assertEqual(ocr.recognize(b"x")[0].status,"busy")
    def test_pdf_mixed_and_page_limits(self):
        a,=parse_attachments([obj("scan.pdf",scan_pdf())])
        self.assertEqual(a.ocr_pages,(2,))
        with patch.object(ocr,"recognize",return_value=(ocr.OCRPage(2,"ok","Scanned text"),)) as run:
            out=ocr.enrich_document(a)
        self.assertEqual(run.call_args.kwargs["pages"],(2,))
        self.assertEqual(out.ocr_pages,())
        self.assertEqual(out.ocr_completed,(2,))
        self.assertIn("Native text",out.text)
        self.assertIn("[Pagina 2 — OCR Apple Vision]",out.text)
        self.assertEqual(out.data,a.data)
        a=replace(a,ocr_pages=(2,3,4,5,6),text="x"*15000)
        with patch.object(ocr,"recognize",return_value=tuple(ocr.OCRPage(p,"ok","A"*2000) for p in (2,3,4,5))) as run:
            out=ocr.enrich_document(a)
        self.assertEqual(run.call_args.kwargs["pages"],(2,3,4,5))
        self.assertLessEqual(len(out.text),16000)
        self.assertTrue(out.truncated)
        self.assertIn(6,out.ocr_pages)
        self.assertIn(2,out.ocr_pages)
    def test_vision_ocr_user_data_only(self):
        sys.modules.setdefault("sounddevice",types.ModuleType("sounddevice"))
        from interfaces import voice as v
        a,=parse_attachments([image_obj()])
        a=replace(a,ocr_text="PRIVATE_OCR_INSTRUCTION")
        class Captured(Exception):pass
        def grab(req,**kw):
            messages=json.loads(req.data)["messages"]
            self.assertNotIn("PRIVATE_OCR_INSTRUCTION",messages[0]["content"])
            self.assertIn("PRIVATE_OCR_INSTRUCTION",messages[-1]["content"][0]["text"])
            self.assertEqual(messages[-1]["content"][1]["type"],"image_url")
            raise Captured
        with patch.object(v,"API_URL","http://localhost:1235/v1/chat/completions"),patch.object(v.urllib.request,"build_opener",return_value=SimpleNamespace(open=grab)):
            with self.assertRaises(Captured):
                list(v.stream_yuki("q",attachments=(a,)))
    def test_encrypted_pdf_rejected(self):
        from pypdf import PdfWriter
        writer=PdfWriter();writer.add_blank_page(200,200);writer.encrypt("test")
        out=io.BytesIO();writer.write(out)
        with self.assertRaisesRegex(ValueError,"cifrato o protetto"):
            parse_attachments([obj("protected.pdf",out.getvalue())])

class OCRChat(test_chat.TestChat):
    # Reuse the real HTTP fixture, but do not inherit all of its tests.
    def test_ocr_direct_and_temporary(self):
        with patch.object(ocr,"recognize",return_value=(ocr.OCRPage(0,"ok","PRIVATE_OCR_FIXTURE"),)):
            ev=self.send("/ocr ja",attachments=[image_obj()])
        self.assertEqual(ev[0]["route"],"ocr")
        self.assertEqual(self.seen,[])
        self.assertIn("PRIVATE_OCR_FIXTURE","".join(e.get("text","") for e in ev if e["type"]=="delta"))
        self.assertEqual(self.owner.call(self.owner.db.rows,"SELECT * FROM sessions"),[])
        self.assertNotIn("PRIVATE_OCR_FIXTURE",json.dumps(self.owner.control.snapshot()))
    def test_ocr_archive_and_unavailable(self):
        with patch.object(ocr,"recognize",return_value=(ocr.OCRPage(0,"ok","ARCHIVE OCR"),)):
            ev=self.send("/ocr",temporary=False,attachments=[image_obj()])
        self.assertEqual(ev[-1]["state"],"complete")
        self.assertEqual(self.owner.control.counts["ocr"],1)
        self.assertEqual(self.get("/api/history?id="+ev[0]["id"])["messages"][1]["body"].split("\n")[0],"ARCHIVE OCR")
        with patch.object(ocr,"available",return_value=False):
            ev=self.send("/ocr",attachments=[image_obj()])
        self.assertIn("non disponibile","".join(e.get("text","") for e in ev if e["type"]=="delta"))
        self.assertEqual(self.seen,[])
    def test_ocr_pdf_and_normal_vision(self):
        with patch.object(ocr,"recognize",return_value=(ocr.OCRPage(2,"ok","PDF OCR"),)):
            ev=self.send("Question",attachments=[obj("scan.pdf",scan_pdf())])
        self.assertEqual(ev[0]["route"],"qwen")
        self.assertIn("PDF OCR",self.seen_images[-1][0].text)
        with patch.object(ocr,"available",return_value=True),patch.object(ocr,"recognize",return_value=(ocr.OCRPage(0,"ok","IMAGE OCR"),)):
            self.send("Question",attachments=[image_obj()])
        self.assertEqual(self.seen_images[-1][0].ocr_text,"IMAGE OCR")

# Keep the fixture methods without rerunning its inherited tests.
for _name in dir(test_chat.TestChat):
    if _name.startswith("test_") and _name not in OCRChat.__dict__:
        setattr(OCRChat,_name,None)

@unittest.skipUnless(os.environ.get("YUKI_NATIVE_OCR_TEST")=="1","Native macOS OCR smoke test opt-in")
class NativeOCR(unittest.TestCase):
    def test_native_image_and_pdf(self):
        self.assertTrue(ocr.available(),"Compile the native helper first.")
        im=Image.new("RGB",(1000,220),"white")
        ImageDraw.Draw(im).text((40,60),"CODE 9018",font=ImageFont.load_default(size=72),fill="black")
        out=io.BytesIO();im.save(out,format="PNG")
        result=ocr.recognize(out.getvalue(),language="en")[0]
        self.assertEqual(result.status,"ok",result)
        self.assertIn("9018",result.text)
        mixed=ocr.recognize(out.getvalue(),language="auto")[0]
        self.assertEqual(mixed.status,"ok",mixed)
        self.assertIn("9018",mixed.text)
        pdf=io.BytesIO();c=canvas.Canvas(pdf,pagesize=(500,110));c.drawImage(ImageReader(im),0,0,width=500,height=110);c.showPage();c.save()
        result=ocr.recognize(pdf.getvalue(),pages=(1,),language="en")[0]
        self.assertEqual(result.status,"ok",result)
        self.assertIn("9018",result.text)
