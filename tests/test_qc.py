import re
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
from qc import QC_FILE_LIMIT, qc_files


class QCTest(unittest.TestCase):
    def test_limit_is_total_across_files(self):
        part = b'x' * (QC_FILE_LIMIT // 3 + 1)
        self.assertEqual(len(qc_files([('one.txt', part), ('two.txt', part)])), 2)
        with self.assertRaises(ValueError):
            qc_files([('one.txt', part), ('two.txt', part), ('three.txt', part)])
        with self.assertRaisesRegex(ValueError, '10 MB'):
            qc_files([('oversized.txt', b'x' * (10 * 1024 * 1024 + 1))])

    def test_assigned_qc_users_upload_and_retest(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'qc.sqlite3', 0) as server, closing(sqlite3.connect(server.database)) as db:
                tokens = {}
                for name, team, modules in (
                    ('lead-qc', 'qc', 'qc,qc_assignment'), ('tester-qc', 'qc', 'qc'),
                    ('sampler-qc', 'qc', 'qc'), ('other', 'qa', 'qa'),
                ):
                    add_user(db, name, 'qc-test-password', profile=(name, team, 'Staff'), modules=modules)
                    tokens[name] = login(db, name, 'qc-test-password')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_qc(server.server_port, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_qc(self, port, tokens):
        base = f'http://127.0.0.1:{port}'

        def request(actor, path, *, files=(), **fields):
            token = tokens[actor]
            values = dict(csrf=fingerprint(token), **fields)
            headers = {'Cookie': f'erp_session={token}'}
            data = urlencode(values).encode() if fields else None
            if files:
                boundary = 'qc-multipart-test'
                parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                         for key, value in values.items()]
                parts.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="{name}"\r\n\r\n'.encode()
                             + payload + b'\r\n' for name, payload in files)
                data = b''.join(parts) + f'--{boundary}--\r\n'.encode()
                headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
            with urlopen(Request(base + path, data=data, headers=headers), timeout=10) as page:
                return page.url.removeprefix(base), page.read()

        markup = request('lead-qc', '/module/qc')[1].decode()
        self.assertIn('multiple', markup)
        self.assertIn('Người phụ trách lấy mẫu', markup)
        self.assertNotIn('Tiến độ (%)', markup)
        fields = dict(code='QC-TEST', sample='Mẫu thành phẩm', stage='Thành phẩm', standard='TCCS mẫu',
                      sampler='sampler-qc', tester='tester-qc')
        with self.assertRaises(HTTPError) as assign:
            request('tester-qc', '/records/qc', **fields)
        self.assertEqual(assign.exception.code, 403)
        payload = b'x' * (10 * 1024 * 1024)
        path, body = request('lead-qc', '/records/qc', **fields, files=(('sample.txt', payload), ('standard.pdf', b'%PDF-test')))
        page = body.decode()
        self.assertIn('Đang kiểm mẫu', page)
        self.assertIn('sample.txt', page)
        self.assertIn('standard.pdf', page)
        upload = re.search(r'href="(/qc-files/\d+)">sample.txt', page)[1]
        self.assertEqual(len(request('tester-qc', upload)[1]), len(payload))
        with self.assertRaises(HTTPError) as denied_download:
            request('other', upload)
        self.assertEqual(denied_download.exception.code, 403)
        with self.assertRaises(HTTPError) as denied_result:
            request('sampler-qc', path, action='result', revision='0', result='pass', conclusion='Đạt')
        self.assertEqual(denied_result.exception.code, 403)
        _, failure = request('tester-qc', path, action='result', revision='0', result='fail', conclusion='Rớt chỉ tiêu A',
                             files=(('failed.pdf', b'%PDF-fail'),))
        for text in ('Kiểm lại mẫu', 'Kiểm mẫu lần 2', 'Rớt chỉ tiêu A', 'failed.pdf'):
            self.assertIn(text, failure.decode())
        _, completed = request('tester-qc', path, action='result', revision='1', result='pass', conclusion='Mẫu đạt',
                               files=(('retest.pdf', b'%PDF-pass'),))
        for text in ('Đã hoàn tất', 'Lần 1 · Không đạt', 'Lần 2 · Đạt', 'retest.pdf'):
            self.assertIn(text, completed.decode())
