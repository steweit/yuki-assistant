"""Canonical WAV tests and actual HTTP/security integration; ASR itself mocked."""
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import socket
import tempfile
import unittest
from unittest.mock import patch
import urllib.request
import urllib.error
import wave
from types import SimpleNamespace
from app import audio_input
from tests import test_chat


def wav(frames=16000, rate=16000, channels=1, width=2):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\0"*(frames*channels*width))
    return out.getvalue()


class AudioInput(unittest.TestCase):
    def test_bounds(self):
        for frames, ms in [(4800, 300), (16000, 1000), (960000, 60000)]:
            self.assertEqual(audio_input.validate_wav(wav(frames)), ms)
        self.assertEqual(len(wav(960000)), audio_input.MAX_WAV_BYTES)
        for value in (None, b"", wav(4799), wav(960001), wav(rate=44100), wav(channels=2), wav(width=1)):
            with self.assertRaises(audio_input.AudioError):
                audio_input.validate_wav(value)

    def test_header_mismatches(self):
        original = wav()
        for offset, fmt, value in [(0,"4s",b"RIFX"),(4,"I",0), (8,"4s",b"xxxx"),
                                   (12,"4s",b"LIST"),(16,"I",18),(20,"H",3),
                                   (28,"I",1),(32,"H",4),(36,"4s",b"JUNK"),(40,"I",1)]:
            changed=bytearray(original)
            struct.pack_into("<"+fmt,changed,offset,value)
            with self.subTest(offset=offset),self.assertRaises(audio_input.AudioError):
                audio_input.validate_wav(bytes(changed))
        for bad in [original[:-1],original+b"\0",original[:43]]:
            with self.assertRaises(audio_input.AudioError):
                audio_input.validate_wav(bad)

    def test_subprocess_and_private_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            data=wav()
            def fake(args, **kw):
                self.assertEqual(args[:-1],["tinyasr","transcribe","--model","en-es-it-pt","--language","it","--offline"])
                p=Path(args[-1])
                self.assertEqual(p.read_bytes(),data)
                self.assertEqual(p.parent.parent,root)
                self.assertEqual(p.parent.stat().st_mode & 0o777,0o700)
                self.assertEqual(p.stat().st_mode & 0o777,0o600)
                self.assertEqual(kw["timeout"],90)
                self.assertEqual(kw["stderr"],subprocess.DEVNULL)
                self.assertTrue(kw["check"])
                return SimpleNamespace(stdout="  prova  \n")
            with patch.object(audio_input.subprocess,"run",side_effect=fake):
                result=audio_input.transcribe(data,root)
            self.assertEqual(result["text"],"prova")
            self.assertEqual(result["duration_ms"],1000)
            self.assertGreaterEqual(result["elapsed_ms"],0)
            self.assertEqual(list(root.iterdir()),[])

    def test_errors_cleanup_and_no_error_leak(self):
        with tempfile.TemporaryDirectory() as d:
            for exc,status in [(FileNotFoundError("PRIVATE_PATH"),503),
                               (subprocess.TimeoutExpired("tinyasr",90),504),
                               (subprocess.CalledProcessError(1,"tinyasr",stderr="PRIVATE_TEXT"),502),
                               (UnicodeError("PRIVATE_TEXT"),502)]:
                with self.subTest(status=status),patch.object(audio_input.subprocess,"run",side_effect=exc):
                    with self.assertRaises(audio_input.AudioError) as error:
                        audio_input.transcribe(wav(),d)
                    self.assertEqual(error.exception.status,status)
                    self.assertNotIn("PRIVATE",str(error.exception))
                    self.assertEqual(list(Path(d).iterdir()),[])
            for output in ["a"*12001,"\x00"]:
                with patch.object(audio_input.subprocess,"run",return_value=SimpleNamespace(stdout=output)):
                    with self.assertRaises(audio_input.AudioError):
                        audio_input.transcribe(wav(),d)
                self.assertEqual(list(Path(d).iterdir()),[])
            with patch.object(audio_input.subprocess,"run",return_value=SimpleNamespace(stdout=" ")):
                self.assertEqual(audio_input.transcribe(wav(),d)["text"],"")

    def test_invalid_never_launches(self):
        with tempfile.TemporaryDirectory() as d,patch.object(audio_input.subprocess,"run") as run:
            with self.assertRaises(audio_input.AudioError):
                audio_input.transcribe(b"not wav",d)
            run.assert_not_called()
            self.assertEqual(list(Path(d).iterdir()),[])

    def test_symlink_audio_root(self):
        with tempfile.TemporaryDirectory() as d:
            real=Path(d)/"real";real.mkdir()
            link=Path(d)/"link";link.symlink_to(real,target_is_directory=True)
            with self.assertRaises(audio_input.AudioError) as e:
                audio_input.transcribe(wav(),link)
            self.assertEqual(e.exception.status,503)


class AudioChat(unittest.TestCase):
    def setUp(self):
        self.fixture=test_chat.TestChat("test_temporary")
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.base=self.fixture.base
        self.token=self.fixture.token

    def request(self,data=None,**overrides):
        headers={"Content-Type":"audio/wav","Origin":self.base,"X-Yuki-Token":self.token}
        headers.update(overrides)
        req=urllib.request.Request(self.base+"/api/transcribe",data=wav() if data is None else data,
                                   method="POST",headers=headers)
        with urllib.request.urlopen(req,timeout=10) as r:
            self.assertEqual(r.headers["Cache-Control"],"no-store")
            return json.load(r)

    def error(self,code,**kw):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.request(**kw)
        self.assertEqual(e.exception.code,code)
        self.assertIn("error",json.load(e.exception))

    def test_http_success_without_conversation_or_metrics(self):
        f=self.fixture; db=f.owner.db
        before=f.owner.control.snapshot()
        with patch.object(audio_input.subprocess,"run",return_value=SimpleNamespace(stdout="PRIVATE_ASR_FIXTURE")) as run:
            result=self.request()
        run.assert_called_once()
        self.assertEqual(result["text"],"PRIVATE_ASR_FIXTURE")
        self.assertEqual(result["engine"],"tinyasr")
        self.assertEqual(f.seen,[])
        self.assertEqual(f.owner.call(db.rows,"SELECT * FROM sessions"),[])
        self.assertEqual(f.owner.call(db.rows,"SELECT * FROM turns"),[])
        self.assertEqual(list(db.root.rglob("*.txt")),[])
        self.assertEqual(list(f.sara.audio_root.iterdir()),[])
        after=f.owner.control.snapshot()
        self.assertEqual(after["counts"],before["counts"])
        self.assertEqual(after["recent"],before["recent"])
        self.assertNotIn("PRIVATE_ASR_FIXTURE",json.dumps(after))
        self.assertTrue(f.gate.acquire(blocking=False))
        f.gate.release()

    def test_auth_validation_and_shared_gate(self):
        with patch.object(audio_input.subprocess,"run") as run:
            self.error(403,**{"X-Yuki-Token":"wrong"})
            self.error(403,Origin="https://invalid.example")
            self.error(403,Host="invalid.example")
            self.error(400,**{"Content-Type":"application/json"})
            self.error(400,**{"Content-Encoding":"gzip"})
            self.error(400,data=b"x"*44)
            self.error(400,data=wav(rate=48000))
            with self.fixture.gate:
                self.error(409)
            run.assert_not_called()

    def test_oversized_content_length_and_transfer_encoding(self):
        # Small body with excessive declared size; rejected before read/ASR.
        with patch.object(audio_input.subprocess,"run") as run:
            self.error(413, data=b"x", **{"Content-Length":str(audio_input.MAX_WAV_BYTES+1)})
            self.error(400, **{"Transfer-Encoding":"chunked"})
            run.assert_not_called()

    def test_partial_upload_and_timeout(self):
        port=int(self.base.rsplit(":",1)[1])
        header=(f"POST /api/transcribe HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n"
                f"Origin: {self.base}\r\nX-Yuki-Token: {self.token}\r\n"
                "Content-Type: audio/wav\r\nContent-Length: 32044\r\n\r\n").encode()
        with patch.object(audio_input.subprocess,"run") as run:
            with socket.create_connection(("127.0.0.1",port),timeout=3) as sock:
                sock.sendall(header+b"RIFF")
                sock.shutdown(socket.SHUT_WR)
                self.assertIn(b" 400 ",sock.recv(4096))
            with patch.object(audio_input,"UPLOAD_TIMEOUT",0.15):
                with socket.create_connection(("127.0.0.1",port),timeout=3) as sock:
                    sock.sendall(header+b"RIFF")
                    self.assertIn(b" 408 ",sock.recv(4096))
            run.assert_not_called()
        with patch.object(audio_input.subprocess,"run",return_value=SimpleNamespace(stdout="ok")):
            self.assertEqual(self.request()["text"],"ok")

    def test_failure_does_not_hold_gate(self):
        with patch.object(audio_input.subprocess,"run",side_effect=subprocess.TimeoutExpired("tinyasr",90)):
            self.error(504)
        with patch.object(audio_input.subprocess,"run",return_value=SimpleNamespace(stdout="secondo")):
            self.assertEqual(self.request()["text"],"secondo")
        self.assertEqual(list(self.fixture.sara.audio_root.iterdir()),[])
