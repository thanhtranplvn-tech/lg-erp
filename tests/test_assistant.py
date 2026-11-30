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


class AssistantTest(unittest.TestCase):
    def test_chat_with_search_and_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'assistant.sqlite'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                for username, permissions in [('allowed', 'assistant'), ('blocked', 'qa')]:
                    add_user(db, username, 'assistant-test-only', modules=permissions)
                allowed, blocked = [login(db, username, 'assistant-test-only') for username in ('allowed', 'blocked')]
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, allowed, blocked)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, allowed, blocked):
        url = f'http://127.0.0.1:{port}/module/assistant'

        def request(token, data=None):
            return urlopen(Request(url, data=urlencode(data).encode() if data is not None else None,
                                   headers={'Cookie': f'erp_session={token}'}), timeout=8)

        data = {'question': 'Nguồn chính thức ở đâu?', 'search': '1', 'history': '["Câu hỏi cũ","Trả lời cũ"]'}
        with patch.dict(os.environ, {'OPENAI_API_KEY': ''}):
            with request(allowed) as page:
                self.assertIn(b'https://chatgpt.com/', page.read())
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
                self.assertIn(b'id="assistant-chat-form"', page.read())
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
            self.assertFalse(payload['store'])
            self.assertEqual(payload['tools'][0]['type'], 'web_search')
            self.assertEqual([entry['role'] for entry in payload['input']], ['user', 'assistant', 'user'])
