"""Customer-level guidance must never broaden visibility or change quote outcomes."""
from copy import deepcopy
import sqlite3
import unittest

from auth import initialize_auth
import crm
from manufacturing_orders import initialize_manufacturing
from quotations import initialize_quotes
import sales_care
import sales_followup as follow
from workplace import initialize_workplace


TODAY = '2027-01-15'


class SalesFollowupGroupsTest(unittest.TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        crm.initialize(db)
        initialize_auth(db)
        initialize_workplace(db)
        initialize_manufacturing(db)
        initialize_quotes(db)
        follow.initialize(db)
        with db:
            db.executemany("""INSERT INTO users(username,role,password_hash,department,modules)
                              VALUES(?,'member','','sales','crm')""", [('rep',), ('peer',), ('lead',)])
            db.executemany("INSERT INTO customers(id,name,owner) VALUES(?,'Trùng tên',?)",
                           [(1, 'rep'), (2, 'rep'), (3, 'peer'), (4, '')])

    def quote(self, key, customer=1, *, expiry='2027-01-30', sent='2027-01-10', requester='rep', version=1):
        with self.db as db:
            db.execute("""INSERT INTO workplace_tasks(id,title,description,origin,department,due,status)
                          VALUES(?,'Thử','','sales','sales','2027-01-09','complete')""", (key,))
            db.execute("""INSERT INTO quotations(id,customer_id,requester,state,version)
                          VALUES(?,?,?,'sent',?)""", (key, customer, requester, version))
            for v in range(1, version + 1):
                db.execute("""INSERT INTO quotation_versions(quotation_id,version,product,specification,quantity,due,valid_until)
                              VALUES(?,?,?,'','50','2027-01-09',?)""", (key, v, f'Mẫu {key}', expiry))
            if sent:
                db.execute("""INSERT INTO workplace_events(task_id,action,actor,origin,destination,note,progress,created_at)
                              VALUES(?,'sent',?,'sales','sales','',100,?)""", (key, requester, sent + ' 01:02:03'))

    def care(self, key, due=TODAY, *, customer=1, owner='rep', kind='quote', version=1, result=None, day=TODAY):
        with self.db as db:
            return db.execute("""INSERT INTO sales_care(kind,source_id,version,customer_id,product,owner,due,
                                  created_by,last_order,result,handled_on,note)
                                  VALUES(?,?,?,?,'Riêng',?,?,'lead',0,?,?,'Ghi chú riêng')""",
                              (kind, key, version, customer, owner, due, result, day if result else None)).lastrowid

    def record(self, key, outcome, day='', actor='rep'):
        fields = dict(quote=str(key), version='1', event='0', outcome=outcome, note='Đã kiểm tra', on_day=day)
        identity = follow.record(self.db, 'own', actor, fields, TODAY)
        with self.db:
            self.db.execute("UPDATE sales_followup_events SET recorded='2027-01-14 05:00:00' WHERE quote_id=?", (key,))
        return identity

    def groups(self, actor='rep', role='own', current=TODAY):
        return follow.customer_groups(follow.quote_rows(self.db, role, actor, current), current)

    def test_group_by_customer_id_not_name_sorted_before_pagination_and_read_only(self):
        self.quote(1, expiry='2027-01-17')
        self.quote(2, 2, expiry=TODAY)
        self.quote(3)
        self.quote(4, 3)
        self.quote(5, sent=TODAY)
        rows = list(follow.quote_rows(self.db, 'own', 'rep', TODAY))
        snapshot = deepcopy(rows)
        self.db.execute('PRAGMA query_only=ON')
        result = follow.customer_groups(reversed(rows), TODAY)
        self.assertEqual(result, self.groups())
        self.assertEqual(rows, snapshot)
        self.assertEqual([(2, 1), (1, 2)], [(g['customer_id'], g['count']) for g in result])
        self.assertEqual([[2], [1, 3]], [[q['id'] for q in g['rows']] for g in result])
        self.assertEqual([0, 0], [g['priority'] for g in result])
        self.assertNotIn('Mẫu 4', str(result))
        self.assertEqual({1, 2, 3}, {g['customer_id'] for g in self.groups('lead', 'manager')})
        for role in ('', 'other'):
            with self.assertRaises(PermissionError):
                self.groups(role=role)

    def test_one_result_affects_one_quote_and_future_internal_dates_do_not_block_other_products(self):
        self.quote(1)
        self.quote(2)
        self.quote(3, expiry=TODAY)
        self.assertEqual(self.record(1, 'wait', '2027-01-19'), 1)
        self.assertEqual(self.record(3, 'wait', '2027-01-18'), 3)
        with self.db as db:
            db.execute("""INSERT INTO opportunities(customer_id,product,stage,market,order_type,follow_up)
                          VALUES(1,'Mẫu 1','paused','domestic','new','2027-01-22')""")
            db.execute('UPDATE quotations SET opportunity_id=1 WHERE id=1')
        group, = self.groups()
        self.assertEqual([3, 2], [r['id'] for r in group['rows']])
        self.assertEqual(('contact', '2027-01-22', None, '', ''),
                         tuple(group[k] for k in ('action', 'internal_due', 'appointment', 'care_due', 'last_contact')))
        self.assertIn('nội bộ', group['guidance'])
        self.assertEqual(self.record(2, 'lost'), 2)
        group, = self.groups()
        self.assertEqual(('scheduled', 1, 3), (group['action'], group['count'], group['rows'][0]['id']))
        self.assertEqual(self.db.execute('SELECT quote_id,outcome FROM sales_followup_events ORDER BY id').fetchall(),
                         [(1, 'wait'), (3, 'wait'), (2, 'lost')])
        self.assertEqual([], self.db.execute('SELECT * FROM sales_care').fetchall())
        with self.assertRaises(ValueError):
            self.record(2, 'lost')

    def test_earliest_open_appointment_across_versions_products_and_reorders(self):
        self.quote(1, version=2)
        self.quote(2)
        self.care(2, '2027-01-23')
        earlier = self.care(1, '2027-01-18', version=1)
        group, = self.groups()
        self.assertEqual(('scheduled', earlier, '2027-01-18'),
                         (group['action'], group['appointment'], group['care_due']))
        self.assertEqual([1], [r['id'] for r in group['rows']])
        self.assertFalse(group['rows'][0]['pending'])
        reorder = self.care(8, '2027-01-14', kind='reorder', version=0)
        self.care(9, '2027-01-10', customer=2)
        group, = self.groups()
        self.assertEqual(('appointment', reorder), (group['action'], group['appointment']))
        self.assertNotIn('Ghi chú riêng', str(group))
        sales_care.update(self.db, 'own', 'rep', dict(appointment=str(reorder), result='done'), TODAY)
        group, = self.groups()
        self.assertEqual((earlier, TODAY), (group['appointment'], group['last_contact']))
        self.assertIn('tránh gọi trùng', group['guidance'])

    def test_ownerless_customers_use_distinct_quote_and_care_scopes_then_follow_handover(self):
        self.quote(1, 4)
        self.quote(2, 4, requester='peer')
        self.care(1, customer=4, owner='peer')
        self.care(2, customer=4, owner='peer', result='done')
        self.record(2, 'wait', '2027-01-25', actor='peer')
        group, = self.groups()
        self.assertEqual(('contact', None, '', ''), tuple(group[k] for k in (
            'action', 'appointment', 'last_contact', 'internal_due')))
        self.assertNotIn('Mẫu 2', str(group))
        self.assertIsNone(group['rows'][0]['appointment'])
        from sales_care_views import schedule_form
        schedule = schedule_form(self.db, 'own', 'rep', 'csrf', 'quote', 1, 1, 'Mẫu')
        self.assertNotIn('?care=', schedule)
        self.assertNotIn('15/01/2027', schedule)
        self.assertIn('?care=', schedule_form(self.db, 'manager', 'lead', 'csrf', 'quote', 1, 1, 'Mẫu'))
        with self.db:
            self.db.execute("UPDATE customers SET owner='peer' WHERE id=4")
        self.assertEqual([], self.groups())
        with self.assertRaises(PermissionError):
            self.record(1, 'lost')
        with self.db:
            self.db.execute("UPDATE customers SET owner='rep' WHERE id=4")
        self.assertEqual([], self.groups('peer'))
        self.assertTrue(next(follow.quote_rows(self.db, 'own', 'rep', TODAY, 1))['pending'])

    def test_only_confirmed_contact_today_counts_as_recent(self):
        self.quote(1)
        self.quote(2)
        self.record(2, 'wait', TODAY)
        for number, result in enumerate(('missed', 'won'), 3):
            self.care(number, result=result)
        self.care(5, result='done', day='2027-01-20')
        self.care(6, result='next', day='2027-01-14')
        group, = self.groups()
        self.assertEqual(('contact', '2027-01-14'), (group['action'], group['last_contact']))
        self.care(7, result='done')
        self.assertEqual('recent', self.groups()[0]['action'])
        self.assertEqual('contact', self.groups(current='2027-01-16')[0]['action'])

    def test_missing_and_expired_data_guide_review_without_fabricating_contact_or_dates(self):
        self.quote(1, sent='', expiry='')
        self.quote(2, 2, expiry='2027-01-14')
        self.quote(3, 2, expiry='')
        self.quote(4, sent='', expiry='')
        self.record(4, 'lost')
        expired, incomplete = self.groups()
        self.assertEqual(('expired', 2, 1), (expired['action'], expired['count'], expired['missing_expiry']))
        self.assertIn('Rà lại hiệu lực', expired['guidance'])
        self.assertEqual(('check', 4, 1, 1, 1),
                         tuple(incomplete[k] for k in ('action', 'priority', 'count', 'missing_sent', 'missing_expiry')))
        for group in (expired, incomplete):
            self.assertEqual(('', '', ''), (group['care_due'], group['internal_due'], group['last_contact']))
            self.assertNotIn('Hỏi phản hồi', group['guidance'])
        self.care(1)
        self.assertEqual([2], [g['customer_id'] for g in self.groups()])

    def test_inconsistent_or_incomplete_dates_do_not_prompt_a_call(self):
        self.quote(1, sent='2027-01-18', expiry='2027-01-17')
        self.quote(2, customer=2)
        self.record(2, 'wait', TODAY)
        with self.db as db:
            db.execute("""INSERT INTO opportunities(customer_id,product,stage,market,order_type,follow_up)
                          VALUES(2,'Mẫu 2','paused','domestic','new','2027-02-30')""")
            db.execute('UPDATE quotations SET opportunity_id=1 WHERE id=2')
        conflict, missing = self.groups()
        self.assertEqual(['check', 'check'], [g['action'] for g in (conflict, missing)])
        self.assertIn('Đối chiếu ngày gửi', conflict['guidance'])
        self.assertIn('ngày hỏi lại còn thiếu', missing['guidance'])
        with self.assertRaises(PermissionError):
            follow.record(self.db, 'own', 'rep', dict(quote=None, version='1', event='0',
                          outcome='lost', note='Thiếu mã'), TODAY)
        self.assertEqual([(2, 'wait')], self.db.execute('SELECT quote_id,outcome FROM sales_followup_events').fetchall())

    def test_invalid_draft_on_sent_tab_stays_visible_when_sibling_is_due(self):
        from sales_followup_views import page
        self.quote(1, sent=TODAY)
        self.quote(2)
        draft = dict(quote='1', outcome='wait', note='Giữ <ghi chú>', on_day='')
        html = page(self.db, 'own', 'rep', set(), TODAY, 'csrf', {}, draft=draft, error='Thiếu ngày')
        self.assertIn('id="quote-1"', html)
        self.assertIn('Giữ &lt;ghi chú&gt;', html)
        self.assertIn('class="action-panel" open', html)
        self.assertIn('?tab=all" aria-current=page', html)
        self.assertNotIn('id="customer-1"', html)

    def test_customer_filter_and_calendar_only_show_authorized_siblings(self):
        import sales_care_views
        import sales_followup_views
        self.quote(1)
        self.quote(2)
        self.quote(3, customer=2)
        self.quote(4, customer=3)
        self.care(1)
        self.care(2, due='2027-01-20')
        self.care(3, customer=2)
        self.care(4, customer=3, owner='peer')
        with self.db as db:
            db.execute("UPDATE customers SET name='<Có & tên>' WHERE id=1")
        self.db.execute('PRAGMA query_only=ON')
        cal = sales_care_views.desk(self.db, 'own', 'rep', 'test', TODAY, '1')
        self.assertIn('1 lịch khác cùng khách', cal)
        self.assertIn('care=2#care-2', cal)
        self.assertNotIn('care=3#care-3', cal)
        self.assertNotIn('care-4', cal)
        self.assertIn('tab=all&amp;customer=1', cal)
        def page(customer, role='own'):
            return sales_followup_views.page(self.db, role, 'rep', set(), TODAY, 'test',
                                             dict(tab=['all'], customer=[str(customer)]))
        mine = page(1)
        self.assertIn('&lt;Có &amp; tên&gt;', mine)
        self.assertIn('id="quote-1"', mine)
        self.assertIn('id="quote-2"', mine)
        self.assertNotIn('id="quote-3"', mine)
        self.assertNotIn('id="quote-4"', page(3))
        self.assertIn('id="quote-4"', page(3, 'manager'))
        self.assertNotIn('id="quote-', page("1' OR 1"))

    def test_updates_are_not_calls_and_refresh_only_the_authorized_group(self):
        import sales_followup_views
        self.quote(1)
        self.quote(2)
        self.quote(3, customer=2)
        self.record(1, 'lost')
        with self.db as db:
            db.execute("UPDATE sales_followup_events SET recorded='2027-01-14 18:00:00'")
        groups = {g['customer_id']:g for g in self.groups()}
        self.assertEqual('updated', groups[1]['action'])
        self.assertFalse(groups[1]['last_contact'])
        self.assertEqual('contact', groups[2]['action'])
        self.assertEqual('contact', self.groups(current='2027-01-16')[1]['action'])
        page = sales_followup_views.page(self.db, 'own', 'rep', set(), TODAY, 'test',
                                         dict(saved=['1'], focus=['1']))
        self.assertIn('id="customer-1" open', page)
        self.assertIn('id="quote-2"', page)
        self.assertNotIn('id="quote-1"', page)
        self.assertIn('Đã lưu kết quả BG-000001', page)
        self.assertEqual(0, self.db.execute('SELECT count(*) FROM sales_care').fetchone()[0])
