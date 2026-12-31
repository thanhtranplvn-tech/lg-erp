import sqlite3
import unittest

import auth
import ceo_ra
import crm
import legal_documents as legal
from legal_library_views import legal_page
import products
import records
import test_quality_lots


CEO = ('director','member','ra,products','Giám đốc','management','Tổng giám đốc')
RA = ('compiler','member','ra,products','Người lập','ra','Nhân viên')
SALES = ('sales','member','sales,products','Kinh doanh','sales','Nhân viên')
ALLOWED = {'ra', 'products'}
DAY = '2027-01-02'
PROFILE = dict(section='product', action='upload', company_product='1', title='Viên thử <01>',
               classification='TPBS', reference='0001/CB', issued='2026-12-01', expires='2027-01-31',
               regulatory='Đã có kết quả', sharing='internal')
FIELDS = dict(title='Bản RA <nội bộ>', stage='Nộp hồ sơ', status='Đang xử lý', progress='50',
              due_date='2027-01-01')


class DeclarationTest(unittest.TestCase):
    def setUp(self):
        self.db = db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        crm.initialize(db)
        auth.initialize_auth(db)
        legal.initialize_legal_documents(db)
        products.initialize_products(db)
        records.initialize_records(db,{})
        with db:
            db.executemany("""INSERT INTO users(username,role,modules,full_name,department,position,password_hash)
                           VALUES(?,?,?,?,?,?,'')""",[CEO,RA,SALES])
            db.execute("INSERT INTO customers(name,owner) VALUES('Cùng tên','sales')")
            db.execute("""INSERT INTO opportunities(customer_id,product,stage,market,order_type)
                          VALUES(1,'Viên thử <01>','new','domestic','new')""")
        self.access = legal.legal_access(RA, ALLOWED)
        self.id = records.create_record(db,'ra',dict(FIELDS, owner='compiler'),author='compiler')

    def profile(self):
        doc = legal.save_legal_document(self.db,self.access,None,PROFILE,dict(copies=[('file.pdf',b'sample')]))
        version = legal.visible(self.db,self.access,doc)[0]['id']
        legal.save_legal_document(self.db,self.access,doc,dict(action='approve',version=str(version)),None)
        return doc, str(version)

    def test_live_only_empty_coverage_and_permissions(self):
        self.assertIsNone(ceo_ra.snapshot(self.db,RA,ALLOWED,DAY))
        self.assertIsNone(ceo_ra.snapshot(self.db,SALES,ALLOWED,DAY))
        first = ceo_ra.snapshot(self.db,CEO,ALLOWED,DAY)
        self.assertEqual((first['total'],first['covered'],first['latest']), (1,0,''))
        self.assertFalse(first['rows'][0]['complete'])
        self.assertEqual(first['rows'][0]['label'],'RA quá hạn')
        self.assertEqual(first['rows'][0]['owner'],'Người lập · compiler')
        with self.db:
            self.db.execute("UPDATE work_records SET kind='demo'")
        self.assertEqual(ceo_ra.snapshot(self.db,CEO,ALLOWED,DAY)['rows'],[])
        self.assertFalse(ceo_ra.record_links(self.db,self.id,SALES,ALLOWED))

    def test_manual_link_survives_revision_and_does_not_mask_expiry(self):
        doc,version = self.profile()
        event = dict(action='link_product',last_link='0',version=version,target=f'ra:{self.id}')
        legal.save_legal_document(self.db,self.access,doc,event,None)
        legal.initialize_legal_documents(self.db)
        records.add_update(self.db,'ra',self.id,'compiler',dict(FIELDS,owner='compiler',note='Đã nộp'),None)
        with self.db:
            self.db.execute("UPDATE work_updates SET created_at='2027-01-01T17:01:00+00:00'")
        current = ceo_ra.snapshot(self.db,CEO,ALLOWED,DAY)
        self.assertEqual((current['total'],current['covered']), (2,2))
        self.assertTrue(all(r['complete'] for r in current['rows']))
        self.assertEqual({url for row in current['rows'] for _,url in row['links']},
                         {f'/records/ra/{self.id}',f'{legal.LEGAL_URL}/{doc}'})
        self.assertIn('Công bố sắp hết hạn', [r['label'] for r in current['rows']])
        self.assertIn('2027-01-02',[r['updated'] for r in current['rows']])
        self.assertIn('Viên thử &lt;01&gt;', ceo_ra.record_links(self.db,self.id,RA,ALLOWED))
        self.assertIn(f'/records/ra/{self.id}',legal_page(self.db,doc,'token',self.access,{}))
        legal.save_legal_document(self.db,self.access,doc,dict(PROFILE,base=version,expires='2099-01-01'),None)
        with self.assertRaises(ValueError):
            legal.save_legal_document(self.db,self.access,doc,dict(event,action='unlink_product',
                                      last_link='1',reason='Kiểm tra'),None)
        self.db.execute('PRAGMA query_only=ON')
        late = ceo_ra.snapshot(self.db,CEO,ALLOWED,'2027-02-01')
        self.assertEqual(2,late['total'])
        self.assertIn('Công bố hết hiệu lực',[r['label'] for r in late['rows']])
        self.db.execute('PRAGMA query_only=OFF')
        legal.save_legal_document(self.db,self.access,doc,dict(action='revoke',version=version),None)
        self.assertIn('Công bố đã thu hồi trên ERP',[r['label'] for r in ceo_ra.snapshot(self.db,CEO,ALLOWED,DAY)['rows']])
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_duplicate_stale_or_out_of_scope_links_rejected_with_audit(self):
        doc,version = self.profile()
        event = dict(action='link_product',last_link='0',version=version,target=f'ra:{self.id}')
        sku = products.add_sku(self.db,dict(name=PROFILE['title'],pack='Hộp',target='0',ra_ref='HS-0001'))
        shared = legal.legal_access(SALES, {'products'})
        self.assertNotIn('Bản RA',legal_page(self.db,doc,'token',shared,{}))
        self.assertNotIn('Bản RA',str(ceo_ra.snapshot(self.db,CEO,{'products'},DAY)))
        self.assertEqual(ceo_ra.snapshot(self.db,CEO,ALLOWED,DAY)['covered'],0)
        with self.assertRaises(PermissionError):
            legal.save_legal_document(self.db,shared,doc,event,None)
        with self.assertRaises(PermissionError):
            legal.save_legal_document(self.db,legal.legal_access(RA,{'ra'}),doc,dict(event,target=f'sku:{sku}'),None)
        legal.save_legal_document(self.db,self.access,doc,event,None)
        for data in (event,dict(event,last_link='1'),dict(event,target='ra:0'),dict(event,target='ra:99999'),
                     dict(event,action='unlink_product',last_link='1')):
            with self.assertRaises(ValueError):
                legal.save_legal_document(self.db,self.access,doc,data,None)
        legal.save_legal_document(self.db,self.access,doc,dict(event,last_link='1',target=f'sku:{sku}'),None)
        for access in (shared,legal.legal_access(RA,{'ra'})):
            self.assertNotIn(f'/module/products?sku={sku}',legal_page(self.db,doc,'token',access,{}))
        legal.save_legal_document(self.db,self.access,doc,dict(event,action='unlink_product',
                                 last_link='2',reason='Sửa <nhầm>'),None)
        page = legal_page(self.db,doc,'token',self.access,{})
        self.assertIn('Sửa &lt;nhầm&gt;',page)
        self.assertIn(f'/module/products?sku={sku}',page)
        self.assertNotIn(f'/records/ra/{self.id}',page)
        self.assertNotIn(f'/records/legal-documents/{doc}',ceo_ra.record_links(self.db,self.id,RA,ALLOWED))
        self.assertEqual(self.db.execute('SELECT actor,linked FROM legal_product_link_events ORDER BY id').fetchall(),
                         [('compiler',1),('compiler',1),('compiler',0)])
        self.assertEqual(self.db.execute('SELECT ra_ref FROM own_skus').fetchone()[0],'HS-0001')

    def test_inactive_owner_and_cancelled_record_do_not_count_as_valid(self):
        doc,version = self.profile()
        event = dict(action='link_product',last_link='0',version=version,target=f'ra:{self.id}')
        legal.save_legal_document(self.db,self.access,doc,event,None)
        records.add_update(self.db,'ra',self.id,'compiler',dict(FIELDS,owner='compiler',note='Đã nộp'),None)
        with self.db:
            self.db.execute("UPDATE users SET active=0 WHERE username='compiler'")
        status = ceo_ra.snapshot(self.db,CEO,ALLOWED,DAY)
        self.assertEqual(status['covered'],1)
        self.assertIn('phụ trách đang hoạt động',status['rows'][0]['detail'])
        records.add_update(self.db,'ra',self.id,'director',dict(FIELDS,status='Đã hủy',note='Hủy'),None)
        cancelled = ceo_ra.snapshot(self.db,CEO,ALLOWED,DAY)
        self.assertEqual((cancelled['total'],cancelled['covered']),(1,0))
        self.assertFalse(cancelled['rows'][0]['links'])
        director = legal.legal_access(CEO, ALLOWED)
        legal.save_legal_document(self.db,director,doc,dict(event,action='unlink_product',last_link='1',
                                                         reason='Đã hủy hồ sơ'),None)
        with self.assertRaises(ValueError):
            legal.save_legal_document(self.db,director,doc,dict(event,last_link='2'),None)

    def test_crm_cannot_be_linked_to_own_sku_or_unrelated_documents(self):
        fields = dict(section='product',action='upload',title='Cùng tên',product='1')
        sku = products.add_sku(self.db,dict(name='Cùng tên',pack='Hộp',target='0'))
        for category in legal.CATEGORIES['product']:
            doc = legal.save_legal_document(self.db,self.access,None,dict(fields,category=category),
                                            dict(copies=[('main.pdf',b'x')]))
            version = legal.visible(self.db,self.access,doc)[0]['id']
            event = dict(action='link_product',last_link='0',version=str(version),target=f'sku:{sku}')
            with self.assertRaises(PermissionError):
                legal.save_legal_document(self.db,self.access,doc,event,None)
            if category != legal.CATEGORIES['product'][0]:
                with self.assertRaises(PermissionError):
                    legal.save_legal_document(self.db,self.access,doc,dict(event,target=f'ra:{self.id}'),None)
        self.assertEqual(ceo_ra.snapshot(self.db,CEO,ALLOWED,DAY)['total'], 2)


class DeclarationHTTPTest(unittest.TestCase):
    def test_existing_library_and_record_entry_points(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        visit, db = fixture.request, fixture.db
        source = records.create_record(db,'ra',FIELDS,author='admin')
        self.assertIn(f'/records/ra/{source}',visit('admin','/module/ra')[1])
        path, page = visit('admin',legal.LEGAL_URL,**dict(PROFILE, expires='2099-01-01'))
        doc = int(path.rsplit('/',1)[1])
        version = str(db.execute('SELECT id FROM legal_document_versions WHERE document=?',(doc,)).fetchone()[0])
        visit('admin',path,action='approve',version=version)
        self.assertIn('Bản RA &lt;nội bộ&gt;',page)
        self.assertNotIn('DM-RA-01',page)
        event = dict(action='link_product',version=version,last_link='0',target=f'ra:{source}')
        visit('sales',path,expected=403,**event)
        demo = db.execute("SELECT id FROM work_records WHERE module='ra' AND kind='demo'").fetchone()[0]
        visit('admin',path,expected=422,**dict(event,target=f'ra:{demo}'))
        self.assertIn(f'/records/ra/{source}',visit('admin',path,**event)[1])
        self.assertIn(path,visit('admin',f'/records/ra/{source}')[1])
        self.assertNotIn('Bản RA',visit('sales',path)[1])
        visit('sales',f'/records/ra/{source}',expected=403)
