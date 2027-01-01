from contextlib import closing
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import create_server
from auth import add_user, fingerprint, login
from legal_documents import Access, save_legal_document


class AssistantTest(unittest.TestCase):
    def test_chat_with_search_and_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'assistant.sqlite'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                for username, permissions in [('allowed', 'assistant'), ('blocked', 'qa')]:
                    add_user(db, username, 'assistant-test-only', modules=permissions)
                allowed, blocked = [login(db, username, 'assistant-test-only') for username in ('allowed', 'blocked')]
                add_user(db, 'sales-helper', 'assistant-test-only', profile=('KD', 'sales', ''), modules='assistant,sales,tasks,crm')
                sales = login(db, 'sales-helper', 'assistant-test-only')
                manager = Access('allowed', frozenset({'factory'}), True)
                for title, sharing in [('GMP được xem', 'internal'), ('GMP hạn chế', 'restricted')]:
                    doc = save_legal_document(db, manager, None, dict(action='upload', section='factory',
                        category='GMP', title=title, sharing=sharing, drive_url='https://drive.google.com/file/d/example/view'), None)
                    save_legal_document(db, manager, doc, dict(action='approve', version=str(doc)), None)
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, allowed, blocked, sales)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, allowed, blocked, sales):
        def request(token, data=None, path='/module/assistant'):
            return urlopen(Request(f'http://127.0.0.1:{port}{path}', data=urlencode(data).encode() if data is not None else None,
                                   headers={'Cookie': f'erp_session={token}'}), timeout=8)

        data = {'mode': 'ai', 'question': 'Nguồn chính thức ở đâu?', 'search': '1', 'history': '["Câu hỏi cũ","Trả lời cũ"]'}
        def lookup(token, question):
            with request(token, dict(csrf=fingerprint(token), question=question)) as response:
                return json.dumps(json.load(response), ensure_ascii=False)

        frame = '/module/assistant/google'
        with patch.dict(os.environ, {'LG_GOOGLE_SEARCH_CX': 'invalid"><script>'}):
            with self.assertRaises(HTTPError) as offline:
                request(allowed, path=frame)
            self.assertEqual(offline.exception.code, 404)
            with request(allowed) as page:
                self.assertNotIn('data-google-inline', page.read().decode())
                self.assertNotIn('frame-src', page.headers['Content-Security-Policy'])
        with patch.dict(os.environ, {'LG_GOOGLE_SEARCH_CX': 'example-123:search'}):
            with request(allowed) as page:
                self.assertIn('data-google-inline', page.read().decode())
                policy = page.headers['Content-Security-Policy']
                self.assertIn("frame-src 'self'", policy)
                self.assertIn("script-src 'self';", policy)
                self.assertNotIn('google.com', policy)
            with request(allowed, path='/workplace/queue') as page:
                self.assertIn("frame-src 'self'", page.headers['Content-Security-Policy'])
            with self.assertRaises(HTTPError) as denied:
                request(blocked, path=frame)
            self.assertEqual(denied.exception.code, 403)
            with request(allowed, path=frame) as response:
                policy = response.headers['Content-Security-Policy']
                self.assertIn("frame-ancestors 'self'", policy)
                self.assertIn('sandbox allow-scripts', policy)
                self.assertNotIn('allow-same-origin', policy)
                self.assertNotIn('allow-top-navigation', policy)
                self.assertEqual(response.headers['Referrer-Policy'], 'no-referrer')
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                body = response.read().decode()
                self.assertIn('cse.js?cx=example-123:search', body)
                self.assertNotIn(fingerprint(allowed), body)
                self.assertNotIn('erp_session', body)
        with patch.dict(os.environ, {'OPENAI_API_KEY': '', 'LG_GOOGLE_SEARCH_CX': ''}):
            with request(allowed) as page:
                html = page.read().decode()
                self.assertNotIn('chatgpt.com', html)
                self.assertIn('id="assistant-chat-form"', html)
                self.assertIn('Google', html)
                self.assertNotIn('value="ai"', html)
                self.assertNotIn('id="assistant-launcher"', html)
            for path in ('/', '/workplace/queue', '/leave'):
                with self.subTest(path=path), request(allowed, path=path) as response:
                    page = response.read().decode()
                    self.assertEqual(page.count('id="assistant-launcher"'), 1)
                    self.assertEqual(page.count('id="assistant-quick"'), int(path == '/workplace/queue'))
                    self.assertNotIn('id="assistant-chat-form"', page)
                    self.assertNotIn('href="/quotations"', page)
                    self.assertNotIn('href="/records/legal-documents"', page)
                with request(blocked, path=path) as response:
                    page = response.read().decode()
                    self.assertNotIn('id="assistant-launcher"', page)
                    self.assertNotIn('id="assistant-quick"', page)
            with request(sales, path='/leave') as response:
                page = response.read().decode()
                for menu in ('desktop-navigation', 'erp-home-drawer-panel'):
                    links = page.split(f'class="{menu}"', 1)[1].split('</nav>', 1)[0]
                    self.assertIn('href="/quotations"', links)
                    self.assertIn('href="/records/legal-documents"', links)
            panel = '/module/assistant?panel=1'
            with request(allowed, path=panel) as response:
                fragment = json.load(response)['html']
                self.assertIn('id="assistant-chat-form"', fragment)
                self.assertIn(fingerprint(allowed), fragment)
                self.assertIn('id="assistant-minimize"', fragment)
                self.assertNotIn('<script', fragment)
                self.assertNotIn('value="ai"', fragment)
            with self.assertRaises(HTTPError) as denied:
                request(blocked, path=panel)
            self.assertEqual(denied.exception.code, 403)
            self.assertIn('/leave', lookup(allowed, 'Lam sao xin nghi phep?'))
            self.assertIn('/records/document-submissions', lookup(allowed, 'Trình ký ở đâu?'))
            self.assertIn('/records/training', lookup(allowed, 'Lịch đào tạo'))
            self.assertNotIn('/quotations', lookup(allowed, 'báo giá'))
            self.assertIn('/quotations/new', lookup(sales, 'Tạo yêu cầu báo giá'))
            results = lookup(sales, 'Tìm chứng nhận GMP')
            self.assertIn('GMP được xem', results)
            self.assertNotIn('GMP hạn chế', results)
            self.assertNotIn('drive.google.com', results)
            self.assertNotIn('GMP được xem', lookup(allowed, 'GMP'))
            with self.assertRaises(HTTPError) as rejected:
                request(blocked)
            self.assertEqual(rejected.exception.code, 403)
            with self.assertRaises(HTTPError) as cross_session:
                request(sales, dict(mode='check', csrf=fingerprint(allowed)))
            self.assertEqual(cross_session.exception.code, 403)
            with request(allowed, dict(mode='check', csrf=fingerprint(allowed))) as response:
                self.assertEqual(json.load(response), {'ok': True})
            with self.assertRaises(HTTPError) as missing:
                request(allowed, dict(data, csrf=fingerprint(allowed)))
            self.assertEqual(missing.exception.code, 503)
        fixture = {'output': [{'type': 'message', 'content': [{
            'text': 'Câu trả lời.', 'annotations': [
                {'type': 'url_citation', 'end_index': 11, 'url': 'https://example.com', 'title': 'Nguồn'},
                {'type': 'url_citation', 'end_index': 11, 'url': 'javascript:alert(1)'},
            ],
        }]}]}
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'fixture-key'}), patch(
            'assistant_chat.urlopen', return_value=BytesIO(json.dumps(fixture).encode()),
        ) as api:
            with request(allowed) as page:
                html = page.read().decode()
                self.assertIn('value="ai"', html)
                self.assertNotIn('fixture-key', html)
            self.assertIn('/leave', lookup(allowed, 'Tạo đơn nghỉ phép riêng tư'))
            with self.assertRaises(HTTPError) as unknown:
                request(allowed, dict(mode='google', question='test', csrf=fingerprint(allowed)))
            self.assertEqual(unknown.exception.code, 422)
            with self.assertRaises(HTTPError) as bad_csrf:
                request(allowed, dict(data, csrf='wrong'))
            self.assertEqual(bad_csrf.exception.code, 403)
            with self.assertRaises(HTTPError) as forbidden:
                request(blocked, dict(data, csrf=fingerprint(blocked)))
            self.assertEqual(forbidden.exception.code, 403)
            api.assert_not_called()
            with request(allowed, dict(data, csrf=fingerprint(allowed))) as response:
                self.assertEqual(json.load(response)['parts'][0]['citations'], [
                    {'end': 11, 'url': 'https://example.com', 'title': 'Nguồn'},
                ])
            payload = json.loads(api.call_args.args[0].data)
            self.assertNotIn('riêng tư', str(payload))
            self.assertNotIn('GMP được xem', str(payload))
            with request(sales) as page:
                self.assertNotIn('Câu hỏi cũ', page.read().decode())
            self.assertFalse(payload['store'])
            self.assertEqual(payload['tools'][0]['type'], 'web_search')
            self.assertEqual([entry['role'] for entry in payload['input']], ['user', 'assistant', 'user'])
