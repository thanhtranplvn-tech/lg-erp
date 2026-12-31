import unittest

import auth
import ceo_cash
import so_tracking
import test_quality_lots
import test_so_tracking


CURRENT = '2027-01-10'
TERMS = dict(reference='HĐ 01',due_on='2027-01-09',planned_amount='2.000.000',
             due_on_2=CURRENT,planned_amount_2='3.000.000',
             due_on_3='2027-01-16',planned_amount_3='1.000.000',
             due_on_4='2027-01-17',planned_amount_4='2.000.000')


class CollectionsTest(unittest.TestCase):
    def setUp(self):
        fixture = test_so_tracking.TrackingTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.db = fixture.db
        self.actor = dict(actor='acct',finance=True,admin=False)
        self.revision = 0

    def save(self, action='so_collections', **changes):
        fields = dict(action=action,revision=str(self.revision))
        if action == 'so_collections':
            fields.update(TERMS)
        fields.update(changes)
        so_tracking.save_tracking(self.db,self.actor,1,fields,CURRENT)
        self.revision += 1

    def contract(self):
        self.save('so_value',amount='10.000.000',reference='HĐ')

    def status(self):
        before = self.db.total_changes
        report = so_tracking.collection_status(self.db,1,CURRENT)
        self.assertEqual(before,self.db.total_changes)
        return report

    def test_fifo_inclusive_cutoff_partial_plan_and_paid_in_full(self):
        self.contract()
        self.save('so_cash',amount='500000',reference='A',kind='deposit',day='2027-01-07')
        entries = so_tracking.financials(self.db,1)
        self.save()
        self.assertEqual(entries,so_tracking.financials(self.db,1))
        result = self.status()
        self.assertEqual(result['collection_days'],{'2027-01-09':1500000,CURRENT:3000000,
                        '2027-01-16':1000000,'2027-01-17':2000000})
        self.assertEqual((result['overdue'],result['due'],result['unscheduled']),(1500000,4000000,2000000))
        self.save('so_cash',amount='3.000.000',reference='B',kind='receipt',day=CURRENT)
        result = self.status()
        self.assertEqual((result['overdue'],result['due'],result['next_due']),(0,2500000,CURRENT))
        self.assertEqual(result['balance'],sum(result['collection_days'].values())+result['unscheduled'])
        self.save('so_cash',amount='6.500.000',reference='C',kind='receipt',day=CURRENT)
        result = self.status()
        self.assertEqual((result['unscheduled'],result['next_due'],result['collection_days']),(0,'',{}))

    def test_permissions_revisions_limits_and_atomic_failure(self):
        with self.assertRaises(ValueError):
            self.save()
        self.contract()
        for bad in (dict(reference=' '),dict(due_on='2027-02-30'),dict(due_on_3=CURRENT),
                    dict(due_on='2027-01-11'),dict(planned_amount='0'),dict(planned_amount_3=''),
                    dict(planned_amount_4='4.000.001'),dict(planned_amount_16='1')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.save(**bad)
        self.assertIsNone(self.status()['plan'])
        with self.assertRaises(PermissionError):
            so_tracking.save_tracking(self.db,dict(self.actor,finance=False),1,
                                      dict(TERMS,action='so_collections',revision='1'),CURRENT)
        self.save()
        for fields in (dict(planned_amount='50'),dict(revision='1',reason='cũ'),dict(reason='lặp')):
            with self.assertRaises(ValueError):
                self.save(**fields)
        self.assertEqual(self.db.execute('SELECT revision FROM customer_pos').fetchone()[0],2)
        self.assertEqual(self.db.execute('SELECT count(*) FROM so_collection_plans').fetchone()[0],1)

    def test_fully_priced_lines_cover_all_installments_without_contract_override(self):
        with self.db:
            self.db.execute("UPDATE customer_po_lines SET accepted_pricing=?", ('{"total":4000000}',))
        self.save()
        self.assertEqual(self.status()['unscheduled'],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM so_finance_entries').fetchone()[0],0)
        self.save('so_cash',amount='8500000',reference='D',kind='receipt',day=CURRENT)
        state = self.status()
        self.assertEqual(state['balance'],-500000)
        self.assertEqual((state['overdue'],state['due'],state['unscheduled']),(0,0,0))
        with self.db:
            self.db.execute("UPDATE customer_po_lines SET accepted_pricing=? WHERE id=1", ('{"total":6000000}',))
        self.assertTrue(self.status()['stale'])
        self.assertEqual(self.status()['unscheduled'],1500000)

    def test_void_and_changed_value_invalidate_until_reconfirmed(self):
        self.contract()
        self.save()
        self.save('so_cash',amount='2000000',reference='A',kind='receipt',day=CURRENT)
        self.assertTrue(self.status()['valid'])
        self.save('so_void',entry='2',reason='Sai')
        result = self.status()
        self.assertTrue(result['void_alert'])
        self.assertEqual((result['valid'],result['collection_days'],result['unscheduled']),(False,{},10000000))
        self.save(reason='Đã đối chiếu sau hủy')
        self.assertEqual(self.status()['overdue'],2000000)
        self.contract()
        self.assertTrue(self.status()['stale'])
        self.assertFalse(self.status()['valid'])
        self.save(reason='Hợp đồng thay thế',planned_amount_4='4.000.000')
        self.assertEqual(self.status()['unscheduled'],0)
        with self.db:
            self.db.execute('UPDATE customer_po_lines SET quantity=quantity+1 WHERE id=2')
        self.assertTrue(self.status()['stale'])
        self.assertIsNone(self.status()['balance'])
        self.contract()
        self.assertTrue(self.status()['stale'])

    def test_document_change_and_withdrawal_preserve_audit(self):
        self.contract()
        self.save()
        with self.db:
            self.db.execute("""INSERT INTO manufacturing_events(po_id,actor,action,happened,note,changes)
                               VALUES(1,'kd','edit','2027-01-10','','{}')""")
            self.db.execute("""INSERT INTO manufacturing_documents VALUES(1,'Phu luc.pdf',X'41')""")
        self.assertTrue(self.status()['stale'])
        self.save(withdraw='1',reason='Điều chỉnh hợp đồng')
        self.assertEqual(self.status()['unscheduled'],10000000)
        self.assertFalse(self.status()['valid'])
        self.assertFalse(self.status()['stale'])
        with self.assertRaises(ValueError):
            self.save(withdraw='1',reason='Lặp')
        so_tracking.initialize(self.db)
        self.assertEqual(self.db.execute('SELECT count(*) FROM so_collection_plans').fetchone()[0],2)
        self.assertEqual(self.db.execute('SELECT count(*) FROM so_finance_entries').fetchone()[0],1)


class CollectionsHttpTest(unittest.TestCase):
    def test_workflow_and_ceo_totals_with_non_financial_users_excluded(self):
        f = test_quality_lots.QualityLotTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        for name,team,position in [('acct','finance-hr','Nhân viên'),('boss','management','Tổng giám đốc'),
                                   ('leader','management','Quản lý')]:
            auth.add_user(f.db,name,'test-tracking-password',profile=(name,team,position),modules='finance,reports')
            f.tokens[name] = auth.login(f.db,name,'test-tracking-password')
        with f.db:
            customer = f.db.execute("INSERT INTO customers(name,owner) VALUES ('Khách thử','sales')").lastrowid
        path, _ = f.request('sales','/records/customer-pos/new',action='create',customer_id=customer,
                            delivery='2099-10-10',product='Mẫu',unit='hộp',quantity='10')
        fields = dict(TERMS,action='so_collections',reference='Lịch riêng <đối chiếu>',revision='1')
        f.request('acct',path,action='so_value',revision='0',amount='10.000.000',reference='HĐ')
        for actor in ('sales','qc-staff','warehouse','leader','boss'):
            f.request(actor,path,expected=403,**fields)
        page = f.request('acct',path,**fields)[1]
        self.assertIn('Thêm đợt thu',page)
        self.assertIn('Lịch riêng &lt;đối chiếu&gt;',page)
        self.assertIn('2.000.000 đ',page)
        stale = f.request('acct',path,expected=422,**dict(fields,reference='Bản đã cũ'))[1]
        self.assertNotIn('Bản đã cũ',stale)
        for actor in ('sales','qc-staff','warehouse','leader'):
            self.assertNotIn('Lịch riêng',f.request(actor,path)[1])
        boss_page = f.request('boss',path)[1]
        self.assertIn('Lịch riêng',boss_page)
        self.assertNotIn('Thêm đợt thu',boss_page)
        boss = auth.session_user(f.db,f.tokens['boss'])
        cash = ceo_cash.snapshot(f.db,boss,set(),CURRENT)
        self.assertEqual((cash['total'],cash['covered']),(1,0))
        totals = cash['metrics']
        self.assertEqual((totals['balance'],totals['collection_overdue'],totals['collection_due'],
                          totals['unscheduled']),(10000000,2000000,4000000,2000000))
        self.assertEqual(cash['rows'][0]['due'],'2027-01-09')
        self.assertEqual(cash['rows'][0]['collection_days'][CURRENT],3000000)
        f.request('acct',path,**dict(fields,revision='2',reason='Sửa lịch',planned_amount_4='4.000.000'))
        cash = ceo_cash.snapshot(f.db,boss,set(),CURRENT)
        self.assertEqual((cash['total'],cash['covered'],cash['metrics']['fully_scheduled']),(1,1,1))
        page = f.request('acct',path,revision='3',action='so_collections',withdraw='1',reason='Chưa xác nhận')[1]
        self.assertIn('Lịch sử dự thu (3)',page)
        self.assertEqual(f.db.execute('PRAGMA foreign_key_check').fetchall(),[])
