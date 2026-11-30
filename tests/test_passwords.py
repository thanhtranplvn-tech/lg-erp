import sqlite3
import tempfile
import threading
import unittest
from base64 import b64decode
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import create_server
from auth import add_user, fingerprint, login, session_user


class PasswordTest(unittest.TestCase):
    def test_change_and_admin_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'accounts.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                add_user(db, 'admin-test', 'admin-test-only', 'admin')
                add_user(db, 'member-test', 'member-test-only')
                admin = login(db, 'admin-test', 'admin-test-only')
                member = login(db, 'member-test', 'member-test-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_routes(server.server_port, db, admin, member)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_routes(self, port, db, admin, member):
        def post(path, token, **fields):
            body = urlencode(dict(csrf=fingerprint(token), **fields)).encode()
            request = Request(f'http://127.0.0.1:{port}{path}', data=body, headers={'Cookie': f'erp_session={token}'})
            return urlopen(request, timeout=5)

        self.exercise_avatar(port, admin, member)
        replacement = dict(new_password='changed-test-only', confirm_password='changed-test-only')
        with self.assertRaises(HTTPError) as wrong:
            post('/account/password', member, current_password='incorrect', **replacement)
        self.assertEqual(wrong.exception.code, 422)
        with self.assertRaises(HTTPError) as forbidden:
            post('/account/password/reset', member, username='admin-test', **replacement)
        self.assertEqual(forbidden.exception.code, 403)
        with post('/account/password', member, current_password='member-test-only', **replacement) as page:
            self.assertIn('Đã đổi mật khẩu', page.read().decode())
        self.assertIsNone(session_user(db, member))
        self.assertIsNone(login(db, 'member-test', 'member-test-only'))
        changed = login(db, 'member-test', 'changed-test-only')
        self.assertTrue(changed)

        temporary = dict(new_password='temporary-test-only', confirm_password='temporary-test-only')
        with self.assertRaises(HTTPError) as admin_target:
            post('/account/password/reset', admin, username='admin-test', **temporary)
        self.assertEqual(admin_target.exception.code, 422)
        with post('/account/password/reset', admin, username='member-test', **temporary) as page:
            self.assertIn('Đã đặt lại mật khẩu', page.read().decode())
        self.assertIsNone(session_user(db, changed))
        self.assertIsNone(login(db, 'member-test', 'changed-test-only'))
        self.assertTrue(login(db, 'member-test', 'temporary-test-only'))

    def exercise_avatar(self, port, admin, member):
        url = f'http://127.0.0.1:{port}/account/avatar'
        pixel = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a/lkAAAAASUVORK5CYII=')

        def upload(data, csrf):
            body = (f'--avatar\r\nContent-Disposition: form-data; name="csrf"\r\n\r\n{csrf}\r\n'
                    '--avatar\r\nContent-Disposition: form-data; name="attachment"; filename="profile.png"\r\n\r\n').encode()
            return urlopen(Request(url, data=body + data + b'\r\n--avatar--\r\n', headers={
                'Content-Type': 'multipart/form-data; boundary=avatar', 'Cookie': f'erp_session={member}',
            }), timeout=5)

        with self.assertRaises(HTTPError) as wrong_csrf:
            upload(pixel, 'invalid')
        self.assertEqual(wrong_csrf.exception.code, 403)
        with self.assertRaises(HTTPError) as wrong_type:
            upload(b'<svg></svg>', fingerprint(member))
        self.assertEqual(wrong_type.exception.code, 422)
        with upload(pixel, fingerprint(member)) as page:
            self.assertIn(b'<img src="/account/avatar"', page.read())
        with urlopen(Request(url, headers={'Cookie': f'erp_session={member}'}), timeout=5) as image:
            self.assertEqual(image.headers['Content-Type'], 'image/png')
            self.assertEqual(image.read(), pixel)
        with self.assertRaises(HTTPError) as other_account:
            urlopen(Request(url, headers={'Cookie': f'erp_session={admin}'}), timeout=5)
        self.assertEqual(other_account.exception.code, 404)
