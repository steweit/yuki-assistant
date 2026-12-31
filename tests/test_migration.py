import csv, json, sqlite3, tempfile, unittest, zipfile
from pathlib import Path
from app.memory import Archive, read_txt
from agents import games_db
from scripts.migrate import migrate
from scripts.maintenance import backup, restore, verify_archive, verified_tree, sha, source_files

class Migration(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.top=Path(self.temp.name)
        self.old=self.top/"old";self.old.mkdir()
        self.new=self.top/"new";self.new.mkdir()
        self.games=self.top/"games";self.csv=self.top/"source.csv"
        with self.csv.open("w",encoding="utf-8",newline="") as f:
            csv.writer(f).writerows([games_db.HEADER,["1","000123","PS2","Test Title","テスト","RPG","JP"]])
        games_db.initial_import(self.games,self.csv)
        with Archive(self.old/"data",initialize=True) as a:
            a.db.execute("INSERT INTO preferences VALUES('user_label','LegacyTest')")
            self.sid=a.new("Sessione test")
            a.save(a.begin(self.sid,"Domanda fixture"),"Risposta fixture")
            a.remember("fact","ComputerTest","RAM","16 GB",confirmed=True)
            a.configure(self.sid,closed=True)
            # emulate genuinely old SQLite, without new private name preference
            a.db.execute("DELETE FROM preferences WHERE key='user_label'")
            self.original=a.file(self.sid);self.original_bytes=self.original.read_bytes()
        (self.old/"note").mkdir();(self.old/"note"/"test.txt").write_text("Private fixture")
        (self.old/"inventario").mkdir();(self.old/"inventario/inventario.json").write_text('{"schema":1}')
        self.db=self.old/"data/db/yuki_core.db"

    def test_preview_copy_resume(self):
        before=sha(self.db)
        plan=migrate(self.old,self.new,self.games)
        self.assertEqual(plan["memory"]["sessions"],1)
        self.assertEqual(plan["games"]["owned"],1)
        self.assertFalse((self.new/"data").exists())
        actual=migrate(self.old,self.new,self.games,apply=True)
        self.assertEqual(plan["memory"],actual["memory"])
        self.assertEqual(sha(self.db),before)
        self.assertEqual(self.original.read_bytes(),self.original_bytes)
        mem=self.new/"data/memory"
        with Archive(mem) as a:
            self.assertEqual(a.user_label(),"LegacyTest")
            self.assertEqual(a.render(self.sid),self.original_bytes)
            self.assertEqual(a.file(self.sid).read_bytes(),self.original_bytes)
            self.assertEqual(read_txt(a.file(self.sid))[1][-1]["body"],"Risposta fixture")
            self.assertEqual(a.recall("ComputerTest")[0]["value"],"16 GB")
        self.assertEqual(games_db.search(self.new/"data/games","000123","code")["count"],1)
        self.assertTrue((self.new/"data/legacy/note/test.txt").exists())
        self.assertTrue((self.new/"data/inventory/inventario.json").exists())
        with self.assertRaises(FileExistsError):migrate(self.old,self.new,self.games,apply=True)
        out=self.top/"data.zip"
        backup(out,root=self.new,data_only=True)
        self.assertTrue(verify_archive(out)["data_only"])
        dest=self.top/"restored";restore(out,dest)
        self.assertEqual(verified_tree(dest),verified_tree(self.new))
        self.assertEqual(games_db.verify(dest/"data/games"),games_db.verify(self.new/"data/games"))

    def test_conflict_no_publish(self):
        self.original.write_bytes(b"corrotto")
        with self.assertRaises(ValueError):migrate(self.old,self.new,self.games,apply=True)
        self.assertFalse((self.new/"data").exists())
        self.assertEqual(self.original.read_bytes(),b"corrotto")

    def test_active_memory(self):
        with Archive(self.old/"data") as a:
            with self.assertRaises(OSError):migrate(self.old,self.new,self.games,apply=True)
        self.assertFalse((self.new/"data").exists())

    def test_source_backup_excludes_data(self):
        from app.paths import ROOT
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"source.zip"
            backup(out,root=ROOT)
            with zipfile.ZipFile(out) as z:
                self.assertEqual(set(z.namelist()),{str(rel) for _,rel in source_files(ROOT)}|{"manifest.json"})
                self.assertFalse(any(n.startswith("data/") or n.endswith((".db",".csv",".pem",".key")) for n in z.namelist()))
            restored=Path(d)/"source";restore(out,restored)
            self.assertTrue((restored/"yuki_voice.py").exists())
            self.assertFalse((restored/"data").exists())

    def test_source_screenshot_allowlist(self):
        root = self.top / "screenshots_test"
        root.mkdir()
        allowed = [
            "docs/screenshots/chat.png",
            "docs/screenshots/controlcenter.png",
            "docs/screenshots/voce.png",
        ]
        forbidden = "docs/screenshots/private.png"
        for name in allowed + [forbidden]:
            p = root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"test")
        manifest = root / "SOURCE_FILES.txt"
        manifest.write_text("\n".join(allowed) + "\n")
        self.assertEqual(
            {str(rel) for _, rel in source_files(root)},
            set(allowed),
        )
        manifest.write_text("\n".join(allowed + [forbidden]) + "\n")
        with self.assertRaisesRegex(ValueError, "Dati privati"):
            list(source_files(root))
