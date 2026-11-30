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


class ResearchTest(unittest.TestCase):
    def test_creation_roles(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'erp.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                tokens = {}
                for actor, team, position, modules in (
                    ('researcher', 'rnd', 'Trưởng phòng', 'rnd,tasks'),
                    ('manager', 'qa', 'Trưởng phòng', 'rnd,rnd_plan'),
                    ('director', 'management', 'Tổng Giám đốc', 'rnd,tasks'),
                ):
                    add_user(db, actor, 'research-test-only', profile=(actor, team, position), modules=modules)
                    tokens[actor] = login(db, actor, 'research-test-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_routes(server.server_port, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_routes(self, port, tokens):
        def request(actor, path, **fields):
            token = tokens[actor]
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            headers = {'Cookie': f'erp_session={token}'}
            with urlopen(Request(f'http://127.0.0.1:{port}{path}', data=data, headers=headers), timeout=5) as page:
                return page.read().decode()

        self.assertNotIn('Tạo kế hoạch nghiên cứu', request('researcher', '/module/rnd'))
        self.assertIn('Tạo kế hoạch nghiên cứu', request('manager', '/module/rnd'))
        self.assertNotIn('Tạo yêu cầu nghiên cứu', request('manager', '/module/rnd'))
        self.assertIn('Tạo yêu cầu nghiên cứu', request('director', '/module/rnd'))
        plan = dict(title='Nghiên cứu mẫu', description='Lập mẫu thử', stage='Tiếp nhận', status='Mới', progress='0')
        with self.assertRaises(HTTPError) as denied:
            request('researcher', '/records/rnd', **plan)
        self.assertEqual(denied.exception.code, 403)
        self.assertIn('Nghiên cứu mẫu', request('manager', '/records/rnd', **plan))
        research = dict(action='research_request', title='Đánh giá mẫu thử', description='Báo cáo kết quả', due='2099-01-01')
        with self.assertRaises(HTTPError) as denied:
            request('manager', '/records/rnd', **research)
        self.assertEqual(denied.exception.code, 403)
        request('director', '/records/rnd', **research)
        self.assertIn('Đánh giá mẫu thử', request('researcher', '/workplace/mine'))
