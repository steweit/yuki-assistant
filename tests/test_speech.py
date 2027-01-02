import unittest
from app.speech import segments,settings,DEFAULTS,language_code,VOICES
from copy import deepcopy

class TestSpeech(unittest.TestCase):
    def test_japanese(self):
        parts=segments("La parola 新聞 significa giornale.")
        self.assertIn(("ja","新聞"),parts)
        self.assertEqual(segments("新聞を読みます。"),[("ja","新聞を読みます。")])
        self.assertFalse(any("新聞" in t for l,t in parts if l!="ja"))
    def test_english(self):
        self.assertEqual(segments("Hai Steam"),[("it","Hai Steam")])
        self.assertEqual(segments("Hai Final Fantasy XIII per PlayStation 3."),[("it","Hai Final Fantasy XIII per PlayStation 3.")])
        self.assertEqual(segments("Shinbun significa giornale."),[("it","Shinbun significa giornale.")])
        self.assertEqual(segments("Hello, this is a voice test."),[("en","Hello, this is a voice test.")])
        self.assertEqual(segments("Ciao, sono Sara."),[("it","Ciao, sono Sara.")])
    def test_explicit(self):
        self.assertEqual(segments("[en]test[/en] [ja]新聞[/ja]"),[("en","test"),("ja","新聞")])
        self.assertEqual(segments("[it]Steam[/it]"),[("it","Steam")])
    def test_config(self):
        self.assertEqual(settings(DEFAULTS),DEFAULTS)
        self.assertEqual(language_code("en","bf_emma"),"b")
        bad=deepcopy(DEFAULTS);bad["en"]["speed"]=float("nan")
        with self.assertRaises(ValueError):settings(bad)
        bad=deepcopy(DEFAULTS);bad["ja"]["voice"]="/bad"
        with self.assertRaises(ValueError):settings(bad)

    def test_removed_voices(self):
        self.assertEqual(VOICES["ja"],("jf_alpha","jf_gongitsune","jm_kumo"))
        for voice in ("jf_nezumi","jf_tebukuro"):
            bad=deepcopy(DEFAULTS);bad["ja"]["voice"]=voice
            with self.assertRaises(ValueError):settings(bad)
