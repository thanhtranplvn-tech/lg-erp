import sqlite3
import re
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
                    ('outsider', 'qc', 'Nhân viên', 'qc,tasks'),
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
        def request(actor, path, *, file_name=None, download=False, **fields):
            token = tokens[actor]
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            headers = {'Cookie': f'erp_session={token}'}
            if file_name:
                boundary = 'research-test-upload'
                parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
                         for key, value in dict(csrf=fingerprint(token), **fields).items()]
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="{file_name}"\r\n'
                             f'Content-Type: application/pdf\r\n\r\n%PDF-1.4 test\r\n--{boundary}--\r\n')
                data = ''.join(parts).encode()
                headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
            with urlopen(Request(f'http://127.0.0.1:{port}{path}', data=data, headers=headers), timeout=5) as page:
                if download:
                    self.assertIn('attachment;', page.headers['Content-Disposition'])
                    return page.read()
                return page.read().decode()

        self.assertNotIn('Tạo kế hoạch nghiên cứu', request('researcher', '/module/rnd'))
        self.assertIn('Tạo kế hoạch nghiên cứu', request('manager', '/module/rnd'))
        self.assertNotIn('Tạo yêu cầu nghiên cứu', request('manager', '/module/rnd'))
        self.assertIn('Tạo yêu cầu nghiên cứu', request('director', '/module/rnd'))
        plan = dict(title='Nghiên cứu mẫu', description='Lập mẫu thử', stage='Tiếp nhận', status='Mới', progress='0')
        with self.assertRaises(HTTPError) as denied:
            request('researcher', '/records/rnd', **plan)
        self.assertEqual(denied.exception.code, 403)
        plan_page = request('manager', '/records/rnd', file_name='plan.pdf', **plan)
        self.assertIn('Nghiên cứu mẫu', plan_page)
        plan_file = re.search(r'href="(/records/rnd/[0-9]+/files/[0-9]+)"', plan_page)[1]
        self.assertEqual(request('researcher', plan_file, download=True), b'%PDF-1.4 test')
        research = dict(action='research_request', title='Đánh giá mẫu thử', due='2099-01-01')
        with self.assertRaises(HTTPError) as denied:
            request('manager', '/records/rnd', **research)
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(HTTPError) as invalid:
            request('director', '/records/rnd', file_name='unsafe.html', **research)
        self.assertEqual(invalid.exception.code, 422)
        request_page = request('director', '/records/rnd', file_name='request.pdf', **research)
        file_path = re.search(r'href="(/workplace/[0-9]+/file)"', request_page)[1]
        self.assertEqual(request('researcher', file_path, download=True), b'%PDF-1.4 test')
        with self.assertRaises(HTTPError) as private:
            request('outsider', file_path, download=True)
        self.assertEqual(private.exception.code, 404)
        self.assertIn('Đánh giá mẫu thử', request('researcher', '/workplace/mine'))
        notices = request('researcher', '/notifications')
        self.assertIn('Đánh giá mẫu thử', notices)
        self.assertIn('"unread": 1', request('researcher', '/notifications/count'))
        self.assertIn('"unread": 0', request('outsider', '/notifications/count'))
        event = re.search(r'name="event" value="([0-9]+)"', notices)[1]
        self.assertNotIn('Đánh giá mẫu thử', request('outsider', '/notifications', event=event))
        self.assertIn('Đánh giá mẫu thử', request('researcher', '/notifications'))
        self.assertIn('Đánh giá mẫu thử', request('researcher', '/notifications', event=event, action='open'))
        self.assertIn('"unread": 0', request('researcher', '/notifications/count'))
        request('director', '/records/rnd', file_name='request.pdf', **research)
        self.assertIn('"unread": 1', request('researcher', '/notifications/count'))
        request('researcher', '/notifications', action='read_all')
        self.assertIn('"unread": 0', request('researcher', '/notifications/count'))
