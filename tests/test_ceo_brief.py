import unittest
from html import unescape

import app
import auth
import ceo_brief
import ceo_cash
import so_tracking
import test_quality_lots
import workplace


class MorningTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f = cls.f = test_quality_lots.QualityLotTest()
        cls.addClassCleanup(f.doCleanups)
        f.setUp()
        db = cls.db = f.db
        for name, team, title in [('director', 'management', 'Tổng giám đốc'),
                                  ('finance', 'finance-hr', 'Trưởng phòng')]:
            auth.add_user(db, name, 'test-brief-password', profile=(name,team,title),
                          modules='reports,tasks,products,finance')
            f.tokens[name] = auth.login(db, name, 'test-brief-password')
        cls.boss = auth.session_user(db, f.tokens['director'])
        cls.allowed = app.allowed_modules(cls.boss)
        with db:
            db.execute("INSERT INTO customers(id,name,owner) VALUES(1,'Sample','sales')")
            db.execute("INSERT INTO customer_pos(id,customer_id,number,delivery,creator) VALUES(1,1,'SO-A','2027-01-01','sales')")
            db.execute("""INSERT INTO customer_po_lines(po_id,source,product,dosage,packaging,unit,quantity)
                          VALUES(1,'manual','Sản phẩm thử','','','hộp',100)""")
            db.execute("""INSERT INTO so_finance_entries(po_id,kind,amount,day,reference,basis,actor)
                          VALUES(1,'value',10000,'2026-12-01','HĐ',?,'finance')""", (so_tracking.pricing_basis(db,1)[0],))
            db.executemany("""INSERT INTO so_finance_entries(po_id,kind,amount,day,reference,actor,void_by)
                              VALUES(1,?,?,?,?, 'finance',?)""",
                           [('deposit',1000,'2026-12-14','A',None),('receipt',2000,'2027-01-10','B',None),
                            ('receipt',5000,'2027-01-10','C','finance'),('receipt',30,'2027-01-31','D',None)])
            db.execute("UPDATE so_finance_entries SET void_reason='Sai',void_day='2027-01-10' WHERE void_by IS NOT NULL")
            db.execute("INSERT INTO suppliers(id,name,phone,email,address) VALUES (1,'NCC <mẫu>','','','')")
            db.execute("INSERT INTO supplier_obligations(id,supplier,doc_ref,doc_key,total) VALUES(1,1,'A','a',500000)")
            db.executemany("""INSERT INTO supplier_payment_requests(obligation,creator,amount,due,reason,state,paid_on)
                              VALUES(1,'warehouse',?,?,'Chi',?,?)""",
                           [(100,'2027-01-09','approved',None),(200,'2027-01-16','approved',None),
                            (300,'2027-01-17','approved',None),(400,'2027-01-03','paid','2027-01-04'),
                            (900,'2027-01-08','ceo',None),(250,'2027-01-01','paid','2026-12-30')])
            db.execute("UPDATE supplier_payment_requests SET payment_ref='TEST-' || id WHERE state='paid'")
            db.executemany("""INSERT INTO procurement_requests(author,department,cost_department,kind,title,reason,
                           urgency,due,equipment,location,impact,state,route,estimate,actual,actual_vat,paid_on)
                           VALUES('warehouse','planning','planning','expense','Hồ sơ','x','normal','2027-01-01',
                           '','','','closed',?,900,500,40,'2027-01-01')""", [('standard',),('direct',)])
            db.execute("UPDATE procurement_requests SET payment_ref='TEST-' || id WHERE route='direct'")
        cls.task = workplace.create_task(db,'director','management',
                       dict(title='Đối chiếu <mẫu>',description='Kiểm tra',department='person:finance',
                            due='2099-01-20',response_due='2099-01-10'),direct_scope='*')

    def test_cash_no_double_counting_inclusive_cutoff_and_effective_receipts(self):
        before = self.db.total_changes
        data = ceo_cash.snapshot(self.db,self.boss,self.allowed,'2027-01-10')
        m = data['metrics']
        self.assertEqual((m['paid'],m['paid_count'],m['received'],m['balance']), (940,2,2000,7000))
        self.assertEqual((m['due'],m['overdue'],m['due_count']), (300,100,2))
        later = ceo_cash.snapshot(self.db,self.boss,self.allowed,'2027-02-01')
        self.assertEqual(later['metrics']['receipts'], 0)
        self.assertEqual(self.db.total_changes,before)

    def test_home_desk_reports_to_sources_and_privacy(self):
        url = ceo_brief.URL
        for start in ('/', '/workplace/queue', '/module/reports'):
            self.assertIn(f'href="{url}"',self.f.request('director',start)[1])
        for actor in ('admin','qa-lead','sales','finance'):
            self.assertNotIn(url,self.f.request(actor,'/')[1])
            self.f.request(actor,url,expected=403)
            self.f.request(actor,url+'&tab=cash&filter=paid',expected=403)
        for tab in ceo_brief.NAMES:
            html = self.f.request('director',url+'&tab='+tab)[1]
            self.assertIn('ceo-brief.css',html)
            self.assertIn('Nguồn dữ liệu và cách tính',html)
        self.f.request('director',url+'&tab=private',expected=403)
        rows = self.f.request('director',unescape(ceo_brief.link('tasks','response_known','finance-hr')))[1]
        self.assertIn('Đối chiếu &lt;mẫu&gt;',rows)
        self.assertIn('Phản hồi 10/01/2099',rows)
        self.assertIn('Hạn 20/01/2099',rows)
        self.assertNotIn('NCC &lt;mẫu&gt;',rows)
        data, alerts = ceo_brief.snapshot(self.db,self.boss,self.allowed,'2027-01-10')
        self.assertEqual(len(data),4)
        self.assertIn('NCC &lt;mẫu&gt;',ceo_brief.overview(data,alerts,'2027-01-10'))
        for key in ('tasks','orders','cash'):
            for row in data[key]['rows']:
                path, _, anchor = row['href'].partition('#')
                _, page = self.f.request('director',path)
                if anchor:
                    self.assertIn(f'id="{anchor}"',page)

    def test_missing_data_top_five_and_paging(self):
        day = '2027-01-10'
        rows = [dict(title=f'Test {i}',href=f'/record/{i}',severity=1,label='Vướng',owner='',
                     detail='',updated='2027-01-02',due=f'2027-01-{i:02d}',complete=False) for i in range(1,16)]
        data = dict(rows=rows,total=len(rows),covered=0,definition='',latest='2027-01-02')
        sections = {'orders':data,'ra':dict(data,rows=[],total=0,latest='')}
        content = ceo_brief.overview(sections,[rows[0]],day)
        self.assertEqual(content.count('class="br-open"'),5)
        self.assertIn('0/15 đủ thông tin',content)
        self.assertIn('8 ngày trước',content)
        self.assertIn('Chưa có số liệu',content)
        html = ceo_brief.listing('orders',data,dict(filter=['gaps'],page=['2']),day)
        self.assertEqual(html.count('class="br-open"'),3)
        self.assertIn('Trang trước',html)
        self.assertIn('Test 15',html)
