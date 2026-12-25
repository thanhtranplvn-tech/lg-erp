import sqlite3
import unittest

import app
import auth
import crm
import records
import research_intakes
import research_rewards as rd
import research_reward_views as views
import workplace
import test_quality_lots

TODAY = '2026-12-25'
MONTH = TODAY[:7]
GROUP = ('director','technical','formula','member1','member2','member3')
USERS = {u:(u,'member','rnd,department_membership_rnd',u,'management' if u in ('director','formula') else 'qc',
            'Tổng Giám đốc' if u=='director' else 'Trưởng phòng') for u in (*GROUP,'other')}


def seed(db):
    with db:
        db.execute("INSERT INTO customers(id,name) VALUES(810,'Client <A>')")
        db.execute("""INSERT INTO workplace_tasks(id,title,description,origin,department,due)
                       VALUES(111,'Case','Description','rnd','rnd','2026-12-14')""")
        db.execute("""INSERT INTO research_intakes(id,customer_id,author,product,dosage,description,due,state,task_id)
                       VALUES(13,810,'formula','Mẫu A','Dạng A','Test','2026-12-14','released',111),
                       (14,810,'formula','Hidden','Dạng B','Test','2026-12-14','contract',NULL)""")
        db.execute("INSERT INTO research_intake_additional_products VALUES(13,2,'Mẫu B','Dạng B')")
        db.execute("""INSERT INTO work_records(id,title,module,status,description,kind)
                      VALUES(901,'Mẫu C','rnd','Mới','','live')""")
        rd.set_team(db,'setup',GROUP)


class ResearchRewardsTest(unittest.TestCase):
    def setUp(self):
        self.db = db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        crm.initialize(db)
        auth.initialize_auth(db)
        records.initialize_records(db,{})
        workplace.initialize_workplace(db)
        research_intakes.initialize_research_intakes(db)
        rd.initialize(db)
        rd.initialize(db)
        with db:
            db.executemany("""INSERT INTO users(username,role,modules,full_name,department,position,password_hash)
                           VALUES(?,?,?,?,?,?,'')""",USERS.values())
        seed(db)

    def post(self,action,user='formula',source='n13-1',**values):
        fields = dict(period=MONTH,version=str(rd.latest(self.db).get(source,{}).get('id',0)),team=str(rd.team(self.db)[0]),
                      action=action,source=source,confirm='yes',note='Đối chiếu',performer='formula',amount='8000000')
        return rd.update(self.db,USERS[user],{'rnd'},TODAY,fields|values)

    def page(self,actor):
        return views.page(self.db,USERS[actor],{'rnd'},TODAY,'token',MONTH)

    def test_workbook_split_and_self_assignment(self):
        self.assertEqual(rd.split(8000000,GROUP,'member2'),
              dict(director=1213335,technical=933333,formula=933333,member1=93333,member2=2333333,member3=93333))
        self.assertEqual(rd.split(4000000,GROUP,'formula')['formula'],1586667)
        for u in USERS:
            for amount in rd.AMOUNTS:
                self.assertEqual(sum(rd.split(amount,GROUP,u).values()),amount*70//100)
        self.post('assign')
        self.post('submit')
        self.assertIn('<strong>3.173.333 đ</strong>',self.page('formula'))
        self.assertIn('Quỹ 30%</span><strong>2.400.000 đ',self.page('director'))
        self.assertIn('Nhóm R&D 70%</span><strong>5.600.000 đ',self.page('director'))
        self.assertEqual(rd.fund(self.db,MONTH)[2],0)
        with self.assertRaises(PermissionError):
            self.post('approve')
        self.post('approve','director')
        self.assertEqual(rd.fund(self.db,MONTH)[2],2400000)
        self.assertEqual(rd.totals(rd.latest(self.db),MONTH)['formula'],3173333)
        self.assertNotIn('<strong>3.173.333 đ</strong>',self.page('member1'))
        self.assertIn('93.333 đ',self.page('member1'))
        self.assertNotIn('Mẫu A',self.page('other'))
        self.assertIn('Client &lt;A&gt;',self.page('director'))

    def test_access_per_product_and_report(self):
        self.assertEqual(set(rd.sources(self.db)),{'n13-1','n13-2','r901'})
        with self.assertRaises(PermissionError):
            self.post('assign','technical')
        with self.assertRaises(ValueError):
            self.post('assign',source='n14-1')
        with self.assertRaises(ValueError):
            self.post('assign',performer='unknown')
        self.post('assign',performer='member1')
        self.post('assign',source='n13-2',performer='member2')
        self.assertTrue(workplace.incoming_notices(self.db,'member1',('rnd',)))
        self.assertIn('Mẫu A',self.page('member1'))
        self.assertNotIn('Mẫu B',self.page('member1'))
        with self.assertRaises(PermissionError):
            self.post('report','member2')
        self.post('report','member1')
        self.post('assign',performer='other')
        self.assertNotIn('Mẫu A',self.page('member1'))
        self.post('submit',amount='4000000')
        with self.assertRaises(ValueError):
            self.post('assign')
        self.post('return','director')
        self.assertEqual(rd.fund(self.db,MONTH)[2],0)
        self.post('submit',amount='4000000')
        self.post('approve','director')
        self.assertEqual(rd.totals(rd.latest(self.db),MONTH)['other'],1120000)
        self.assertIn('1.120.000 đ',self.page('other'))

    def test_stale_review_lock_and_fund_rollover(self):
        self.post('assign')
        with self.assertRaises(ValueError):
            self.post('submit',amount='1000000')
        self.post('submit',period='2026-11')
        with self.assertRaises(ValueError):
            self.post('approve','director',version='1')
        self.post('approve','director')
        self.assertEqual(rd.fund(self.db,MONTH)[0],2400000)
        for action in ('approve','return'):
            with self.assertRaises(ValueError):
                self.post(action,'director')
        with self.assertRaises(ValueError):
            self.post('assign',performer='member1')
        with self.assertRaises(PermissionError):
            self.post('spend',version='0')
        with self.assertRaises(ValueError):
            self.post('spend','director',version='0')
        self.post('spend','director',version='0',amount='2000000')
        with self.assertRaises(ValueError):
            self.post('spend','director',version='0',amount='500000')
        self.post('paid','director')
        with self.assertRaises(ValueError):
            self.post('paid','director')
        self.assertEqual(rd.fund(self.db,MONTH)[2],400000)
        self.assertEqual(rd.totals(rd.latest(self.db),'2026-11')['formula'],3173333)

    def test_team_change_invalidates_pending_but_preserves_approved(self):
        for src in ('n13-1','r901'):
            self.post('assign',source=src)
            self.post('submit',source=src)
        self.post('approve','director')
        with self.assertRaises(PermissionError):
            self.post('team')
        with self.assertRaises(ValueError):
            self.post('team','director',**{f'u{i}':'member1' for i in range(6)})
        replacement = (*GROUP[:2],'other',*GROUP[3:])
        self.post('team','director',**{f'u{i}':u for i,u in enumerate(replacement)})
        with self.assertRaises(PermissionError):
            self.post('assign',source='n13-2')
        with self.assertRaises(ValueError):
            self.post('approve','director',source='r901')
        self.post('return','director',source='r901')
        self.post('assign','other',source='r901',performer='other')
        self.assertEqual(rd.totals(rd.latest(self.db),MONTH)['formula'],3173333)

    def test_routes(self):
        f = test_quality_lots.QualityLotTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        for username,(_,_,modules,name,department,job) in USERS.items():
            auth.add_user(f.db,username,'test-only-research',profile=(name,department,job),modules=modules)
        for u in ('formula','director','member1'):
            f.tokens[u] = auth.login(f.db,u,'test-only-research')
        seed(f.db)
        f.request('sales',rd.URL,expected=403)
        f.request('formula',rd.URL+'?period=bad',expected=400)
        self.assertIn('Giao thực hiện',f.request('formula',rd.URL)[1])
        self.assertIn('focus=n13-2',f.request('formula','/records/research-requests/13')[1])
        self.assertIn('focus=r901',f.request('formula','/records/rnd/901')[1])
        self.assertIn('id="rd-n13-2" open',f.request('formula',rd.URL+'?focus=n13-2')[1])
        data = dict(action='assign',version='0',period=app.today()[:7],team='1',source='n13-1',performer='member1',confirm='yes')
        f.request('member1',rd.URL,expected=403,**data)
        self.assertIn('Đã lưu thay đổi',f.request('formula',rd.URL,**data)[1])
        self.assertIn('Gửi kết quả',f.request('member1',rd.URL)[1])
        self.assertIn('việc cần báo kết quả',f.request('member1','/workplace/queue')[1])
        response=f.request('formula',rd.URL,**dict(data,action='submit',amount='4000000',version='1',note='Test'))[1]
        self.assertIn('Chờ Giám đốc duyệt',response)
        self.assertIn('Duyệt thưởng',f.request('director',rd.URL)[1])
        self.assertIn('Đã duyệt',f.request('director',rd.URL,**dict(data,action='approve',version='2'))[1])
