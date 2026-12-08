import io,json,sys,tempfile,unittest
from pathlib import Path
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Store,validate_fields,validate_template,check_rect,DEFAULT_TEMPLATE,FIELDS,render_pages
from reports import archive_json,csv_report,word_report

class FakeAgent:
    def __init__(self,filters=None,action='search_archives'):
        self.filters=filters or {};self.action=action
    def plan(self,q):
        f={k:'' for k in ['batch_number','inspector','conclusion','date_from','date_to','status']};f.update(self.filters)
        return {'action':self.action,'filters':f,'reason':'test','unsupported':''},{'model':'test'}

class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.s=Store(Path(__file__).resolve().parents[1],self.tmp.name)
        image=Image.new('RGB',(400,600),'white');b=io.BytesIO();image.save(b,'PNG');self.raw=b.getvalue()
        self.did=self.s.add('report.png',self.raw)['id']
        folder=self.s.root/self.did;image.save(folder/'page-1.png')
        self.fields=dict(document_type='出货检验报告',batch_number='B-01',inspector='张三',inspection_date='2026-04-28',defect_rate='0.5%',conclusion='合格')
        with self.s.connect() as c:
            c.execute('INSERT INTO pages(document_id,page_number,path,width,height) VALUES(?,?,?,?,?)',(self.did,1,self.did+'/page-1.png',400,600))
            c.execute("UPDATE documents SET status='waiting_review',"+','.join(k+'=?' for k in FIELDS)+' WHERE id=?',tuple(self.fields[k] for k in FIELDS)+(self.did,))
    def tearDown(self):self.tmp.cleanup()
    def test_duplicate(self):self.assertEqual(self.s.add('renamed.png',self.raw),{'id':self.did,'duplicate':True})
    def test_path_filename(self):self.assertEqual(self.s.list()[0]['filename'],'report.png')
    def test_invalid_date(self):self.assertTrue(validate_fields({**self.fields,'inspection_date':'2026-02-30'}))
    def test_invalid_percent(self):self.assertTrue(validate_fields({**self.fields,'defect_rate':'101%'}))
    def test_invalid_conclusion(self):self.assertTrue(validate_fields({**self.fields,'conclusion':'未知'}))
    def test_outside_rect(self):
        with self.assertRaises(ValueError):check_rect([0,0,2,1])
    def test_reversed_rect(self):
        with self.assertRaises(ValueError):check_rect([.7,.7,.5,.9])
    def test_template_invalid_kind(self):
        with self.assertRaises(ValueError):validate_template({'name':'t','regions':[{'kind':'code','page':1,'rect':[0,0,.5,.5]}]})
    def test_template_page(self):
        with self.assertRaises(ValueError):validate_template({'name':'t','regions':[{'kind':'seal','page':0,'rect':[0,0,.5,.5]}]})
    def test_crop_association_hash(self):
        self.s.slice(self.did,1,'signature',[.1,.2,.8,.6]);d=self.s.get(self.did);self.assertEqual(len(d['assets']),1)
        asset=d['assets'][0]
        with Image.open(self.s.root/asset['path']) as im:self.assertEqual(im.size,(280,240))
        self.assertEqual(asset['page_number'],1);self.assertEqual(len(asset['sha256']),64)
    def test_archive_needs_confirmation(self):
        self.s.slice(self.did,1,'seal',[.1,.2,.8,.6]);d=self.s.get(self.did)
        with self.assertRaises(ValueError):self.s.review(self.did,self.fields,d['version'],False,True)
    def test_archive_needs_assets(self):
        with self.assertRaises(ValueError):self.s.review(self.did,self.fields,0,True,True)
    def test_archive_transaction(self):
        self.s.slice(self.did,1,'seal',[.1,.2,.8,.6]);d=self.s.get(self.did);r=self.s.review(self.did,self.fields,d['version'],True,True)
        self.assertEqual(r['status'],'archived');self.assertEqual(archive_json(r)['status'],'database_inserted_successfully')
        self.assertEqual(r['audits'][-1]['action'],'archive')
    def test_stale_version(self):
        self.s.slice(self.did,1,'seal',[.1,.2,.8,.6])
        with self.assertRaises(ValueError):self.s.review(self.did,self.fields,0,True,False)
    def test_manual_edit_audit(self):
        r=self.s.review(self.did,{**self.fields,'inspector':'李四'},0,False,False)
        self.assertEqual(json.loads(r['audits'][0]['before_json'])['inspector'],'张三');self.assertEqual(r['inspector'],'李四')
    def test_no_crop_archived(self):
        self.s.slice(self.did,1,'seal',[.1,.2,.8,.6]);d=self.s.get(self.did);self.s.review(self.did,self.fields,d['version'],True,True)
        with self.assertRaises(ValueError):self.s.slice(self.did,1,'seal',[.1,.2,.8,.6])
    def test_persistent_reopen(self):
        self.assertEqual(Store(self.s.resource,self.tmp.name).get(self.did)['batch_number'],'B-01')
    def test_sql_injection_literal(self):
        self.s.agent=FakeAgent({'batch_number':"' OR 1=1 --"});self.assertEqual(self.s.query('test')['total'],0)
    def test_sql_wildcard_literal(self):
        self.s.agent=FakeAgent({'batch_number':'%'});self.assertEqual(self.s.query('test')['total'],0)
    def test_query_filter(self):
        self.s.agent=FakeAgent({'conclusion':'不合格'});self.assertEqual(self.s.query('test')['total'],0)
    def test_query_summary(self):
        self.s.agent=FakeAgent();r=self.s.query('test');self.assertEqual(r['total'],1);self.assertIn('100.0%',r['answer'])
    def test_query_read_only(self):
        self.s.agent=FakeAgent(action='delete');
        with self.assertRaises(ValueError):self.s.query('delete')
        self.assertEqual(len(self.s.list()),1)
    def test_invalid_query_date(self):
        self.s.agent=FakeAgent({'date_from':'x'})
        with self.assertRaises(ValueError):self.s.query('date')
    def test_csv_formula_escape(self):
        data=csv_report([{**self.fields,'batch_number':'=1+1','status':'archived'}]).decode('utf-8-sig');self.assertIn("'=1+1",data)
    def test_word_export_valid_package(self):
        from zipfile import ZipFile
        z=ZipFile(io.BytesIO(word_report([self.s.get(self.did)])));self.assertIn('word/document.xml',z.namelist())
    def test_bad_extension(self):
        with self.assertRaises(ValueError):self.s.add('a.exe',self.raw)
    def test_invalid_image_stops(self):
        with self.assertRaises(Exception):list(render_pages(b'broken','.png'))

if __name__=='__main__':unittest.main()
