import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import create_server
from auth import add_user, fingerprint, login
from workplace import create_task, initialize_workplace, move_task, task_list


class WorkplaceTest(unittest.TestCase):
    def test_handoff_is_visible_and_only_new_department_can_receive(self):
        with sqlite3.connect(':memory:') as db:
            initialize_workplace(db)
            task = create_task(db, 'sales-user', 'sales', {
                'title': 'Rà soát yêu cầu', 'description': 'Cần nhận xét',
                'department': 'rnd', 'due': '2099-01-01',
            })
            self.assertEqual(len(task_list(db, 'sales')), 1)
            self.assertEqual(len(task_list(db, 'rnd')), 1)
            self.assertEqual(task_list(db, 'qc'), [])
            with self.assertRaises(PermissionError):
                move_task(db, task, 'sales-user', 'sales', 0, {'action': 'receive'})
            move_task(db, task, 'rd-user', 'rnd', 0, {'action': 'receive'})
            move_task(db, task, 'rd-user', 'rnd', 1, {'action': 'forward', 'department': 'qc', 'note': 'Chuyển kiểm tra'})
            self.assertEqual(len(task_list(db, 'rnd')), 1)
            self.assertEqual(len(task_list(db, 'qc')), 1)
            with self.assertRaises(ValueError):
                move_task(db, task, 'qc-user', 'qc', 1, {'action': 'receive'})
            move_task(db, task, 'qc-user', 'qc', 2, {'action': 'receive'})
            move_task(db, task, 'qc-user', 'qc', 3, {'action': 'complete', 'note': 'Đã xong'})
            self.assertEqual(db.execute('SELECT status, progress FROM workplace_tasks').fetchone(), ('complete', 100))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM workplace_events').fetchone()[0], 5)

    def test_http_department_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'workplace.sqlite3', 0) as server:
                with closing(sqlite3.connect(server.database)) as db:
                    keys = {}
                    for department in ('sales', 'qa', 'qc'):
                        add_user(db, department + '-user', 'workplace-test-only', profile=(department, department, 'Nhân viên'), modules='tasks')
                        keys[department] = login(db, department + '-user', 'workplace-test-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_http(server.server_port, keys)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_http(self, port, keys):
        base = f'http://127.0.0.1:{port}'

        def request(team, path, **fields):
            token = keys[team]
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            return urlopen(Request(base + path, data=data, headers={'Cookie': 'erp_session=' + token}), timeout=5)

        with request('sales', '/workplace', title='Rà soát hồ sơ', description='Kiểm tra phiên bản', department='qa', due='2099-01-01') as page:
            path = page.url.removeprefix(base)
            self.assertIn('Chờ tiếp nhận', page.read().decode())
        with self.assertRaises(HTTPError) as forbidden:
            request('qc', path)
        self.assertEqual(forbidden.exception.code, 404)
        with request('qa', path, action='receive', revision='0') as page:
            self.assertIn('qa-user', page.read().decode())
        with request('qa', path, action='forward', revision='1', department='qc', note='Kiểm tra lại chứng từ') as page:
            self.assertIn('Kiểm tra lại chứng từ', page.read().decode())
        with request('qc', '/workplace') as page:
            self.assertIn('Rà soát hồ sơ', page.read().decode())
