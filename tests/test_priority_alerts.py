import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import app
import auth
import priority_alerts as alerts
import priority_views
import quality
import workplace


class PriorityAlertsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test.db'
        self.server = app.create_server(self.path, 0)
        self.addCleanup(self.server.server_close)
        db = self.db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        db.executescript("""
            PRAGMA foreign_keys=ON;
            INSERT INTO users(username,password_hash,role,full_name,department,position,modules) VALUES
              ('boss','','member','Giám đốc','management','Tổng giám đốc','tasks,reports,finance,executive_assignment'),
              ('acct','','member','Kế toán','finance-hr','Nhân viên','finance,tasks'),
              ('other','','member','Nhân sự','finance-hr','Nhân viên','tasks'),
              ('planner','','member','Kế hoạch','planning','Nhân viên','tasks');
            INSERT INTO suppliers(name,phone,email,address) VALUES('NCC A','','',''),('NCC B','','','');
            INSERT INTO procurement_requests(id,author,department,cost_department,kind,title,reason,urgency,due,
                equipment,location,impact,state,supplier,estimate,vat)
                VALUES(3,'acct','finance-hr','finance-hr','purchase','<b>Private</b>','Lý do','normal','2099-12-31',
                       '','','','approved',1,100000000,0);
            INSERT INTO supplier_obligations(id,supplier,doc_ref,doc_key,total,procurement)
                VALUES(4,2,'HĐ','hd',100000000,3);
            INSERT INTO supplier_payment_requests(obligation,creator,amount,due,reason,state)
                VALUES(4,'acct',100000000,'2099-12-31','Nội dung','approved');
        """)
        self.boss = self.person('boss')
        self.fields = dict(group='payment', alert='pay:3', previous='0', due='2099-12-31',
                           basis=alerts.basis(next(alerts.PAYMENT.source(db))), assignee='acct', partner='planner')

    def person(self, name):
        return self.db.execute('SELECT username,role,modules,full_name,department,position FROM users WHERE username=?',
                               (name,)).fetchone()

    def board(self, **query):
        return priority_views.board(self.db, self.boss, app.allowed_modules, '*', 'token', quality.today(), query)

    def assign(self, **values):
        return alerts.assign(self.db, self.boss, app.allowed_modules, '*', {**self.fields, **values})

    def test_concurrent_posts_create_one_task_and_source_data_is_not_copied_or_modified(self):
        ready = threading.Barrier(2)

        def post():
            with closing(sqlite3.connect(self.path, timeout=15)) as db:
                ready.wait(timeout=10)
                return alerts.assign(db, self.boss, app.allowed_modules, '*', self.fields)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = [job.result() for job in (pool.submit(post), pool.submit(post))]
        self.assertEqual(first, second)
        self.assertEqual(self.db.execute("SELECT count(*) FROM workplace_events WHERE action='create'").fetchone(), (1,))
        task, = workplace.task_list(self.db, 'finance-hr')
        self.assertEqual(task[8], 'acct')
        self.assertEqual(workplace.participant_role(self.db, first, 'planner'), 'collaborator')
        self.assertNotIn('Private', str(task))
        self.assertNotIn('100.000.000', str(task))
        self.assertEqual(self.db.execute('SELECT state,amount FROM supplier_payment_requests').fetchall(),
                         [('approved', 100000000)])
        self.assertEqual(self.board(assigned=['yes'])['assigned'], 1)
        self.assertNotIn(alerts.ASSIGN_URL, self.board()['panel'])
        self.assertNotIn('Private', self.board(assigned=['no'])['panel'])

    def test_recheck_basis_and_explicit_reassignment_after_completion(self):
        first = self.assign()
        workplace.move_task(self.db, first, 'boss', 'management', 0, dict(action='complete'))
        with self.assertRaisesRegex(ValueError, 'Công việc trước'):
            self.assign()
        self.assertIn('Giao kiểm tra lại', self.board()['panel'])
        second = self.assign(previous=str(first))
        self.assertNotEqual(first, second)
        with self.db:
            self.db.execute('UPDATE supplier_payment_requests SET amount=90000000')
        with self.assertRaisesRegex(ValueError, 'Dữ liệu nguồn'):
            self.assign()
        self.assertIn('Căn cứ đã thay đổi', self.board()['panel'])
        with self.db:
            self.db.execute('UPDATE procurement_requests SET supplier=2')
        self.assertEqual(self.board()['count'], 0)
        with self.assertRaisesRegex(ValueError, 'Dữ liệu nguồn'):
            self.assign()
        self.assertEqual(len(workplace.task_list(self.db, 'management')), 2)

    def test_live_source_and_permission_follow_the_task(self):
        task = self.assign()

        def access(name):
            return alerts.task_access(self.db, task, self.person(name), app.allowed_modules, details=True)

        self.assertEqual(access('acct').path, '/supplier-payments/1')
        self.assertFalse(access('planner').path)
        self.assertFalse(access('other').can_process)
        with self.db:
            self.db.execute("""INSERT INTO supplier_payment_requests(obligation,creator,amount,due,reason,state)
                               VALUES(4,'acct',1,'2099-12-31','Nội dung','approved')""")
        self.assertEqual(access('acct').path, '/supplier-payments/2')
        self.assertIn('đã thay đổi', access('acct').notice)
        with self.db:
            self.db.execute("UPDATE supplier_payment_requests SET state='returned'")
        self.assertEqual(access('acct').path, '/supplier-payments/1')
        self.assertIn('lúc giao việc', access('acct').notice)

    def test_direct_scope_and_eligible_people_and_dates(self):
        self.assertIn('&lt;b&gt;Private&lt;/b&gt;', self.board()['panel'])
        self.assertNotIn('value="other"', self.board()['panel'])
        with self.assertRaises(PermissionError):
            alerts.assign(self.db, self.person('acct'), app.allowed_modules, '*', self.fields)
        with self.assertRaises(PermissionError):
            alerts.assign(self.db, self.boss, app.allowed_modules, '', self.fields)
        for values in (dict(assignee='other'), dict(assignee='boss'), dict(partner='other')):
            with self.assertRaises(PermissionError):
                self.assign(**values)
        for values in (dict(due='2000-01-01'), dict(due=''), dict(assignee=''), dict(basis='invalid')):
            with self.assertRaises(ValueError):
                self.assign(**values)
        with self.db:
            self.db.execute("UPDATE users SET active=0 WHERE username='acct'")
        with self.assertRaises(ValueError):
            self.assign(assignee='', partner='')
        self.assertEqual(alerts.last_tasks(self.db), {})

    def test_http_guarded_handoff_and_csrf(self):
        # Issue local test sessions without real credentials.
        with self.db:
            for name in ('boss', 'acct', 'other'):
                self.db.execute('INSERT INTO sessions SELECT ?,id,4102444800 FROM users WHERE username=?',
                                (auth.fingerprint(name), name))
        worker = threading.Thread(target=self.server.serve_forever)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)

        def request(name, path, data=None, expected=200):
            payload = None if data is None else urlencode({'csrf': auth.fingerprint(name), **data}).encode()
            req = Request(f'http://127.0.0.1:{self.server.server_port}' + path, data=payload,
                          headers={'Cookie': 'erp_session=' + name})
            try:
                response = urlopen(req, timeout=20)
            except HTTPError as error:
                response = error
            with response:
                self.assertEqual(response.code, expected)
                return response.read().decode()

        fields = dict(self.fields, assignee='', partner='')
        request('boss', alerts.ASSIGN_URL, dict(fields, csrf='bad'), 403)
        request('acct', alerts.ASSIGN_URL, fields, 403)
        request('boss', alerts.ASSIGN_URL, dict(fields, basis='old'), 422)
        self.assertIn('Mở hồ sơ cần đối chiếu', request('boss', alerts.ASSIGN_URL, fields))
        path = '/workplace/' + str(alerts.last_tasks(self.db)['pay:3']['id'])
        self.assertNotIn('value="receive"', request('other', path))
        for action in ('receive', 'complete'):
            request('other', path, dict(action=action, revision=0), 403)
        request('boss', path, dict(action='assign', revision=0, assignee='other'), 422)
        self.assertIn('Mở hồ sơ cần đối chiếu', request('acct', path, dict(action='receive', revision=0)))
        request('acct', path, dict(action='forward', department='planning', note='Chuyển', revision=1), 422)
        request('acct', path, dict(action='complete', revision=1))
        self.assertIn('Giao kiểm tra lại', request('boss', '/?priority=payment'))

    def test_pagination_and_filters_keep_totals_and_respect_source_access(self):
        for person in ('acct', 'planner', 'other'):
            self.assertIsNone(priority_views.board(self.db, self.person(person), app.allowed_modules,
                                                   '*', 'token', quality.today(), {}))
        limited = ('chief', 'member', 'tasks,reports', 'BOD', 'management', 'Tổng giám đốc')
        self.assertNotIn(alerts.STOCK, alerts.groups_for(limited, app.allowed_modules(limited)))
        with self.db:
            for i in range(4, 10):
                self.db.execute("""INSERT INTO procurement_requests(id,author,department,cost_department,kind,
                                   title,reason,urgency,due,equipment,location,impact,state,supplier,estimate,vat)
                                   SELECT ?,author,department,cost_department,kind,?,reason,urgency,due,equipment,
                                          location,impact,state,supplier,estimate,vat FROM procurement_requests WHERE id=3""",
                                (i, f'Mua hàng {i}'))
                doc = f'HD-{i}'
                bill = self.db.execute("""INSERT INTO supplier_obligations(supplier,doc_ref,doc_key,total,procurement)
                                          VALUES(2,?,?,100000000,?)""", (doc, doc, i)).lastrowid
                self.db.execute("""INSERT INTO supplier_payment_requests(obligation,creator,amount,due,reason,state)
                                   VALUES(?,'acct',100000000,'2099-12-31','Nội dung','approved')""", (bill,))
        first = self.board(priority=['payment'], assigned=['no'], batch=['x'])
        last = self.board(priority=['payment'], assigned=['no'], batch=['999'])
        self.assertEqual(first['count'], 7)
        self.assertIn('700 triệu đ', last['cards'])
        self.assertEqual(first['panel'].count('class="pa-item"'), 6)
        self.assertIn('priority=payment&amp;assigned=no&amp;batch=2', first['panel'])
        self.assertEqual(last['panel'].count('class="pa-item"'), 1)
        self.assertIn('Mua hàng 9', last['panel'])
        self.assertNotIn('Mua hàng 9', first['panel'])

    def test_units_are_not_summed_across_incompatible_quantities(self):
        kg = dict(amount=Decimal('2.25'), unit='kg')
        self.assertEqual(priority_views.total([kg, kg]), '4,5 kg')
        self.assertEqual(priority_views.total([kg, dict(amount=1, unit='hộp')]), '2 cảnh báo')
        self.assertEqual(priority_views.total([dict(amount=100000000, unit='đ')]), '100 triệu đ')
        self.assertEqual(priority_views.total([dict(amount=100000001, unit='đ')]), '100.000.001 đ')
