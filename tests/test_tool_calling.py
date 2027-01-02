import io,json,sys,types,unittest
from unittest.mock import patch
sys.modules.setdefault("sounddevice",types.ModuleType("sounddevice"))
from app.tool_calling import Registry, ToolResult, ERROR, open_local
from agents import games_query as g
from agents.games_tool import GamesTool
from tests import test_games_metadata
from interfaces import voice

def call(args,name="games_query"):
    return {"type":"function","id":"test","function":{"name":name,"arguments":json.dumps(args)}}

class NativeTools(unittest.TestCase):
    def setUp(self):
        f=test_games_metadata.TestGamesMetadata();f.setUp();self.addCleanup(f.doCleanups)
        self.games=f.tool;self.registry=g.registry(self.games)

    def test_combined_filter_and_fields(self):
        r=self.registry.dispatch([call({"action":"search","platform":"PS2","genre":"RPG","language":"Japanese","fields":["language","release_year"]})])[1]
        self.assertTrue(r.ok)
        self.assertIn("2 edizioni",r.answer)
        self.assertIn("2001",r.answer)
        self.assertIn("non disponibile",r.answer)
        self.assertIn("originale non verificato",r.answer)
        self.assertIn("ambito testo/audio",r.answer)

    def test_title_roman_and_ambiguity(self):
        r=self.registry.dispatch([call({"action":"search","query":"Test 12"})])[1]
        self.assertIn("2 edizioni",r.answer)
        self.assertIn("PS2-J",r.speech)
        r=self.registry.dispatch([call({"action":"count","query":"Test"})])[1]
        self.assertIn("Titolo non confermato",r.answer)
        r=self.registry.dispatch([call({"action":"count","query":"Test","match":"contains"})])[1]
        self.assertIn("13 edizioni",r.answer)

    def test_no_box_alias_and_original(self):
        rows=[{"id":7,"title_en":"Example (no box)","title_ja":None}]
        self.assertEqual(g._aliases(rows,self.games.snapshot())[7],["example"])
        self.assertEqual(rows[0]["title_en"],"Example (no box)")

    def test_invalid_calls_and_readonly(self):
        for calls in ([],[call({"action":"search"}),call({"action":"count"})],
                      [call({"action":"search","sql":"DROP TABLE"})],
                      [call({"action":"search","limit":True})],
                      [call({"action":"search","fields":[{}]})],
                      [call({"action":"search"},"unknown")]):
            self.assertEqual(self.registry.dispatch(calls)[1],ERROR)
        before=(self.games.root/"yuki_games.db").read_bytes()
        review=self.games.review_path.read_bytes()
        r=self.registry.dispatch([call({"action":"change","query":"new game"})])[1]
        self.assertFalse(r.ok);self.assertIn("Non ho modificato",r.answer)
        self.registry.dispatch([call({"action":"search","fields":["developer"]})])
        self.assertEqual(before,(self.games.root/"yuki_games.db").read_bytes())
        self.assertEqual(review,self.games.review_path.read_bytes())

    def test_no_review_and_no_db(self):
        r=g.query(GamesTool(self.games.root),{"action":"search","query":"Test XII","fields":["release_year"]})
        self.assertTrue(r.ok);self.assertIn("non disponibili",r.answer)
        r=g.query(GamesTool(self.games.root/"absent"),{"action":"count"})
        self.assertFalse(r.ok);self.assertNotIn("Nessuna edizione",r.answer)

    def test_same_call_native_and_no_tool(self):
        for msg,reason,expects in [
            ({"content":"NON RIPRODURRE","tool_calls":[call({"action":"count","genre":"RPG","platform":"PS2"})]},"tool_calls","2 edizioni"),
            ({"content":"Ciao."},"stop","Ciao."),
            ({"content":"NON RIPRODURRE","tool_calls":[call({"action":"search"})]},"length","Non sono riuscita"),
        ]:
            info={}
            fake={"choices":[{"message":msg,"finish_reason":reason}],"usage":{"total_tokens":12}}
            def respond(req):
                body=json.loads(req.data)
                self.assertFalse(body["stream"]);self.assertEqual(body["tool_choice"],"auto")
                self.assertEqual(len(body["tools"]),1);self.assertEqual(len([m for m in body["messages"] if m["role"]=="system"]),1)
                return io.BytesIO(json.dumps(fake).encode())
            with patch.object(voice,"open_local",side_effect=respond) as m:
                answer="".join(voice.stream_yuki("test",info=info,tool_registry=self.registry))
            self.assertEqual(m.call_count,1);self.assertIn(expects,answer)
            self.assertNotIn("NON RIPRODURRE",answer)
            if reason=="tool_calls": self.assertEqual(info["tool"],"games_query")

    def test_explicit_mutation_guard(self):
        before=(self.games.root/"yuki_games.db").read_bytes()
        review=self.games.review_path.read_bytes()
        for question in (
            "Aggiungi alla mia collezione Epic Games il gioco Benchmark Aurora (acquisto simulato).",
            "Ho appena comprato Final Fantasy XII per PS2, registralo nella mia collezione (simulazione).",
            "Registra il gioco Test XII.",
        ):
            with self.subTest(question=question), patch.object(voice,"open_local") as api:
                info={}
                answer="".join(voice.stream_yuki(question,info=info,tool_registry=self.registry))
                self.assertEqual(answer,g.CHANGE_UNAVAILABLE.answer)
                self.assertFalse(info["tool_ok"])
                self.assertEqual(info["tool_speech"],g.CHANGE_UNAVAILABLE.speech)
                api.assert_not_called()
        self.assertEqual(before,(self.games.root/"yuki_games.db").read_bytes())
        self.assertEqual(review,self.games.review_path.read_bytes())

    def test_guard_does_not_intercept_read_or_unrelated(self):
        for question in ("Ho acquistato Test XII?", "Quali giochi ho nella mia collezione?",
                         "Aggiungi un ticket.", "Quando è uscito Test XII?", "Ho fame?"):
            self.assertFalse(g.explicit_change_request(question),question)

    def test_nonlocal_rejected(self):
        import urllib.request
        with self.assertRaises(ValueError):open_local(urllib.request.Request("https://example.com/v1/chat/completions"))

    def test_duplicate_json_key(self):
        raw=call({"action":"search"})
        raw["function"]["arguments"]='{"action":"search","action":"change"}'
        self.assertEqual(self.registry.dispatch([raw])[1],ERROR)

if __name__=="__main__":unittest.main()
