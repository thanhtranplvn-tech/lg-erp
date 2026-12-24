import sqlite3
import attachment_store
import unittest
from datetime import timedelta
from io import BytesIO
from zipfile import ZipFile

from legal_documents import (
    CATEGORIES, SECTIONS, Access, bundle, expiry_notices, initialize_legal_documents,
    legal_file, read_expiry, save_legal_document, today, visible, youtube_embed_url,
)
from legal_library_views import legal_page


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE customers(id INTEGER PRIMARY KEY,name TEXT,owner TEXT);
            CREATE TABLE opportunities(id INTEGER PRIMARY KEY,customer_id INTEGER,product TEXT);
            INSERT INTO customers VALUES(1,'Khách A','sale-a'),(2,'Khách B','sale-b');
            INSERT INTO opportunities VALUES(11,1,'Cùng tên'),(22,2,'Cùng tên');
        """)
        initialize_legal_documents(self.db)
        initialize_legal_documents(self.db)
        attachment_store.initialize(self.db)
        self.ra = Access('ra',frozenset(SECTIONS),True)
        self.sales = Access('sale-a',frozenset(),False)

    def create(self, section, **kwargs):
        fields = dict(action='upload', section=section, category=CATEGORIES[section][0],
                      title=section, sharing='external')
        fields.update(kwargs)
        files = {'copies':[('main.pdf',b'copy'),('approved.pdf',b'copy2')],
                 'originals':[('original.pdf',b'original')]}
        doc = save_legal_document(self.db,self.ra,None,fields,files)
        rev = visible(self.db,self.ra,doc)[0]['id']
        self.action(doc,rev,'approve')
        return doc,rev

    def action(self,doc,rev,action):
        save_legal_document(self.db,self.ra,doc,{'action':action,'version':str(rev)},None)

    def test_youtube_links_only_embed_video_ids(self):
        embed = 'https://www.youtube-nocookie.com/embed/AbCd-12_345'
        for link in ('https://youtu.be/AbCd-12_345?si=discard',
                     'https://www.youtube.com/watch?list=discard&v=AbCd-12_345',
                     'https://m.youtube.com/shorts/AbCd-12_345/',
                     'https://youtube.com/live/AbCd-12_345',
                     'https://www.youtube.com/embed/AbCd-12_345?autoplay=1'):
            self.assertEqual(youtube_embed_url(link), embed)
        self.assertEqual(youtube_embed_url('https://youtu.be/AbCd-12_345?t=1m30s'), embed + '?start=90')
        for link in ('https://youtu.be/demo', 'https://youtube.com/@company',
                     'https://www.youtube.com/watch?v=AbCd-12_345%22',
                     'https://youtu.be.example/AbCd-12_345', 'http://youtu.be/AbCd-12_345',
                     'https://youtube.com/playlist?list=AbCd-12_345', 'https://youtube.com/embed/AbCd-12_345/extra'):
            self.assertFalse(youtube_embed_url(link))

    def test_video_detail_respects_access_and_keeps_links(self):
        fields = dict(action='upload', section='company', category='Video giới thiệu',
                      title='Tham quan "Life Gift"', sharing='external', video='https://youtu.be/AbCd-12_345')
        doc = save_legal_document(self.db, self.ra, None, fields, None)
        rev = visible(self.db, self.ra, doc)[0]['id']
        with self.assertRaises(LookupError):
            legal_page(self.db, doc, 'csrf', self.sales, {})
        self.action(doc, rev, 'approve')
        listing = legal_page(self.db, None, 'csrf', self.sales, {})
        self.assertNotIn('<iframe', listing)
        self.assertIn(f'/records/legal-documents/{doc}#video-{rev}', listing)
        detail = legal_page(self.db, doc, 'csrf', self.sales, {})
        self.assertIn('src="https://www.youtube-nocookie.com/embed/AbCd-12_345"', detail)
        self.assertIn('Tham quan &quot;Life Gift&quot;', detail)
        self.assertIn('allowfullscreen', detail)
        self.assertIn('data-copy-video="https://youtu.be/AbCd-12_345"', detail)
        self.action(doc, rev, 'revoke')
        with self.assertRaises(LookupError):
            legal_page(self.db, doc, 'csrf', self.sales, {})

    def test_drive_links_are_revision_scoped_and_do_not_copy_the_file(self):
        link = 'https://drive.google.com/file/d/abc-123/view?usp=sharing'
        fields = dict(action='upload', section='company', category='Catalogue', title='Hồ sơ Drive',
                      sharing='external', drive_url=link)
        for url in ('https://drive.google.com.example/file/d/private/view', 'http://drive.google.com/open?id=abc',
                    'https://drive.google.com/drive/my-drive', 'https://example.com/file.pdf'):
            with self.assertRaisesRegex(ValueError, 'Google Drive'):
                save_legal_document(self.db, self.ra, None, dict(fields, drive_url=url), None)
        doc = save_legal_document(self.db, self.ra, None, fields, None)
        rev = visible(self.db, self.ra, doc)[0]['id']
        self.assertFalse(visible(self.db, self.sales, doc))
        self.assertIsNone(legal_file(self.db, doc, rev, self.ra))
        self.assertEqual(self.db.execute('SELECT length(content) FROM legal_document_versions WHERE id=?',
                                         (rev,)).fetchone()[0], 0)
        self.action(doc, rev, 'approve')
        self.assertIn(f'#drive-{rev}', legal_page(self.db, None, 'csrf', self.sales, {}))
        detail = legal_page(self.db, doc, 'csrf', self.sales, {})
        self.assertIn('https://drive.google.com/file/d/abc-123/preview', detail)
        with ZipFile(BytesIO(bundle(self.db, self.sales, [str(rev)], ''))) as zipped:
            self.assertEqual(zipped.namelist(), [f'HS-{doc}/v1/Google-Drive.txt'])
            self.assertEqual(zipped.read(zipped.namelist()[0]), link.encode())
        folder = 'https://drive.google.com/drive/u/1/folders/demo?usp=sharing'
        save_legal_document(self.db, self.ra, doc, dict(fields, drive_url=folder, sharing='internal'), None)
        new = visible(self.db, self.ra, doc)[0]['id']
        self.assertNotIn(folder, legal_page(self.db, doc, 'csrf', self.sales, {}))
        self.action(doc, new, 'approve')
        detail = legal_page(self.db, doc, 'csrf', self.sales, {})
        self.assertNotIn(link, detail)
        self.assertIn('Mở thư mục Google Drive', detail)
        self.assertNotIn('<iframe', detail)
        with self.assertRaises(ValueError):
            bundle(self.db, self.sales, [str(new)], '')
        self.action(doc, new, 'revoke')
        self.assertFalse(visible(self.db, self.sales, doc))

    def test_sales_collections_use_existing_company_permissions_and_profiles(self):
        self.create('company', category='Hồ sơ năng lực', title='Life Gift 2026')
        self.create('company', category='Catalogue', title='Bộ sản phẩm')
        self.create('company', category='Catalogue', title='Hồ sơ giới hạn', sharing='restricted')
        self.create('company', category='Sale kit', title='Hướng dẫn tư vấn', sharing='internal')
        self.create('company', category='Video giới thiệu', title='Tham quan nhà máy')
        for key, alias, expected in [('profile','HSNL','Life Gift 2026'),('catalogue','catalog','Bộ sản phẩm'),
                                     ('kit','sales kit','Hướng dẫn tư vấn'),('video','youtube','Tham quan nhà máy')]:
            for query in ({'collection':[key]}, {'q':[alias]}):
                page = legal_page(self.db,None,'csrf',self.sales,query)
                self.assertIn(expected,page)
                self.assertEqual(page.count('class="library-card vault-row"'),1)
                self.assertNotIn('Hồ sơ giới hạn',page)
                self.assertNotIn('type="file"',page)
        share = legal_page(self.db,None,'csrf',self.sales,{'mode':['share']})
        self.assertNotIn('Hướng dẫn tư vấn',share)
        self.assertEqual(share.count('name="v"'),3)
        form = legal_page(self.db,None,'csrf',self.ra,{'collection':['kit']})
        self.assertIn('value="Sale kit" selected',form)
        self.assertIn('.pptx',form)
        with self.assertRaises(PermissionError):
            save_legal_document(self.db,self.sales,None,dict(action='upload',section='company'),None)

    def test_sales_kit_files_and_private_originals(self):
        fields = dict(action='upload',section='company',category='Sale kit',title='Bộ tư vấn',sharing='external')
        slides = b'slides' * 1024
        files = {'copies':[('slides.pptx',slides),('profile.pdf',b'pdf')], 'originals':[('private.pptx',slides)]}
        doc = save_legal_document(self.db,self.ra,None,fields,files)
        rev = visible(self.db,self.ra,doc)[0]['id']
        self.assertFalse(visible(self.db,self.sales,doc))
        self.action(doc,rev,'approve')
        self.assertIn(f'/bundle?v={rev}" download',legal_page(self.db,None,'csrf',self.sales,{}))
        with ZipFile(BytesIO(bundle(self.db,self.sales,[str(rev)],''))) as packet:
            self.assertCountEqual([packet.read(n) for n in packet.namelist()],[slides,b'pdf'])
        private = self.db.execute('SELECT id FROM legal_extra_files WHERE revision=? AND internal=1', (rev,)).fetchone()[0]
        self.assertEqual(self.db.execute('SELECT refs FROM attachment_objects').fetchall(), [(2,)])
        self.assertIsNone(legal_file(self.db, doc, rev, self.sales, private))
        self.assertEqual(legal_file(self.db, doc, rev, self.ra, private), ('private.pptx', slides))
        for invalid in (dict(files,originals=files['originals']*4),dict(files,copies=[('x.pptm',b'macro')])):
            with self.assertRaises(ValueError):
                save_legal_document(self.db,self.ra,None,fields,invalid)
        self.assertEqual(len(visible(self.db,self.ra)),1)
        self.action(doc,rev,'revoke')
        self.assertNotIn('Tải trọn bộ',legal_page(self.db,None,'csrf',self.ra,{}))
        with self.assertRaises(ValueError):
            bundle(self.db,self.sales,[str(rev)],'')

    def test_large_files_only_for_company_catalogues_and_profiles(self):
        from records import validated_attachment
        data = b'x' * (10 * 1024**2 + 1)
        file = ('gioi-thieu.pdf',data)
        fields = dict(action='upload',section='company',title='Tài liệu mẫu',sharing='external')
        with self.assertRaises(ValueError):
            validated_attachment(file)
        for category in ('Catalogue','Hồ sơ năng lực'):
            with memoryview(data) as uploaded:
                doc = save_legal_document(self.db,self.ra,None,fields | dict(category=category),[(file[0], uploaded)])
            rev = visible(self.db,self.ra,doc)[0]['id']
            self.assertEqual(len(legal_file(self.db,doc,rev,self.ra)[1]),len(data))
            self.assertIn('150 MB mỗi tệp',legal_page(self.db,doc,'token',self.ra,{}))
            self.action(doc,rev,'approve')
            self.action(doc,rev,'revoke')
            with self.assertRaisesRegex(ValueError,'10 MB'):
                save_legal_document(self.db,self.ra,doc,fields | dict(action='revise',base=str(rev),category='Sale kit'),None)
        doc,_ = self.create('company',category='Sale kit')
        with self.assertRaisesRegex(ValueError,'10 MB'):
            save_legal_document(self.db,self.ra,doc,fields | dict(category='Catalogue'),[file])
        with self.assertRaisesRegex(ValueError,'10 MB'):
            save_legal_document(self.db,self.ra,None,fields | dict(category='Sale kit'),{'originals':[file]})
        big_file = ('catalogue.pdf',b'X' * (30*1024**2+1))
        with self.assertRaisesRegex(ValueError,'150 MB'):
            save_legal_document(self.db,self.ra,None,fields | dict(category='Catalogue'),
                                {'copies':[big_file]*3,'originals':[big_file]*2})

    def test_catalogue_limit_and_internal_original(self):
        from legal_documents import library_file_limit
        self.assertEqual(library_file_limit('company','Catalogue'),150*1024**2)
        self.assertEqual(library_file_limit('company','Hồ sơ năng lực'),150*1024**2)
        self.assertEqual(library_file_limit('factory','Catalogue'),10*1024**2)
        self.assertEqual(library_file_limit('company','Video giới thiệu'),10*1024**2)
        doc,_ = self.create('company',category='Hồ sơ năng lực')
        original = ('hsnl.pdf', b'a' * (10*1024**2+1))
        save_legal_document(self.db,self.ra,doc,dict(action='upload',sharing='restricted'),{'originals':[original]})
        rev = visible(self.db,self.ra,doc)[0]['id']
        fid, = self.db.execute('SELECT id FROM legal_extra_files WHERE revision=?',(rev,)).fetchone()
        self.assertEqual(len(legal_file(self.db,doc,rev,self.ra,fid)[1]),len(original[1]))
        self.assertIsNone(legal_file(self.db,doc,rev,self.sales,fid))

    def test_large_upload_is_session_bound_ordered_and_single_use(self):
        from library_uploads import Transfers, PART_SIZE
        transfers = Transfers()
        token = 'a'*32
        with self.assertRaisesRegex(ValueError,'giới hạn'):
            transfers.append('admin','session-a',token,150*1024**2,b'x')
        with self.assertRaisesRegex(ValueError,'giới hạn'):
            transfers.append('admin','session-a',token,0,b'x'*(PART_SIZE+1))
        transfers.append('admin','session-a',token,0,b'abc')
        with self.assertRaises(ValueError):
            transfers.append('admin','session-b',token,3,b'def')
        with self.assertRaises(ValueError):
            transfers.append('admin','session-a',token,4,b'def')
        transfers.append('admin','session-a',token,3,b'def')
        manifest = '[["copies","cat.pdf",4],["originals","private.pdf",2]]'
        with self.assertRaises(ValueError):
            with transfers.take('admin','session-b',token,manifest):
                self.fail('wrong session')
        with transfers.take('admin','session-a',token,manifest) as files:
            self.assertEqual(bytes(files['copies'][0][1]),b'abcd')
            self.assertEqual(bytes(files['originals'][0][1]),b'ef')
        with self.assertRaises(ValueError):
            with transfers.take('admin','session-a',token,manifest):
                self.fail('replayed upload')
        transfers.append('admin','session-a',token,0,b'abc')
        with self.assertRaises(ValueError):
            with transfers.take('admin','session-a',token,manifest):
                self.fail('truncated upload')
        transfers.append('admin','session-a',token,0,b'abc')
        transfers.expire('admin',transfers.pending['admin'][3])
        self.assertNotIn('admin',transfers.pending)

    def test_multi_file_customer_bundle_and_private_original(self):
        doc,rev = self.create('product',product='11')
        _,other = self.create('product',product='22')
        _,factory = self.create('factory',coverage='11')
        _,wrong_factory = self.create('factory',coverage='22')
        _,named = self.create('company',sharing='customer',recipient='2')
        self.assertNotIn(other,[r['id'] for r in visible(self.db,self.sales)])
        self.assertNotIn(named,[r['id'] for r in visible(self.db,self.sales)])
        for key in (other,wrong_factory,named):
            with self.assertRaises(ValueError):
                bundle(self.db,self.sales,[str(key)],'1','11')
        data = bundle(self.db,self.sales,[str(rev),str(factory)],'1','11')
        with ZipFile(BytesIO(data)) as archive:
            self.assertEqual(len(archive.namelist()),4)
            self.assertFalse(any('original' in f for f in archive.namelist()))
        private = self.db.execute('SELECT id FROM legal_extra_files WHERE revision=? AND internal=1',(rev,)).fetchone()[0]
        self.assertIsNone(legal_file(self.db,doc,rev,self.sales,private))
        self.assertEqual(legal_file(self.db,doc,rev,self.ra,private)[1],b'original')
        self.assertNotIn('original.pdf',legal_page(self.db,doc,'token',self.sales,{}))
        self.assertIn('original.pdf',legal_page(self.db,doc,'token',self.ra,{}))

    def test_replacement_expiry_and_withdrawal(self):
        doc,old = self.create('company',expires=(today()+timedelta(days=8)).isoformat())
        self.assertEqual(expiry_notices(self.db,self.ra)[0][-1],30)
        read_expiry(self.db,self.ra,doc)
        self.assertFalse(expiry_notices(self.db,self.ra))
        self.db.execute('UPDATE legal_document_versions SET expires=? WHERE id=?',((today()+timedelta(days=3)).isoformat(),old))
        self.db.commit()
        self.assertEqual(expiry_notices(self.db,self.ra)[0][-1],7)
        save_legal_document(self.db,self.ra,doc,{'action':'upload','sharing':'external',
                            'video':'https://youtu.be/demo'},None)
        new = visible(self.db,self.ra,doc)[0]['id']
        self.assertEqual([old],[r['id'] for r in visible(self.db,self.sales,doc)])
        self.action(doc,new,'approve')
        with self.assertRaises(ValueError):
            bundle(self.db,self.sales,[str(old)],'')
        with ZipFile(BytesIO(bundle(self.db,self.sales,[str(new)],''))) as z:
            self.assertEqual(z.read(z.namelist()[0]),b'https://youtu.be/demo')
        self.action(doc,new,'revoke')
        self.assertEqual([],visible(self.db,self.sales,doc))

    def test_visible_upload_and_scoped_cards(self):
        from html.parser import HTMLParser

        class UploadProbe(HTMLParser):
            def __init__(self):
                super().__init__()
                self.details = 0
                self.picker = False
            def handle_starttag(self, tag, attrs):
                if tag == 'details':
                    self.details += 1
                if tag == 'input' and dict(attrs).get('name') == 'attachment':
                    self.picker = self.details == 0
            def handle_endtag(self, tag):
                if tag == 'details':
                    self.details -= 1

        for section in SECTIONS:
            probe = UploadProbe()
            probe.feed(legal_page(self.db,None,'csrf',self.ra,{'section':[section]}))
            self.assertTrue(probe.picker,section)
        reader_page = legal_page(self.db,None,'csrf',self.sales,{})
        self.assertNotIn('type="file"',reader_page)
        self.assertIn('quyền tra cứu',reader_page)
        doc,rev = self.create('product',product='11')
        other,_ = self.create('product',product='22')
        cards = legal_page(self.db,None,'csrf',self.sales,{})
        self.assertIn(f'/legal-documents/{doc}/file/{rev}?preview=1',cards)
        self.assertNotIn(f'/legal-documents/{other}/',cards)

    def test_correct_certificate_title_only_for_the_selected_revision(self):
        drive = 'https://drive.google.com/file/d/old/view'
        doc, rev = self.create('factory', title='GPM cũ', category='GMP', reference='09',
                               drive_url=drive, expires=(today()+timedelta(days=15)).isoformat())
        before = visible(self.db, self.ra, doc)[0]
        fields = dict(action='correct_title', version=str(rev), last_change='0', title='  Chứng nhận GMP  ')
        with self.assertRaises(PermissionError):
            save_legal_document(self.db, self.sales, doc, fields, None)
        for invalid in ('   ', 'a'*161):
            with self.assertRaisesRegex(ValueError, 'Tên hồ sơ'):
                save_legal_document(self.db, self.ra, doc, dict(fields, title=invalid), None)
        self.assertEqual(save_legal_document(self.db, self.ra, doc, fields, None), doc)
        self.assertEqual(visible(self.db, self.ra, doc), [dict(before, title='Chứng nhận GMP')])
        self.assertEqual(self.db.execute('SELECT title FROM legal_documents WHERE id=?',(doc,)).fetchone()[0], 'Chứng nhận GMP')
        self.assertEqual(legal_file(self.db, doc, rev, self.sales), ('main.pdf', b'copy'))
        self.assertEqual(expiry_notices(self.db, self.ra)[0][2], 'Chứng nhận GMP')
        with self.assertRaisesRegex(ValueError, 'vừa được'):
            save_legal_document(self.db, self.ra, doc, dict(fields, title='Ghi đè'), None)
        search = legal_page(self.db, None, 'csrf', self.ra, {'q':['chung nhan gmp']})
        self.assertIn('Chứng nhận GMP', search)
        self.assertIn('GPM cũ', legal_page(self.db, doc, 'csrf', self.ra, {}))
        self.assertNotIn('GPM cũ', legal_page(self.db, doc, 'csrf', self.sales, {}))
        save_legal_document(self.db, self.ra, doc, dict(action='upload', drive_url=drive, sharing='external'), None)
        current, published = visible(self.db, self.ra, doc)
        self.assertEqual(current['title'], published['title'])
        save_legal_document(self.db, self.ra, doc, dict(fields, version=str(current['id']), title='GMP <mới>'), None)
        self.assertIn('GMP &lt;mới&gt;', legal_page(self.db, doc, 'csrf', self.ra, {}))
        self.assertEqual(self.db.execute('SELECT title FROM legal_documents WHERE id=?',(doc,)).fetchone()[0], 'Chứng nhận GMP')
        self.assertEqual(visible(self.db, self.sales, doc)[0]['title'], 'Chứng nhận GMP')
        self.action(doc, current['id'], 'approve')
        with self.assertRaisesRegex(ValueError, 'Phiên bản'):
            save_legal_document(self.db, self.ra, doc, fields, None)
        self.action(doc, current['id'], 'revoke')
        with self.assertRaisesRegex(ValueError, 'Phiên bản'):
            save_legal_document(self.db, self.ra, doc, dict(fields, version=str(current['id'])), None)

    def test_correct_expiry_without_replacing_or_reapproving_file(self):
        doc,revision = self.create('company',issued='2020-01-01',expires='2021-01-01')
        data = {'action':'correct_expiry','version':str(revision),'last_change':'0','expires':'2090-01-03'}
        self.assertFalse(visible(self.db,self.sales,doc))
        with self.assertRaises(LookupError):
            save_legal_document(self.db,self.sales,doc,data,None)
        with self.assertRaises(ValueError):
            save_legal_document(self.db,self.ra,doc,{**data,'expires':'2019-12-31'},None)
        save_legal_document(self.db,self.ra,doc,data,None)
        self.assertEqual(legal_file(self.db,doc,revision,self.sales)[1],b'copy')
        with self.assertRaises(PermissionError):
            save_legal_document(self.db,self.sales,doc,data,None)
        audit = self.db.execute('SELECT id,previous,replacement,actor FROM legal_expiry_changes').fetchone()
        self.assertEqual(audit[1:],('2021-01-01','2090-01-03','ra'))
        with self.assertRaises(ValueError):
            save_legal_document(self.db,self.ra,doc,{**data,'expires':'2035-02-01'},None)
        save_legal_document(self.db,self.ra,doc,{**data,'expires':'','last_change':str(audit[0])},None)
        self.assertEqual(len(visible(self.db,self.ra,doc)),1)
        self.assertIn('Lịch sử sửa ngày (2)',legal_page(self.db,doc,'csrf',self.ra,{}))
        self.assertNotIn('Sửa ngày hết hiệu lực',legal_page(self.db,doc,'csrf',self.sales,{}))
        self.action(doc,revision,'revoke')
        with self.assertRaises(ValueError):
            save_legal_document(self.db,self.ra,doc,{**data,'last_change':'2'},None)

    def test_correct_and_reissue_withdrawn_business_registration(self):
        from document_submissions import legal_choices
        category = 'Đăng ký doanh nghiệp'
        doc, old = self.create('company',title='GPKD cũ',category=category,reference='01',
                               expires='2090-03-04',note='Bản gốc')
        self.action(doc,old,'revoke')
        self.assertIn('Sửa để phát hành lại',legal_page(self.db,None,'csrf',self.ra,{}))
        form = legal_page(self.db,doc,'csrf',self.ra,{})
        for value in ('GPKD cũ','2090-03-04','Bản gốc','value="revise"'):
            self.assertIn(value,form)
        fields = dict(action='revise',base=str(old),title='GPKD đúng',category=category,
                      reference='02',expires='2091-03-04',sharing='external')
        with self.assertRaises(LookupError):
            save_legal_document(self.db,self.sales,doc,fields,None)
        save_legal_document(self.db,self.ra,doc,fields,None)
        with self.assertRaises(ValueError):
            save_legal_document(self.db,self.ra,doc,fields,None)
        new, history = visible(self.db,self.ra,doc)
        self.assertEqual((history['title'],history['reference'],history['revoked_by']),('GPKD cũ','01','ra'))
        self.assertEqual((new['title'],new['expires'],new['version']),('GPKD đúng','2091-03-04',2))
        self.assertFalse(visible(self.db,self.sales,doc))
        self.assertIn('Duyệt phát hành lại',legal_page(self.db,doc,'csrf',self.ra,{}))
        self.action(doc,new['id'],'approve')
        self.assertEqual(self.db.execute('SELECT title FROM legal_documents WHERE id=?',(doc,)).fetchone()[0], 'GPKD đúng')
        # Recreate a pre-upgrade reissue with the original name still in the master record.
        with self.db:
            self.db.execute('UPDATE legal_documents SET title=? WHERE id=?', ('GPKD cũ', doc))
            self.db.execute('DELETE FROM legal_version_labels WHERE revision=?', (old,))
        initialize_legal_documents(self.db)
        initialize_legal_documents(self.db)
        self.assertEqual(self.db.execute('SELECT title FROM legal_documents WHERE id=?',(doc,)).fetchone()[0], 'GPKD đúng')
        self.assertEqual([r['title'] for r in visible(self.db, self.ra, doc)], ['GPKD đúng', 'GPKD cũ'])
        for access in (self.ra, self.sales):
            self.assertEqual(legal_choices(self.db, access)[doc], 'GPKD đúng')
            self.assertIn('<h1>GPKD đúng</h1>', legal_page(self.db, doc, 'csrf', access, {}))
            listing = legal_page(self.db, None, 'csrf', access, {})
            self.assertIn('GPKD đúng', listing)
            self.assertNotIn('GPKD cũ', listing)
        self.assertEqual([r['id'] for r in visible(self.db,self.sales,doc)],[new['id']])
        self.assertIsNone(legal_file(self.db,doc,old,self.sales))
        with ZipFile(BytesIO(bundle(self.db,self.sales,[str(new['id'])],''))) as archive:
            self.assertCountEqual([archive.read(p) for p in archive.namelist()],[b'copy',b'copy2'])
        self.assertNotIn('original.pdf',legal_page(self.db,doc,'csrf',self.sales,{}))
        self.action(doc,new['id'],'revoke')
        save_legal_document(self.db,self.ra,doc,{**fields,'base':str(new['id'])},
                            {'copies':[('new.pdf',b'new')]})
        replaced = visible(self.db,self.ra,doc)[0]['id']
        self.assertEqual(legal_file(self.db,doc,replaced,self.ra),('new.pdf',b'new'))
        self.assertEqual(self.db.execute('SELECT filename,internal FROM legal_extra_files WHERE revision=?',
                                        (replaced,)).fetchall(),[('original.pdf',1)])

    def test_invalid_inputs_are_atomic(self):
        with self.assertRaises(ValueError):
            self.create('product',product='99')
        with self.assertRaises(ValueError):
            self.create('factory',coverage='99')
        with self.assertRaises(ValueError):
            self.create('company',video='https://fake.example/video')
        with self.assertRaises(ValueError):
            self.create('company',sharing='customer')
        self.assertEqual(self.db.execute('SELECT count(*) FROM legal_documents').fetchone()[0],0)

    def test_company_product_register_without_crm_or_file_then_issue_a_revision(self):
        query = {'section': ['product']}
        listing = legal_page(self.db, None, 'token', self.ra, query)
        self.assertIn('Thêm sản phẩm', listing)
        self.assertIn('Tải hồ sơ CRM', listing)
        new = legal_page(self.db, None, 'token', self.ra, dict(query, register=['1']))
        for name in ('classification', 'title', 'issued', 'reference', 'uses', 'attachment', 'drive_url'):
            self.assertIn(f'name="{name}"', new)
        self.assertNotIn('name="product"', new)
        fields = dict(section='product', action='upload', company_product='1', title='Sản phẩm A',
                      classification='Thực phẩm bổ sung')
        doc = save_legal_document(self.db, self.ra, None, fields, None)
        row = visible(self.db, self.ra, doc)[0]
        self.assertIsNone(row['product'])
        self.assertEqual('restricted', row['sharing'])
        self.action(doc, row['id'], 'approve')
        self.assertEqual(visible(self.db, self.sales, doc), [])
        self.assertNotIn('Thêm sản phẩm', legal_page(self.db, None, 'token', self.sales, dict(query, register=['1'])))
        updated = dict(fields, title='Sản phẩm A mới', base=str(row['id']), issued='2026-11-09',
                       reference='00012/2026/ĐKSP', regulatory='Đã có kết quả', uses='Dữ liệu <mẫu>',
                       packaging='Hộp 30 viên', audience='Người lớn', ingredients='Thành phần A',
                       dosage_form='Viên', site='Cơ sở A', issuer='Đơn vị A', holder='Life Gift',
                       sharing='internal', drive_url='https://drive.google.com/drive/folders/1234567890abcdef')
        files = dict(copies=[('hoso.pdf', b'file')], originals=[('original.pdf', b'private')])
        save_legal_document(self.db, self.ra, doc, updated, files)
        rev = visible(self.db, self.ra, doc)[0]['id']
        self.assertFalse(visible(self.db, self.sales, doc))
        self.action(doc, rev, 'approve')
        detail = legal_page(self.db, doc, 'token', self.sales, {})
        for value in ('Dữ liệu &lt;mẫu&gt;', '09/11/2026', '00012/2026/ĐKSP', 'Người lớn', 'Thành phần A',
                      'Hộp 30 viên', 'Cơ sở A', 'hoso.pdf', 'Đã có kết quả'):
            self.assertIn(value, detail)
        self.assertNotIn('original.pdf', detail)
        self.assertNotIn('Cập nhật sản phẩm', detail)
        self.assertFalse(visible(self.db, self.sales, doc, shared=True))
        for term in ('du lieu', '00012/2026', 'san pham a moi'):
            table = legal_page(self.db, None, 'csrf', self.sales, dict(query, q=[term]))
            self.assertIn('<th>STT</th>', table)
            self.assertIn('Sản phẩm A mới', table)
        self.assertNotIn('Sản phẩm A mới', legal_page(self.db, None, 'csrf', self.sales,
                                                       dict(query, classification=['Thuốc'])))
        with self.assertRaises(ValueError):
            save_legal_document(self.db, self.ra, doc, updated, files)
        save_legal_document(self.db, self.ra, doc, dict(updated, base=str(rev), keep_files='1', uses='Bản sau'), None)
        latest, prior, first = visible(self.db, self.ra, doc)
        self.assertEqual(first['title'], 'Sản phẩm A')
        self.assertEqual(prior['uses'], 'Dữ liệu <mẫu>')
        self.assertEqual(latest['uses'], 'Bản sau')
        self.assertEqual(legal_file(self.db, doc, latest['id'], self.ra)[1], b'file')
        self.assertIn('original.pdf', legal_page(self.db, doc, 'token', self.ra, {}))
        self.assertEqual(visible(self.db, self.sales, doc)[0]['id'], rev)

    def test_product_class_choices_and_legacy_profiles(self):
        query = {'section': ['product']}
        choices = ('Thuốc', 'TPBVSK', 'TPBS')
        for params in (query, dict(query, register=['1'])):
            page = legal_page(self.db, None, 'csrf', self.ra, params)
            select = page.split('<select name="classification"', 1)[1].split('</select>', 1)[0]
            self.assertEqual(select.count('<option'), 4)  # prompt or all, then the three classes
            for code in choices:
                self.assertIn(f'<option value="{code}">{code}</option>', select)
        fields = dict(section='product', action='upload', company_product='1', title='Sản phẩm thử')
        with self.assertRaisesRegex(ValueError, 'phân loại'):
            save_legal_document(self.db, self.ra, None, dict(fields, classification='Mỹ phẩm'), None)
        for code in choices:
            doc = save_legal_document(self.db, self.ra, None, dict(fields, classification=code), None)
            self.assertEqual(visible(self.db, self.ra, doc)[0]['classification'], code)
        rev = visible(self.db, self.ra, doc)[0]['id']
        with self.db:
            self.db.execute("UPDATE legal_product_profiles SET classification='Thực phẩm bổ sung' WHERE revision=?", (rev,))
        self.assertIn('<option value="TPBS" selected>', legal_page(self.db, doc, 'csrf', self.ra, {}))
        listing = legal_page(self.db, None, 'csrf', self.ra, dict(query, classification=['TPBS'], q=['thuc pham bo sung']))
        self.assertIn(f'/legal-documents/{doc}"', listing)
        self.assertEqual(listing.count('<th scope="row">'), 1)
        with self.db:
            self.db.execute("UPDATE legal_product_profiles SET classification='Mỹ phẩm' WHERE revision=?", (rev,))
        detail = legal_page(self.db, doc, 'csrf', self.ra, {})
        self.assertIn('<dd>Mỹ phẩm</dd>', detail)
        self.assertIn('Chọn lại phân loại', detail)
        self.assertNotIn('<option value="Mỹ phẩm"', detail)

    def test_register_validates_profile_and_cannot_change_crm_scope(self):
        fields = dict(section='product', action='upload', company_product='1', title='Sản phẩm A',
                      classification='Thực phẩm bổ sung')
        for change in (dict(title=' '), dict(classification=' '), dict(sharing='customer'),
                       dict(sharing='external'), dict(section='factory'), dict(product='11'),
                       dict(issued='2026-02-30'), dict(issued='2026-12-20', expires='2025-01-01')):
            with self.assertRaises(ValueError):
                save_legal_document(self.db, self.ra, None, {**fields, **change}, None)
        with self.assertRaises(PermissionError):
            save_legal_document(self.db, self.sales, None, fields, None)
        self.assertEqual(visible(self.db, self.ra), [])
        doc, rev = self.create('product', product='11')
        with self.assertRaises(ValueError):
            save_legal_document(self.db, self.ra, doc, dict(fields, base=str(rev)), None)
        own = save_legal_document(self.db, self.ra, None, fields, None)
        with self.assertRaises(ValueError):
            save_legal_document(self.db, self.ra, own, dict(action='upload'), [('wrong.pdf', b'wrong')])
        listing = legal_page(self.db, None, 'token', self.ra, dict(section=['product']))
        self.assertIn('Sản phẩm A', listing)
        self.assertIn('Khách A', listing)
        self.assertNotIn('Sản phẩm A', legal_page(self.db, None, 'token', self.ra,
                                               dict(section=['product'], customer=['1'])))
