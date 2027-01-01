from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
import sqlite3
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

import app
import auth
import daily_brief as brief
import test_priority_alerts
import web_leads
import workplace
from work_actions import DecisionAction

NOW = datetime.fromisoformat('2099-04-20T09:00:00+07:00')


class DailyTest(unittest.TestCase):
    def setUp(self):
        f = self.f = test_priority_alerts.PriorityAlertsTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.db = f.db
        with self.db:
            self.db.executemany("""INSERT INTO users(username,role,password_hash,department,position,modules)
                VALUES(?,'member','',?,'Nhân viên',?)""", [
                    ('sales', 'sales', 'sales,crm,tasks'), ('sales2','sales','sales,crm'),
                    ('ra', 'ra', 'ra,rnd'), ('bod','management','tasks'), ('guest','',''),
                    ('lead','finance-hr','tasks,department_assignment')])

    def view(self, actor, at=NOW, mode='manual', db=None):
        db = db or self.db
        user = db.execute('SELECT username,role,modules,full_name,department,position FROM users WHERE username=?',
                          (actor,)).fetchone()
        return brief.open_for(db, user, app.allowed_modules(user), app.assignment_scope(user), mode, at)

    def task(self, title='Bổ sung <tệp>', **kwargs):
        values = dict(title=title,description='Dữ liệu thử',department='person:acct',
                      response_due='2099-04-18',due='2099-04-22')
        return workplace.create_task(self.db,'boss','management',values | kwargs,direct_scope='*')

    def sent_quote(self, identity, customer=1, owner='sales', expiry='2099-04-28'):
        with self.db:
            self.db.execute("""INSERT OR IGNORE INTO customers(id,name,owner) VALUES(?,'Cùng tên <A>',?)""",
                            (customer, owner))
            self.db.execute("""INSERT INTO workplace_tasks(id,title,description,origin,department,due,status)
                VALUES(?,'Mẫu','','sales','sales','2099-04-15','complete')""", (identity,))
            self.db.execute("""INSERT INTO quotations(id,customer_id,requester,state,version)
                VALUES(?,?,?,'sent',1)""", (identity, customer, owner))
            self.db.execute("""INSERT INTO quotation_versions(quotation_id,version,product,specification,quantity,due,valid_until)
                VALUES(?,1,'Viên nén','','1000','2099-04-15',?)""", (identity, expiry))
            self.db.execute("""INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress,created_at)
                VALUES(?,'sent',?,'sales','sales','',100,'2099-04-16 03:00:00')""", (identity, owner))

    def test_competing_devices_vietnam_midnight_and_manual_reopen(self):
        midnight = datetime(2099, 4, 20, 17, tzinfo=timezone.utc)
        barrier = threading.Barrier(2)

        def request(_):
            with closing(sqlite3.connect(self.f.path, timeout=12)) as db:
                barrier.wait(timeout=10)
                return self.view('other', midnight - timedelta(seconds=1), 'auto', db)

        with ThreadPoolExecutor(max_workers=2) as pool:
            cards = list(pool.map(request, range(2)))
        self.assertEqual(sum(map(bool,cards)), 1)
        self.assertIn('20/04/2099', ''.join(cards))
        self.assertIn('21/04/2099', self.view('other', midnight, 'auto'))
        self.assertFalse(self.view('other', midnight, 'auto'))
        self.assertIn('Gợi ý hôm nay', self.view('other', midnight))
        self.assertIn('Gợi ý hôm nay', self.view('guest', midnight, 'auto'))
        self.assertEqual(self.db.execute('SELECT count(*) FROM daily_brief_views').fetchone(), (2,))
        with self.db:
            self.db.execute("UPDATE users SET locked=1 WHERE username='other'")
        with self.assertRaises(PermissionError):
            self.view('other')

    def test_scoped_tasks_response_and_processing_are_distinct(self):
        identity = self.task(collaborator_planner='1')
        card = self.view('acct')
        self.assertIn(f'href="/workplace/{identity}"', card)
        self.assertIn('Bổ sung &lt;tệp&gt;',card)
        self.assertIn('18/04',card)
        self.assertIn('22/04/2099',card)
        self.assertIn('phối hợp',self.view('planner'))
        self.assertIn('Bổ sung &lt;tệp&gt;',self.view('lead'))
        self.assertNotIn('Bổ sung &lt;tệp&gt;',self.view('other'))
        self.assertNotIn('Bổ sung &lt;tệp&gt;',self.view('bod'))
        self.assertNotIn('section=morning',self.view('bod'))
        self.assertIn('section=morning',self.view('boss'))
        with self.db:
            self.db.execute("UPDATE workplace_tasks SET owner='other' WHERE id=?", (identity,))
        self.assertNotIn('Bổ sung &lt;tệp&gt;', self.view('acct'))
        self.assertIn('Bổ sung &lt;tệp&gt;', self.view('other'))

    def test_personal_handoff_wins_over_a_team_alert_for_the_same_work(self):
        identity = self.task(collaborator_lead='1',watcher_other='1')
        card = self.view('lead')
        self.assertEqual(card.count(f'href="/workplace/{identity}"'),1)
        self.assertIn('Tiếp nhận phần phối hợp',card)
        self.assertIn('Báo kết quả cho Kế toán',card)
        self.assertNotIn('Quá hạn phản hồi',card)
        self.assertNotIn('Nhân sự',card)
        workplace.move_task(self.db,identity,'lead','finance-hr',0,dict(action='collaborator_receive'))
        workplace.move_task(self.db,identity,'lead','finance-hr',1,
                            dict(action='collaborator_update',progress='60',note='Còn chờ'))
        card = self.view('lead')
        self.assertIn('60%',card)
        self.assertIn('Kế toán',card)
        workplace.move_task(self.db,identity,'lead','finance-hr',2,
                            dict(action='collaborator_update',progress='100',note='Đủ'))
        self.assertIn('Việc của phòng',self.view('lead'))

    def test_pending_names_are_escaped_and_no_longer_listed_when_done(self):
        with self.db:
            self.db.execute("UPDATE users SET full_name='A <x>' WHERE username='planner'")
        identity = self.task(collaborator_planner='1',watcher_other='1')
        workplace.move_task(self.db,identity,'acct','finance-hr',0,dict(action='receive'))
        card = self.view('acct')
        self.assertIn('A &lt;x&gt;',card)
        self.assertNotIn('Nhân sự',card)
        workplace.move_task(self.db,identity,'planner','planning',1,dict(action='collaborator_receive'))
        workplace.move_task(self.db,identity,'planner','planning',2,
                            dict(action='collaborator_update',progress='100',note='Đủ'))
        self.assertNotIn('A &lt;x&gt;',self.view('acct'))

    def test_all_departments_including_bod_no_invented_tasks(self):
        with self.db:
            for team in auth.DEPARTMENTS:
                self.db.execute("INSERT INTO users(username,role,password_hash,department,modules) VALUES(?,'member','',?,'')",
                                ('a_' + team,team))
        for team in auth.DEPARTMENTS:
            with self.subTest(team=team):
                result = self.view('a_' + team)
                self.assertIn(brief.TIPS[team][NOW.date().toordinal() % 2],result)
                self.assertNotIn('NCC A', result)
                self.assertNotIn('section=morning', result)
        self.assertIn('Chưa có việc nổi bật', self.view('guest'))

    def test_top_three_no_duplicates_missing_deadline_and_decision_precedence(self):
        pending = [('/workplace/1','No date','Nhận việc',''),
                   ('/workplace/2','Past','Báo tiến độ','2099-04-10'),
                   ('/workplace/2','Duplicated','Lặp','2099-04-12'),
                   ('/workplace/3','Due','Phản hồi','2099-04-20'),
                   DecisionAction('/quotations/9','Decision','Duyệt nội dung','2099-04-20')]
        with patch.object(brief, 'personal_actions',return_value=pending):
            result = self.view('bod')
            self.assertEqual(result.count('<li>'),3)
            self.assertLess(result.index('Past'),result.index('Decision'))
            self.assertLess(result.index('Decision'),result.index('>Due<'))
            self.assertNotIn('Duplicated',result)
            self.assertNotIn('No date',result)
        with patch.object(brief,'personal_actions',return_value=pending[:1]):
            self.assertIn('Chưa có hạn',self.view('bod'))

    def test_planned_start_is_not_an_approval_release_or_revision_deadline(self):
        with self.db:
            self.db.execute("UPDATE users SET modules='tasks,reports' WHERE username='bod'")
            self.db.execute("UPDATE users SET modules='tasks,warehouse,production_plan' WHERE username='planner'")
            for key, state in enumerate(('review', 'approved', 'returned'), 1):
                self.db.execute("INSERT INTO production_plans(id,author,state) VALUES(?,'planner',?)", (key, state))
                self.db.execute("""INSERT INTO production_plan_versions
                    (plan_id,number,source,product,quantity,unit,lot,line,start,finish,delivery,response_due,note)
                    VALUES(?,1,'own',?,1,'Hộp','','','2099-04-10','','','','')""", (key, 'Kế hoạch ' + str(key)))
        self.task('Việc quá hạn phản hồi', department='person:bod')
        review = self.view('bod')
        self.assertIn('Chờ quyết định · Dự kiến bắt đầu sản xuất · 10/04', review)
        self.assertLess(review.index('Việc quá hạn phản hồi'), review.index('Kế hoạch 1'))
        editor = self.view('planner')
        self.assertIn('Phát hành kế hoạch sản xuất', editor)
        self.assertIn('Bổ sung kế hoạch sản xuất', editor)
        self.assertEqual(editor.count('Dự kiến bắt đầu sản xuất · 10/04'), 2)
        self.assertNotIn('Quá hạn', editor)
        with self.db:
            self.db.execute("UPDATE production_plan_versions SET start='' WHERE plan_id=2")
        self.assertIn('Chưa có ngày dự kiến bắt đầu sản xuất', self.view('planner'))

    def test_plan_team_and_milestone_still_rank_as_real_deadlines(self):
        items = [('/production-plans/1', 'Chờ phát hành', 'Phát hành kế hoạch sản xuất', '2099-04-01'),
                 ('/production-plans/2?version=1#team-planning', 'Chờ phản hồi', 'Phản hồi kế hoạch sản xuất', '2099-04-18'),
                 ('/production-plans/3?version=1#milestone-sales_confirm', 'Chờ xác nhận', 'Phối hợp', '2099-04-19')]
        with patch.object(brief, 'personal_actions', return_value=items):
            result = self.view('planner')
        self.assertIn('Quá hạn · 18/04', result)
        self.assertIn('Quá hạn · 19/04', result)
        self.assertNotIn('Quá hạn · 01/04', result)
        self.assertLess(result.index('#team-planning'), result.index('#milestone-sales_confirm'))
        self.assertLess(result.index('#milestone-sales_confirm'), result.index('Chờ phát hành'))

    def test_plan_links_collapse_by_plan_and_keep_the_most_urgent_destination(self):
        items = [('/production-plans/8', 'Phát hành', 'Phát hành kế hoạch sản xuất', '2099-04-22'),
                 ('/production-plans/8?version=1#team-sales', 'Chờ phối hợp', 'Phản hồi kế hoạch sản xuất', '2099-04-18'),
                 ('/production-plans/8#milestone-delivery', 'Chờ giao', 'Phối hợp', '2099-04-19')]
        with patch.object(brief, 'personal_actions', return_value=items):
            result = self.view('planner')
        self.assertEqual(result.count('<li>'),1)
        self.assertIn('href="/production-plans/8?version=1#team-sales"',result)
        self.assertIn('Mốc phối hợp · Quá hạn · 18/04',result)

    def test_management_distinguishes_a_lot_update_from_delivery_and_avoids_loading_shipments(self):
        reports = brief.executive_reports
        plan = reports.Entry('/production-plans/8#milestone-delivery', 'Hẹn giao', '', 'Có nguy cơ trễ',
                             ('risk','plans'), '2099-04-21', 'Hạn giao', 'Giao hàng · Kho')
        lot = reports.Entry('/records/quality-lots/9', 'Lô cần kiểm', '', 'Cách ly',
                            ('hold',), '2099-04-13', 'Cập nhật lô', 'QC')
        with patch.object(reports, 'sections_for', return_value=('production','quality')), patch.object(
                reports, 'plan_entries',return_value=[plan]), patch.object(
                reports, 'quality_entries',return_value=[lot]), patch.object(
                reports, 'production_entries', side_effect=AssertionError('Không cần tải từng đợt xuất')):
            result = self.view('bod')
        self.assertIn('Hạn giao 21/04/2099',result)
        self.assertIn('Giao hàng · Kho',result)
        self.assertIn('Cập nhật lô 13/04/2099',result)
        self.assertNotIn('Quá hạn',result)
        self.assertNotIn('section=morning',result)

    def test_ceo_task_times_and_owner_come_from_original_work(self):
        self.task()
        result = self.view('boss')
        self.assertIn('Kế toán',result)
        self.assertIn('Hạn phản hồi 18/04/2099',result)
        self.assertIn('Hạn xử lý 22/04/2099',result)
        self.assertNotIn('Hạn giao',result)

    def test_research_and_ra_only_live_open_exact_owners(self):
        with self.db:
            self.db.executemany("""INSERT INTO work_records(module,title,description,status,kind,owner,due_date)
                                VALUES(?,?,'',?,?,?,'2099-04-16')""", [
                ('ra','Công bố mẫu','Đang xử lý','live','ra'),
                ('rnd','Mẫu mới','Mới','live','ra'),
                ('ra','Finished','Hoàn thành','live','ra'),
                ('rnd','Confirmed','Đã xác nhận','live','ra'),
                ('ra','Cancelled','Đã hủy','live','ra'),
                ('ra','Other owner','Đang xử lý','live','other'),
                ('ra','Demo','Đang xử lý','demo','ra')])
        page = self.view('ra')
        self.assertIn('Công bố mẫu',page)
        self.assertIn('Mẫu mới',page)
        self.assertEqual(page.count('<li>'),2)
        self.assertNotIn('Công bố mẫu',self.view('other'))

    def test_unknown_deadlines_do_not_outrank_real_due_dates(self):
        with self.db:
            self.db.executemany("""INSERT INTO work_records(module,title,description,status,kind,owner,due_date)
                VALUES('ra',?,'','Đang xử lý','live','ra',?)""", [
                    ('Thiếu hạn',''), ('Sai hạn','0000-00-00'), ('Hạn hôm nay','2099-04-20')])
        card = self.view('ra')
        self.assertLess(card.index('Hạn hôm nay'), card.index('Sai hạn'))
        self.assertEqual(card.count('Chưa có hạn'), 2)
        self.assertNotIn('Quá hạn', card)

    def test_lead_and_appointment_follow_handover_and_active_state(self):
        payload = dict.fromkeys(web_leads.FIELDS,'')
        payload.update(site='lifegiftvietnam.com',event_id='12345678-1234-4212-9811-123456789012',
                       name='Liên hệ riêng',email='u@test.invalid',lang='vi',submitted_at='2099-04-20T01:00:00Z')
        with self.db:
            self.db.execute("INSERT INTO customers(name,email,owner) VALUES('Lịch hẹn riêng','u@test.invalid','sales')")
            self.db.execute("""INSERT INTO sales_care(kind,source_id,version,customer_id,product,owner,due,created_by,last_order)
                VALUES('reorder',1,0,1,'Viên nén','sales','2099-04-20','sales',0)""")
        web_leads.ingest(self.db, payload, NOW)
        result = self.view('sales')
        self.assertIn('Lịch hẹn riêng',result)
        self.assertIn('Liên hệ riêng',result)
        self.assertIn('care=1#care-1',result)
        self.assertNotIn('Liên hệ riêng',self.view('sales2'))
        with self.db:
            self.db.execute("UPDATE customers SET owner='sales2'")
        self.assertNotIn('riêng',self.view('sales'))
        self.assertIn('Liên hệ riêng',self.view('sales2'))
        web_leads.act(self.db,'sales','sales2',dict(id='1',action='contact',note='Đã gọi'),NOW)
        self.assertNotIn('Liên hệ riêng',self.view('sales2'))

    def test_quote_brief_groups_by_customer_preserves_ownership_and_is_read_only(self):
        self.sent_quote(71)
        self.sent_quote(72, expiry='2099-04-21')
        self.sent_quote(73, customer=2)
        self.sent_quote(74, customer=3, owner='sales2')
        user = self.f.person('sales')
        changes = self.db.total_changes
        rows = brief.suggestions(self.db, user, app.allowed_modules(user), app.assignment_scope(user), NOW)
        self.assertEqual(self.db.total_changes, changes)
        card = brief.fragment(user, NOW, rows)
        self.assertEqual(card.count('<li>'), 2)
        self.assertEqual(card.count('Cùng tên &lt;A&gt;'), 2)
        self.assertIn('KH-000001 · 2 báo giá cần xem', card)
        self.assertIn('Hiệu lực đến 21/04/2099', card)
        self.assertIn('KH-000002 · 1 báo giá cần xem', card)
        self.assertIn('href="/sales/follow-up?tab=due&amp;focus=72#customer-1"', card)
        self.assertIn('href="/sales/follow-up?tab=due&amp;focus=73#customer-2"', card)
        self.assertNotIn('#customer-3', card)
        self.assertNotIn('#customer-', self.view('other'))
        with self.db:
            self.db.execute("UPDATE customers SET owner='sales2' WHERE id=1")
            self.db.execute("UPDATE users SET position='Trưởng phòng Kinh doanh' WHERE username='sales'")
        self.assertNotIn('#customer-1', self.view('sales'))
        self.assertIn('#customer-1', self.view('sales2'))
        with self.db:
            self.db.execute("UPDATE users SET modules='' WHERE username='sales2'")
        self.assertNotIn('#customer-', self.view('sales2'))

    def test_website_alerts_apply_inbox_permissions_before_grouping_private_threads(self):
        with self.db:
            self.db.execute("UPDATE users SET position='Trưởng phòng Kinh doanh' WHERE username='sales'")
        base = dict(name='Cùng tên',owner='sales2',owner_name='An <Kinh doanh>',status='pending',
                    submitted_at='2099-04-20T08:30:00+07:00',customer_id=None,thread_id=101,
                    minutes=30,sla=30,contacted_at=None)
        leads = [dict(base,id=101),dict(base,id=102,minutes=120,sla=120,submitted_at='2099-04-20T07:00:00+07:00'),
                 dict(base,id=103,minutes=29,sla=15),dict(base,id=104,thread_id=104)]
        with patch.object(web_leads,'records',return_value=leads):
            result = self.view('sales')
            other = self.view('bod')
        self.assertEqual(result.count('<li>'),2)
        self.assertIn('2 yêu cầu',result)
        self.assertIn('An &lt;Kinh doanh&gt;',result)
        self.assertIn('?id=102',result)
        self.assertIn('?id=104',result)
        self.assertNotIn('?id=103',result)
        self.assertNotIn('Cùng tên',other)

    def test_due_appointment_prevents_second_contact_card_for_other_quotes(self):
        self.sent_quote(71, expiry='2099-04-20')
        self.sent_quote(72)
        brief.sales_care.update(self.db, 'own', 'sales', dict(action='care_schedule', kind='quote',
                                source='71', version='1', care_due='2099-04-20'), '2099-04-19')
        card = self.view('sales')
        self.assertIn('care=1#care-1', card)
        self.assertNotIn('#customer-1', card)
        self.assertEqual(card.count('<li>'), 1)
        before = self.view('sales', NOW - timedelta(days=1))
        self.assertNotIn('Mở lịch hẹn', before)
        self.assertEqual(before.count('#customer-1'), 1)
        self.assertNotIn('Hỏi điều gì còn khiến khách cân nhắc', before)
        brief.sales_care.update(self.db, 'own', 'sales', dict(action='care_result', appointment='1',
                                result='done'), '2099-04-20')
        after = self.view('sales')
        self.assertIn('Hết hạn hôm nay', after)
        self.assertIn('Đã ghi nhận liên hệ hôm nay', after)
        self.assertNotIn('Mở lịch hẹn', after)

    def test_one_card_per_customer_appointments_before_quotes_then_forecasts(self):
        with self.db:
            self.db.execute("INSERT INTO customers(id,name,owner) VALUES(1,'Cùng khách','sales')")
            for order, day, product in ((1,'01','Viên nang'), (2,'03','Viên nén'),
                                        (3,'13','Viên nang'), (4,'12','Viên nén')):
                self.db.execute("""INSERT INTO customer_pos(id,customer_id,number,delivery,creator)
                    VALUES(?,1,?,'2099-04-30','sales')""", (order, str(order)))
                self.db.execute("""INSERT INTO customer_po_lines(id,po_id,source,product,dosage,packaging,unit,quantity)
                    VALUES(?,?,'manual',?,'','','Hộp',1)""", (order, order, product))
                self.db.execute("""INSERT INTO manufacturing_events(po_id,actor,action,happened,note,changes)
                    VALUES(?,'sales','create',?,'','{}')""", (order, f'2099-04-{day}T10:00:00+07:00'))
        forecasts = self.view('sales')
        self.assertEqual(forecasts.count('<li>'), 1)
        self.assertIn('2 gợi ý tái đơn', forecasts)
        self.assertIn('tab=repeat&amp;focus=4#reorder-4', forecasts)
        self.assertNotIn('#reorder-', self.view('sales2'))
        self.sent_quote(71)
        self.sent_quote(72)
        quotes = self.view('sales')
        self.assertIn('2 báo giá cần xem', quotes)
        self.assertNotIn('#reorder-', quotes)
        for source, day in ((71,'20'), (72,'18')):
            brief.sales_care.update(self.db, 'own', 'sales', dict(action='care_schedule', kind='quote',
                                    source=str(source), version='1', care_due='2099-04-' + day), '2099-04-17')
        self.sent_quote(73)
        card = self.view('sales')
        self.assertEqual(card.count('<li>'), 1)
        self.assertIn('2 lịch hẹn', card)
        self.assertIn('Quá hạn · 18/04', card)
        self.assertIn('care=2#care-2', card)
        self.assertNotIn('/sales/follow-up', card)
        self.assertEqual(2, len(brief.sales_care.desk_data(self.db,'own','sales','2099-04-20')[0]))
        self.assertEqual(2, len(brief.sales_followup.forecasts(self.db,'own','sales','2099-04-20')))

    def test_quote_group_keeps_most_urgent_date_without_displacing_higher_priorities(self):
        self.sent_quote(71)
        self.sent_quote(72, expiry='2099-04-21')
        self.sent_quote(73, customer=2)
        brief.sales_followup.record(self.db, 'own', 'sales', dict(quote='71', version='1', event='0',
                                    outcome='wait', note='Riêng tư', on_day='2099-04-18'), '2099-04-17')
        tasks = [DecisionAction('/quotations/7', 'Việc cần duyệt', 'Duyệt', '2099-04-19'),
                 ('/workplace/11', 'Việc hôm nay', 'Báo tiến độ', '2099-04-20')]
        with patch.object(brief, 'personal_actions', return_value=tasks):
            card = self.view('sales')
        self.assertLess(card.index('Việc cần duyệt'), card.index('#customer-1'))
        self.assertLess(card.index('#customer-1'), card.index('Việc hôm nay'))
        self.assertIn('Quá ngày xem lại 18/04/2099', card)
        self.assertIn('focus=71#customer-1', card)
        self.assertNotIn('#customer-2', card)
        self.assertNotIn('Riêng tư', card)
        self.assertIn('Ưu tiên 3 trong 4', card)

    def test_ceo_qa_hold_first_and_no_financial_access_for_other_bod(self):
        cases = [('/workplace/' + str(i), 'Task ' + str(i), 'Ghi nhận', '2099-03-20') for i in range(5)]
        risk = dict(label='Đang tạm giữ', title='Lô nguyên liệu', href='/records/quality-lots/1', due='',
                    updated='', severity=1, qa_hold=True, owner='Phòng QA')
        with patch.object(brief, 'personal_actions', return_value=cases), patch.object(
                brief.ceo_brief, 'snapshot', return_value=({},[risk])) as snapshot:
            result = self.view('boss')
            self.assertLess(result.index('Lô nguyên liệu'), result.index('Task 0'))
            self.assertNotIn('Lô nguyên liệu',self.view('bod'))
            self.assertEqual(snapshot.call_count, 1)

    def test_employee_requests_keep_distinct_links_and_do_not_invent_deadlines(self):
        items = [DecisionAction('/account/salary-advances#advance-' + str(i),
                                'Đề xuất ' + str(i),'Kiểm tra','2099-04-12') for i in (2,3)]
        with patch.object(brief,'personal_actions',return_value=items):
            view = self.view('bod')
            self.assertNotIn('Quá hạn',view)
            self.assertEqual(view.count('Ngày muốn nhận'),2)
        self.assertEqual(brief._when('2099-04-19T18:00:00+00:00',NOW),(0,'Quá hạn · 20/04 · 01:00'))

    def test_automatic_display_is_only_a_preference_not_a_deletion_dependency(self):
        import account_removal
        self.view('guest',mode='auto')
        key = self.db.execute("SELECT id FROM users WHERE username='guest'").fetchone()[0]
        self.assertFalse(account_removal.dependencies(self.db, 'guest', key))
        self.assertEqual(self.db.execute('SELECT count(*) FROM daily_brief_views').fetchone(),(1,))

    def test_home_and_workdesk_entry_csrf_no_cache_and_reopen(self):
        t = threading.Thread(target=self.f.server.serve_forever,kwargs={'poll_interval':.05})
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(self.f.server.shutdown)
        with self.db:
            self.db.execute("INSERT INTO sessions SELECT ?,id,4102444800 FROM users WHERE username='acct'",
                            (auth.fingerprint('acct'),))

        def request(path, expected, mode='', csrf=auth.fingerprint('acct'), cookie='acct'):
            headers = {'Cookie': 'erp_session=' + cookie, 'Content-Type':'application/x-www-form-urlencoded'}
            data = urlencode(dict(mode=mode,csrf=csrf)) if mode else None
            with closing(HTTPConnection('127.0.0.1',self.f.server.server_port,timeout=15)) as client:
                client.request('POST' if mode else 'GET',path,data,headers)
                response = client.getresponse()
                self.assertEqual(response.status,expected)
                if expected in (200,204):
                    self.assertEqual(response.getheader('Cache-Control'),'no-store')
                return response.read().decode()

        for path in ('/', '/workplace/queue'):
            html = request(path,200)
            self.assertEqual(html.count('id="sd-dialog"'),1)
            self.assertIn('/daily-brief.js?v=',html)
            self.assertIn('/daily-brief.css?v=',html)
        request(brief.URL,403,'auto',csrf='wrong')
        request(brief.URL,403,'auto',cookie='')
        request(brief.URL,400,'send')
        self.assertIn('Gợi ý hôm nay',request(brief.URL,200,'auto'))
        self.assertEqual(request(brief.URL,204,'auto'),'')
        self.assertIn('Việc nên làm hôm nay',request(brief.URL,200,'manual'))
