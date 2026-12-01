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
from auth import add_user, fingerprint, login


class CommunityTest(unittest.TestCase):
    def test_profiles_and_feed(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'community.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                for name in ('author', 'reader'):
                    add_user(db, name, 'community-test-only', modules='')
                tokens = {name: login(db, name, 'community-test-only') for name in ('author', 'reader')}
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_routes(server.server_port, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_routes(self, port, tokens):
        base = f'http://127.0.0.1:{port}'

        def request(path, name=None, *, payload=None, content_type=None, **fields):
            headers = {}
            if name:
                headers['Cookie'] = f'erp_session={tokens[name]}'
            if fields:
                fields.setdefault('csrf', fingerprint(tokens[name]))
                payload = urlencode(fields).encode()
            if content_type:
                headers['Content-Type'] = content_type
            with urlopen(Request(base + path, data=payload, headers=headers), timeout=5) as page:
                return page.url, page.read()

        self.assertTrue(request('/community')[0].endswith('/login'))
        self.assertIn(b'/community', request('/account', 'author')[1])
        with self.assertRaises(HTTPError) as invalid_csrf:
            request('/community/post', 'author', body='example', csrf='incorrect')
        self.assertEqual(invalid_csrf.exception.code, 403)
        with self.assertRaises(HTTPError) as empty:
            request('/community/post', 'author', body=' ')
        self.assertEqual(empty.exception.code, 422)
        request('/community/post', 'author', body='Status <example>')
        self.assertIn(b'Status &lt;example&gt;', request('/people/author', 'reader')[1])
        for _ in range(2):
            page = request('/community/heart', 'reader', post='1')[1]
        self.assertIn(b'aria-pressed="true"', page)
        self.assertIn('Thả tim · 1'.encode(), page)
        page = request('/community/unheart', 'reader', post='1')[1]
        self.assertIn('Thả tim · 0'.encode(), page)
        with self.assertRaises(HTTPError) as forbidden:
            request('/community/delete', 'reader', post='1')
        self.assertEqual(forbidden.exception.code, 403)
        self.assertNotIn(b'Status &lt;example&gt;', request('/community/delete', 'author', post='1')[1])

        pixel = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a/lkAAAAASUVORK5CYII=')
        cover = (f'--cover\r\nContent-Disposition: form-data; name="image_kind"\r\n\r\ncover\r\n'
                 f'--cover\r\nContent-Disposition: form-data; name="csrf"\r\n\r\n{fingerprint(tokens["author"])}\r\n'
                 '--cover\r\nContent-Disposition: form-data; name="attachment"; filename="cover.png"\r\n\r\n').encode()
        request('/account/avatar', 'author', payload=cover + pixel + b'\r\n--cover--\r\n',
                content_type='multipart/form-data; boundary=cover')
        self.assertIn(b'/people/author/cover', request('/account', 'author')[1])
        self.assertEqual(request('/people/author/cover', 'reader')[1], pixel)
        self.assertTrue(request('/people/author/cover')[0].endswith('/login'))
