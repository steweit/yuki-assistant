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
    def test_title_punctuation_and_identity(self):
        self.write(self.rows+[
            ["5","ABC123","PSP","Test: New—Episode (XII)","テスト・新編１２","",""],
            ["6","ABC-456","PS2-J","Test New Episode XII","別タイトル","",""],
            ["7","C-PLUS","PSP","C++ & Friends #2","シー","",""],
            ["8","PLAIN","PSP","C Friends 2","別","",""],
        ])
        g.initial_import(self.root,self.src)
        file=self.root/g.DB_NAME
        with sqlite3.connect(file) as con:
            con.execute("INSERT INTO title_aliases(item_id,alias,alias_norm,provenance,created_at) VALUES(?,?,?,?,?)",
                        (5,"Manual: Alias-XII",g.norm("Manual: Alias-XII"),"manual",g.now()))
        before=file.read_bytes()
        def ids(q,mode="exact",**kwargs):
            return [r["id"] for r in g.search(self.root,q,mode,**kwargs)["records"]]
        for q in ("Test New Episode XII","Test: New - Episode [XII]","TEST：NEW—EPISODE XII"):
            self.assertEqual(ids(q),[5,6])
        self.assertEqual(ids("Test New Episode XII",platform="PS2-J"),[6])
        self.assertEqual(ids("Test special"),[4])
        self.assertEqual(ids("Test New Episode","partial"),[5,6])
        self.assertEqual(ids("Test New Episode XIII","partial"),[])
        self.assertEqual(ids("Episode XI","partial"),[])
        self.assertEqual(ids("テスト 新編１２"),[5])
        self.assertEqual(ids("新編１２","partial"),[5])
        self.assertEqual(ids("新編１３","partial"),[])
        self.assertEqual(ids("Manual Alias XII"),[5])
        self.assertEqual(ids("Manual Alias XIII","partial"),[])
        self.assertEqual(ids("Manual Alias 12","best"),[5])
        self.assertEqual(g.search(self.root,"Manual Alias 12","best")["mode"],"equivalent")
        self.assertEqual(ids("Manual Alias 13","best"),[])
        self.assertEqual(ids("Test New Episode 12","best"),[5,6])
        self.assertEqual(ids("Test New Episode 13","best"),[])
        self.assertEqual(ids("Test New Episod 12","best"),[5,6])
        self.assertEqual(g.search(self.root,"Test New Episod 12","best")["mode"],"fuzzy")

        self.assertEqual(ids("C++ & Friends #2"),[7])
        self.assertEqual(ids("C Friends 2"),[8])
        self.assertEqual(ids("ABC-123","code"),[1,2])
        self.assertEqual(ids("ABC123","code"),[5])
        self.assertEqual(ids("000123","code"),[4])
        self.assertEqual(ids("123","code"),[])
        self.assertEqual(ids("5","id"),[5])
        self.assertEqual(ids("5.","id"),[])
        with self.assertRaises(ValueError): ids("— ... :","partial")
        self.assertEqual(file.read_bytes(),before)
        self.assertEqual(g.verify(self.root)["raw_rows"],8)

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
