import threading
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import app
import auth
import ceo_tasks
import dashboard_actions
import test_priority_alerts
import workplace


DAY = '2099-05-15'


class BriefingTasksTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f = test_priority_alerts.PriorityAlertsTest()
        cls.addClassCleanup(f.doCleanups)
        f.setUp()
        cls.fixture = f
        cls.db = f.db
        cls.boss = f.boss
        cls.fields = dict(title='Đối chiếu',description='Tài liệu thử',department='person:acct',
                          response_due='2099-05-11',due='2099-05-14')

    def setUp(self):
        with self.db:
            for table in ('priority_alert_tasks','workplace_comment_recipients','workplace_task_participants',
                          'workplace_removed_tasks','workplace_response_deadlines','workplace_events',
                          'quotation_versions','quotations','workplace_tasks'):
                self.db.execute('DELETE FROM ' + table)

    def create(self, **fields):
        return workplace.create_task(self.db,'boss','management',self.fields | fields,direct_scope='*')

    def report(self):
        before = self.db.total_changes
        result = ceo_tasks.snapshot(self.db,self.boss,app.allowed_modules(self.boss),DAY)
        self.assertEqual(before,self.db.total_changes)
        return result

    def times(self,task,**events):
        with self.db:
            for action, stamp in events.items():
                self.db.execute("UPDATE workplace_events SET created_at=? WHERE task_id=? AND action=?",
                                (stamp,task,action))

    def test_deadline_validation_and_immutable_after_first_receive(self):
        for value in ('2099-05-15','2000-01-01','2099-04-31'):
            with self.assertRaisesRegex(ValueError,'phản hồi'):
                self.create(response_due=value)
        self.assertEqual(self.report()['total'],0)
        task = self.create()
        adjusted = dict(self.fields,response_due='2099-05-12')
        workplace.edit_task(self.db,task,'boss','management',0,adjusted)
        with self.assertRaises(PermissionError):
            workplace.edit_task(self.db,task,'acct','finance-hr',1,self.fields)
        with self.assertRaises(ValueError):
            workplace.edit_task(self.db,task,'boss','management',0,self.fields)
        with self.assertRaises(ValueError):
            workplace.edit_task(self.db,task,'boss','management',1,dict(adjusted,due='2099-05-10'))
        actor = self.fixture.person('acct')
        def due():
            return next(item[3] for item in dashboard_actions.personal_actions(self.db,actor,app.allowed_modules(actor))
                        if item[0]==f'/workplace/{task}')
        self.assertEqual(due(),'2099-05-12')
        workplace.move_task(self.db,task,'acct','finance-hr',1,dict(action='receive'))
        self.assertEqual(due(),'2099-05-14')
        with self.assertRaisesRegex(ValueError,'Đã tiếp nhận'):
            workplace.edit_task(self.db,task,'boss','management',2,self.fields)
        workplace.edit_task(self.db,task,'boss','management',2,dict(self.fields,due='2099-05-16',response_due='2099-05-12'))
        self.assertEqual(workplace.response_info(self.db,task)[0],'2099-05-12')
        self.assertIn('2099-05-11 → 2099-05-12', str(self.db.execute(
            "SELECT note FROM workplace_events WHERE action='edit'").fetchall()))

    def test_first_response_resolution_hours_and_midnight_vietnam(self):
        for completion in ('2099-05-14 16:59:59','2099-05-14 17:00:00'):
            task = self.create()
            workplace.move_task(self.db,task,'acct','finance-hr',0,dict(action='receive'))
            workplace.move_task(self.db,task,'acct','finance-hr',1,dict(action='complete'))
            self.times(task, create='2099-05-10 17:00:00', receive='2099-05-10 18:30:00', complete=completion)
        task = self.create(response_due='')
        workplace.move_task(self.db,task,'boss','management',0,dict(action='complete'))
        self.times(task, create='2099-05-10 17:00:00', complete='2099-05-12 17:00:00')
        report = self.report()
        team, = report['teams']
        self.assertEqual((3,2,3,1),(team['done'],team['on_time'],team['assessed'],team['done_late']))
        self.assertEqual((2,1.5,3,80.0),(team['response_count'],team['response_hours'],
                                        team['resolution_count'],team['resolution_hours']))
        self.assertEqual(2,report['covered'])
        self.assertEqual('2099-05-15',report['latest'])
        self.assertEqual(2,sum('1 giờ 30 phút' in row['detail'] for row in report['rows']))
        self.assertTrue(any('48 giờ' in row['detail'] for row in report['rows']))

    def test_no_inference_from_comments_legacy_dates_or_closed_and_deleted(self):
        task = self.create(response_due='')
        self.times(task,create='2099-05-10 01:00:00')
        workplace.comment_on_task(self.db,task,'acct','finance-hr',dict(note='Đang xem'))
        self.times(task,comment='2099-05-15 01:00:00')
        closed = self.create()
        workplace.move_task(self.db,closed,'boss','management',0,dict(action='close',note='Hủy'))
        old = self.create()
        workplace.move_task(self.db,old,'boss','management',0,dict(action='complete'))
        self.times(old,complete='2099-04-15 10:00:00')
        removed = self.create()
        with self.db:
            self.db.execute("INSERT INTO workplace_removed_tasks(task_id,removed_by) VALUES(?,'boss')",(removed,))
            self.db.execute("UPDATE workplace_tasks SET due='' WHERE id=?",(task,))
        workplace.initialize_workplace(self.db)
        report = self.report()
        self.assertEqual(1,report['total'])
        self.assertEqual(0,report['covered'])
        self.assertEqual({'open','missing','stale'},set(report['rows'][0]['flags']))
        self.assertEqual(0,report['teams'][0]['response_known'])
        self.assertIsNone(report['teams'][0]['response_hours'])

    def test_visible_tasks_only_no_private_work_or_process_automatic_assignments(self):
        for name in ('acct','other','planner'):
            with self.assertRaises(PermissionError):
                ceo_tasks.snapshot(self.db,self.fixture.person(name),{'tasks','reports'},DAY)
        with self.assertRaises(PermissionError):
            ceo_tasks.snapshot(self.db,self.boss,{'reports'},DAY)
        workplace.create_task(self.db,'acct','finance-hr',dict(self.fields,title='Privé',department='planning'))
        linked = self.create(title='Báo giá riêng')
        with self.db:
            self.db.execute("INSERT INTO customers(id,name) VALUES(37,'Khách thử')")
            self.db.execute("INSERT INTO quotations VALUES(?,37,NULL,'acct','pricing',1)",(linked,))
        self.assertNotIn('Privé',str(self.report()))
        self.assertEqual(0,self.report()['total'])

    def test_waiting_collaborator_counts_once_and_forward_does_not_reset_ack(self):
        task = self.create(collaborator_planner='1',watcher_other='1')
        self.times(task,create='2099-05-10 02:00:00')
        team, = self.report()['teams']
        self.assertEqual((1,1,1,1,1),(team['total'],team['late'],team['cooperation'],team['stale'],team['response_late']))
        workplace.move_task(self.db,task,'planner','planning',0,dict(action='collaborator_receive'))
        workplace.move_task(self.db,task,'planner','planning',1,dict(action='collaborator_update',progress='100',note='Ok'))
        workplace.move_task(self.db,task,'acct','finance-hr',2,dict(action='receive'))
        workplace.move_task(self.db,task,'acct','finance-hr',3,dict(action='forward',department='qa',note='Giao QA'))
        self.times(task,receive='2099-05-10 11:00:00',forward='2099-05-11 08:00:00')
        team, = self.report()['teams']
        self.assertEqual(('qa',0,0,0),(team['team'],team['response_late'],team['cooperation'],team['response_count']))
        self.assertFalse(workplace.pending_responses(self.db,workplace.task_list(self.db,'management')))

    def test_http_form_and_alert_assignment_both_support_separate_deadlines(self):
        f = self.fixture
        with f.db:
            for name in ('boss','acct'):
                f.db.execute('INSERT INTO sessions SELECT ?,id,4102444800 FROM users WHERE username=?',
                             (auth.fingerprint(name), name))
        worker = threading.Thread(target=f.server.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(f.server.shutdown)

        def visit(actor, path, data=None, expected=200):
            body = urlencode(dict(csrf=auth.fingerprint(actor),**data)).encode() if data else None
            req = Request(f'http://127.0.0.1:{f.server.server_port}'+path,data=body,
                          headers={'Cookie':'erp_session='+actor})
            try:
                res = urlopen(req,timeout=20)
            except HTTPError as error:
                res = error
            with res:
                self.assertEqual(res.status,expected)
                return res.read().decode()

        self.assertIn('name="response_due"',visit('boss','/workplace'))
        self.assertIn('name="response_due"',f.board()['panel'])
        visit('boss','/workplace',dict(self.fields,response_due='2099-05-16'),422)
        visit('boss','/workplace',self.fields)
        entry = self.report()['rows'][0]
        self.assertIn('11/05/2099',visit('acct',entry['href']))
        self.assertIn('14/05/2099',visit('boss',entry['href']))
        visit('acct',entry['href'],dict(action='receive',revision='0'))
        self.assertNotIn('name="response_due"',visit('boss',entry['href']))
        alert = f.assign(response_due='2099-06-05')
        self.assertEqual('2099-06-05',workplace.response_info(self.db,alert)[0])
        self.assertEqual([],self.db.execute('PRAGMA foreign_key_check').fetchall())
