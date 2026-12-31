import base64
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image, PngImagePlugin

from app.attachments import parse_images, local_endpoint, MAX_ENCODED
from app.memory import Archive, ATTACHMENT_DDL, DDL, APP, read_txt, restore, validate, now, digest


def image_obj(fmt="PNG", size=(640,480), name="fixture.png"):
    out=io.BytesIO()
    im=Image.new("RGB",size,(22,145,200))
    mime={"PNG":"image/png","JPEG":"image/jpeg","WEBP":"image/webp","GIF":"image/gif"}[fmt]
    kw={}
    if fmt=="PNG":
        info=PngImagePlugin.PngInfo();info.add_text("secret","PRIVATE_FIXTURE")
        kw["pnginfo"]=info
    im.save(out,format=fmt,**kw)
    return {"name":name,"mime":mime,"data":base64.b64encode(out.getvalue()).decode()}


class AttachmentTests(unittest.TestCase):
    def test_normalize_formats_and_metadata(self):
        for fmt in ("PNG","JPEG","WEBP"):
            obj=image_obj(fmt,size=(2500,1000),name="fixture."+fmt.lower())
            a,=parse_images([obj])
            self.assertEqual((a.width,a.height),(2048,819))
            self.assertEqual(a.mime, "image/jpeg" if fmt=="JPEG" else "image/png")
            self.assertNotIn(b"PRIVATE_FIXTURE",a.data)
            with Image.open(io.BytesIO(a.data)) as im:
                im.load()
                self.assertEqual(im.size,(a.width,a.height))
                self.assertFalse(im.info.get("exif"))
            part=a.model_part()
            self.assertEqual(part["type"],"image_url")
            self.assertEqual(base64.b64decode(part["image_url"]["url"].split(",",1)[1]),a.data)

    def test_reject_invalid(self):
        obj=image_obj()
        cases = [
            None, {}, [obj,obj], [{"name":"../fixture","mime":obj["mime"],"data":obj["data"]}],
            [{**obj,"name":"a\\b.png"}], [{**obj,"name":"a\u202eb.png"}],
            [{**obj,"data":"!notbase64"}], [{**obj,"data":"data:image/png;base64,"+obj["data"]}],
            [{**obj,"mime":"image/jpeg"}], [{**obj,"mime":"image/svg+xml"}],
            [{**obj,"data":"A"*(MAX_ENCODED+1)}],
            [{**obj,"data":base64.b64encode(b"..."*5).decode()}],
            [{**obj,"data":base64.b64encode(base64.b64decode(obj["data"])[:30]).decode()}],
            [image_obj(size=(4097,10))], [image_obj(size=(3000,3000))],
            [image_obj("GIF")],
        ]
        for raw in cases:
            with self.subTest(case=type(raw).__name__),self.assertRaises(ValueError):parse_images(raw)

    def test_reject_animation(self):
        out=io.BytesIO()
        Image.new("RGB",(20,20),"red").save(out,format="PNG",save_all=True,
            append_images=[Image.new("RGB",(20,20),"blue")],duration=100,loop=0)
        obj={"name":"a.png","mime":"image/png","data":base64.b64encode(out.getvalue()).decode()}
        with self.assertRaises(ValueError):parse_images([obj])

    def test_local_only(self):
        for u in ("http://localhost:1235/v1/chat/completions","http://127.0.0.1:1235/v1/chat/completions","http://[::1]:1235/v1/chat/completions"):
            self.assertEqual(local_endpoint(u),u)
        for u in ("https://example.com/v1/chat/completions","http://192.168.1.1","http://localhost.evil.io","http://user@localhost","http://localhost?x=y"):
            with self.assertRaises(ValueError):local_endpoint(u)

    def test_v1_migration_preserves_transcript_and_old_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"memory"
            # Construct a v1 DB and v1 TXT using the same schema with images absent.
            with Archive(root,initialize=True) as a:
                sid=a.new("Legacy");tid=a.begin(sid,"old user");a.save(tid,"old answer")
                a.configure(sid,closed=True)
                p=a.file(sid);before=p.read_bytes()
                a.db.execute("DROP TABLE attachments")
                a.db.execute("DELETE FROM migrations")
                a.db.execute("INSERT INTO migrations VALUES(1,?)",(now(),))
                a.db.execute("PRAGMA user_version=1")
            # Produce a snapshot from v1 without opening it under the new Archive.
            snap=Path(d)/"legacy-backup";snap.mkdir()
            src=root/"db/yuki_core.db"
            with sqlite3.connect(src) as db, sqlite3.connect(snap/"snapshot.db") as dst:
                validate(db);db.backup(dst);validate(dst)
            (snap/"sha256.txt").write_text(digest((snap/"snapshot.db").read_bytes()))
            with Archive(root) as a:
                self.assertEqual(a.db.execute("PRAGMA user_version").fetchone()[0],3)
                self.assertEqual(p.read_bytes(),before)
                self.assertEqual(a.rows("SELECT * FROM attachments"),[])
                self.assertEqual(a.rows("SELECT version FROM migrations ORDER BY version"),[{"version":1},{"version":2},{"version":3}])
            with Archive(root) as a:self.assertEqual(p.read_bytes(),before)
            restored=Path(d)/"restored";restore(snap,restored)
            with Archive(restored) as a:
                self.assertEqual(a.file(sid).read_bytes(),before)
                self.assertEqual(a.db.execute("PRAGMA user_version").fetchone()[0],3)

    def test_archive_atomic_backup_delete(self):
        a_image,=parse_images([image_obj()])
        with tempfile.TemporaryDirectory() as d:
            with Archive(Path(d)/"memory",initialize=True) as a:
                sid=a.new("Image fixture")
                # Duplicate image violates UNIQUE(message): turn and message should roll back.
                with self.assertRaises(sqlite3.IntegrityError):
                    a.begin(sid,"bad",attachments=[a_image,a_image])
                self.assertEqual(a.rows("SELECT * FROM turns"),[])
                self.assertEqual(a.rows("SELECT * FROM attachments"),[])
                tid=a.begin(sid,"image",attachments=[a_image],operation="fixture")
                self.assertEqual(a.begin(sid,"image",attachments=[a_image],operation="fixture"),tid)
                with self.assertRaises(ValueError):a.begin(sid,"image",operation="fixture")
                a.save(tid,"image answer");a.configure(sid,closed=True)
                msg=read_txt(a.file(sid))[1][0]
                meta=msg["attachments"][0];aid=meta["id"]
                self.assertEqual(meta["sha256"],a_image.sha256)
                self.assertEqual(a.image(sid,aid),(a_image.mime,a_image.data))
                self.assertNotIn(base64.b64encode(a_image.data),a.file(sid).read_bytes())
                snap=Path(d)/"snapshot";a.snapshot(snap)
                restored=Path(d)/"restored";restore(snap,restored)
                with Archive(restored) as other:
                    self.assertEqual(other.image(sid,aid),(a_image.mime,a_image.data))
                    self.assertEqual(other.file(sid).read_bytes(),a.file(sid).read_bytes())
                p=a.file(sid)
                self.assertEqual(a.remove(sid,erase=True,confirmed=True),"removed")
                self.assertFalse(p.exists())
                self.assertEqual(a.rows("SELECT * FROM attachments"),[])
                with self.assertRaises(KeyError):a.image(sid,aid)

    def test_backup_detects_corrupt_blob(self):
        image,=parse_images([image_obj()])
        with tempfile.TemporaryDirectory() as d, Archive(Path(d)/"memory",initialize=True) as a:
            sid=a.new("fixture");tid=a.begin(sid,"image",attachments=[image]);a.save(tid,"ok")
            aid=a.one("SELECT id FROM attachments")["id"]
            a.db.execute("UPDATE attachments SET data=? WHERE id=?",(b"damaged",aid))
            with self.assertRaises(ValueError):a.image(sid,aid)
            with self.assertRaises(ValueError):validate(a.db)

    def test_existing_data_backup_restores_images(self):
        from scripts.maintenance import backup, restore as restore_backup
        image,=parse_images([image_obj()])
        with tempfile.TemporaryDirectory() as d:
            top=Path(d); root=top/"project"
            (root/"data").mkdir(parents=True)
            with Archive(root/"data/memory",initialize=True) as a:
                sid=a.new("Image fixture")
                a.save(a.begin(sid,"image",attachments=[image]),"answer")
                a.configure(sid,closed=True)
                aid=a.one("SELECT id FROM attachments")["id"]
                original=a.file(sid).read_bytes()
            out=top/"data.zip"
            backup(out,root=root,data_only=True)
            dest=top/"restored";restore_backup(out,dest)
            with Archive(dest/"data/memory") as a:
                self.assertEqual(a.image(sid,aid),(image.mime,image.data))
                self.assertEqual(a.file(sid).read_bytes(),original)
