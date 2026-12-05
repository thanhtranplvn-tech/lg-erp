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
from design_requests import DESIGN_URL


class DesignRequestTest(unittest.TestCase):
    def test_customer_packaging_requires_ra_and_named_approval_per_version(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'design.sqlite', 0) as server, closing(sqlite3.connect(server.database)) as db:
                actors = {}
                for username, department, module in (
                    ('seller','sales','crm'), ('designer','design','design'), ('regulatory','ra','ra'),
                    ('ceo','management','reports'), ('outsider','qc','qc'),
                ):
                    add_user(db, username, 'design-test-only', profile=(username, department, 'Nhân viên'), modules=module)
                    actors[username] = login(db, username, 'design-test-only')
                with db:
                    db.execute("INSERT INTO customers(id,name) VALUES (701,'Khách hàng thử')")
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, actors)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, actors):
        path = DESIGN_URL + '/1'

        def request(actor, url=path, expected=200, attachment=None, **fields):
            token = actors[actor]
            headers = {'Cookie': 'erp_session=' + token}
            values = dict(fields, csrf=fingerprint(token))
            body = urlencode(values).encode() if fields else None
            if attachment is not None:
                boundary = 'design-test-boundary'
                inputs = ''.join(
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
                    for name, value in values.items()
                )
                body = (inputs + f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="ban-thiet-ke.pdf"\r\n\r\n').encode()
                body += attachment + f'\r\n--{boundary}--\r\n'.encode()
                headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
            req = Request(f'http://127.0.0.1:{port}{url}', data=body, headers=headers)
            try:
                page = urlopen(req, timeout=5)
            except HTTPError as error:
                page = error
            with page:
                self.assertEqual(page.code, expected)
                return page.read()

        self.assertIn(DESIGN_URL.encode(), request('seller', '/module/design'))
        draft = dict(kind='customer', category='packaging', priority='normal', customer_id='701',
                     title='Hồ sơ bao bì', description='Thiết kế hộp', due='2099-02-01')
        request('outsider', DESIGN_URL + '/new', expected=403, **draft)
        self.assertIn('TK-000001'.encode(), request('seller', DESIGN_URL + '/new', **draft))
        request('designer', action='assign', owner='designer', revision='0')
        request('designer', action='add_reviewer', reviewer='regulatory', revision='1')
        request('designer', action='add_reviewer', reviewer='ceo', revision='2')
        request('designer', action='version', revision='3', attachment=b'FIRST VERSION')
        request('outsider', path + '/files/1', expected=404)
        request('ceo', action='approve', revision='4', expected=403)
        self.assertIn(b'"unread": 1', request('regulatory', '/notifications/count'))
        request('regulatory', action='approve', revision='4')
        self.assertIn(b'"unread": 1', request('ceo', '/notifications/count'))
        self.assertIn('Cần chỉnh sửa'.encode(), request('ceo', action='changes', revision='5', note='Sửa bố cục'))
        request('designer', action='version', revision='6', attachment=b'SECOND VERSION')
        self.assertEqual(request('seller', path + '/files/1'), b'FIRST VERSION')
        self.assertEqual(request('seller', path + '/files/2'), b'SECOND VERSION')
        request('seller', action='approve', revision='7', expected=403)
        request('regulatory', action='approve', revision='7')
        request('ceo', action='approve', revision='8')
        request('seller', action='approve', revision='9', expected=422)
        request('seller', action='approve', revision='9', note='Khách xác nhận V2')
        self.assertIn('Đã bàn giao'.encode(), request('designer', action='hand', revision='10'))
        internal = dict(kind='internal', category='event', priority='normal',
                        title='Backdrop nội bộ', description='Thiết kế sự kiện', due='2099-02-01')
        self.assertIn(b'TK-000002', request('outsider', DESIGN_URL + '/new', **internal))
        second = DESIGN_URL + '/2'
        request('outsider', second, action='comment', revision='0', note='Góp ý cũ')
        body = request('designer', second, action='comment', revision='1', note='Góp ý mới').decode()
        self.assertLess(body.index('Góp ý mới'), body.index('Góp ý cũ'))
        self.assertLess(body.index('id="discussion"'), body.index('Thông tin yêu cầu'))
        self.assertIn('<summary>Viết góp ý</summary>', body)
