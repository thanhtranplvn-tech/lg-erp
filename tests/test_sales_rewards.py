import sqlite3
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import sales_rewards as rewards
import sales_reward_views as views
import so_tracking
from auth import initialize_auth
from crm import initialize
from manufacturing_orders import initialize_manufacturing
import test_quality_lots
from sales_rewards import M, calculate



DIRECTOR = ('director','admin','','Admin','','')
MANAGER = ('lead','member','sales','Lead','sales','Trưởng phòng Kinh doanh')
REP = ('rep','member','sales','Rep','sales','NVKD')
ASSISTANT = ('helper','member','sales','Helper','sales','Trợ lý kinh doanh')
ALLOWED = {'sales','crm'}
DAY = '2027-02-01'
PERIOD = '2027-01'


class RewardsTest(unittest.TestCase):
    def setUp(self):
        self.db = db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        initialize(db)
        initialize_auth(db)
        initialize_manufacturing(db)
        so_tracking.initialize(db)
        rewards.initialize(db)
        rewards.initialize(db)
        with db:
            db.executemany("""INSERT INTO users(username,role,modules,full_name,department,position,password_hash)
                            VALUES(?,?,?,?,?,?,'')""",[DIRECTOR,MANAGER,REP,ASSISTANT])
            db.execute("INSERT INTO customers(name,owner) VALUES('Sample','rep')")

    def order(self, identity, value, paid, day='2027-01-05'):
        db = self.db
        with db:
            db.execute("""INSERT INTO customer_pos(id,customer_id,creator,number,delivery)
                          VALUES(?,1,'helper',?,'2027-01-30')""",(identity,'SO-'+str(identity)))
            db.execute("""INSERT INTO customer_po_lines(po_id,source,product,dosage,packaging,unit,quantity)
                          VALUES(?,'manual','A','','','box',1)""",(identity,))
            db.execute("""INSERT INTO so_finance_entries(po_id,kind,amount,day,reference,basis,actor)
                       VALUES(?,'value',?,?,'HĐ',?,'director')""",(identity,value,day,so_tracking.pricing_basis(db,identity)[0]))
            if paid:
                db.execute("""INSERT INTO so_finance_entries(po_id,kind,amount,day,reference,actor)
                       VALUES(?,'deposit',?,?,'PT1','director')""",(identity,paid,day))

    def state(self):
        return rewards.ledger(self.db,PERIOD,DAY)

    def submit(self,action,user=MANAGER,**fields):
        draft = dict(action=action,period=PERIOD,confirm='yes',version=self.state()['version'])
        rewards.update(self.db,user,ALLOWED,DAY,draft | fields)

    def test_tiers_apply_to_entire_month_and_conserve_dong(self):
        for n,amt in [(0,0),(1,2100),(50,105000),(100,210000),(300,735000),(450,1102500),
                      (500,1400000),(1000,3150000),(2000,7000000),(3000,11550000),
                      (4000,16800000),(5000,22750000),(6000,29400000),(7000,36750000),
                      (8000,44800000),(9000,56700000),(10000,70000000)]:
            r = calculate(n*M)
            self.assertEqual(r['own'],amt)
            self.assertEqual(r['total'],r['own']+r['fund'])
        self.assertEqual(calculate(300*M-1)['rate'],30)
        self.assertIsNone(calculate(10000*M+1))

    def test_full_collection_void_and_crossover(self):
        self.order(1,450*M,450*M)
        self.order(2,50*M,20*M,'2026-12-10')
        self.assertEqual(self.state()['pool'],472500)
        page = views.page(self.db,REP,ALLOWED,DAY,'x','2027-02')
        self.assertIn('Chờ thanh toán đủ',page)
        with self.db:
            self.db.execute("""INSERT INTO so_finance_entries(po_id,kind,amount,day,reference,actor)
                    VALUES(2,'receipt',30000000,'2027-01-18','PT2','director')""")
        self.assertEqual(self.state()['pool'],600000)
        self.assertEqual(self.state()['people']['rep'][1]['own'],1400000)
        with self.db:
            self.db.execute("UPDATE so_finance_entries SET void_by='director' WHERE reference='PT2'")
        self.assertEqual(self.state()['pool'],472500)

    def test_snapshots_privacy_stale_submissions_and_audit(self):
        self.order(1,500*M,500*M)
        self.order(2,300*M,300*M)
        self.submit('assign',recipient='lead',po='2',reason='Record correction')
        self.assertEqual(self.state()['pool'],915000)
        self.assertNotIn('SO-2',views.page(self.db,REP,ALLOWED,DAY,'x',PERIOD))
        for user in (REP,ASSISTANT):
            with self.assertRaises(PermissionError):
                self.submit('close',user)
            with self.assertRaises(PermissionError):
                views.page(self.db,user,ALLOWED,DAY,'x',PERIOD,fund=True)
        with self.assertRaises(ValueError):
            self.submit('close',period=DAY[:7],version=rewards.ledger(self.db,DAY[:7],DAY)['version'])
        self.submit('close')
        with self.db:
            self.db.execute("UPDATE customers SET owner='lead'")
        self.assertEqual(self.state()['people']['rep'][0],500*M)
        old = self.state()['version']
        edit = dict(recipient='rep',amount='600.000',reason='<ok>')
        self.submit('allocate',**edit)
        for args in [dict(version=old),dict(amount='315001'),dict(recipient='helper')]:
            with self.assertRaises(ValueError):
                self.submit('allocate',**(edit|args))
        self.assertIn('&lt;ok&gt;',views.page(self.db,MANAGER,ALLOWED,DAY,'x',PERIOD,fund=True))
        self.submit('void',entry='1',reason='Correction')
        self.assertEqual(self.state()['spent'],0)
        self.submit('allocate',**edit)
        self.assertIn('2.000.000 đ',views.page(self.db,REP,ALLOWED,DAY,'x',PERIOD))
        with self.assertRaises(PermissionError):
            self.submit('paid',reason='Proof')
        self.submit('paid',DIRECTOR,reason='Proof')
        with self.assertRaises(ValueError):
            self.submit('void',entry='2',reason='Correction')

    def test_post_close_changes_detected_and_not_counted_twice(self):
        self.order(1,500*M,500*M)
        self.submit('close')
        with self.db:
            self.db.execute("UPDATE so_finance_entries SET day=? WHERE kind='deposit'",(DAY,))
        self.assertTrue(self.state()['blocked'])
        self.assertEqual(rewards.ledger(self.db,DAY[:7],DAY)['pool'],0)
        with self.assertRaises(ValueError):
            self.submit('paid',DIRECTOR,reason='Proof')

    def test_policy_future_only_and_director_only(self):
        draft = dict(effective='2027-03',personal='75',rates='0 0,30\n10000 1\n12000 1,10',revision='0')
        with self.assertRaises(PermissionError):
            self.submit('policy',MANAGER,**draft)
        for bad in [dict(effective='2027-02'),dict(personal='110'),dict(rates='0 1\n10 0.1')]:
            with self.assertRaises(ValueError):
                self.submit('policy',DIRECTOR,**(draft|bad))
        self.submit('policy',DIRECTOR,**draft)
        self.assertEqual(rewards.policy(self.db,'2027-02'),rewards.DEFAULT)
        self.assertEqual(calculate(12000*M,rewards.policy(self.db,'2027-03'))['own'],99000000)

    def test_reassignment_needs_fresh_form_and_unknown_price_has_no_credit(self):
        self.order(1,500*M,500*M)
        with self.db:
            self.db.execute("DELETE FROM so_finance_entries WHERE kind='value'")
            self.db.execute("UPDATE customers SET owner='helper'")
        stale = self.state()['version']
        self.assertEqual(self.state()['pool'],0)
        self.submit('assign',recipient='rep',po='1',reason='Sales contact')
        with self.assertRaises(ValueError):
            self.submit('assign',recipient='lead',po='1',reason='Old page',version=stale)
        self.assertIn('Chưa xác nhận giá trị đơn',views.page(self.db,REP,ALLOWED,DAY,'x',PERIOD))
        self.assertEqual(self.state()['pool'],0)
        with self.db:
            self.db.execute("""UPDATE customer_po_lines SET accepted_pricing='{"total":500000000}'""")
        self.assertEqual(self.state()['pool'],600000)
        self.assertEqual(self.state()['people']['rep'][1]['own'],1400000)

    def test_http_roles_csrf_and_assets(self):
        f = test_quality_lots.QualityLotTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        path = rewards.URL
        f.request('qc-staff',path,expected=403)
        f.request('sales',path+'?view=fund',expected=403)
        f.request('sales',path,expected=403,action='close')
        with self.assertRaises(HTTPError) as denied:
            urlopen(Request(f'http://127.0.0.1:{f.server.server_port}{path}', data=b'csrf=bad&action=close',
                            headers={'Cookie':'erp_session='+f.tokens['admin']}), timeout=15)
        self.assertEqual(denied.exception.code,403)
        denied.exception.close()
        f.request('sales',path+'?period=oops',expected=400)
        self.assertIn('Quỹ thưởng chưa phân bổ',f.request('admin',path)[1])
        self.assertIn('Thưởng cá nhân tạm tính',f.request('sales','/workplace/queue')[1])
        html = f.request('sales',path)[1]
        self.assertIn('/sales-rewards.js?v=',html)
        self.assertIn('/sales-rewards.css?v=',html)
        self.assertNotIn('Phân bổ thưởng',html)
        self.assertIn('Thử doanh số tháng',html)
