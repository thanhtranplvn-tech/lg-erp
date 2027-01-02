import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import app
import auth
import operations_review as review
import task_checkpoints
import test_priority_alerts
import workplace
import workplace_updates


class OperationsReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = test_priority_alerts.PriorityAlertsTest()
        cls.addClassCleanup(cls.f.doCleanups)
        cls.f.setUp()
        cls.db = cls.f.db
        with cls.db:
            cls.db.execute("""INSERT INTO users(username,password_hash,role,full_name,department,position,modules)
                VALUES('lead','','member','Trưởng phòng','finance-hr','Trưởng phòng',
                      'tasks,department_assignment,department_membership_planning')""")
            for actor in ('lead','acct','planner','boss'):
                cls.db.execute('INSERT INTO sessions SELECT ?,id,4102444800 FROM users WHERE username=?',
                               (auth.fingerprint(actor),actor))
        worker = threading.Thread(target=cls.f.server.serve_forever)
        worker.start()
        cls.addClassCleanup(worker.join)
        cls.addClassCleanup(cls.f.server.shutdown)

    def setUp(self):
        with self.db:
            for table in ('workplace_review_weeks','workplace_comment_recipients','workplace_notice_reads',
                          'workplace_events','workplace_tasks','manufacturing_holidays'):
                self.db.execute('DELETE FROM ' + table)
        self.today = app.today()
        self.late = (date.fromisoformat(self.today)-timedelta(days=3)).isoformat()
        self.fields = dict(title='Đối chiếu <lô>',department='person:acct',description='Test',due=self.late)
        self.identity = self.create()
        self.point = dict(action='receive',next_step='Chốt số lượng',blocker='Kho <1>',next_check=self.today)

    def create(self, **values):
        return workplace.create_task(self.db,'boss','management',self.fields | values,direct_scope='*')

    def args(self, actor):
        user = self.f.person(actor)
        return user, app.allowed_modules(user), self.today, app.assignment_scope(user)

    def http(self, actor, path, status=200, **fields):
        data = urlencode(dict(csrf=auth.fingerprint(actor),**fields)).encode() if fields else None
        request = Request(f'http://127.0.0.1:{self.f.server.server_port}'+path, data,
                          {'Cookie':'erp_session='+actor})
        try:
            response = urlopen(request, timeout=30)
        except HTTPError as exc:
            response = exc
        with response:
            self.assertEqual(response.status,status)
            return response.read().decode()

    def test_desk_drilldown_owner_and_acl(self):
        self.create(title='Riêng kế hoạch', department='person:planner')
        path = f'/workplace/{self.identity}'
        self.assertNotIn(review.URL,self.http('acct','/workplace/queue'))
        self.http('acct',review.URL,403)
        self.http('acct','/workplace/queue',403,action='start_review',review_day=self.today)
        self.assertIn('Hẹn báo lại',self.http('acct',path))
        self.http('acct',path,422,revision=0,**dict(self.point,next_check=self.late))
        self.assertEqual(self.db.execute('SELECT status,revision FROM workplace_tasks WHERE id=?',
                                         (self.identity,)).fetchone(),('waiting',0))
        result = self.http('acct',path,revision=0,**self.point)
        self.assertIn('Ngày báo lại vượt hạn',result)
        self.assertIn('Kho &lt;1&gt;',result)
        self.assertIn(review.URL,self.http('lead','/workplace/queue'))
        page = self.http('lead',review.URL+'&team=planning')
        self.assertIn('Kho &lt;1&gt;',page)
        self.assertNotIn('Riêng kế hoạch',page)
        self.assertIn('Riêng kế hoạch',self.http('boss', review.URL))
        self.assertIn('Chốt số lượng',self.http('lead','/workplace?review=team&status=blocked'))
        self.assertIn('1 còn mở',self.http('lead','/workplace/queue',action='start_review',review_day=self.today))

    def test_checkpoint_stays_with_owner_and_completion_is_final(self):
        change = lambda rev, fields: workplace.move_task(self.db,self.identity,'acct','finance-hr',rev,fields)
        change(0,self.point)
        with self.assertRaises(ValueError):
            change(0,self.point)
        change(1,dict(action='update',progress='30',note='Đang xử lý'))
        self.assertIn('Kho &lt;1&gt;',review.page(self.db,*self.args('lead'),'csrf'))
        change(2,dict(action='update',progress='40',note='Đã đủ',next_step='Báo cáo',next_check=self.today))
        points = task_checkpoints.active(self.db,[self.identity])
        self.assertEqual(points[self.identity]['blocker'],'')
        self.assertIn('revisit',workplace_updates.queues(self.db,*self.args('acct'))['mine'][0]['flags'])
        change(3,dict(action='forward',department='planning',note='Gửi'))
        self.assertFalse(task_checkpoints.active(self.db,[self.identity]))
        self.assertNotIn('Chốt số lượng',review.page(self.db,*self.args('lead'),'csrf'))
        workplace.move_task(self.db,self.identity,'planner','planning',4,dict(action='receive'))
        self.assertFalse(task_checkpoints.active(self.db,[self.identity]))
        self.assertEqual(self.db.execute('SELECT count(*) FROM workplace_checkpoints').fetchone()[0],2)

    def test_baseline_idempotent_counts_new_late_and_does_not_rewrite_due(self):
        args = self.args('lead')
        bad = dict(review_day=self.late)
        with self.assertRaises(ValueError):
            review.start(self.db,*args,bad)
        def start(_):
            with closing(sqlite3.connect(self.f.path, timeout=20)) as db:
                review.start(db,*args,dict(review_day=self.today))
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(start,range(2)))
        self.assertEqual(self.db.execute('SELECT count(*) FROM workplace_review_weeks').fetchone()[0],1)
        self.create(title='Việc phát sinh')
        workplace.edit_task(self.db,self.identity,'boss','management',0,dict(self.fields,due='2099-05-27'))
        html = review.page(self.db,*args,'csrf')
        self.assertIn('1 khác hạn đầu đợt',html)
        self.assertIn('Hạn đầu đợt '+task_checkpoints.day(self.late),html)
        self.assertIn('Quá hạn ngoài danh sách đầu đợt · 1',html)
        workplace.move_task(self.db,self.identity,'acct','finance-hr',1,dict(action='complete',note='Đã có'))
        self.assertIn('1/1 đã hoàn tất',review.page(self.db,*args,'csrf'))
        later = (date.fromisoformat(self.today)+timedelta(days=35)).isoformat()
        self.assertIn('1/1 đã hoàn tất',review.page(self.db,args[0],args[1],later,args[3],'csrf'))
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_baseline_lost_access_is_not_success_and_holidays_are_excluded(self):
        with self.db:
            self.db.execute("INSERT INTO manufacturing_holidays VALUES('2027-01-05','Nghỉ')")
        self.assertEqual(review.review_end(self.db,'2027-01-02'),'2027-01-13')
        args = self.args('lead')
        review.start(self.db,*args,dict(review_day=self.today))
        workplace.move_task(self.db,self.identity,'acct','finance-hr',0,dict(action='receive'))
        workplace.move_task(self.db,self.identity,'acct','finance-hr',1,dict(action='forward',department='planning',note='Gửi'))
        rendered = review.page(self.db,*args,'csrf')
        self.assertIn('1 việc không còn đối chiếu',rendered)
        self.assertNotIn('Đối chiếu &lt;lô&gt;',rendered)
        self.assertIn('0/1 đã hoàn tất',rendered)
