import sqlite3
import tempfile
import threading
import unittest
from base64 import b64decode
from contextlib import closing
from json import loads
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
                add_user(db, 'manager', 'community-test-only', 'admin')
                add_user(db, 'pending-user', 'community-test-only', active=False,
                         profile=('Nguyễn Ánh', 'qa', 'Nhân viên'))
                tokens = {name: login(db, name, 'community-test-only') for name in ('author', 'reader', 'manager')}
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
        account = request('/account', 'author')[1]
        self.assertIn(b'Life gift community', account)
        self.assertIn('Kết nối sức mạnh nội sinh'.encode(), account)
        self.assertNotIn('Yêu cầu thiết kế'.encode(), account)
        self.assertEqual(account.count(b'data-profile-image-picker'), 2)
        self.assertNotIn('<summary>Đổi ảnh'.encode(), account)
        self.assertLess(account.index(b'id="account-utilities"'), account.index(b'id="community"'))
        utilities = account.split(b'id="account-utilities"', 1)[1].split(b'</section>', 1)[0]
        for path in (b'/leave', b'/account/salary-advances', b'/workplace/queue'):
            self.assertIn(b'href="' + path + b'"', utilities)
        self.assertNotIn(b'href="/account/approve"', account)
        with self.assertRaises(HTTPError) as forbidden:
            request('/account/approve', 'reader')
        self.assertEqual(forbidden.exception.code, 403)
        admin_account = request('/account', 'manager')[1]
        self.assertLess(admin_account.index(b'href="/account/approve"'), admin_account.index(b'id="community"'))
        self.assertNotIn(b'action="/account/approve"', admin_account)
        directory = request('/account/approve?view=pending&q=nguyen+anh', 'manager')[1]
        self.assertIn('Nguyễn Ánh'.encode(), directory)
        self.assertIn(b'href="/account/approve/access"', directory)
        with self.assertRaises(HTTPError) as access_denied:
            request('/account/approve/access', 'reader')
        self.assertEqual(access_denied.exception.code, 403)
        self.assertIn('Khóa tài khoản'.encode(), request('/account/approve/access', 'manager')[1])
        self.assertIn(b'action="/account/approve"', directory)
        self.assertNotIn(b'data-community-compose', directory)
        removal = '/account/approve/delete'
        review = removal + '?username=pending-user'
        self.assertIn(review.encode(), directory)
        self.assertIn('Xóa vĩnh viễn'.encode(), request(review, 'manager')[1])
        for person, fields in [('reader', {}), ('reader', dict(username='pending-user')),
                               ('manager', dict(username='pending-user', csrf='incorrect'))]:
            with self.assertRaises(HTTPError) as denied:
                request(removal if fields else review, person, **fields)
            self.assertEqual(denied.exception.code, 403)
        visitor_profile = request('/people/author', 'reader')[1]
        self.assertIn(b'person-hero', visitor_profile)
        self.assertIn('Nhắn tin'.encode(), visitor_profile)
        self.assertNotIn(b'data-profile-image-picker', visitor_profile)
        self.assertEqual(request('/people/author', 'author')[1].count(b'data-profile-image-picker'), 2)
        with self.assertRaises(HTTPError) as invalid_csrf:
            request('/community/post', 'author', body='example', csrf='incorrect')
        self.assertEqual(invalid_csrf.exception.code, 403)
        with self.assertRaises(HTTPError) as empty:
            request('/community/post', 'author', body=' ')
        self.assertEqual(empty.exception.code, 422)
        with self.assertRaises(HTTPError) as too_long:
            request('/community/post', 'author', body='a' * 281)
        self.assertEqual(too_long.exception.code, 422)
        request('/community/post', 'author', body='Status <example>')
        self.assertIn(b'Status &lt;example&gt;', request('/people/author', 'reader')[1])
        self.assertIn(b'person-post-options', request('/people/author', 'author')[1])
        for _ in range(2):
            profile_url, page = request('/community/heart', 'reader', post='1', person='author')
        self.assertTrue(profile_url.endswith('/people/author#post-1'))
        self.assertIn(b'aria-pressed="true"', page)
        self.assertIn('Thả tim · 1'.encode(), page)
        page = request('/community/unheart', 'reader', post='1')[1]
        self.assertIn('Thả tim · 0'.encode(), page)
        self.assertIn('Bình luận · 0'.encode(), page)
        self.assertTrue(request('/community/posts/1')[0].endswith('/login'))
        with self.assertRaises(HTTPError) as bad_csrf:
            request('/community/comment', 'reader', post='1', body='Bình luận', csrf='incorrect')
        self.assertEqual(bad_csrf.exception.code, 403)
        with self.assertRaises(HTTPError) as missing:
            request('/community/comment', 'reader', post='1', body=' ')
        self.assertEqual(missing.exception.code, 422)
        self.assertIn('Nhập bình luận'.encode(), missing.exception.read())
        comment_url, detail = request('/community/comment', 'reader', post='1', body='Mời @manager xem giúp 👀')
        self.assertTrue(comment_url.endswith('/community/posts/1#comments'))
        self.assertIn('Mời @manager xem giúp 👀'.encode(), detail)
        self.assertIn('Bình luận Community'.encode(), request('/notifications', 'author')[1])
        self.assertGreater(loads(request('/notifications/count', 'manager')[1])['community_comment'], 0)
        self.assertEqual(loads(request('/notifications/count', 'reader')[1])['community_comment'], 0)
        opened, _ = request('/notifications', 'manager', action='community_comment_open', community_post='1')
        self.assertTrue(opened.endswith('/community/posts/1#comments'))
        self.assertEqual(loads(request('/notifications/count', 'manager')[1])['community_comment'], 0)
        self.assertGreater(loads(request('/notifications/count', 'author')[1])['community_comment'], 0)
        request('/notifications', 'author', action='read_all')
        self.assertEqual(loads(request('/notifications/count', 'author')[1])['community_comment'], 0)
        held, _ = request('/community/heart', 'reader', post='1', surface='post')
        self.assertTrue(held.endswith('/community/posts/1#post-1'))
        with self.assertRaises(HTTPError) as forbidden:
            request('/community/delete', 'reader', post='1')
        self.assertEqual(forbidden.exception.code, 403)
        self.assertNotIn(b'Status &lt;example&gt;', request('/community/delete', 'author', post='1')[1])

        pixel = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a/lkAAAAASUVORK5CYII=')
        cover = (f'--cover\r\nContent-Disposition: form-data; name="image_kind"\r\n\r\ncover\r\n'
                 f'--cover\r\nContent-Disposition: form-data; name="csrf"\r\n\r\n{fingerprint(tokens["author"])}\r\n'
                 '--cover\r\nContent-Disposition: form-data; name="attachment"; filename="cover.png"\r\n\r\n').encode()
        from struct import pack
        from zlib import crc32

        padding = b'tEXtComment\0' + b'x' * (10 * 1024 * 1024 - len(pixel) - len(b'tEXtComment\0') - 8)
        large_cover = pixel[:-12] + pack('>I', len(padding) - 4) + padding + pack('>I', crc32(padding)) + pixel[-12:]
        request('/account/avatar', 'author', payload=cover + large_cover + b'\r\n--cover--\r\n',
                content_type='multipart/form-data; boundary=cover')
        self.assertIn(b'/people/author/cover', request('/account', 'author')[1])
        self.assertEqual(request('/people/author/cover', 'reader')[1], large_cover)
        avatar = cover.replace(b'\r\ncover\r\n', b'\r\navatar\r\n')
        profile_avatar = (b'--cover\r\nContent-Disposition: form-data; name="surface"\r\n\r\nprofile\r\n'
                          + avatar + pixel + b'\r\n--cover--\r\n')
        after_upload, _ = request('/account/avatar', 'author', payload=profile_avatar,
                                  content_type='multipart/form-data; boundary=cover')
        self.assertTrue(after_upload.endswith('/people/author'))
        self.assertEqual(request('/account/avatar', 'author')[1], pixel)
        self.assertTrue(request('/people/author/cover')[0].endswith('/login'))

        photo = cover.replace(b'\r\ncover\r\n', b'\r\npost\r\n')
        closing_boundary = b'\r\n--cover--\r\n'
        with self.assertRaises(HTTPError) as too_large:
            request('/account/avatar', 'author', payload=photo + b'0' * (10 * 1024 * 1024 + 1) + closing_boundary,
                    content_type='multipart/form-data; boundary=cover')
        self.assertEqual(too_large.exception.code, 422)
        request('/account/avatar', 'author', payload=photo + pixel + closing_boundary,
                content_type='multipart/form-data; boundary=cover')
        self.assertIn(b'/community/images/2', request('/community', 'reader')[1])
        self.assertEqual(request('/community/images/2', 'reader')[1], pixel)
        self.assertTrue(request('/community/images/2')[0].endswith('/login'))
        request('/community/delete', 'author', post='2')
        with self.assertRaises(HTTPError) as removed:
            request('/community/images/2', 'reader')
        self.assertEqual(removed.exception.code, 404)
