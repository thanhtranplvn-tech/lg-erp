import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import app
import auth
import ceo_tasks
import test_priority_alerts
import workplace
import workplace_updates as updates


DAY = '2099-04-20'


class WorkplaceUpdatesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f = test_priority_alerts.PriorityAlertsTest()
        cls.addClassCleanup(cls.f.doCleanups)
        cls.f.setUp()
        cls.db = cls.f.db
        with cls.db:
            cls.db.executemany("""INSERT INTO users(username,password_hash,role,full_name,department,position,modules)
                                  VALUES(?, '', 'member', ?, ?, 'Trưởng phòng', ?)""", [
                ('lead','Trưởng phòng','finance-hr','tasks,department_assignment,department_membership_planning'),
                ('seller','Kinh doanh','sales','tasks,sales'),
                ('disabled','Không có quyền','planning','crm')])
            for actor in ('lead','acct','seller','disabled','planner','other'):
                cls.db.execute("INSERT INTO sessions SELECT ?,id,4102444800 FROM users WHERE username=?",
                               (auth.fingerprint(actor),actor))
        worker = threading.Thread(target=cls.f.server.serve_forever)
        worker.start()
        cls.addClassCleanup(worker.join)
        cls.addClassCleanup(cls.f.server.shutdown)

    def setUp(self):
        with self.db:
            for table in ('workplace_notice_reads','workplace_comment_recipients','workplace_task_participants',
                          'workplace_removed_tasks','workplace_response_deadlines','workplace_events',
                          'quotations','workplace_tasks'):
                self.db.execute('DELETE FROM ' + table)
            self.db.execute("UPDATE users SET active=1,locked=0 WHERE username='other'")

    def create(self, **fields):
        values = dict(title='Kiểm tra <mẫu>',description='Dữ liệu thử',department='person:acct',
                      response_due='2099-04-18',due='2099-04-19')
        return workplace.create_task(self.db,'boss','management',values | fields,direct_scope='*')

    def args(self, actor):
        user = self.f.person(actor)
        return self.db,user,app.allowed_modules(user),DAY

    def review(self, actor):
        args = self.args(actor)
        before = self.db.total_changes
        rows = updates.queues(*args,app.assignment_scope(args[1]))
        self.assertEqual(before,self.db.total_changes)
        return rows

    def page(self, actor, **query):
        args = self.args(actor)
        return updates.page(*args,{k:[v] for k,v in query.items()},app.assignment_scope(args[1]))

    def test_same_deadlines_as_ceo_one_row_even_when_multiple_people_or_reasons(self):
        task = self.create(collaborator_planner='1',collaborator_other='1')
        with self.db:
            self.db.execute("UPDATE workplace_events SET created_at='2099-04-16 17:00:00' WHERE task_id=?",(task,))
        row, = self.review('acct')['mine']
        self.assertEqual(row['flags'],['late','response_late','stale','cooperation'])
        self.assertEqual(row['row']['updated'],'2099-04-17')
        brief = ceo_tasks.snapshot(self.db,self.f.boss,app.allowed_modules(self.f.boss),DAY)
        self.assertEqual(brief['rows'],[row['row']])
        self.assertEqual([row['row']],[r['row'] for r in self.review('lead')['team']])
        panel = updates.desk(*self.args('acct'),'')
        self.assertIn('<strong>1</strong>',panel)
        self.assertIn('1 quá hạn',panel)
        page = self.page('lead',review='team',status='stale',q='kiem tra')
        self.assertEqual(page.count(f'href="/workplace/{task}"'),1)
        self.assertIn('Chờ 2 người phối hợp',page)
        self.assertIn('Kiểm tra &lt;mẫu&gt;',page)
        self.assertIn('Phản hồi 18/04/2099',page)
        self.assertIn('Hạn xử lý 19/04/2099',page)

    def test_comment_does_not_refresh_and_the_third_calendar_day_is_inclusive(self):
        task = self.create(response_due=DAY,due=DAY)
        workplace.comment_on_task(self.db,task,'acct','finance-hr',dict(note='Tin nhắn'))
        with self.db:
            self.db.execute("UPDATE workplace_events SET created_at='2099-04-17 17:00:00' WHERE action='create'")
            self.db.execute("UPDATE workplace_events SET created_at='2099-04-20 03:00:00' WHERE action='comment'")
        self.assertFalse(self.review('acct')['mine'])
        with self.db:
            self.db.execute("UPDATE workplace_events SET created_at='2099-04-17 16:59:59' WHERE action='create'")
        row, = self.review('acct')['mine']
        self.assertEqual(row['flags'],['stale'])
        workplace.move_task(self.db,task,'acct','finance-hr',0,dict(action='receive'))
        with self.db:
            self.db.execute("UPDATE workplace_events SET created_at='2099-04-20 04:00:00' WHERE action='receive'")
        self.assertEqual(self.review('acct')['mine'],[])

    def test_next_step_names_only_pending_people_and_follows_the_current_owner(self):
        task = self.create(collaborator_planner='1',collaborator_other='1',watcher_seller='1')
        panel = updates.desk(*self.args('acct'),'')
        self.assertEqual(panel.count('class="desk-update-next"'),1)
        self.assertIn(f'href="/workplace/{task}"',panel)
        self.assertIn('Kiểm tra &lt;mẫu&gt;',panel)
        self.assertIn('Kế hoạch',panel)
        self.assertIn('Nhân sự',panel)
        self.assertNotIn('Kinh doanh',panel)
        self.assertEqual(updates.desk(*self.args('seller'),''),'')
        self.assertIn('Báo kết quả cho Kế toán',self.page('planner',review='mine'))
        workplace.move_task(self.db,task,'planner','planning',0,dict(action='collaborator_receive'))
        workplace.move_task(self.db,task,'planner','planning',1,dict(action='collaborator_update',progress='100',note='Đủ'))
        panel = updates.desk(*self.args('acct'),'')
        self.assertNotIn('Kế hoạch',panel)
        self.assertIn('Nhân sự',panel)
        workplace.move_task(self.db,task,'acct','finance-hr',2,dict(action='receive'))
        workplace.move_task(self.db,task,'acct','finance-hr',3,
                            dict(action='forward',department='planning',assignee='planner',note='Bàn giao'),direct_scope='*')
        self.assertIn('Báo kết quả cho Kế hoạch',self.page('other',review='mine'))
        self.assertEqual(updates.desk(*self.args('acct'),''),'')

    def test_desk_uses_one_personal_update_before_room_review_and_escapes_people(self):
        room_task = self.create(title='Ưu tiên phòng')
        self.assertIn(f'href="/workplace/{room_task}"',updates.desk(*self.args('lead'),'finance-hr'))
        personal = self.create(title='Việc chính',department='person:lead',collaborator_other='1',due=DAY)
        with self.db:
            self.db.execute("UPDATE users SET full_name='A <x>' WHERE username='other'")
        self.addCleanup(self.db.execute,"UPDATE users SET full_name='Nhân sự' WHERE username='other'")
        panel = updates.desk(*self.args('lead'),'finance-hr')
        self.assertEqual(panel.count('class="desk-update-next"'),1)
        self.assertIn(f'href="/workplace/{personal}"',panel)
        self.assertNotIn('Ưu tiên phòng',panel)
        self.assertIn('A &lt;x&gt;',panel)
        self.assertIn('A &lt;x&gt;',self.page('lead',review='mine'))

    def test_unavailable_collaborator_requires_assignment_review(self):
        self.create(collaborator_planner='1',collaborator_other='1')
        for active, locked in ((1,1),(0,0)):
            with self.db:
                self.db.execute("UPDATE users SET active=?,locked=? WHERE username='other'", (active,locked))
            panel = updates.desk(*self.args('acct'),'')
            self.assertIn('Kiểm tra lại phân công người phối hợp',panel)
            self.assertNotIn('Hẹn phản hồi với',panel)
            self.assertNotIn('Nhân sự',panel)

    def test_handoff_stays_short_and_does_not_direct_results_to_an_inactive_owner(self):
        self.create(department='person:other',collaborator_planner='1',collaborator_acct='1',collaborator_seller='1')
        panel = updates.desk(*self.args('other'),'')
        self.assertIn('và 1 người khác',panel)
        self.assertEqual(sum(name in panel for name in ('Kế toán','Kế hoạch','Kinh doanh')),2)
        with self.db:
            self.db.execute("UPDATE users SET locked=1 WHERE username='other'")
        partner = updates.desk(*self.args('planner'),'')
        self.assertIn('Xác minh người nhận kết quả',partner)
        self.assertNotIn('Báo kết quả cho Nhân sự',partner)

    def test_pending_collaborator_only_and_handoff_resets_team_not_first_response(self):
        task = self.create(collaborator_planner='1',watcher_other='1')
        self.assertEqual(len(self.review('planner')['mine']),1)
        self.assertEqual(self.review('other')['mine'],[])
        self.assertEqual(self.review('boss')['mine'],[])
        workplace.move_task(self.db,task,'planner','planning',0,dict(action='collaborator_receive'))
        workplace.move_task(self.db,task,'planner','planning',1,dict(action='collaborator_update',progress='100',note='Đủ'))
        self.assertEqual(self.review('planner')['mine'],[])
        workplace.move_task(self.db,task,'acct','finance-hr',2,dict(action='receive'))
        workplace.move_task(self.db,task,'acct','finance-hr',3,dict(action='forward',department='planning',note='Chuyển'))
        self.assertEqual(self.review('acct')['mine'],[])
        # Secondary membership does not make the leader the planning manager.
        self.assertEqual(self.review('lead')['team'],[])
        brief = ceo_tasks.snapshot(self.db,self.f.boss,app.allowed_modules(self.f.boss),DAY)
        self.assertEqual(brief['teams'][0]['unassigned'],1)
        self.assertEqual(brief['teams'][0]['response_late'],0)

    def test_no_private_closed_removed_or_automatic_records(self):
        self.create(department='planning',title='Phòng khác')
        done = self.create()
        workplace.move_task(self.db,done,'boss','management',0,dict(action='complete'))
        removed = self.create()
        linked = self.create()
        with self.db:
            self.db.execute("INSERT INTO workplace_removed_tasks(task_id,removed_by) VALUES(?,'boss')",(removed,))
            self.db.execute("INSERT INTO customers(id,name) VALUES(88,'Thử')")
            self.db.execute("INSERT INTO quotations VALUES(?,88,NULL,'acct','pricing',1)",(linked,))
        self.assertFalse(self.review('lead')['team'])
        self.assertFalse(self.review('acct')['mine'])
        with self.assertRaises(PermissionError):
            self.page('acct',review='team')
        with self.assertRaises(PermissionError):
            self.page('seller',review='team')
        with self.assertRaises(PermissionError):
            self.review('disabled')

    def test_unassigned_inactive_owner_missing_dates_filters_and_pagination(self):
        self.create(department='finance-hr',title='Đợi giao')
        self.create(department='person:other',title='Đổi người')
        for i in range(11):
            self.create(title=f'Kiểm tra {i}')
        with self.db:
            self.db.execute("UPDATE users SET active=0,locked=1 WHERE username='other'")
            self.db.execute("UPDATE workplace_tasks SET due='' WHERE title='Kiểm tra 0'")
        rows = self.review('lead')['team']
        self.assertEqual(len(rows),13)
        self.assertEqual(sum('unassigned' in r['flags'] for r in rows),2)
        self.assertEqual(self.page('lead',review='team').count('class="workplace-entry"'),12)
        last = self.page('lead',review='team',page='2')
        self.assertEqual(last.count('class="workplace-entry"'),1)
        self.assertIn('Trang trước',last)
        self.assertIn('Đổi người', self.page('lead',review='team',status='unassigned'))
        self.assertIn('Kiểm tra 0',self.page('lead',review='team',status='missing'))
        self.assertNotIn('Đợi giao',self.page('lead',review='team',q='Ke toan'))
        self.assertNotIn('"><script>',self.page('lead',review='team',q='"><script>'))

    def test_waiting_only_shows_visible_delegations_or_owner_awaiting_others(self):
        task = self.create(collaborator_planner='1', watcher_other='1')
        def waiting(name):
            return updates.waiting_on_others(*self.args(name)[:3])
        self.assertEqual(len(waiting('boss')), 1)
        self.assertIn('Chờ Kế toán tiếp nhận', waiting('boss')[0][2])
        self.assertEqual(waiting('boss')[0][3], '2099-04-18')
        self.assertIn('Chờ 1 người phối hợp', waiting('acct')[0][2])
        self.assertEqual(waiting('acct')[0][3], '2099-04-19')
        for user in ('other', 'planner', 'seller', 'disabled'):
            self.assertEqual(waiting(user), [])
        with self.db:
            self.db.execute("UPDATE workplace_tasks SET status='working' WHERE id=?", (task,))
            self.db.execute("UPDATE workplace_task_participants SET progress=100, acknowledged=1 WHERE task_id=?", (task,))
        self.assertFalse(waiting('acct'))
        self.assertEqual(waiting('boss')[0][3], '2099-04-19')
        with self.db:
            self.db.execute("UPDATE workplace_tasks SET status='complete' WHERE id=?", (task,))
        self.assertFalse(waiting('boss'))

    def test_http_desk_to_task_and_forged_filters(self):
        task = self.create(collaborator_planner='1',watcher_other='1')
        self.create(department='planning',title='Việc riêng phòng kế hoạch')
        def get(name, path, expected=200):
            req = Request(f'http://127.0.0.1:{self.f.server.server_port}'+path,
                          headers={'Cookie':'erp_session='+name})
            try:
                res = urlopen(req,timeout=20)
            except HTTPError as err:
                res = err
            with res:
                self.assertEqual(res.status,expected,(name,path))
                return res.read().decode()
        self.assertIn('/workplace?review=mine',get('acct','/workplace/queue'))
        path = '/workplace/queue?work=waiting&actor=acct'
        block = get('acct', path).split('id="desk-queue"',1)[1].split('</section>',1)[0]
        self.assertIn(f'href="/workplace/{task}"', block)
        self.assertIn('Chờ 1 người phối hợp', block)
        self.assertNotIn('desk-pin-form', block)
        self.assertNotIn('Kiểm tra &lt;mẫu&gt;', get('other', path))
        self.assertNotIn('Kiểm tra &lt;mẫu&gt;', get('disabled', path))
        self.assertIn('/workplace?review=team',get('lead','/workplace/queue'))
        self.assertIn('Cần cập nhật',get('lead','/workplace'))
        html = get('lead','/workplace?review=team&status=cooperation&team=planning')
        self.assertIn(f'href="/workplace/{task}"',html)
        self.assertNotIn('Việc riêng phòng kế hoạch',html)
        self.assertNotIn('Kiểm tra &lt;mẫu&gt;',get('other','/workplace?review=mine&actor=acct'))
        self.assertIn('Tiếp nhận phần phối hợp',get('planner','/workplace?review=mine'))
        self.assertIn('Kiểm tra &lt;mẫu&gt;',get('lead',f'/workplace/{task}'))
        for name in ('acct','other','seller'):
            get(name,'/workplace?review=team&department=finance-hr',403)
        get('disabled','/workplace?review=mine',403)
