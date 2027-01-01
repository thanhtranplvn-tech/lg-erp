"""Exercise the private website bridge and CRM through the ERP's actual HTTP handler."""
from contextlib import ExitStack, closing
from datetime import datetime, timedelta
import hmac
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

from app import CRMHandler, create_server
from auth import add_user, fingerprint, login
import web_lead_intake as intake
from web_leads import SITES, URL


class QuietHandler(CRMHandler):
    def log_message(self, fmt, *args):
        pass


class WebLeadHttpTest(unittest.TestCase):
    def setUp(self):
        self.key = secrets.token_hex(32)
        self.now = datetime.fromisoformat('2027-01-04T09:00:00+07:00')
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, LG_CRM_WEBHOOK_SECRET=self.key, LG_CRM_WEBHOOK_SECRET_GIACONG=''))
        stack.enter_context(patch.object(intake, 'clock', lambda: self.now))
        directory = stack.enter_context(tempfile.TemporaryDirectory())
        self.server = stack.enter_context(create_server(Path(directory) / 'web.sqlite3', 0))
        self.server.RequestHandlerClass = QuietHandler
        self.db = stack.enter_context(closing(sqlite3.connect(self.server.database)))
        self.tokens = {}
        thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .05})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.payload = dict(site='lifegiftvietnam.com', event_id=str(uuid4()), submitted_at='2027-01-04T02:00:00Z',
                            form_id='12', form_name='Đề nghị tư vấn', lang='vi', name='Khách <thử>',
                            phone='0901234567', email='info@example.org', company='A & B', product='Viên nén',
                            country='', message='Đợt đầu 500 hộp', source='search', medium='organic', campaign='Tết',
                            landing_path='/tu-van', page_path='/lien-he', referrer='www.example.org')

    def request(self, path, expected, data=None, headers=None):
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=15)) as client:
            client.request('POST' if data is not None else 'GET', path, body=data, headers=headers or {})
            with client.getresponse() as response:
                body = response.read().decode()
                self.assertEqual(response.status, expected, path)
                if expected in (200, 303):
                    self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                if expected == 303:
                    return response.getheader('Location')
                if path in (intake.CHECK, intake.LEADS):
                    self.assertEqual(response.headers.get_content_type(), 'application/json')
                    if expected != 200:
                        self.assertEqual(json.loads(body), {})
                return body

    def webhook(self, payload, expected=200, *, path=intake.LEADS, delta=0, tamper=False, headers=None, key=None):
        data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
        timestamp = str(int(self.now.timestamp()) + delta)
        signing_key = self.key if key is None else key
        signature = hmac.digest(signing_key.encode(), timestamp.encode() + b'.' + data, 'sha256').hex()
        signed = {'Content-Type': 'application/json; charset=utf-8', 'X-LifeGift-Time': timestamp,
                  'X-LifeGift-Signature': signature}
        signed.update(headers or {})
        return json.loads(self.request(path, expected, data + b' ' if tamper else data, signed))

    def erp(self, actor, path=URL, expected=200, **fields):
        if actor not in self.tokens:
            team = 'qa' if actor == 'outside' else 'sales'
            job = 'Trưởng phòng Kinh doanh' if actor == 'manager' else 'Nhân viên'
            password = secrets.token_urlsafe(20)
            add_user(self.db, actor, password, profile=(actor, team, job), modules='tasks,crm')
            self.tokens[actor] = login(self.db, actor, password)
        token = self.tokens[actor]
        headers = {'Cookie': f'erp_session={token}', 'Content-Type': 'application/x-www-form-urlencoded'}
        data = urlencode({'csrf': fingerprint(token), **fields}).encode() if fields else None
        return self.request(path, expected, data, headers)

    def assert_empty(self):
        for table in ('web_leads', 'web_lead_events', 'web_lead_rotation', 'customers', 'opportunities'):
            self.assertEqual(0, self.db.execute(f'SELECT count(*) FROM {table}').fetchone()[0], table)

    def test_signed_connection_check_is_read_only_and_disabled_without_configuration(self):
        probe = {'site': self.payload['site']}
        with patch.dict(os.environ, LG_CRM_WEBHOOK_SECRET=''):
            self.webhook(probe, 503, path=intake.CHECK)
            self.webhook(self.payload, 503)
            self.assertIn('Chưa bật kết nối website', self.erp('manager'))
            self.assertNotIn('Chưa bật kết nối website', self.erp('alpha'))
        self.assertEqual(self.webhook(probe, path=intake.CHECK), {'ok': True})
        self.webhook(self.payload, 400, path=intake.CHECK)
        self.webhook(probe, 401, path=intake.CHECK, tamper=True)
        self.webhook(probe, 422)
        self.assert_empty()

    def test_invalid_delivery_is_rejected_without_persistence_or_customer_data_in_response(self):
        self.webhook(self.payload, 401, headers={'X-LifeGift-Signature': ''})
        self.webhook(self.payload, 401, tamper=True)
        for delta in (-301, 301):
            self.webhook(self.payload, 401, delta=delta)
        self.webhook(self.payload, 415, headers={'Content-Type': 'text/plain'})
        self.webhook(self.payload, 400, headers={'Content-Encoding': 'gzip'})
        self.webhook(b'x' * (intake.MAX_BYTES + 1), 413)
        self.webhook([], 400)
        self.webhook(dict(self.payload, site='other.example.org'), 400)
        for invalid in (b'{', b'{"site":"one","site":"two"}', b'\xff', dict(self.payload, form_id=12),
                        dict(self.payload, submitted_at='2026-01-01T01:00:00Z'), dict(self.payload, country='A\nB'),
                        dict(self.payload, message='x' * 10001), dict(self.payload, page_path='/form?private=example'),
                        dict(self.payload, phone='', email=''), dict(self.payload, extra='private')):
            self.webhook(invalid, 422)
        self.assert_empty()

    def test_each_site_needs_its_own_valid_key_and_shared_keys_disable_both(self):
        first, second = SITES
        other_key = secrets.token_hex(32)
        self.assertTrue(intake.configured())
        self.assertFalse(intake.configured(second))
        self.assertFalse(intake.configured('www.' + first))
        for invalid in ('', 'Z' * 64, 'b' * 63, 'a' * 64 + ' '):
            with patch.dict(os.environ, LG_CRM_WEBHOOK_SECRET_GIACONG=invalid):
                self.assertEqual(intake.configured_sites(), (first,))
                self.webhook({'site': second}, 401, path=intake.CHECK, key=invalid)
                self.webhook(dict(self.payload, site=second), 400)
                self.assertEqual(self.webhook({'site': first}, path=intake.CHECK), {'ok': True})
            with patch.dict(os.environ, LG_CRM_WEBHOOK_SECRET=invalid, LG_CRM_WEBHOOK_SECRET_GIACONG=other_key):
                self.assertFalse(intake.configured())
                self.assertTrue(intake.configured(second))
                self.assertEqual(intake.configured_sites(), (second,))
                self.webhook(self.payload, 401)
                self.assertEqual(self.webhook({'site': second}, path=intake.CHECK, key=other_key), {'ok': True})
        with patch.dict(os.environ, LG_CRM_WEBHOOK_SECRET_GIACONG=self.key):
            self.assertEqual(intake.configured_sites(), ())
            for site in SITES:
                self.assertFalse(intake.configured(site))
                self.webhook({'site': site}, 503, path=intake.CHECK)
                self.webhook(dict(self.payload, site=site), 503)
        self.assert_empty()

    def test_authenticated_site_must_match_signed_json_before_any_ingestion(self):
        first, second = SITES
        other_key = secrets.token_hex(32)
        with patch.dict(os.environ, LG_CRM_WEBHOOK_SECRET_GIACONG=other_key):
            self.assertEqual(intake.configured_sites(), SITES)
            for site, key, other in ((first, self.key, second), (second, other_key, first)):
                self.assertEqual(self.webhook({'site': site}, path=intake.CHECK, key=key), {'ok': True})
                self.webhook({'site': other}, 400, path=intake.CHECK, key=key)
                self.webhook(dict(self.payload, site=other), 400, key=key)
                self.webhook(dict(self.payload, site='www.' + site), 400, key=key)
                self.webhook(dict(self.payload, site=site), 401, key=key, tamper=True)
                self.webhook(dict(self.payload, site=site), 401, key=key, delta=-301)
            self.webhook(b'{', 401, key=secrets.token_hex(32))
            self.webhook(b'{', 422, key=other_key)
            self.webhook(f'{{"site":"{first}","site":"{second}"}}'.encode(), 422, key=other_key)
        self.assert_empty()

    def test_same_event_id_on_both_sites_is_delivered_once_per_source(self):
        first, second = SITES
        other_key = secrets.token_hex(32)
        other_payload = dict(self.payload, site=second, source='other campaign')
        ack = {'accepted': True, 'event_id': self.payload['event_id']}
        with patch.dict(os.environ, LG_CRM_WEBHOOK_SECRET_GIACONG=other_key):
            for _ in range(2):
                self.assertEqual(self.webhook(self.payload), ack)
                self.assertEqual(self.webhook(other_payload, key=other_key), ack)
            self.webhook(dict(other_payload, name='Thay đổi'), 422, key=other_key)
        self.assertEqual(self.db.execute('SELECT site,source,status FROM web_leads ORDER BY id').fetchall(),
                         [(first, 'search', 'review'), (second, 'other campaign', 'review')])
        self.assertEqual(self.db.execute('SELECT lead_id,action FROM web_lead_events ORDER BY id').fetchall(),
                         [(1, 'ingest'), (2, 'ingest')])
        self.assertEqual(self.db.execute('SELECT count(*) FROM customers').fetchone()[0], 0)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_ingestion_to_first_contact_and_crm_through_authenticated_routes(self):
        self.assertIn('/crm/web-leads', self.erp('alpha', '/crm'))
        self.assertNotIn('/crm/web-leads', self.erp('outside', '/crm'))
        self.erp('outside', expected=403)
        settings = dict(action='settings', revision='0', domestic_alpha='1', day_1='1', start='08:00', end='17:00')
        self.erp('alpha', URL + '?settings=1', 403)
        self.erp('alpha', expected=403, **settings)
        self.erp('manager', expected=403, csrf='wrong', **settings)
        form = self.erp('manager', URL + '?settings=1')
        self.assertIn('name="domestic_alpha"', form)
        self.assertIn('/web-leads.css?v=', form)
        self.assertEqual(self.erp('manager', expected=303, **settings), URL + '?settings=1&saved=1')
        self.erp('manager', expected=422, **settings)
        self.assertNotIn('website_lead', json.loads(self.erp('alpha', '/notifications/count')))
        ack = {'accepted': True, 'event_id': self.payload['event_id']}
        self.assertEqual(self.webhook(self.payload), ack)
        self.assertEqual(self.webhook(self.payload), ack)
        self.webhook(dict(self.payload, message='Nội dung khác'), 422)
        self.assertEqual(self.db.execute('SELECT id,status,owner FROM web_leads').fetchall(), [(1, 'pending', 'alpha')])
        self.assertEqual(self.db.execute('SELECT customer_id FROM web_leads').fetchall(), [(None,)])
        self.assertEqual(self.db.execute('SELECT count(*) FROM customers').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT action FROM web_lead_events').fetchall(), [('ingest',)])
        detail = URL + '?id=1'
        self.assertIn('Khách &lt;thử&gt;', self.erp('alpha'))
        pending = self.erp('alpha', detail)
        self.assertIn('Gợi ý cuộc gọi đầu', pending)
        self.assertIn('Trang ghi nhận nguồn</dt><dd>/tu-van', pending)
        self.assertIn('hộp thư riêng', pending)
        self.assertNotIn('/crm?q=KH-', pending)
        basic = ('Khách &lt;thử&gt;', self.payload['phone'], self.payload['email'])
        shared = self.erp('outside', '/crm')
        for value in basic:
            self.assertNotIn(value, shared)
        self.assertIn('1 chờ liên hệ', self.erp('alpha', '/workplace/queue'))
        self.assertIn(detail, self.erp('alpha', '/notifications'))
        notice = json.loads(self.erp('alpha', '/notifications/count'))
        self.assertEqual((notice['unread'], notice['website_lead']), (1, 1))
        self.erp('alpha', '/notifications', 303, action='read_all')
        self.assertIn(detail, self.erp('alpha', '/notifications'))
        self.assertNotIn('website_lead', json.loads(self.erp('manager', '/notifications/count')))
        self.now += timedelta(minutes=30)
        self.assertIn('Báo quản lý', self.erp('manager', '/notifications'))
        self.assertEqual(1, json.loads(self.erp('manager', '/notifications/count'))['website_lead'])
        self.assertNotIn('Khách &lt;thử&gt;', self.erp('other'))
        contact = dict(action='contact', id='1', note='Đã gọi <khách>')
        for who in ('other', 'outside'):
            self.erp(who, detail, 403)
            self.erp(who, expected=403, **contact)
            self.assertNotIn('website_lead', json.loads(self.erp(who, '/notifications/count')))
        self.erp('alpha', URL + '?id=bad', 404)
        self.erp('alpha', expected=403, csrf='', **contact)
        self.erp('alpha', expected=422, **dict(contact, note=''))
        convert = dict(action='convert', id='1', product='Sản phẩm thử', market='domestic', confirm_need='1')
        self.erp('alpha', expected=422, **convert)
        self.assertEqual(self.erp('alpha', expected=303, **contact), detail + '&saved=1')
        contacted = self.erp('alpha', detail)
        self.assertIn('Đã gọi &lt;khách&gt;', contacted)
        self.assertIn('người có quyền CRM sẽ thấy tên, số điện thoại, email của khách và sản phẩm', contacted)
        self.assertIn('name="confirm_need" value="1" required', contacted)
        omitted = {k: v for k, v in convert.items() if k != 'confirm_need'}
        for invalid in (omitted, dict(convert, confirm_need='on'), dict(convert, confirm_need='1 ')):
            retry = self.erp('alpha', expected=422, **invalid)
            self.assertIn('xác nhận nhu cầu và sản phẩm với khách trước khi tạo cơ hội', retry)
        bad_product = self.erp('alpha', expected=422, **dict(convert, product=''))
        self.assertNotRegex(bad_product, r'name="confirm_need"[^>]*\bchecked\b')
        self.assertEqual(self.db.execute('SELECT count(*) FROM customers').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM opportunities').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT status,customer_id FROM web_leads').fetchall(), [('contacted', None)])
        shared = self.erp('other', '/crm')
        for value in basic:
            self.assertNotIn(value, shared)
        for who in ('manager', 'alpha'):
            self.assertNotIn('website_lead', json.loads(self.erp(who, '/notifications/count')))
        self.assertEqual(self.erp('alpha', expected=303, **convert), detail + '&saved=1')
        self.erp('alpha', expected=422, **convert)
        converted = self.erp('alpha', detail)
        self.assertEqual(self.db.execute('SELECT id,owner FROM customers').fetchall(), [(1, 'alpha')])
        self.assertEqual(self.db.execute('SELECT customer_id,new_customer FROM web_leads').fetchall(), [(1, 1)])
        shared = self.erp('outside', '/crm')
        for value in (*basic, convert['product']):
            self.assertIn(value, shared)
        for value in (self.payload['message'], 'Đã gọi &lt;khách&gt;', self.payload['event_id']):
            self.assertNotIn(value, shared)
        self.erp('outside', detail, 403)
        self.erp('other', detail, 403)
        self.assertIn('/crm#opportunity-1', converted)
        self.assertIn('/quotations/new?opportunity=1', converted)
        self.assertIn('id="opportunity-1"', self.erp('alpha', '/crm'))
        self.assertIn('Sản phẩm thử', self.erp('alpha', '/quotations/new?opportunity=1'))
        self.assertEqual(1, self.db.execute('SELECT count(*) FROM opportunities').fetchone()[0])
        self.assertEqual(0, self.db.execute('SELECT count(*) FROM quotations').fetchone()[0])
        for who in ('alpha', 'outside'):
            self.erp(who, URL + '/report', 403)
        report = self.erp('manager', URL + '/report')
        self.assertIn('Cơ hội #1', report)
        self.assertIn(detail, report)
        self.assertNotIn('Doanh thu thuần', report)
        self.assertEqual([], self.db.execute('PRAGMA foreign_key_check').fetchall())
