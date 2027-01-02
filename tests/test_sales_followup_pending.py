"""A late sales handoff is not evidence of a missed send or a reason to contact a customer twice."""
import unittest

import sales_followup as follow
import sales_followup_views as views
import test_sales_followup_groups as fixtures


CURRENT = fixtures.TODAY
REP = ('rep', 'member', 'crm,tasks', 'Đại diện', 'sales', 'Nhân viên')
LEAD = ('lead', 'member', 'crm,tasks', 'Phụ trách', 'sales', 'Trưởng phòng')
ALLOWED = {'quote-register', 'crm', 'tasks'}


class PendingSalesTest(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.SalesFollowupGroupsTest()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.db = self.case.db

    def waiting(self, key, state, *, customer=1, owner='rep', due='2027-01-10'):
        self.case.quote(key, customer, sent='', version=2)
        with self.db as db:
            db.execute('UPDATE quotations SET state=? WHERE id=?', (state,key))
            db.execute('UPDATE workplace_tasks SET status="working",owner=? WHERE id=?', (owner,key))
            db.execute('UPDATE quotation_versions SET due=? WHERE quotation_id=? AND version=2',(due,key))

    def page(self, tab='pending', focus=''):
        return views.page(self.db,'own','rep',ALLOWED,CURRENT,'csrf',dict(tab=[tab],customer=[focus]),user=REP)

    def test_one_customer_prioritises_send_checks_and_links_to_actual_sent_versions(self):
        self.waiting(1, 'clarify', due='2027-01-02')
        self.waiting(2, 'ready')
        self.waiting(3, 'final_approved')
        self.waiting(4, 'ready', customer=2, due=CURRENT)
        self.waiting(5, 'ready', customer=2, due='2027-02-31')
        self.waiting(6, 'sales_hold')
        self.waiting(7, 'pricing')
        self.case.quote(8)
        with self.db:
            self.db.execute("UPDATE quotation_versions SET product='Mẫu <A>',internal_cost='Không tiết lộ'")
        self.db.execute('PRAGMA query_only=ON')
        group, = follow.pending_groups(self.db, REP, ALLOWED, CURRENT)
        self.assertEqual((1,3,'2027-01-02'), (group['customer_id'],group['count'],group['due']))
        self.assertEqual([3,2,1], [r['id'] for r in group['rows']])
        self.assertEqual('/sales/follow-up?tab=pending&customer=1#customer-1',group['href'])
        html = self.page(focus='1')
        self.assertEqual(1,html.count('id="customer-1" open'))
        self.assertIn('Rà các báo giá đã gửi',html)
        self.assertIn('Mở BG-000003 · V2',html)
        self.assertIn('<b>1</b> Đối chiếu việc gửi',html)
        self.assertIn('<b>1</b> Bổ sung thông tin',html)
        self.assertIn('Mẫu &lt;A&gt;',html)
        self.assertNotIn('Không tiết lộ',html)
        self.assertNotIn('name="outcome"',html)
        self.assertIn('Rà 3 hồ sơ quá hẹn',self.page('due'))
        self.assertIn('1 khách · 3 hồ sơ',views.desk(self.db,'own','rep',CURRENT,user=REP,allowed=ALLOWED))

    def test_quote_handler_does_not_gain_another_owners_schedule_or_contacts(self):
        self.waiting(1, 'clarify', customer=3)
        self.waiting(2, 'ready', customer=1, owner='peer')
        self.waiting(3, 'ready', customer=4, owner='')
        self.case.care(9,customer=3,owner='peer')
        self.case.care(10,customer=3,owner='peer',result='done')
        groups = follow.pending_groups(self.db,REP,ALLOWED,CURRENT)
        self.assertEqual({3,4}, {g['customer_id'] for g in groups})
        self.assertFalse(any(g['appointment'] for g in groups))
        self.assertFalse(follow.pending_groups(self.db,REP,ALLOWED-{'tasks'},CURRENT))
        self.assertFalse(follow.pending_groups(self.db,REP,ALLOWED-{'quote-register'},CURRENT))
        html = self.page(focus='1')
        self.assertNotIn('id="customer-1"',html)
        self.assertNotIn('Đã liên hệ hôm nay',html)
        self.assertNotIn('Mở lịch hẹn',html)
        self.assertIn('Cần xác nhận người xử lý',html)
        self.assertIn('Phối hợp với người phụ trách CRM',html)
        manager = follow.pending_groups(self.db,LEAD,ALLOWED,CURRENT)
        self.assertEqual(3,len(manager))
        self.assertIn('Đã liên hệ hôm nay',next(g for g in manager if g['customer_id']==3)['guidance'])

    def test_earliest_appointment_and_customer_focus_across_pages(self):
        with self.db:
            self.db.executemany("INSERT INTO customers(id,name,owner) VALUES(?,'Tên trùng','rep')",
                                [(n,) for n in range(5,16)])
        for n in range(5,16):
            self.waiting(n,'ready',customer=n)
        self.case.care(16,due='2027-01-24',customer=15)
        first = self.case.care(15,due='2027-01-23',customer=15)
        html = self.page(focus='15')
        self.assertIn('Trang 2/2',html)
        self.assertIn('id="customer-15" open',html)
        self.assertIn(f'?care={first}#care-{first}',html)
        self.assertEqual(1,html.count('Mở lịch hẹn'))

    def test_desk_to_late_quote_http(self):
        import test_quality_lots
        from test_sales_followup import seed

        f = test_quality_lots.QualityLotTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        with f.db:
            f.db.execute("INSERT INTO customers(id,name,owner) VALUES(17,'Công ty <Thử>','sales')")
        seed(f.db,'sales',17)
        with f.db:
            f.db.execute("UPDATE workplace_events SET action='approve_final' WHERE task_id=71")
            f.db.execute("UPDATE quotations SET state='final_approved' WHERE id=71")
            f.db.execute("UPDATE workplace_tasks SET owner='sales',status='working' WHERE id=71")
            f.db.execute("UPDATE quotation_versions SET due='2001-01-01',valid_until='2099-01-01' WHERE quotation_id=71")
        f.request('qa-staff',follow.PENDING_URL,expected=403)
        self.assertIn(follow.PENDING_URL,f.request('sales','/workplace/queue')[1])
        page = f.request('sales',follow.PENDING_URL+'&customer=17')[1]
        self.assertIn('id="customer-17" open',page)
        self.assertIn('href="/quotations/71"',page)
        self.assertIn('Đối chiếu email, Zalo',f.request('sales','/quotations/71')[1])
        self.assertEqual(('final_approved',),f.db.execute('SELECT state FROM quotations WHERE id=71').fetchone())
