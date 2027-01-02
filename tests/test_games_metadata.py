"""Synthetic review data only. Optionally run against the actual GMA 0.1.2 DDL."""
import csv
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from agents import games_db as db, games_metadata as gm
from agents.games_tool import GamesTool
from config.settings import games_review_path

# Minimal faithful projection of the GMA v2 schema used by the adapter.
# Actual DDL can be used via YUKI_TEST_GMA_SCHEMA_DIR, without distributing it.
FIXTURE = """
PRAGMA user_version=2;
CREATE TABLE import_runs(run_id INTEGER PRIMARY KEY,schema_version INTEGER NOT NULL,agent_version TEXT NOT NULL,created_at_utc TEXT NOT NULL,fingerprint TEXT UNIQUE NOT NULL,inputs_json TEXT NOT NULL,source_versions_json TEXT NOT NULL);
CREATE TABLE collection_items(item_id TEXT PRIMARY KEY,run_id INTEGER NOT NULL,row_no INTEGER UNIQUE NOT NULL,codice_original TEXT NOT NULL,console_original TEXT NOT NULL,title_en_original TEXT NOT NULL,title_jp_original TEXT NOT NULL,genre_original TEXT NOT NULL,languages_original TEXT NOT NULL);
CREATE TABLE review_meta(meta_id INTEGER PRIMARY KEY,review_schema_version INTEGER NOT NULL,review_agent_version TEXT NOT NULL,db_instance_id TEXT NOT NULL,dataset_fingerprint TEXT NOT NULL,baseline_sha256 TEXT NOT NULL,baseline_size_bytes INTEGER NOT NULL,initialized_at_utc TEXT NOT NULL,revision INTEGER NOT NULL);
CREATE TABLE review_batches(batch_id INTEGER PRIMARY KEY,db_instance_id TEXT,dataset_fingerprint TEXT,batch_type TEXT,group_name TEXT,status TEXT,base_revision INTEGER,applied_revision INTEGER,actions_count INTEGER,is_bulk INTEGER,snapshot_json TEXT,created_at_utc TEXT,closed_at_utc TEXT);
CREATE TABLE source_results(result_id INTEGER PRIMARY KEY,item_id TEXT NOT NULL,provider TEXT NOT NULL,original_status TEXT NOT NULL,status_group TEXT NOT NULL,warnings_json TEXT NOT NULL,payload_json TEXT NOT NULL);
CREATE TABLE source_candidates(candidate_id INTEGER PRIMARY KEY,result_id INTEGER NOT NULL,candidate_role TEXT NOT NULL,ordinal INTEGER NOT NULL,external_id TEXT NOT NULL,source_name TEXT NOT NULL,provenance_json TEXT NOT NULL,raw_ref TEXT NOT NULL);
CREATE TABLE metadata_proposals(proposal_id INTEGER PRIMARY KEY,candidate_id INTEGER NOT NULL,field_key TEXT NOT NULL,source_field TEXT NOT NULL,value_json TEXT NOT NULL,raw_ref TEXT NOT NULL,decision_status TEXT NOT NULL);
CREATE TABLE candidate_decisions(candidate_id INTEGER PRIMARY KEY,item_id TEXT NOT NULL,decision_status TEXT NOT NULL,decision_scope TEXT,reason TEXT NOT NULL,batch_id INTEGER NOT NULL,revision INTEGER NOT NULL,decided_at_utc TEXT NOT NULL);
CREATE TABLE conflicts(conflict_id INTEGER PRIMARY KEY,result_id INTEGER NOT NULL,ordinal INTEGER NOT NULL,conflict_scope TEXT NOT NULL,severity TEXT NOT NULL,field_key TEXT NOT NULL,raw_ref TEXT NOT NULL);
CREATE TABLE effective_metadata(item_id TEXT NOT NULL,field_key TEXT NOT NULL,value_json TEXT NOT NULL,origin TEXT NOT NULL,proposal_id INTEGER,candidate_id INTEGER,reason TEXT NOT NULL,batch_id INTEGER NOT NULL,revision INTEGER NOT NULL,updated_at_utc TEXT NOT NULL,PRIMARY KEY(item_id,field_key));
CREATE VIEW v_effective_with_provenance AS
SELECT em.*,sr.provider,sc.source_name,sc.external_id,cd.decision_scope
FROM effective_metadata em LEFT JOIN source_candidates sc USING(candidate_id)
LEFT JOIN source_results sr USING(result_id) LEFT JOIN candidate_decisions cd USING(candidate_id);
"""

class TestGamesMetadata(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.top=Path(temp.name); self.root=self.top/"games"; self.review=self.top/"review.sqlite"
        self.src=self.top/"input.csv"
        self.rows=[
            ["1","000123","PS2","Test XII","Test XII","Action","EN"],
            ["2","000123","PS2-J","Test XII","Test XII","JRPG","JP"],
            ["3","ABC","PS4","Test XIII","Test XIII","RPG","EN"],
            ["4","DEF","PS4","Other Saga","Other Saga","RPG","JP"],
            ["5","XYZ","PS4","Unknown","Unknown","",""],
        ]+[[str(i),"D"+str(i),"PS4","Test Extra "+str(i),"Test Extra "+str(i),"",""] for i in range(6,16)]
        with self.src.open("w",encoding="utf-8",newline="") as f:
            csv.writer(f).writerows([db.HEADER,*self.rows])
        db.initial_import(self.root,self.src)
        self.digest=hashlib.sha256(self.src.read_bytes()).hexdigest()
        self.stamp="2026-01-01T00:00:00Z"
        self.real=os.environ.get("YUKI_TEST_GMA_SCHEMA_DIR")
        with sqlite3.connect(self.review) as c:
            if self.real:
                c.executescript((Path(self.real)/"schema.sql").read_text())
            else:
                c.executescript(FIXTURE)
            c.execute("INSERT INTO import_runs VALUES(1,1,'test',?,'fingerprint',?,'{}')",
                      (self.stamp,json.dumps([{"logical_name":"inventory","sha256":self.digest}])))
            for n,row in enumerate(self.rows,1):
                c.execute("INSERT INTO collection_items VALUES(?,1,?,?,?,?,?,?,?)",(row[0],n,*row[1:]))
            if self.real:
                c.executescript((Path(self.real)/"schema_review.sql").read_text())
            c.execute("INSERT INTO review_meta VALUES(1,2,'test','instance','fingerprint','baseline',0,?,1)",(self.stamp,))
            c.execute("""INSERT INTO review_batches(batch_id,db_instance_id,dataset_fingerprint,batch_type,group_name,status,base_revision,applied_revision,actions_count,is_bulk,snapshot_json,created_at_utc,closed_at_utc)
                         VALUES(1,'instance','fingerprint','field_proposals','test','applied',0,1,1,0,'{}',?,?)""",(self.stamp,self.stamp))
            for i in range(1,6):
                self.candidate(c,i,i)
            self.proposal(c,1,1,"title","Alias XII",True)
            self.proposal(c,2,1,"genre",["Role-Playing","Adventure"],True)
            self.proposal(c,3,1,"language",["Japanese","English"],True)
            self.proposal(c,4,1,"description","An original synthetic description.",True)
            self.proposal(c,5,1,"franchise","Test Saga",True)
            self.proposal(c,6,1,"release_year",2001,True)
            self.proposal(c,7,1,"publisher","Pending Publisher")
            self.proposal(c,8,2,"title","Pending Alias")
            self.proposal(c,9,2,"developer","Conflicting A")
            self.proposal(c,10,2,"developer","Conflicting B")
            self.proposal(c,11,3,"franchise","Test Saga",True)
            self.proposal(c,12,4,"genre","Action",True)
            self.proposal(c,13,5,"language",None,True)
            self.proposal(c,14,1,"alternate_title",["テスト１２","Alternative XII"],True)
            self.proposal(c,15,2,"region","Rejected Region",status="rejected")
            self.proposal(c,16,2,"publisher","Blocked Publisher")
            self.proposal(c,17,3,"developer","Competing A")
            self.proposal(c,18,3,"developer","Competing B")
            c.execute("INSERT INTO conflicts(conflict_id,result_id,ordinal,conflict_scope,severity,field_key,raw_ref) VALUES(1,2,1,'field','warning','publisher','test')")
            c.execute("INSERT INTO effective_metadata VALUES('2','developer',?,'user',NULL,NULL,'manual',1,1,?)",(json.dumps("Manual Dev"),self.stamp))
        self.tool=GamesTool(self.root,review_path=self.review)

    def candidate(self,c,item,cid,scope="exact_edition",accepted=True,provider="launchbox"):
        c.execute("""INSERT INTO source_results(result_id,item_id,provider,original_status,status_group,warnings_json,payload_json)
                         VALUES(?,?,?,'match','proposed_match','[]','{}')""",(cid,str(item),provider))
        c.execute("""INSERT INTO source_candidates(candidate_id,result_id,candidate_role,ordinal,external_id,source_name,provenance_json,raw_ref)
                         VALUES(?,?,'proposed_match',1,?,'Synthetic source','{}','test')""",(cid,cid,str(cid)))
        if accepted:
            c.execute("INSERT INTO candidate_decisions VALUES(?,?,'accepted',?,'test',1,1,?)",(cid,str(item),scope,self.stamp))

    def proposal(self,c,pid,cid,key,value,effective=False,status="pending"):
        raw=json.dumps(value,ensure_ascii=False)
        c.execute("INSERT INTO metadata_proposals VALUES(?,?,?,?,?,?,'pending')",(pid,cid,key,key,raw,str(pid)))
        if effective:
            c.execute("UPDATE metadata_proposals SET decision_status='accepted' WHERE proposal_id=?",(pid,))
            item=c.execute("SELECT item_id FROM source_results WHERE result_id=?",(cid,)).fetchone()[0]
            c.execute("INSERT INTO effective_metadata VALUES(?,?,?,'external',?,?,'test',1,1,?)",(item,key,raw,pid,cid,self.stamp))
        elif status=="rejected":
            c.execute("UPDATE metadata_proposals SET decision_status='rejected' WHERE proposal_id=?",(pid,))

    def answer(self,q,tool=None):
        result=(tool or self.tool).route(q)
        self.assertTrue(result and result.ok,(q,result))
        return result

    def test_alias_search_and_paging(self):
        for q in ["Ho Alias XII?","/giochi cerca Alternative XII","/giochi cerca テスト１２"]:
            self.assertIn("1 edizione",self.answer(q).answer)
        self.assertIn("NON RISULTA",self.answer("/giochi cerca Pending Alias").answer)
        self.assertIn("NON RISULTA",self.answer("/giochi cerca Alias XIII").answer)
        self.assertIn("2 edizioni",self.answer("/giochi codice 000123 | PS2").answer)
        self.assertIn("1 edizione",self.answer("/giochi codice 000123 | PS2-J").answer)
        self.assertIn("Possibili corrispondenze",self.answer("/giochi cerca Test").answer)
        self.assertIn("pagina 2", self.answer("/giochi cerca Test | pagina 2").answer)

    def test_punctuation_in_review_aliases(self):
        with sqlite3.connect(self.review) as c:
            self.proposal(c,19,2,"alternate_title",["Second: Alias-XII"],True)
            c.execute("INSERT INTO effective_metadata VALUES('3','title',?,'user',NULL,NULL,'manual',1,1,?)",
                      (json.dumps("Manual: Alias-XIII"),self.stamp))
            self.proposal(c,20,2,"alternate_title","Pending: Secret-XII")
            self.proposal(c,21,4,"title","Rejected: Secret-XII",status="rejected")
        for q in ("Ho Second Alias XII?","/giochi info Second—Alias XII | PS2-J",
                  "Ho Manual Alias XIII?"):
            self.assertIn("CE L'HAI — 1 edizione",self.answer(q).answer)
        for q in ("Second Alias XIII","Pending Secret XII","Rejected Secret XII"):
            self.assertIn("NON RISULTA",self.answer("/giochi info "+q).answer)
            self.assertIsNone(self.tool.route("Ho "+q+"?"))
        self.assertIn("NON RISULTA",self.answer("/giochi info Second Alias XII | PS4").answer)

    def test_voice_equivalence_approved_aliases(self):
        with sqlite3.connect(self.review) as c:
            self.proposal(c,19,2,"alternate_title",["Example Saga: Peace Walker XII"],True)
            self.proposal(c,20,2,"alternate_title","Pending Secret XIII")
        for q in ("O Alias 12.", "Possiedo Example Saga Peacewalker 12?",
                  "Tra i miei giochi c'è Example Saga Peace Walker 12?"):
            self.assertIn("CE L'HAI — 1 edizione",self.answer(q).answer)
        r=self.answer("O Example Saga Peacewalk 12.")
        self.assertIn("Titolo simile, non confermato",r.answer)
        self.assertNotIn("CE L'HAI",r.answer)
        for q in ("Possiedo Pending Secret 13?","Possiedo Example Saga Peacewalk 13?"):
            self.assertIn("NON RISULTA",self.answer(q).answer)

    def test_detail_and_hypotheses(self):
        result=self.answer("/giochi id 1")
        self.assertIn("synthetic description",result.answer)
        self.assertIn("LaunchBox; edizione esatta",result.answer)
        self.assertIn("2001",result.answer)
        self.assertIn("IPOTESI NON CONFERMATA",result.answer)
        self.assertIn("Pending Publisher",result.answer)
        self.assertNotIn("Pending Publisher",result.speech)
        self.assertNotIn("synthetic description",result.speech)
        self.assertNotIn("Pending Publisher",self.answer("/giochi cerca Alias XII").answer)
        second=self.answer("/giochi id 2").answer
        self.assertIn("Manual Dev",second)
        self.assertNotIn("Conflicting A",second)
        self.assertNotIn("Blocked Publisher",second)
        self.assertNotIn("Rejected Region",second)
        third=self.answer("/giochi id 3").answer
        self.assertNotIn("Competing A",third)
        self.assertNotIn("Competing B",third)
        self.assertIn("Specifica l'ID",self.answer("/giochi info Test XII").answer)
        self.assertIn("Nessun metadato approvato",self.answer("/giochi info Unknown").answer)

    def test_genre_language_series(self):
        a=self.answer("/giochi genere RPG").answer
        self.assertIn("3 voci",a)
        self.assertIn("Approvati: 1; originali non verificati: 2",a)
        self.assertNotIn("Other Saga",a)
        a=self.answer("Quanti giochi ho in giapponese?").answer
        self.assertIn("3 voci",a)
        self.assertIn("Approvati: 1; originali non verificati: 2",a)
        a=self.answer("/giochi serie Test Saga | PS4").answer
        self.assertIn("1 voce",a)
        self.assertIn("potenzialmente incompleto",a)
        self.assertNotIn("Other Saga",a)
        self.assertIn("2 voci",self.answer("Quali giochi della serie Test Saga possiedo?").answer)

    def test_readonly_and_fallback(self):
        paths=[self.review,self.root/db.DB_NAME]
        before=[p.read_bytes() for p in paths]
        self.answer("/giochi id 1")
        self.answer("/giochi genere RPG")
        self.assertEqual(before,[p.read_bytes() for p in paths])
        missing=self.top/"not-created.sqlite"
        self.assertIn("non disponibile",self.answer("/giochi id 1",GamesTool(self.root,review_path=missing)).answer)
        self.assertFalse(missing.exists())
        corrupt=self.top/"corrupt.sqlite"; corrupt.write_bytes(b"not sqlite")
        self.assertIn("non disponibile",self.answer("/giochi id 1",GamesTool(self.root,review_path=corrupt)).answer)
        self.assertIn("CE L'HAI",self.answer("/giochi id 1",GamesTool(self.root)).answer)
        self.assertFalse(GamesTool(self.root).route("/giochi serie Test Saga").ok)
        with patch.object(gm,"load",side_effect=AssertionError("unnecessary metadata read")):
            self.assertIn("15 voci",self.answer("Quanti giochi ho?").answer)

    def test_import_identity(self):
        # Real archive has immutable originals: tamper only with a copy by removing
        # fixture triggers, to prove adapter does not trust a claimed hash alone.
        with sqlite3.connect(self.review) as c:
            if self.real:
                c.execute("DROP TRIGGER trg_collection_items_no_update")
            c.execute("UPDATE collection_items SET title_en_original='Other' WHERE item_id='1'")
        self.assertEqual(gm.load(self.root,self.review).status,"unavailable")
        self.assertIn("NON RISULTA",self.answer("/giochi cerca Alias XII").answer)

    def test_hash_and_schema(self):
        with sqlite3.connect(self.review) as c:
            if self.real:
                c.execute("DROP TRIGGER trg_import_runs_no_update")
            c.execute("UPDATE import_runs SET inputs_json='[]'")
        self.assertEqual(gm.load(self.root,self.review).status,"unavailable")

    def test_archived_and_new_batch(self):
        with db.connect(self.root,write=True) as c, c:
            c.execute("UPDATE collection_items SET state='archived' WHERE id=1")
            # New source has a unique canonical path; identity cannot be inherited.
            digest="a"*64
            c.execute("INSERT INTO import_batches VALUES(2,?,?,?,0,1,?)",(digest,"other.csv","sources/"+digest+".csv",self.stamp))
            c.execute("INSERT INTO import_rows VALUES(2,1,'1','NEW','PS4','New','New','','')")
            c.execute("""INSERT INTO collection_items(initial_batch_id,initial_row_no,platform_id,code,title_en,title_ja,code_norm,title_en_norm,title_ja_norm,created_at,updated_at)
                         VALUES(2,1,'ps4','NEW','New','New','new','new','new',?,?)""",(self.stamp,self.stamp))
            c.execute("""INSERT INTO collection_items(platform_id,code,title_en,title_ja,code_norm,title_en_norm,title_ja_norm,created_at,updated_at)
                         VALUES('ps4','LOCAL','Local','Local','local','local','local',?,?)""",(self.stamp,self.stamp))
        self.assertEqual(gm.load(self.root,self.review).status,"ready")
        self.assertIn("NON RISULTA",self.answer("/giochi cerca Alias XII").answer)
        self.assertNotIn("synthetic description",self.answer("/giochi cerca New").answer)
        self.assertNotIn("synthetic description",self.answer("/giochi cerca Local").answer)

    def test_scope_and_invalid_value(self):
        with sqlite3.connect(self.review) as c:
            self.candidate(c,3,20,scope="same_game_general_only",provider="libretro")
            self.proposal(c,21,20,"description","General description",True)
            if not self.real:
                self.proposal(c,22,20,"title","Wrong Edition",True)
        snap=gm.load(self.root,self.review)
        self.assertEqual(snap.status,"ready")
        self.assertIn("stesso gioco",snap.get(3,"description").source)
        self.assertIsNone(snap.get(3,"title"))
        self.assertIsNone(snap.get(5,"language"))
        self.assertEqual(snap.notice,"")
        self.assertIn("ignorati",snap.notice_for(([5],{"language"})))
        self.assertIn("NON RISULTA",self.answer("/giochi cerca Wrong Edition").answer)

    def test_date_precision_and_normalization(self):
        dates = {1:"2001", 2:"2004-02", 3:"2004-02-29", 4:"2004-01-01", 5:"2004-13-40"}
        with sqlite3.connect(self.review) as c:
            for i, original in dates.items():
                self.proposal(c,100+i,i,"release_date_iso",original,True)
        before=self.review.read_bytes()
        snap=gm.load(self.root,self.review)
        expected = {1:("2001-01-01","year"),2:("2004-02-01","month"),
                    3:("2004-02-29","day"),4:("2004-01-01","day")}
        for i,(iso,precision) in expected.items():
            value=snap.get(i,"release_date_iso")
            self.assertEqual(value.value,iso)
            self.assertEqual(value.precision,precision)
            self.assertEqual(value.original_value,dates[i])
            self.assertIn(iso,self.answer(f"/giochi id {i}").answer)
            self.assertEqual("convenzionale" in value.text,precision!="day")
        self.assertIsNone(snap.get(5,"release_date_iso"))
        self.assertIn("release_date_iso",snap.invalid_fields[5])
        self.assertEqual(before,self.review.read_bytes())
        for malformed in ("0000","2019-02-29","2018-00","2018-13","2018-1","2018-01-32","2018/01/01",True,2018):
            with self.subTest(malformed=malformed), self.assertRaises((ValueError,TypeError)):
                gm.decode("release_date_iso",json.dumps(malformed))

    def test_relevant_warnings_only(self):
        with sqlite3.connect(self.review) as c:
            self.proposal(c,104,4,"release_date_iso","2004-02-30",True)
        snap=gm.load(self.root,self.review)
        self.assertIn("release_date_iso",snap.invalid_fields[4])
        self.assertIn("language",snap.invalid_fields[5])
        for q in ("/giochi id 1","/giochi info Missing","/giochi serie Test Saga",
                  "Quanti RPG ho per PS4?", "Quanti giochi ho in giapponese per PS2?"):
            self.assertNotIn("non validi ignorati",self.answer(q).answer,q)
        self.assertIn("Data pubblicazione",self.answer("/giochi id 4").answer)
        self.assertIn("non validi ignorati",self.answer("/giochi id 4").answer)
        self.assertIn("Lingue",self.answer("/giochi id 5").answer)
        count=self.answer("Quanti giochi ho in giapponese per PS4?")
        self.assertIn("non validi ignorati",count.answer)
        self.assertNotIn("Data pubblicazione",count.answer)
        self.assertNotIn("non validi ignorati",count.speech)
        self.assertNotIn("Data pubblicazione",self.answer("/giochi lista PS4").answer)
        self.assertNotIn("non validi ignorati",self.answer("/giochi lista PS4 | pagina 2").answer)
        self.assertNotIn("non validi ignorati",self.answer("/giochi id 5 | pagina 2").answer)

    def test_speech_and_singular(self):
        r=self.answer("/giochi id 1")
        self.assertIn("1 edizione corrispondente",r.answer)
        self.assertIn("Test XII per PS2",r.speech)
        self.assertIn("Genere approvato: Role-Playing",r.speech)
        self.assertNotIn("Pending Publisher",r.speech)
        self.assertNotIn("synthetic description",r.speech)
        self.assertNotIn("metadati non validi",r.speech)
        legacy=self.answer("/giochi id 2")
        self.assertIn("PS2-J",legacy.speech)
        self.assertIn("originali, non verificato: JRPG",legacy.speech)
        self.assertNotIn("Sì, hai Test XII per",self.answer("/giochi info Test XII").speech)
        self.assertNotIn("Sì, hai",self.answer("/giochi cerca Test Extra").speech)
        unavailable=self.answer("/giochi id 1",GamesTool(self.root,review_path=self.top/"absent.sqlite"))
        self.assertIn("non disponibile",unavailable.speech)
        self.assertIn("Test XII",unavailable.speech)
        self.assertNotIn("Sì, hai",self.answer("/giochi id 1 | pagina 2").speech)

    def test_routing_settings(self):
        for q in ("Ho fame?","Che ore sono?","/web giochi PS2","Qual è la capitale del Giappone?"):
            self.assertIsNone(self.tool.route(q))
        with patch.dict(os.environ,{"YUKI_GAMES_REVIEW_DB":str(self.review)}):
            self.assertEqual(games_review_path(),self.review)
            self.assertIsNone(GamesTool(self.root).review_path)
            self.assertEqual(GamesTool().review_path,self.review)
