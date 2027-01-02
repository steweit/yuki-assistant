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
        self.assertIn("1 edizione",self.answer("/giochi id 4"))
        self.assertIn("Possibili corrispondenze",self.answer("/giochi cerca Test"))
        self.assertIn("NON RISULTA",self.answer("Possiedo sconosciuto?"))
        self.assertNotIn("Test XIII",self.answer("/giochi cerca Test XII"))
    def test_title_punctuation_routing(self):
        # Independent catalogue so other inventory-count fixtures stay unchanged.
        root=self.root.parent/"punctuation"
        src=self.root.parent/"punctuation.csv"
        rows=[
            ["1","S-1","PSP","Example Saga: Peace Walker","例・平和","",""],
            ["2","S-2","PSP","Example Saga: Other Story","別","",""],
            ["3","S-3","SWITCH","Example Bros. Wonder","例","",""],
            ["4","S-4","PS4","A New Game","新","",""],
        ]
        with src.open("w",encoding="utf-8",newline="") as f: csv.writer(f).writerows([db.HEADER,*rows])
        db.initial_import(root,src)
        tool=GamesTool(root)
        for q in ("Ho Example Saga Peace Walker?","Ho Example Saga: Peace Walker?",
                  "/giochi info Example Saga Peace Walker","Ho Example Saga Peace Walker per PSP?"):
            with self.subTest(q=q):
                r=tool.route(q)
                self.assertTrue(r and r.ok)
                self.assertIn("CE L'HAI — 1 edizione",r.answer)
                self.assertIn("Example Saga: Peace Walker",r.answer)
        for q,n in (("Ho Example Saga?",2),("Ho Example Bros?",1)):
            self.assertIn(f"Possibili corrispondenze: {n}",tool.route(q).answer)
        for q in ("Ho fame?","Ho dormito?","Ho sconosciuto?","Ho a---?","Ho ...?"):
            self.assertIsNone(tool.route(q),q)
        for q in ("Ho il gioco sconosciuto?","Ho sconosciuto per PS4?",
                  "/giochi info sconosciuto","/giochi info Example Saga Peace Walker | PS4"):
            self.assertIn("NON RISULTA",tool.route(q).answer)
        self.assertFalse(tool.route("/giochi cerca ...").ok)

    def test_voice_intent_and_equivalence(self):
        root=self.root.parent/"voice"; src=root.parent/"voice.csv"
        rows=[
            ["1","S-1","PSP","Example Saga: Peace Walker","Example Saga: Peace Walker","",""],
            ["2","S-2","PS2","Example Fantasy XII","Example Fantasy XII","",""],
            ["3","S-3","PS3","Example Fantasy XIII","Example Fantasy XIII","",""],
            ["4","S-4","PS4","Example Fantasy 14","Example Fantasy 14","",""],
            ["5","S-5","PS4","Example Fantasy XIII-2","Example Fantasy XIII-2","",""],
            ["6","S-6","PSP","Example Saga: Peace Walker 2","Example Saga: Peace Walker 2","",""],
            ["7","S-7","PSP","Example Saga: Peace Walker 1 3","Example Saga: Peace Walker 1 3","",""],
        ]
        with src.open("w",encoding="utf-8",newline="") as f: csv.writer(f).writerows([db.HEADER,*rows])
        db.initial_import(root,src)
        tool=GamesTool(root)
        before=(root/db.DB_NAME).read_bytes()
        for q,title in (
            ("Ho Example Fantasy 13.","Example Fantasy XIII"),
            ("O Example Fantasy 12.","Example Fantasy XII"),
            ("Ho Example Fantasy XIV?","Example Fantasy 14"),
            ("Possiedo il gioco Example Fantasy XIII?","Example Fantasy XIII"),
            ("Possiedo il gioco Example Saga Peacewalker?","Example Saga: Peace Walker"),
            ("O Example Saga Peacewalker.","Example Saga: Peace Walker"),
            ("Tra i miei giochi c'è Example Fantasy XIII?","Example Fantasy XIII"),
            ("Nella mia collezione c'è Example Fantasy XIII?","Example Fantasy XIII"),
            ("Quello che ti sto chiedendo è se io ho Example Saga Peacewalker.","Example Saga: Peace Walker"),
            ("Mi dici se io ho Example Fantasy 12?","Example Fantasy XII"),
            ("/giochi info Example Fantasy 13 | PS3","Example Fantasy XIII"),
            ("O Example Fantasy 13 per PS3.","Example Fantasy XIII"),
        ):
            with self.subTest(q=q):
                r=tool.route(q)
                self.assertTrue(r and r.ok)
                self.assertIn("CE L'HAI — 1 edizione",r.answer)
                self.assertIn(title,r.answer)
        for q in ("O Example Saga Peacewalk.","Ho Example Saga Peacewalk?",
                  "Possiedo Example Saga Peacewaker?"):
            with self.subTest(q=q):
                r=tool.route(q)
                self.assertTrue(r and r.ok)
                self.assertIn("Titolo simile, non confermato",r.answer)
                self.assertIn("ID 1 ·",r.answer)
                self.assertNotIn("ID 6 ·",r.answer)
                self.assertNotIn("CE L'HAI",r.answer)
                self.assertNotIn("Sì, hai",r.speech)
                self.assertIn("Intendevi",r.speech)
        for q in ("Ho fame?","O fame?","Oggi vado al lavoro","O sconosciuto.",
                  "Ho dormito?","Oggi ho un problema","Ho a---?"):
            self.assertIsNone(tool.route(q),q)
        for q in ("Tra i miei giochi c'è Elden Ring?","Possiedo il gioco Elden Ring?",
                  "O il gioco Elden Ring?","Ho il gioco Example Fantasy 15?",
                  "Possiedo Example Saga Peacewalk 13?","/giochi info Example Fantasy 12 | PS4"):
            r=tool.route(q)
            self.assertTrue(r and r.ok,q)
            self.assertIn("NON RISULTA",r.answer,q)
        self.assertIn("Possibili corrispondenze",tool.route("Ho Example Saga?").answer)
        self.assertEqual(db.search(root,"S-1","code")["count"],1)
        self.assertEqual(db.search(root,"S1","code")["count"],0)
        self.assertEqual(db.search(root,"XIII","id")["count"],0)
        self.assertEqual((root/db.DB_NAME).read_bytes(),before)

    def test_three_fixed_commands_and_speech(self):
        for prefix in ("Ho il gioco", "O il gioco", "Oh il gioco",
                       "Possiedo il gioco", "Tra i miei giochi c'è"):
            for name in ("Test 12", "Unknown title"):
                with self.subTest(prefix=prefix,name=name):
                    q=f"{prefix} {name}."
                    # Routing is deterministic even with an inaccessible DB.
                    self.assertEqual(self.tool.intent(q)[0],"cerca")
                    missing=GamesTool(self.root/"missing").route(q)
                    self.assertFalse(missing.ok)
                    r=self.tool.route(q)
                    self.assertTrue(r.ok)
                    if name=="Test 12":
                        self.assertIn("2 edizioni",r.answer)
                        self.assertIn("2 edizioni su 2 piattaforme",r.speech)
                        self.assertIn("PS2",r.speech)
                        self.assertIn("PS2-J",r.speech)
                    else:
                        self.assertIn("NON RISULTA",r.answer)
        self.assertIsNone(self.tool.route("Ho fame?"))

    def test_platform_speech_all_pages(self):
        root=self.root.parent/"multi";src=root.parent/"multi.csv"
        rows=[[str(i),f"CODE-{i}","PS2" if i<=8 else "PS4","Same Title","Same Title","",""] for i in range(1,11)]
        with src.open("w",encoding="utf-8",newline="") as f: csv.writer(f).writerows([db.HEADER,*rows])
        db.initial_import(root,src)
        tool=GamesTool(root)
        for q in ("Ho il gioco Same Title?", "/giochi cerca Same Title | pagina 2"):
            r=tool.route(q)
            self.assertIn("10 edizioni su 2 piattaforme",r.speech)
            self.assertIn("PS2 (8 edizioni)",r.speech)
            self.assertIn("PS4 (2 edizioni)",r.speech)
        self.assertNotIn("Sì, hai",tool.route("/giochi cerca Same Title | pagina 3").speech)

    def test_filters(self):
        self.assertIn("2 voci",self.answer("Quanti giochi ho per PS2?"))
        self.assertIn("1 voce",self.answer("Quanti giochi ho per PS2-J?"))
        self.assertIn("2 voci",self.answer("/giochi genere RPG"))
        self.assertIn("2 voci",self.answer("/giochi lingua giapponese"))
        self.assertIn("1 voce",self.answer("/giochi mancanti lingua"))
        self.assertIn("4 voci",self.answer("Quanti giochi ho?"))
        self.assertNotIn("PS2:",self.answer("Quanti giochi ho?"))
        detailed=self.tool.route("/giochi statistiche")
        self.assertIn("PS2:",detailed.answer)
        self.assertNotIn("PS2:",detailed.speech)
        self.assertIn("schermo",detailed.speech)
        self.assertIn("pagina richiesta è vuota",self.answer("/giochi lista PS2 | pagina 2"))
        self.assertIn("1 voce",self.answer("/giochi lista Steam"))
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
