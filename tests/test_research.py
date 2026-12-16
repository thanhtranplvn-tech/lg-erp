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

from app import CRMHandler, create_server
from auth import add_user, fingerprint, login


class ResearchHandler(CRMHandler):
    def log_message(self, fmt, *args):
        # send_response logs before writing the headers. Keep terminal I/O out of
        # this local server's response path, including when run without -b.
        self.server.requests.append(fmt % args)


class ResearchTest(unittest.TestCase):
    def test_creation_roles(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'erp.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                server.requests = []
                server.RequestHandlerClass = ResearchHandler
                tokens = {}
                for actor, team, position, modules in (
                    ('researcher', 'rnd', 'Trưởng phòng', 'rnd,tasks'),
                    ('manager', 'qa', 'Trưởng phòng', 'rnd,rnd_plan'),
                    ('director', 'management', 'Tổng Giám đốc', 'rnd,tasks'),
                    ('outsider', 'qc', 'Nhân viên', 'qc,tasks'),
                    ('delegate', 'qc', 'Nhân viên', 'qc,rnd,department_membership_rnd'),
                    ('seller', 'sales', 'Nhân viên', 'rnd,sales'),
                ):
                    add_user(db, actor, 'research-test-only', profile=(actor, team, position), modules=modules)
                    tokens[actor] = login(db, actor, 'research-test-only')
                db.execute("INSERT INTO customers(id,name) VALUES (800,'Test CRM customer')")
                db.commit()
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_routes(server, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_routes(self, server, tokens):
        def request(actor, path, *, file_name=None, more_files=(), download=False, preview=False, **fields):
            token = tokens[actor]
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            headers = {'Cookie': f'erp_session={token}'}
            if file_name:
                boundary = 'research-test-upload'
                parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
                         for key, value in dict(csrf=fingerprint(token), **fields).items()]
                for name in (file_name, *more_files):
                    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="{name}"\r\n'
                                 'Content-Type: application/pdf\r\n\r\n%PDF-1.4 test\r\n')
                parts.append(f'--{boundary}--\r\n')
                data = ''.join(parts).encode()
                headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
            req = Request(f'http://127.0.0.1:{server.server_port}{path}', data=data, headers=headers)
            try:
                response = urlopen(req, timeout=20)
            except TimeoutError as error:
                raise TimeoutError(f'R&D · {req.get_method()} {path} · {actor} · '
                                   f'20 giây · Nhật ký gần nhất {server.requests[-3:]}') from error
            with response as page:
                if download:
                    self.assertIn('attachment;', page.headers['Content-Disposition'])
                    return page.read()
                if preview:
                    self.assertEqual(page.headers.get_content_type(), 'application/pdf')
                    self.assertIn('inline;', page.headers['Content-Disposition'])
                    return page.read()
                return page.read().decode()

        self.assertNotIn('Tạo kế hoạch nghiên cứu', request('researcher', '/module/rnd'))
        manager = request('manager', '/module/rnd')
        self.assertIn('Tạo kế hoạch nghiên cứu', manager)
        self.assertIn('KH-000800 · Test CRM customer', manager)
        self.assertIn('value="delegate"', manager)
        self.assertNotIn('value="seller"', manager)
        self.assertNotIn('Tạo yêu cầu nghiên cứu', request('manager', '/module/rnd'))
        self.assertIn('Tạo yêu cầu nghiên cứu', request('director', '/module/rnd'))
        plan = dict(title='Nghiên cứu mẫu', description='Lập mẫu thử', stage='Tiếp nhận', status='Mới', progress='0')
        with self.assertRaises(HTTPError) as denied:
            request('researcher', '/records/rnd', **plan)
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(HTTPError) as invalid_owner:
            request('manager', '/records/rnd', owner='seller', **plan)
        self.assertEqual(invalid_owner.exception.code, 422)
        plan_page = request('manager', '/records/rnd', file_name='plan.pdf', more_files=('test-method.pdf', 'results.pdf'),
                            owner='delegate', customer_id='800', **plan)
        self.assertIn('Nghiên cứu mẫu', plan_page)
        self.assertIn('Khách hàng CRM</dt><dd>KH-000800 · Test CRM customer', plan_page)
        self.assertIn('value="delegate" selected', plan_page)
        plan_file = re.search(r'href="(/records/rnd/[0-9]+/files/[0-9]+)"', plan_page)[1]
        self.assertEqual(request('researcher', plan_file, download=True), b'%PDF-1.4 test')
        file_links = re.findall(r'href="(/records/rnd/[0-9]+/attachments/[0-9]+\?preview=1)"', plan_page)
        self.assertEqual(len(file_links), 2)
        self.assertEqual(request('delegate', file_links[0], preview=True), b'%PDF-1.4 test')
        self.assertEqual(request('delegate', file_links[1], preview=True), b'%PDF-1.4 test')
        with self.assertRaises(HTTPError) as private_preview:
            request('outsider', file_links[0])
        self.assertEqual(private_preview.exception.code, 403)
        notices = request('delegate', '/notifications')
        event = re.search(r'name="research_event" value="([0-9]+)"', notices)[1]
        self.assertIn('"unread": 1', request('delegate', '/notifications/count'))
        self.assertIn('Nghiên cứu mẫu', request('delegate', '/notifications', research_event=event, action='open_research'))
        self.assertIn('"unread": 0', request('delegate', '/notifications/count'))
        research = dict(action='research_request', title='Đánh giá mẫu thử', due='2099-01-01')
        with self.assertRaises(HTTPError) as denied:
            request('manager', '/records/rnd', **research)
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(HTTPError) as invalid:
            request('director', '/records/rnd', file_name='unsafe.html', **research)
        self.assertEqual(invalid.exception.code, 422)
        request_page = request('director', '/records/rnd', file_name='request.pdf', more_files=('brief.pdf',), **research)
        self.assertIn('brief.pdf', request_page)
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
