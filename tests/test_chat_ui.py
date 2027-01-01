"""Optional actual-browser tests against the local Chat backend.

Run: YUKI_UI_TESTS=1 python -m unittest tests.test_chat_ui -v
Requires Playwright and Chromium (set YUKI_CHROMIUM to local binary if needed).
No dependency at runtime; default unit tests skip browser tests.
"""
import base64
import os
import unittest
from pathlib import Path
from tests import test_chat
from tests.test_attachments import image_obj


@unittest.skipUnless(os.environ.get("YUKI_UI_TESTS")=="1","Optional browser test; set YUKI_UI_TESTS=1")
class BrowserChat(unittest.TestCase):
    get=test_chat.TestChat.get
    post=test_chat.TestChat.post
    send_api=test_chat.TestChat.send

    def setUp(self):
        from playwright.sync_api import sync_playwright
        test_chat.TestChat.setUp(self)
        self.addCleanup(test_chat.TestChat.tearDown,self)
        self.pw=sync_playwright().start()
        self.addCleanup(self.pw.stop)
        options={"headless":True,"args":["--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream"]}
        if os.environ.get("YUKI_CHROMIUM"):options["executable_path"]=os.environ["YUKI_CHROMIUM"]
        self.browser=self.pw.chromium.launch(**options)
        self.addCleanup(self.browser.close)
        self.page=self.browser.new_page(accept_downloads=True,viewport={"width":1440,"height":920})
        self.errors=[]
        self.page.on("pageerror",lambda e:self.errors.append(str(e)))
        self.page.goto(self.base)
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('Pronta')")
        self.page.select_option("#voice","silenziosa")

    def png(self):
        return base64.b64decode(image_obj()["data"])

    def choose(self,name,buf,mime):
        self.page.locator("#attachment-input").set_input_files({"name":name,"mimeType":mime,"buffer":buf})

    def send(self):
        self.page.click("#send")
        self.page.wait_for_function("!document.querySelector('#send').disabled && document.querySelector('#stop').hidden")
        self.assertFalse(self.errors,self.errors)

    def test_temporary_image_and_attachment_only(self):
        p=self.page
        self.choose("prova.png",self.png(),"image/png")
        p.locator("#attachment-preview img").wait_for()
        p.wait_for_function("document.querySelector('#attachment-preview img').naturalWidth > 0")
        self.send()
        self.assertEqual(self.seen[-1][0],"Descrivi l'immagine allegata.")
        self.assertEqual(len(self.seen_images[-1]),1)
        self.assertEqual(self.owner.call(self.owner.db.rows,"SELECT * FROM attachments"),[])
        self.assertTrue(p.locator("#attachment-preview").is_hidden())
        self.assertTrue(p.locator(".user .attachment-image").is_visible())
        p.click("#new")
        self.assertEqual(p.locator(".attachment-image").count(),0)

    def test_archive_document_and_image_download(self):
        p=self.page
        p.locator("label.toggle.private").click()
        self.choose("prova.txt",b"fixture 14850","text/plain")
        p.fill("#message","Leggi il documento")
        self.send()
        self.assertEqual(p.locator(".user .attachment-name").text_content(),"prova.txt")
        with p.expect_download() as download:
            p.get_by_role("button",name="Scarica",exact=True).click()
        self.assertEqual(Path(download.value.path()).read_bytes(),b"fixture 14850")
        self.choose("prova.webp",self.png(),"image/png") # actual signature mismatches declared WebP
        self.send()
        self.assertTrue(p.locator("#attachment-preview").is_visible())
        p.get_by_role("button",name="Rimuovi",exact=True).click()
        self.choose("prova.png",self.png(),"image/png")
        self.send()
        p.get_by_role("button",name="Mostra immagine",exact=True).click()
        p.wait_for_function("document.querySelector('.user .attachment-image')?.naturalWidth > 0")
        p.get_by_role("button",name="Nascondi immagine",exact=True).click()
        self.assertEqual(p.locator(".attachment-image").count(),0)
        p.reload()
        p.wait_for_function("document.querySelector('#status').textContent.includes('Pronta')")
        p.locator(".session-row button").first.click()
        p.get_by_role("button",name="Mostra immagine",exact=True).wait_for()
        self.assertEqual(p.locator(".user .attachment-card").count(),2)
        with p.expect_download() as download:
            p.get_by_role("button",name="Scarica",exact=True).first.click()
        self.assertEqual(Path(download.value.path()).read_bytes(),b"fixture 14850")

    def test_invalid_multiple_cancel_and_paste_drop(self):
        p=self.page
        self.choose("bad.exe",b"123","application/octet-stream")
        self.assertIn("Formato",p.locator("#attachment-error").text_content())
        # Simulate paste as a real browser ClipboardEvent.
        p.locator("#message").evaluate("""(target,raw)=>{
          const dt=new DataTransfer();
          dt.items.add(new File([Uint8Array.from(atob(raw),c=>c.charCodeAt(0))],"clipboard.png",{type:"image/png"}));
          target.dispatchEvent(new ClipboardEvent("paste",{clipboardData:dt,bubbles:true,cancelable:true}));
        }""",base64.b64encode(self.png()).decode())
        p.locator("#attachment-preview img").wait_for()
        self.choose("second.txt",b"second","text/plain")
        self.assertIn("Rimuovi",p.locator("#attachment-error").text_content())
        p.get_by_role("button",name="Rimuovi",exact=True).click()
        self.assertTrue(p.locator("#attachment-preview").is_hidden())
        p.locator("#composer").evaluate("""target=>{
          const dt=new DataTransfer();dt.items.add(new File(["test"],"drag.txt",{type:"text/plain"}));
          target.dispatchEvent(new DragEvent("drop",{dataTransfer:dt,bubbles:true,cancelable:true}));
        }""")
        self.assertEqual(p.locator("#attachment-preview .attachment-name").text_content(),"drag.txt")
        p.click("#new")
        self.assertTrue(p.locator("#attachment-preview").is_hidden())
        self.assertEqual(self.seen,[])

    def test_server_rejection_preserves_message(self):
        p=self.page
        self.choose("broken.png",b"invalid image","image/png")
        p.fill("#message","Non perdere il testo")
        self.send()
        self.assertEqual(p.locator("#message").input_value(),"Non perdere il testo")
        self.assertTrue(p.locator("#attachment-preview").is_visible())
        self.assertTrue(p.locator("#attachment-error").is_visible())
        self.assertEqual(p.locator(".message").count(),0)
        self.assertEqual(self.seen,[])

    def test_voice_capture_and_ocr_button(self):
        from unittest.mock import patch
        from app.audio_input import validate_wav
        p=self.page
        p.add_init_script("""window.testStreams=[];
        const original=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
        navigator.mediaDevices.getUserMedia=async (...args)=>{
          const stream=await original(...args);window.testStreams.push(stream);return stream;
        };""")
        p.reload()
        p.wait_for_function("!document.querySelector('#record').disabled")
        p.fill("#message","Bozza")
        calls=[]
        def fake_transcribe(wav,root):
            duration=validate_wav(wav)
            calls.append(duration)
            return {"text":"prova vocale","duration_ms":1000,"elapsed_ms":1}
        with patch("app.audio_input.transcribe",side_effect=fake_transcribe):
            p.click("#record")
            p.locator("#record-stop").wait_for()
            p.wait_for_timeout(1200)
            p.click("#record-stop")
            p.wait_for_function("document.querySelector('#message').value==='Bozza prova vocale'")
            p.wait_for_function("window.testStreams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
            self.assertEqual(len(calls),1)
            p.click("#record")
            p.locator("#record-stop").wait_for()
            p.click("#record-cancel")
            p.wait_for_function("window.testStreams.length===2 && window.testStreams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
            self.assertEqual(len(calls),1)
            self.assertEqual(p.locator("#message").input_value(),"Bozza prova vocale")
        self.assertEqual(self.seen,[])
        self.assertFalse(self.errors,self.errors)
        self.choose("prova.png",self.png(),"image/png")
        p.click("#ocr-quick")
        self.assertEqual(p.locator("#message").input_value(),"Bozza prova vocale")
        p.fill("#message","")
        p.click("#ocr-quick")
        self.assertEqual(p.locator("#message").input_value(),"/ocr ja")
        p.select_option("#ocr-language","en")
        self.assertEqual(p.locator("#message").input_value(),"/ocr en")
        self.assertEqual(self.seen,[])

    def test_pending_focus_history(self):
        p=self.page
        ev=self.send_api("messaggio da trovare",temporary=False)
        sid=ev[0]["id"]
        p.reload()
        p.wait_for_function("document.querySelector('#status').textContent.includes('Pronta')")
        p.click("#search-all")
        p.fill("#search-query","messaggio da trovare")
        p.locator("#search-form button").click()
        p.locator(".search-result").first.click()
        p.locator("#focus-bar").wait_for()
        self.assertTrue(p.locator("#attach").is_disabled())
        p.click("#latest")
        p.wait_for_function("!document.querySelector('#attach').disabled")
        self.assertEqual(p.locator(".user .user-text").text_content(),"messaggio da trovare")


class AttachmentAPI(unittest.TestCase):
    setUp=test_chat.TestChat.setUp
    tearDown=test_chat.TestChat.tearDown
    get=test_chat.TestChat.get
    post=test_chat.TestChat.post
    send=test_chat.TestChat.send

    def test_attachment_metadata_in_session_event(self):
        from tests.test_document_chat import obj
        events=self.send("",temporary=False,attachments=[obj()])
        session=events[0]
        self.assertEqual(session["type"],"session")
        meta=session["attachments"][0]
        self.assertEqual(meta["name"],"fixture.txt")
        self.assertNotIn("data",meta)
        history=self.get("/api/history?id="+session["id"])
        self.assertEqual(history["messages"][0]["attachments"],session["attachments"])
        self.assertEqual(history["messages"][0]["body"],"Analizza il documento allegato.")
        events=self.send("",attachments=[image_obj()])
        self.assertNotIn("attachments",events[0])
        self.assertIsNone(events[0]["id"])

    def test_csp_preview_without_remote_or_inline_scripts(self):
        import urllib.request
        with urllib.request.urlopen(self.base) as r:
            csp=r.headers["Content-Security-Policy"]
            page=r.read().decode()
        self.assertIn("img-src 'self' blob:",csp)
        self.assertIn("script-src 'self';",csp)
        self.assertNotIn("unsafe-inline",csp)
        self.assertIn('id="attachment-input"',page)
        self.assertIn('id="attachment-preview"',page)
        self.assertIn('id="record"',page)
        self.assertIn('id="ocr-quick"',page)
        for name in ("chat_voice.mjs","browser_audio_recorder.mjs","audio_dsp.mjs","audio_worklet.js"):
            with urllib.request.urlopen(self.base+"/"+name) as r:
                self.assertEqual(r.headers.get_content_type(),"application/javascript")
                self.assertTrue(r.read())
