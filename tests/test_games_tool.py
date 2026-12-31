import csv, tempfile, unittest
from pathlib import Path
from agents import games_db as db
from agents.games_tool import GamesTool, parse

class TestGamesTool(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"games"
        src=self.root.parent/"fixture.csv"
        rows=[["1","000123","PS2","Test XII","テスト１２","JRPG","JP-ENG"],
              ["2","000123","PS2-J","Test XII","テスト１２","","JP"],
              ["3","ABC","STEAM (pc)","Test XIII","テスト１３","Action RPG","EN-IT"],
              ["4","DEF","PS4","Test XII Deluxe","テスト１２デラックス","Action",""]]
        with src.open("w",encoding="utf-8",newline="") as f: csv.writer(f).writerows([db.HEADER,*rows])
        db.initial_import(self.root,src)
        self.tool=GamesTool(self.root)
    def answer(self,q): 
        result=self.tool.route(q)
        self.assertIsNotNone(result,q)
        self.assertTrue(result.ok,result)
        return result.answer
    def test_title(self):
        self.assertIn("CE L'HAI",self.answer("Ce l’ho Test XII?"))
        self.assertIn("2 edizioni",self.answer("Ho Test XII?"))
        self.assertIn("2 edizioni",self.answer("/giochi cerca テスト１２"))
        self.assertIn("PS2-J",self.answer("/giochi codice 000123"))
        self.assertIn("1 edizioni",self.answer("/giochi id 4"))
        self.assertIn("Possibili corrispondenze",self.answer("/giochi cerca Test"))
        self.assertIn("NON RISULTA",self.answer("Possiedo sconosciuto?"))
        self.assertNotIn("Test XIII",self.answer("/giochi cerca Test XII"))
    def test_filters(self):
        self.assertIn("2 voci",self.answer("Quanti giochi ho per PS2?"))
        self.assertIn("1 voci",self.answer("Quanti giochi ho per PS2-J?"))
        self.assertIn("2 voci",self.answer("/giochi genere RPG"))
        self.assertIn("2 voci",self.answer("/giochi lingua giapponese"))
        self.assertIn("1 voci",self.answer("/giochi mancanti lingua"))
        self.assertIn("4 voci",self.answer("Quanti giochi ho?"))
        self.assertNotIn("PS2:",self.answer("Quanti giochi ho?"))
        detailed=self.tool.route("/giochi statistiche")
        self.assertIn("PS2:",detailed.answer)
        self.assertNotIn("PS2:",detailed.speech)
        self.assertIn("schermo",detailed.speech)
        self.assertIn("pagina richiesta è vuota",self.answer("/giochi lista PS2 | pagina 2"))
        self.assertIn("1 voci",self.answer("/giochi lista Steam"))
    def test_platform_inventory(self):
        for question in ("Tutte le piattaforme su cui ho i giochi", "Quali sono tutte le piattaforme su cui ho i giochi?", "Su quali piattaforme ho giochi?", "Elencami le console per cui possiedo videogiochi", "Piattaforme dei miei giochi", "/giochi piattaforme", "/giochi console"):
            result=self.tool.route(question)
            self.assertTrue(result and result.ok, (question,result))
            self.assertEqual(result.detail,"Piattaforme SQLite")
            for platform in ("PS2", "PS2-J", "STEAM (pc)", "PS4"):
                self.assertIn(platform,result.answer)
            self.assertIn("4 piattaforme",result.answer)
            self.assertNotIn("PS5",result.answer)
            self.assertNotIn("PS2",result.speech)
        self.assertIn("4 piattaforme",self.answer("Su quante piattaforme ho giochi?"))
        self.assertNotIn("PS2",self.answer("Su quante piattaforme ho giochi?"))
        self.assertIn("PS2:",self.answer("Quanti giochi ho per piattaforma?"))
        self.assertFalse(self.tool.route("Quali dei miei giochi hanno una copertina rossa?").ok)
        self.assertIn("2 edizioni",self.answer("Su quali piattaforme ho il gioco Test XII?"))
        self.assertIsNone(self.tool.route("Quali piattaforme hanno giochi in esclusiva?"))
        self.assertIsNone(self.tool.route("Come posso vendere i miei giochi?"))
    def test_privacy_and_readonly(self):
        before=(self.root/db.DB_NAME).read_bytes()
        for q in ["Ho fame?", "Che ore sono?", "/web giochi PS2", "Qual è la capitale del Giappone?", "Ho un Mac?"]:
            self.assertIsNone(self.tool.route(q),q)
        self.assertIn("NON RISULTA",self.answer("/giochi cerca ' OR 1=1 --"))
        self.assertFalse(self.tool.route("/giochi lista sconosciuta").ok)
        self.assertFalse(GamesTool(self.root/"missing").route("/giochi statistiche").ok)
        self.assertEqual((self.root/db.DB_NAME).read_bytes(),before)
