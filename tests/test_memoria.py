import os, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from app.memory import Archive, Conversation, read_txt, restore

class Core(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.data=self.root/'data'
        self.back=self.root/'backup'
        self.a=Archive(self.data,initialize=True)
        self.addCleanup(lambda:self.a.close())

    def reopen(self):
        self.a.close()
        self.a=Archive(self.data)

    def sample(self):
        s=self.a.new('Prova','Yuki')
        self.a.save(self.a.begin(s,'Preferisco Sara'),'Pedaggi 1200 euro')
        return s

    def test_long(self):
        s=self.a.new('Studio','jp')
        answer='  8,9\r\n    if True:\n        pass\nUtenteTest {}\nかな 📝 è  '*50
        for i in range(15):
            self.a.save(self.a.begin(s,str(i)),answer)
        self.reopen()
        head,rows=read_txt(self.a.file(s))
        self.assertEqual(rows,self.a.transcript(s))
        self.assertEqual(rows[-1]['body'],answer)
        self.assertEqual(len(self.a.search('かな',day=head['local_date'][:10],project='jp')),15)
        self.assertFalse(self.a.search('かな',day='2000-01-01'))
        self.assertEqual(len(self.a.search('E\u0300',limit=10,offset=10)),5)
        self.assertFalse(self.a.search("' OR 1=1 --"))

    def test_private(self):
        self.assertEqual(self.a.default(),'temporary')
        c=Conversation()
        c.exchange('PRIVATE_SENTINEL','abc')
        self.assertTrue(c.recent())
        c.close()
        self.assertFalse(c.recent())
        self.assertFalse(Conversation(self.a).recent())
        self.a.snapshot(self.back)
        self.assertTrue((self.back/'snapshot.db').exists())
        self.assertFalse(list(self.a.originals.rglob('*.txt')))
        for f in self.root.rglob('*'):
            if f.is_file():
                self.assertNotIn(b'PRIVATE_SENTINEL',f.read_bytes())

    def test_context(self):
        self.a.default('archive')
        c=Conversation(self.a,'Giochi')
        c.exchange('a','b')
        c.close()
        self.reopen()
        self.assertEqual(self.a.default(),'archive')
        self.a.configure(c.sid,closed=False)
        self.assertEqual(Conversation(self.a,sid=c.sid).recent(),[('a','b')])
        self.assertFalse(Conversation(self.a).recent())

    def test_idempotent(self):
        s=self.a.new('Demo')
        t=self.a.begin(s,'q',operation='1')
        self.a.save(t,'a')
        self.a.save(t,'a')
        self.assertEqual(self.a.begin(s,'q',operation='1'),t)
        with self.assertRaises(ValueError):
            self.a.begin(s,'x',operation='1')
        self.assertEqual(len(self.a.transcript(s)),2)

    def test_decision(self):
        s=self.sample()
        self.assertFalse(self.a.recall('1200'))
        source=self.a.transcript(s)[0]['id']
        with self.assertRaises(PermissionError):
            self.a.remember('fact','a','b','c')
        r=self.a.remember('decision','Yuki','voce','Sara',reason='Naturale',alternatives='Alice',source=source,confirmed=True)
        at=self.a.history(r)[0]['since']
        self.a.revise(r,'Alice',reason='Velocità',confirmed=True)
        self.assertEqual(self.a.recall(at=at)[0]['source'],source)
        self.assertEqual(self.a.recall()[0]['value'],'Alice')
        self.assertEqual(self.a.history(r)[0]['until'],self.a.history(r)[1]['since'])
        self.a.configure(s,closed=True)
        with self.assertRaises(ValueError):
            self.a.remove(s,erase=True,confirmed=True)
        self.assertEqual(self.a.forget(r,confirmed=True),[source])
        self.assertFalse(self.a.history(r))
        self.assertFalse(self.a.recall())
        self.assertTrue(self.a.search('Sara'))

    def test_rollback(self):
        r=self.a.remember('fact','Mac','RAM','18',confirmed=True)
        with self.assertRaises(KeyError):
            self.a.revise(r,'64',source='missing',confirmed=True)
        with self.assertRaises(ValueError):
            self.a.remember('fact','mac','Ram','64',confirmed=True)
        self.assertEqual(self.a.recall()[0]['value'],'18')
        with self.assertRaises(ValueError):
            self.a.remember('decision','Yuki','x','y',confirmed=True)
        self.assertEqual(len(self.a.rows("SELECT * FROM records")),1)

    def test_disk(self):
        for exc in (OSError(28,'full'),PermissionError()):
            s=self.a.new('demo')
            old=self.a.file(s).read_bytes()
            with patch.object(self.a,'_replace',side_effect=exc):
                self.a.save(self.a.begin(s,'q'),'answer')
            self.assertEqual(self.a.session(s)['state'],'pending')
            self.assertEqual(self.a.file(s).read_bytes(),old)
            self.reopen()
            self.assertEqual(self.a.session(s)['state'],'ok')
            self.assertEqual(read_txt(self.a.file(s))[1][-1]['body'],'answer')

    def test_conflict(self):
        s=self.sample()
        p=self.a.file(s)
        p.write_text('modifica')
        self.a.configure(s,closed=True)
        self.reopen()
        self.assertEqual(self.a.session(s)['state'],'conflict')
        with self.assertRaises(ValueError):
            self.a.snapshot(self.back)
        self.assertEqual(p.read_text(),'modifica')
        p.rename(self.root/'manuale')
        self.assertEqual(self.a.sync(s),'ok')

    def test_remove(self):
        s=self.sample()
        self.a.configure(s,closed=True,important=True)
        self.a.snapshot(self.back)
        with self.assertRaises(ValueError):
            self.a.remove(s,confirmed=True,backup=self.back)
        self.a.configure(s,important=False)
        with self.assertRaises(ValueError):
            self.a.remove(s,confirmed=True,backup=self.back)
        b=self.root/'second'
        self.a.snapshot(b)
        self.a.remove(s,confirmed=True,backup=b)
        self.reopen()
        self.a.repair(full=True)
        self.assertFalse(self.a.file(s).exists())
        self.assertTrue(self.a.transcript(s))
        self.a.regenerate(s,confirmed=True)
        self.assertTrue(self.a.file(s).exists())

    def test_restore(self):
        s=self.sample()
        r=self.a.remember('decision','Yuki','voice','Sara',reason='A',confirmed=True,source=self.a.transcript(s)[0]['id'])
        self.a.revise(r,'Alice',reason='B',confirmed=True)
        self.a.snapshot(self.back)
        dest=self.root/'restored'
        restore(self.back,dest)
        with Archive(dest) as other:
            self.assertEqual(other.history(r),self.a.history(r))
            self.assertEqual(other.transcript(s),self.a.transcript(s))
            self.assertEqual(other.file(s).read_bytes(),self.a.file(s).read_bytes())
        with self.assertRaises(FileExistsError):
            restore(self.back,dest)
        (self.back/'snapshot.db').write_bytes(b'broken')
        with self.assertRaises(ValueError):
            restore(self.back,self.root/'extra')

    def test_schema(self):
        with self.assertRaises(BlockingIOError):
            Archive(self.data)
        self.a.db.execute("PRAGMA user_version=99")
        self.a.close()
        with self.assertRaises(ValueError):
            Archive(self.data,initialize=True)

    def test_missing(self):
        self.sample()
        self.a.close()
        self.a.path.rename(self.root/'saved')
        with self.assertRaises(FileNotFoundError):
            Archive(self.data,initialize=True)

    def test_export(self):
        s=self.sample()
        p=self.root/'export.txt'
        self.a.export(s,p)
        with self.assertRaises(FileExistsError):
            self.a.export(s,p)
        p.write_bytes(p.read_bytes()[:-2])
        with self.assertRaises(ValueError):
            read_txt(p)

    def test_state(self):
        s=self.a.new('test')
        t=self.a.begin(s,'q',route='calculator')
        self.a.save(t,'12',meta={'tokens':0})
        self.a.audio(t,'error')
        self.assertEqual(self.a.transcript(s)[1]['role'],'tool')
        self.assertEqual(self.a.transcript(s)[1]['state'],'complete')

    def crash(self,s,body):
        self.a.close()
        r=subprocess.run([sys.executable,'-c',
            'from app.memory import *\nimport sys\na=Archive(sys.argv[1])\ns=sys.argv[2]\n'+body,
            str(self.data),s],cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(r.returncode,23)
        self.reopen()

    def test_crash_before_commit(self):
        s=self.sample()
        self.crash(s,"with a.tx():\n a.db.execute('DELETE FROM sessions')\n os._exit(23)")
        self.assertEqual(len(self.a.transcript(s)),2)

    def test_crash_commit(self):
        s=self.a.new('prova')
        self.crash(s,"a.sync=lambda sid:os._exit(23)\na.begin(s,'q')")
        self.assertEqual(self.a.transcript(s)[0]['state'],'interrupted')
        self.assertEqual(self.a.session(s)['state'],'ok')

    def test_crash_draft(self):
        s=self.a.new('prova')
        self.crash(s,"a.save(a.begin(s,'q'),'bozza',state='open')\nos._exit(23)")
        row=read_txt(self.a.file(s))[1][-1]
        self.assertEqual((row['state'],row['body']),('interrupted','bozza'))

    def test_crash_write(self):
        s=self.a.new('prova')
        self.crash(s,"def fail(p,d):\n p.with_suffix('.yuki-tmp').write_bytes(d[:17])\n os._exit(23)\na._replace=fail\na.begin(s,'q')")
        self.assertEqual(self.a.file(s).read_bytes(),self.a.render(s))
        self.assertFalse(list(self.data.rglob('*.yuki-tmp')))

    def test_crash_replace(self):
        s=self.a.new('prova')
        self.crash(s,"old=a._replace\ndef fail(p,d):\n old(p,d)\n os._exit(23)\na._replace=fail\na.begin(s,'q',operation='retry')")
        self.a.begin(s,'q',operation='retry')
        self.assertEqual(len(read_txt(self.a.file(s))[1]),1)
        self.assertEqual(self.a.session(s)['state'],'ok')

    def test_crash_erase(self):
        s=self.sample()
        self.a.configure(s,closed=True)
        p=self.a.file(s)
        self.crash(s,"a.sync=lambda sid:os._exit(23)\na.remove(s,erase=True,confirmed=True)")
        self.assertFalse(p.exists())
        self.assertFalse(self.a.search('Sara'))
        self.assertFalse(self.a.transcript(s))

    def test_forget_context(self):
        s=self.sample()
        c=Conversation(self.a,sid=s)
        r=self.a.remember('preference','Yuki','voce','Sara',source=self.a.transcript(s)[0]['id'],confirmed=True)
        self.assertTrue(c.recent())
        self.a.forget(r,confirmed=True)
        self.assertFalse(c.recent())
        self.assertTrue(self.a.search('Sara'))

    def test_pending_erase(self):
        s=self.sample()
        p=self.a.file(s)
        self.a.configure(s,closed=True)
        p.write_text('modifica')
        self.assertEqual(self.a.remove(s,erase=True,confirmed=True),'conflict')
        self.assertFalse(self.a.search('Sara'))
        self.assertFalse(self.a.transcript(s))
        with self.assertRaises(PermissionError):
            self.a.export(s,self.root/'extra')
        p.rename(self.root/'manuale')
        self.reopen()
        self.assertFalse(p.exists())
        with self.assertRaises(KeyError):
            self.a.session(s)

    def test_diagnostics(self):
        s=self.sample()
        with self.assertRaises(ValueError):
            self.a.begin(s,'test',route='tts')
        with self.assertRaises(PermissionError):
            self.a.remove(s,erase=True)
        self.assertEqual(len(self.a.transcript(s)),2)

    def test_missing_txt(self):
        s=self.sample()
        p=self.a.file(s)
        raw=p.read_bytes()
        p.unlink()
        self.a.repair(full=True)
        self.assertEqual(p.read_bytes(),raw)

if __name__=='__main__':
    unittest.main(verbosity=2)
