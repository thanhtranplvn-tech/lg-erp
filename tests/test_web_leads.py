import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import auth
import crm
import web_leads as leads


NOW = datetime(2026, 1, 2, 16, 50, tzinfo=timezone(timedelta(hours=7)))  # Friday


def submission(key='first', **changes):
    return dict(dict.fromkeys(leads.FIELDS, ''), **dict({
        'site': 'lifegiftvietnam.com', 'event_id': str(uuid4()), 'submitted_at': NOW.astimezone(timezone.utc).isoformat(),
        'form_id': '5', 'form_name': 'Tư vấn', 'lang': 'vi', 'name': 'Khách ' + key, 'email': key + '@example.invalid',
        'message': 'Tư vấn sản phẩm', 'source': 'search', 'campaign': 'campaign A', 'page_path': '/lien-he/',
    }, **changes))


def roster(domestic=(), export=(), start='00:00', end='00:00', days='1234567'):
    fields = {'action': 'settings', 'start': start, 'end': end}
    fields.update({'day_' + d: '1' for d in days})
    fields.update({'domestic_' + u: '1' for u in domestic})
    fields.update({'export_' + u: '1' for u in export})
    return fields


def prepare(db):
    auth.initialize_auth(db)
    crm.initialize(db)
    leads.initialize(db)
    with db:
        db.executemany("""INSERT INTO users(username,role,password_hash,department,position,modules,active,locked)
                          VALUES (?,?,'',?,?,?,?,?)""", [
            ('boss', 'member', 'sales', 'Trưởng phòng Kinh doanh', 'crm', 1, 0),
            ('ceo', 'member', 'management', 'Tổng giám đốc', 'crm', 1, 0),
            ('admin', 'admin', '', '', '', 1, 0),
            ('alpha', 'member', 'sales', 'Kinh doanh', 'crm', 1, 0),
            ('beta', 'member', 'sales', 'Kinh doanh', None, 1, 0),
            ('export', 'member', 'marketing', '', 'department_membership_sales,crm', 1, 0),
            ('marketing', 'member', 'marketing', 'Trưởng phòng', 'crm', 1, 0),
            ('sales_only', 'member', 'sales', 'Trưởng phòng', 'sales', 1, 0),
            ('disabled', 'member', 'sales', '', 'crm', 0, 0),
            ('locked', 'member', 'sales', '', 'crm', 1, 1),
        ])


class WebLeadTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        prepare(self.db)

    def configure(self, *args, **kwargs):
        leads.act(self.db, 'manager', 'boss', roster(*args, **kwargs), NOW)

    def receive(self, key='first', **kwargs):
        return leads.ingest(self.db, submission(key, **kwargs), NOW)

    def row(self, identity, now=NOW):
        return leads.detail(self.db, 'manager', 'boss', identity, now)

    def action(self, identity, action, actor='boss', role='manager', now=NOW, **fields):
        return leads.act(self.db, role, actor, dict(action=action, id=str(identity), **fields), now)

    def test_empty_roster_review_then_manual_assignment_is_atomic(self):
        lead = self.receive()
        row = self.row(lead)
        self.assertEqual(('review', '', None, 0, True),
                         (row['status'], row['owner'], row['customer_id'], row['new_customer'], row['can_assign']))
        self.assertEqual([], leads.records(self.db, 'sales', 'alpha', NOW))
        for owner in ('disabled', 'locked', 'marketing', 'sales_only', ''):
            with self.assertRaises(ValueError):
                self.action(lead, 'assign', owner=owner, market='domestic', note='Đã xác minh')
        self.assertEqual([], self.db.execute('SELECT * FROM customers').fetchall())
        self.action(lead, 'assign', owner='alpha', market='domestic', note='Đã xác minh')
        self.assertEqual((0, 'alpha'), self.db.execute('SELECT new_customer,owner FROM web_leads').fetchone())
        self.assertEqual('pending', self.row(lead)['status'])
        self.assertEqual([], self.db.execute('SELECT * FROM customers').fetchall())
        with self.assertRaises(PermissionError):
            self.action(lead, 'assign', 'alpha', 'sales', owner='beta', market='domestic', note='Không ghi đè')
        self.assertEqual(['assign', 'ingest'], [e['action'] for e in self.row(lead)['events']])

    def test_rosters_are_explicit_and_filter_unavailable_users_at_distribution_time(self):
        people = leads.settings(self.db, 'manager', 'boss')['people']
        self.assertEqual({'alpha', 'beta', 'export', 'boss'}, set(people))
        for user in ('marketing', 'sales_only', 'disabled', 'locked', 'unknown'):
            with self.assertRaises(ValueError):
                self.configure([user])
        self.configure(['alpha', 'beta'], ['export', 'beta'])
        users = [self.row(self.receive(str(i), lang=lang))['owner'] for i, lang in enumerate(('vi', 'en', 'zh', 'vi'))]
        self.assertEqual(['alpha', 'beta', 'export', 'beta'], users)
        with self.db:
            self.db.execute("UPDATE users SET locked=1 WHERE username='alpha'")
        self.assertEqual('beta', self.row(self.receive('other'))['owner'])
        with self.db:
            self.db.execute("UPDATE users SET modules='' WHERE username='beta'")
        self.assertEqual('review', self.row(self.receive('unroutable'))['status'])
        self.assertEqual('review', self.row(self.receive('unknown', lang=''))['status'])
        self.assertEqual(0, self.db.execute('SELECT count(*) FROM customers').fetchone()[0])

    def test_private_repeat_does_not_create_shared_customer_or_advance_rotation(self):
        self.configure(['alpha', 'beta'])
        first = self.receive(phone='+84 900 111 222')
        before = self.db.execute('SELECT * FROM customers').fetchall()
        repeat = self.receive(name='Người khác cùng công ty', phone='0900-111-222', email='FIRST@example.invalid',
                              campaign='campaign B', lang='en')
        row = self.row(repeat)
        self.assertEqual(('alpha', 0, 'campaign B'), (row['owner'], row['new_customer'], row['campaign']))
        self.assertEqual([first], [item['id'] for item in row['history']])
        self.assertEqual(before, self.db.execute('SELECT * FROM customers').fetchall())
        self.assertEqual('beta', self.row(self.receive('other'))['owner'])
        self.assertEqual(0, self.row(first)['new_customer'])
        self.assertEqual([], self.db.execute('SELECT * FROM customers').fetchall())
        self.action(first, 'contact', 'alpha', 'sales', note='Đã gọi')
        self.assertEqual([], self.db.execute('SELECT * FROM customers').fetchall())
        self.action(first, 'convert', 'alpha', 'sales', product='Mẫu', market='domestic', confirm_need='1')
        self.assertEqual(1, self.row(first)['new_customer'])
        self.assertEqual(0, self.row(repeat)['new_customer'])
        self.assertEqual(self.row(first)['customer_id'], self.row(repeat)['customer_id'])
        self.assertEqual([('Khách first', '0900111222', 'first@example.invalid', 'alpha')],
                         self.db.execute('SELECT name,phone,email,owner FROM customers').fetchall())
        self.assertEqual('alpha', self.row(self.receive())['owner'])

    def test_conflicting_incomplete_or_ambiguous_contacts_remain_manager_only(self):
        self.configure(['alpha', 'beta'])
        self.receive(phone='0900000001')
        self.receive('second', phone='0900000002')
        for kwargs in (dict(phone='0900000002'), dict(phone='0900000001', email='other@example.invalid'),
                       dict(email='', phone=''), dict(name=''),
                       dict(phone='invalid'), dict(email='invalid')):
            lead = self.receive(**kwargs)
            row = self.row(lead)
            self.assertEqual(('review', '', None, False), (row['status'], row['owner'], row['customer_id'], row['can_assign']))
            self.assertTrue(row['reason'])
            with self.assertRaises(PermissionError):
                leads.detail(self.db, 'sales', 'alpha', lead, NOW)
            with self.assertRaises(ValueError):
                self.action(lead, 'assign', owner='alpha', market='domestic', note='Không ghi đè')
        self.assertEqual(0, self.db.execute('SELECT count(*) FROM customers').fetchone()[0])
        self.assertEqual(8, self.db.execute('SELECT count(*) FROM web_leads').fetchone()[0])
        with self.db:
            self.db.execute("INSERT INTO customers(name,phone) VALUES('Legacy', '+84 900 000 002')")
            self.db.execute("INSERT INTO customers(name,phone) VALUES('Legacy 2', '0900000002')")
        self.assertEqual(leads.CONFLICT, self.row(self.receive(phone='0900000002', email=''))['reason'])

    def test_unowned_or_locked_existing_customer_must_be_handed_over_in_crm(self):
        self.configure(['beta'])
        customer = crm.add_customer(self.db, dict(name='Khách CRM', phone='0900123456'))
        lead = self.receive(phone='+84 900 123 456')
        self.assertEqual(customer, self.row(lead)['customer_id'])
        self.assertFalse(self.row(lead)['can_assign'])
        with self.db:
            self.db.execute("UPDATE customers SET owner='disabled'")
        self.action(lead, 'recheck')
        self.assertEqual('review', self.row(lead)['status'])
        crm.handover_customer(self.db, customer, 'ceo', dict(owner='alpha', current_owner='disabled', note='Bàn giao'))
        self.action(lead, 'recheck')
        row = leads.detail(self.db, 'sales', 'alpha', lead, NOW)
        self.assertEqual(('pending', 0, 'alpha'), (row['status'], row['new_customer'], row['owner']))
        self.assertIsNone(self.db.execute('SELECT email FROM customers').fetchone()[0])
        self.assertEqual('beta', self.row(self.receive('next'))['owner'])

    def test_locked_private_owner_requires_manager_handover_and_preserves_first_contact(self):
        self.configure(['alpha', 'beta'])
        first = self.receive(phone='0900001111')
        self.action(first, 'contact', 'alpha', 'sales', note='Đã gọi')
        with self.db:
            self.db.execute("UPDATE users SET locked=1 WHERE username='alpha'")
        second = self.receive(phone='+84900001111', email='')
        self.assertEqual('review', self.row(second)['status'])
        self.assertTrue(self.row(first)['can_assign'])
        self.assertEqual([], leads.records(self.db, 'sales', 'beta', NOW))
        self.action(second, 'assign', owner='beta', market='domestic', note='Bàn giao')
        self.assertEqual(('contacted', 'alpha', 'beta'), tuple(self.row(first)[key]
                         for key in ('status', 'contacted_by', 'owner')))
        self.assertEqual('beta', self.row(self.receive())['owner'])
        self.assertEqual([], self.db.execute('SELECT * FROM customers').fetchall())
        with self.db:
            self.db.execute("UPDATE users SET locked=0 WHERE username='alpha'")
        self.assertEqual([], leads.records(self.db, 'sales', 'alpha', NOW))
        self.action(first, 'convert', 'beta', 'sales', product='A', market='domestic', confirm_need='1')
        self.assertEqual([('beta',)], self.db.execute('SELECT owner FROM customers').fetchall())
        self.assertEqual(1, self.row(second)['customer_id'])

    def test_conversion_rechecks_new_crm_contact_and_never_reveals_another_owner(self):
        self.configure(['alpha'])
        first = self.receive()
        self.action(first, 'contact', 'alpha', 'sales', note='Đã gọi')
        existing = crm.add_customer(self.db, dict(name='Bí mật', email='first@example.invalid'), actor='beta')
        with self.assertRaises(ValueError) as caught:
            self.action(first, 'convert', 'alpha', 'sales', product='A', market='domestic', confirm_need='1')
        self.assertNotIn('Bí mật', str(caught.exception))
        self.assertNotIn('beta', str(caught.exception))
        self.assertIsNone(self.row(first)['customer_id'])
        self.assertEqual([], self.db.execute('SELECT * FROM opportunities').fetchall())
        self.action(first, 'recheck')
        with self.assertRaises(PermissionError):
            leads.detail(self.db, 'sales', 'alpha', first, NOW)
        self.action(first, 'convert', 'beta', 'sales', product='A', market='domestic', confirm_need='1')
        self.assertEqual((existing, 0), self.db.execute('SELECT customer_id,new_customer FROM web_leads').fetchone())
        self.assertEqual([('Bí mật', 'beta')], self.db.execute('SELECT name,owner FROM customers').fetchall())

    def test_conversion_reuses_late_same_owner_customer_and_private_close_never_publishes(self):
        self.configure(['alpha'])
        first = self.receive()
        self.action(first, 'contact', 'alpha', 'sales', note='Đã gọi')
        crm.add_customer(self.db, dict(name='Đã nhập riêng', email='first@example.invalid'), actor='alpha')
        self.action(first, 'convert', 'alpha', 'sales', product='A', market='domestic', confirm_need='1')
        self.assertEqual(0, self.row(first)['new_customer'])
        other = self.receive('other')
        self.action(other, 'close', 'alpha', 'sales', note='Đã đóng')
        self.assertIsNone(self.row(other)['customer_id'])
        self.assertEqual([('Đã nhập riêng',)], self.db.execute('SELECT name FROM customers').fetchall())

    def test_distinct_private_and_crm_contacts_cannot_be_joined_by_one_submission(self):
        self.configure(['alpha', 'beta'])
        self.receive(email='', phone='0900001111')
        crm.add_customer(self.db, dict(name='CRM', email='first@example.invalid'), actor='beta')
        combined = self.receive(phone='0900001111')
        self.assertEqual(leads.CONFLICT, self.row(combined)['reason'])
        for actor in ('alpha', 'beta'):
            with self.assertRaises(PermissionError):
                leads.detail(self.db, 'sales', actor, combined, NOW)

    def test_partial_history_is_not_published_or_shared_via_indirect_contact(self):
        self.configure(['alpha', 'beta'])
        both = self.receive(phone='0900001111')
        phone_only = self.receive(phone='0900001111', email='')
        email_only = self.receive()
        self.action(email_only, 'contact', 'alpha', 'sales', note='Đã xác nhận')
        self.action(email_only, 'convert', 'alpha', 'sales', product='A', market='domestic', confirm_need='1')
        self.assertIsNone(self.db.execute('SELECT phone FROM customers').fetchone()[0])
        self.assertIsNone(self.row(phone_only)['customer_id'])
        self.assertEqual(1, self.row(both)['customer_id'])
        crm.handover_customer(self.db, 1, 'ceo', dict(owner='beta', current_owner='alpha', note='Tiếp nhận'))
        with self.assertRaises(PermissionError):
            leads.detail(self.db, 'sales', 'beta', phone_only, NOW)
        self.action(phone_only, 'contact', 'alpha', 'sales', note='Đã gọi')
        with self.assertRaises(ValueError):
            self.action(phone_only, 'convert', 'alpha', 'sales', product='B', market='domestic', confirm_need='1')
        self.assertEqual(1, self.db.execute('SELECT count(*) FROM customers').fetchone()[0])

    def test_handover_and_revocation_apply_to_all_reads_and_writes(self):
        self.configure(['alpha'])
        crm.add_customer(self.db, dict(name='Khách CRM', email='first@example.invalid'), actor='alpha')
        lead = self.receive()
        crm.handover_customer(self.db, self.row(lead)['customer_id'], 'ceo',
                              dict(owner='beta', current_owner='alpha', note='Bàn giao'))
        self.assertEqual([], leads.records(self.db, 'sales', 'alpha', NOW))
        self.assertEqual('beta', leads.detail(self.db, 'sales', 'beta', lead, NOW)['owner'])
        with self.assertRaises(PermissionError):
            self.action(lead, 'contact', 'alpha', 'sales', note='Không được ghi')
        with self.db:
            self.db.execute("UPDATE users SET locked=1 WHERE username='beta'")
        self.assertEqual('review', self.row(lead)['status'])
        for role, actor in (('sales', 'beta'), ('sales', 'marketing'), ('manager', 'alpha'),
                            ('sales', 'disabled'), ('sales', 'sales_only'), ('', 'admin')):
            with self.assertRaises(PermissionError):
                leads.records(self.db, role, actor, NOW)
            with self.assertRaises(PermissionError):
                self.action(lead, 'contact', actor, role, note='Không được ghi')
        for name in ('admin', 'ceo', 'boss'):
            self.assertEqual(1, len(leads.records(self.db, 'manager', name, NOW)))

    def test_settings_restricted_validated_and_revision_checked(self):
        self.configure(['alpha'])
        for actor in ('alpha', 'beta'):
            with self.assertRaises(PermissionError):
                leads.settings(self.db, 'sales', actor)
            with self.assertRaises(PermissionError):
                leads.act(self.db, 'sales', actor, roster(), NOW)
        for invalid in (roster(days=''), roster(start='24:00'), roster(start='12:00', end='11:00'),
                        dict(roster(), revision='0')):
            with self.assertRaises(ValueError):
                leads.act(self.db, 'manager', 'boss', invalid, NOW)
        self.assertEqual(['alpha'], leads.settings(self.db, 'manager', 'boss')['domestic'])

    def test_sla_based_on_submission_with_schedule_snapshot_and_first_contact_only(self):
        self.configure(['alpha'], start='08:00', end='17:00', days='12345')
        lead = leads.ingest(self.db, submission(), NOW + timedelta(minutes=6))
        self.configure(['beta'])
        monday = NOW + timedelta(days=3, hours=-8, minutes=-50)
        self.assertEqual(10, self.row(lead, monday)['minutes'])
        for age, level in ((14, 0), (15, 15), (29, 15), (30, 30), (119, 30), (120, 120)):
            when = monday + timedelta(minutes=age - 10)
            self.assertEqual(level, self.row(lead, when)['sla'])
        self.assertEqual(10 + 10 * 540, self.row(lead, monday + timedelta(weeks=2))['minutes'])
        self.action(lead, 'contact', 'alpha', 'sales', monday + timedelta(minutes=22), note='Đã gọi')
        with self.assertRaises(ValueError):
            self.action(lead, 'contact', 'alpha', 'sales', monday + timedelta(hours=1), note='Lần khác')
        row = self.row(lead, monday + timedelta(days=5))
        self.assertEqual(('contacted', 32, 0, 'alpha'), (row['status'], row['minutes'], row['sla'], row['contacted_by']))
        self.assertEqual([], leads.records(self.db, 'manager', 'boss', monday, only_active=True))

    def test_close_stops_reminders_without_implying_contact(self):
        lead = self.receive()
        self.assertEqual(120, self.row(lead, NOW + timedelta(hours=2))['sla'])
        with self.assertRaises(ValueError):
            self.action(lead, 'close', note=' ')
        self.action(lead, 'close', now=NOW + timedelta(hours=2), note='Khách rút yêu cầu')
        row = self.row(lead, NOW + timedelta(days=2))
        self.assertEqual(('closed', 0, 120, None), (row['status'], row['sla'], row['minutes'], row['contacted_at']))
        self.assertEqual([], leads.records(self.db, 'manager', 'boss', NOW, only_active=True))

    def test_explicit_confirmation_required_for_both_private_and_existing_contacts(self):
        self.configure(['alpha'])
        crm.add_customer(self.db, dict(name='CRM', email='known@example.invalid'), actor='alpha')
        for identity in (self.receive(product='A'), self.receive('known', product='A')):
            self.action(identity, 'contact', 'alpha', 'sales', note='Khách chưa nghe máy')
            before = self.row(identity)
            changes = self.db.total_changes
            for actor, role in (('alpha', 'sales'), ('boss', 'manager')):
                for value in (None, '', '0', 'true', 'on', '01', '1 ', ' 1', 1, True):
                    fields = {} if value is None else {'confirm_need': value}
                    with self.subTest(actor=actor, value=value), self.assertRaisesRegex(ValueError, 'xác nhận nhu cầu'):
                        self.action(identity, 'convert', actor, role, product='A', market='domestic', **fields)
            self.assertEqual(changes, self.db.total_changes)
            self.assertEqual(before, self.row(identity))
        self.assertEqual([('CRM',)], self.db.execute('SELECT name FROM customers').fetchall())
        self.assertEqual([], self.db.execute('SELECT * FROM opportunities').fetchall())

    def test_only_contacted_submissions_convert_once_to_a_new_opportunity(self):
        self.configure(['alpha'])
        first, repeat = self.receive(), self.receive()
        fields = dict(market='export', product='Công thức A', country='Thái Lan', confirm_need='1')
        with self.assertRaises(ValueError):
            self.action(first, 'convert', **fields)
        for identity in (first, repeat):
            self.action(identity, 'contact', 'alpha', 'sales', note='Đã xác nhận nhu cầu')
        for params in (dict(fields, product=''), dict(fields, country=''), dict(fields, market='unknown')):
            with self.assertRaises(ValueError):
                self.action(first, 'convert', **params)
        self.action(first, 'convert', 'alpha', 'sales', customer='999', stage='contracted', **fields)
        row = self.row(first)
        self.assertEqual('converted', row['status'])
        self.assertEqual([(row['opportunity_id'], row['customer_id'], 'Công thức A', 'export', 'Thái Lan', 'new')],
                         self.db.execute('SELECT id,customer_id,product,market,country,stage FROM opportunities').fetchall())
        for identity in (first, repeat):
            with self.assertRaises(ValueError):
                self.action(identity, 'convert', product='CÔNG  thức a', market='domestic', confirm_need='1')
        self.assertIsNone(self.row(repeat)['opportunity_id'])
        self.assertEqual(1, self.db.execute('SELECT count(*) FROM opportunities').fetchone()[0])

    def test_retries_conflicts_and_repeat_initialization(self):
        self.configure(['alpha', 'beta'])
        data = submission()
        identity = leads.ingest(self.db, data, NOW)
        leads.initialize(self.db)
        self.assertEqual(identity, leads.ingest(self.db, data, NOW + timedelta(days=1)))
        for bad in (dict(data, name='Thay đổi'), dict(data, site='other.invalid'), dict(data, event_id='1'),
                    dict(data, submitted_at='2026-01-01'), dict(data, extraneous='ignore'), dict(data, lang=None)):
            with self.assertRaises(ValueError):
                leads.ingest(self.db, bad, NOW)
        self.assertEqual(1, len(self.row(identity)['events']))
        self.assertEqual('beta', self.row(self.receive('other'))['owner'])
        self.assertEqual([], self.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_only_exact_approved_domains_are_accepted(self):
        self.assertEqual(leads.SITES, ('lifegiftvietnam.com', 'giacongthucphamchucnang.vn'))
        before = self.db.total_changes
        for site in leads.SITES:
            for invalid in ('www.' + site, site.upper(), site + '.', 'https://' + site, site + ' ', site + '.invalid'):
                with self.subTest(site=invalid), self.assertRaises(ValueError):
                    self.receive(site=invalid)
        self.assertEqual(before, self.db.total_changes)

    def test_both_sites_share_owner_routing_and_inbox_but_have_independent_events(self):
        self.configure(['alpha', 'beta'])
        first_site, second_site = leads.SITES
        first = submission()
        repeat = dict(first, site=second_site, campaign='Khác')
        first_id = leads.ingest(self.db, first, NOW)
        repeat_id = leads.ingest(self.db, repeat, NOW)
        self.assertNotEqual(first_id, repeat_id)
        for data, identity in ((first, first_id), (repeat, repeat_id)):
            self.assertEqual(leads.ingest(self.db, data, NOW + timedelta(minutes=1)), identity)
            with self.assertRaises(ValueError):
                leads.ingest(self.db, dict(data, message='Đổi nội dung'), NOW)
            self.assertEqual(len(self.row(identity)['events']), 1)
        inbox = leads.records(self.db, 'sales', 'alpha', NOW, only_active=True)
        self.assertEqual([(row['id'], row['site'], row['status']) for row in inbox],
                         [(repeat_id, second_site, 'pending'), (first_id, first_site, 'pending')])
        self.assertEqual([first_id], [row['id'] for row in self.row(repeat_id)['history']])
        self.assertEqual([], leads.records(self.db, 'sales', 'beta', NOW))
        self.assertEqual('beta', self.row(self.receive('next', site=second_site))['owner'])
        self.assertEqual([], self.db.execute('SELECT * FROM customers').fetchall())
        customer = crm.add_customer(self.db, dict(name='CRM', email='existing@example.invalid'), actor='beta')
        known = self.row(self.receive('existing', site=second_site))
        self.assertEqual((known['customer_id'], known['owner']), (customer, 'beta'))
        self.assertEqual([], self.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_failure_rolls_back_customer_rotation_opportunity_and_audit_trail(self):
        self.configure(['alpha', 'beta'])
        self.db.execute("""CREATE TRIGGER fail_event BEFORE INSERT ON web_lead_events
                           BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.receive()
        for table in ('customers', 'web_leads', 'web_lead_events', 'web_lead_rotation'):
            self.assertEqual(0, self.db.execute(f'SELECT count(*) FROM {table}').fetchone()[0])
        self.db.execute('DROP TRIGGER fail_event')
        lead = self.receive()
        self.action(lead, 'contact', note='Đã gọi')
        self.db.execute("""CREATE TRIGGER fail_event BEFORE INSERT ON web_lead_events
                           BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.action(lead, 'convert', market='domestic', product='Sản phẩm', confirm_need='1')
        self.assertEqual('contacted', self.row(lead)['status'])
        self.assertEqual(0, self.db.execute('SELECT count(*) FROM opportunities').fetchone()[0])
        self.assertEqual(0, self.db.execute('SELECT count(*) FROM customers').fetchone()[0])

    def test_concurrent_delivery_does_not_duplicate_or_rotate_twice(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'fixture.sqlite'
            db = sqlite3.connect(path)
            try:
                prepare(db)
                leads.act(db, 'manager', 'boss', roster(['alpha', 'beta']), NOW)
                payload = submission()
                barrier = Barrier(2)

                def deliver():
                    conn = sqlite3.connect(path)
                    try:
                        barrier.wait(timeout=5)
                        return leads.ingest(conn, payload, NOW)
                    finally:
                        conn.close()

                with ThreadPoolExecutor(2) as pool:
                    results = [pool.submit(deliver) for _ in range(2)]
                    self.assertEqual([1, 1], [pending.result() for pending in results])
                leads.ingest(db, submission('other'), NOW)
                self.assertEqual([('alpha',), ('beta',)], db.execute('SELECT owner FROM web_leads ORDER BY id').fetchall())
                self.assertEqual(0, db.execute('SELECT count(*) FROM customers').fetchone()[0])
            finally:
                db.close()
