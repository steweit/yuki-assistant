"""Regression tests for the standalone calculator (stdlib only)."""
import unittest
from agents.calculator import Calculator

class Tests(unittest.TestCase):
    def setUp(self): self.c=Calculator()
    def check(self,query,expected):
        result=self.c.route(query)
        self.assertIsNotNone(result,query)
        self.assertEqual(result.answer,expected,query)
    def test_examples(self):
        for q,a in [
            ("Quanto fa 50 più 50?","100"),
            ("100 per 25","2500"),
            ("85 meno 25 più 32 per 17 quanto fa?","604"),
            ("25 più 30 per 11","355"),
            ("Quanto è il 22% di 1.500?","330"),
            ("aumenta 250 del 15%","287,5"),
            ("diminuisci 250 del 15 per cento","212,5"),
            ("dividi 1.500 per 12","125"),
            ("quanto fa 2 elevato alla decima?","1024"),
            ("quanto fa (2+3)*4","20"),
            ("quanto fa 2,5 + 3,2","5,7"),
            ("quanto fa cinquanta più cinquanta","100"),
            ("quanto fa cento per cento","10000"),
            ("quanto è il 22 per cento di millecinquecento","330"),
            ("quanto fa 1/3","circa 0,333333333333"),
            ("quanto fa -2^2","-4"),
            ("quanto fa (-2)^2","4"),
            ("quanto fa 2^3^2","512"),
            ("quanto fa 10-3-2","5"),
            ("quanto fa 0,1+0,2","0,3"),
            ("sottrai 4 da 10","6"),
            ("aggiungi 4 a 10","14"),
            ("/calc 100 * 25","2500"),
        ]: self.check(q,"Il risultato è "+a+".")
    def test_lists(self):
        self.check("Ho 5 dati: 25, 32, 11, 30 e 40. Quanto fa in totale?","Il totale è 138.")
        self.check("Fammi la media degli stessi valori","La media è 27,6.")
        self.check("massimo degli stessi valori","Il massimo è 40.")
        self.check("minimo degli stessi valori","Il minimo è 11.")
        self.check("somma 2,5; 3,2","Il totale è 5,7.")
        self.assertIn("ne ho riconosciuti",self.c.route("Ho 4 dati: 1, 2 e 3. Quanto fa in totale?").answer)
        self.assertIn("Non ho ancora",self.c.route("media degli stessi valori").answer)
    def test_screenshot_variants(self):
        self.check("Ho 5 dati 25, 32, 11, 30 e 40, quanto fanno in totale?","Il totale è 138.")
        self.check("Ho i seguenti dati 25, 32, 11, 30 e 40. Quanto fa la somma?","Il totale è 138.")
        self.check("Fammi la media degli stessi valori.","La media è 27,6.")
        self.check("Quanto fa? 40 più 50 più 12 più 77?","Il risultato è 179.")
        self.check("Quanto fa? 10 diviso 0?","Non si può dividere per zero.")
        self.check("Se somassi 25, 11, 79 e 35 e togliessi 5, quanto mi ribarrebbe?","Il risultato è 145.")
        self.check("Se sommassi 25, 11, 79 e 35 e togliessi 5, quanto mi rimarrebbe?","Il risultato è 145.")
        self.check("50 più 30 più 79 più 25.","Il risultato è 184.")
        self.check("Quanto è il 22% di 1450?","Il risultato è 319.")
        self.check("Quanto fanno 25, 32 e 11?","Il totale è 68.")
        self.check("Quanto fanno 2,5 più 2,5?","Il risultato è 5.")
        self.check("Somma 5, 6 e 7 e poi moltiplica per 2","Il risultato è 36.")
        self.check("Ho questi valori 5, 6 e 7. Quanto fanno in totale?","Il totale è 18.")
    def test_errors(self):
        self.check("quanto fa 10/0","Non si può dividere per zero.")
        for q in ["/calc __import__('os')","/calc 2**999999","/calc 1//2","/calc 2(3)","somma 1,2,3","quanto fa 2+","/calc 1e10","quanto fa 5 mele + 3 pere"]:
            self.assertIn("Non riesco",self.c.route(q).answer,q)
    def test_normal_questions(self):
        for q in ["Qual è la capitale del Burundi?", "Quanto dura Final Fantasy 7?", "Quanto vale una PS4?", "Quanto vale 1 bitcoin?", "Ho 5 videogiochi per PS2", "Che cosa pensi dell'inquinamento?"]:
            self.assertIsNone(self.c.route(q),q)

if __name__=="__main__": unittest.main(verbosity=2)
