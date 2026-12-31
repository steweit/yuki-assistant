"""Synthetic fixture only; separate real CSV smoke test performed during packaging."""
import csv,io,tempfile,unittest,sqlite3
from pathlib import Path
import agents.games_db as g

class Games(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.top=Path(self.temp.name);self.root=self.top/"games";self.src=self.top/"source.csv"
        self.rows=[["1","ABC-123","PS2","Test XII","テスト１２","RPG","JP-ENG"],
                   ["2","ABC-123","PS2-J","Test XII","テスト１２","",""],
                   ["3","online only","epic (pc)","Test XIII","Test XIII","",""],
                   ["4","000123","EPIC (pc)","Test, special","Test","",""]]
        self.write(self.rows)
    def tearDown(self):self.temp.cleanup()
    def write(self,rows):
        with self.src.open("w",encoding="utf-8",newline="") as f:csv.writer(f).writerows([g.HEADER,*rows])
    def test_import_identity_search(self):
        self.assertEqual(g.preview(self.root,self.src)["action"],"initial_import")
        self.assertFalse(self.root.exists())
        self.assertEqual(g.initial_import(self.root,self.src)["owned"],4)
        self.assertEqual(g.initial_import(self.root,self.src)["action"],"identical")
        self.assertEqual(g.verify(self.root)["raw_rows"],4)
        self.assertEqual(g.search(self.root,"test xii","partial")["count"],2)
        self.assertEqual(g.search(self.root,"ABC-123","code")["count"],2)
        self.assertEqual(g.search(self.root,"000123","code")["count"],1)
        self.assertEqual(g.search(self.root,"Test","partial",family="ps2")["count"],2)
        self.assertEqual(g.search(self.root,"Test","partial",platform="Epic")["count"],2)
        self.assertEqual(g.search(self.root,"' OR 1=1 --","partial")["count"],0)
        self.assertEqual(g.search(self.root,"Test","partial",limit=1)["more"],True)
        with g.connect(self.root) as db:
            with self.assertRaises(sqlite3.OperationalError):db.execute("DELETE FROM collection_items")
        self.assertEqual(g.stats(self.root)["missing_genre"],3)
    def test_updates_blocked(self):
        g.initial_import(self.root,self.src)
        changed=[r.copy() for r in self.rows];changed[0][3]="Edited";self.write(changed+ [["5","x","PSP","New","New","",""]])
        self.assertEqual(g.preview(self.root,self.src)["changed"],[1])
        self.assertEqual(g.preview(self.root,self.src)["added"],[5])
        with self.assertRaises(ValueError):g.initial_import(self.root,self.src)
        self.assertEqual(g.verify(self.root)["owned"],4)
    def test_invalid(self):
        self.write(self.rows+[self.rows[0]])
        with self.assertRaises(ValueError):g.initial_import(self.root,self.src)
        self.assertFalse((self.root/g.DB_NAME).exists())
        self.write(self.rows)
        with self.assertRaises(FileNotFoundError):g.verify(self.root)
    def test_backup_restore_export(self):
        g.initial_import(self.root,self.src);out=self.top/"backup.zip"
        g.backup(self.root,out);dest=self.top/"restore"
        self.assertEqual(g.restore(out,dest),g.verify(self.root))
        with self.assertRaises(FileExistsError):g.restore(out,dest)
        exp=self.top/"original.csv";g.export_original(dest,exp)
        self.assertEqual(exp.read_bytes(),self.src.read_bytes())
        with self.assertRaises(FileExistsError):g.export_original(dest,exp)
        g.export_catalog(dest,self.top/"catalog.csv")
        with self.assertRaises(FileExistsError):g.backup(self.root,out)
        p=next((dest/"sources").iterdir());p.write_bytes(b"tampered")
        with self.assertRaises(ValueError):g.verify(dest)
if __name__=="__main__":unittest.main()
