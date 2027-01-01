from datetime import datetime, timedelta
import sqlite3
import unittest
from uuid import uuid4

import auth
import crm
import web_leads as leads
import web_lead_views as views


NOW = datetime.fromisoformat('2027-01-04T09:00:00+07:00')


class WebLeadViewsTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        auth.initialize_auth(self.db)
        crm.initialize(self.db)
        leads.initialize(self.db)
        with self.db:
            self.db.executemany(
                """INSERT INTO users(username,full_name,position,role,password_hash,department,modules)
                   VALUES(?,?,?,'member','','sales','crm')""",
                [('lead', 'Quản lý', 'Trưởng phòng'), ('an', 'An & Co', 'NVKD'), ('binh', 'Bình', 'NVKD')])

    def configure(self):
        settings = dict(action='settings', revision='0', domestic_an='1', export_binh='1',
                        day_1='1', start='08:00', end='17:00')
        leads.act(self.db, 'manager', 'lead', settings, NOW)

    def receive(self, **fields):
        payload = dict.fromkeys(leads.FIELDS, '')
        payload.update(site='lifegiftvietnam.com', submitted_at='2027-01-04T02:00:00Z',
                       event_id=str(uuid4()), name='Đức <Anh>', phone='0901 234 567', email='an@example.org',
                       lang='vi', product='Thảo mộc', message='Xin giá <script>', source='website',
                       campaign='Xuân & Tết', page_path='/lien-he')
        payload.update(fields)
        return leads.ingest(self.db, payload, NOW)

    def page(self, query=None, who='lead', **kwargs):
        role = 'manager' if who == 'lead' else 'sales'
        return views.page(self.db, role, who, NOW, 'csrf&', query or {}, **kwargs)

    def test_empty_and_forbidden_states_do_not_require_inbox_access(self):
        self.assertIn('Chưa có yêu cầu', self.page())
        self.assertEqual('', views.desk(None, '', 'outsider', NOW))
        self.assertEqual('', views.notifications(None, '', 'outsider', NOW))
        self.assertEqual((0, 0), views.notice_summary(None, '', 'outsider', NOW))
        with self.assertRaises(PermissionError):
            views.page(None, '', 'outsider', NOW, '', {})
        with self.assertRaises(PermissionError):
            self.page({'settings': ['1']}, 'an')
        with self.assertRaises(LookupError):
            self.page({'id': ['9' * 5000]})

    def test_routing_is_manager_only_and_retry_preserves_values_without_overwriting_new_settings(self):
        listing = self.page()
        self.assertIn('/crm/web-leads?settings=1', listing)
        self.assertIn('/crm/web-leads/report', listing)
        own = self.page(who='an')
        for value in ('?settings=1', '/report', 'name="owner"', 'Bình'):
            self.assertNotIn(value, own)
        settings = self.page({'settings': ['1']})
        self.assertIn('Khách mới chỉ xuất hiện trong CRM khi tạo cơ hội', settings)
        self.assertIn('name="day_7" value="1" checked', settings)
        self.assertIn('name="revision" value="0"', settings)
        self.assertIn('name="csrf" value="csrf&amp;"', settings)
        self.assertIn('An &amp; Co', settings)
        retry = dict(action='settings', revision='0', export_an='1', start='09:12', end='07:00', day_2='1')
        invalid = self.page(error='Giờ <sai>', draft=retry)
        self.assertIn('Giờ &lt;sai&gt;', invalid)
        self.assertIn('name="export_an" value="1" checked', invalid)
        self.assertIn('name="day_2" value="1" checked', invalid)
        self.assertNotIn('name="day_7" value="1" checked', invalid)
        self.assertIn('value="09:12"', invalid)
        self.configure()
        stale = self.page(error='Đã thay đổi', draft=retry)
        self.assertNotIn('name="export_an" value="1" checked', stale)
        self.assertIn('name="domestic_an" value="1" checked', stale)
        self.assertIn('name="revision" value="1"', stale)

    def test_review_priorities_and_action_forms(self):
        raw = self.receive(phone='bad" onclick="x', email='bad@ex.org?bcc=other@ex.org',
                           page_path='javascript:alert(1)', message='<img src=x>')
        reroute = self.receive()
        self.assertNotIn('Đức', self.page(who='an'))
        review = self.page({'id': [str(raw)]})
        self.assertIn('value="recheck"', review)
        self.assertNotIn('value="assign"', review)
        self.assertNotIn('href="javascript:', review)
        self.assertNotIn('href="tel:', review)
        self.assertNotIn('href="mailto:', review)
        self.assertNotIn('<img src', review)
        self.assertNotIn(' onclick="', review)
        assign = self.page({'id': [str(reroute)]})
        self.assertIn('value="assign"', assign)
        self.assertIn('name="owner"', assign)
        self.assertIn('Phân công yêu cầu', assign)
        self.assertNotIn('Tạo khách và phân công', assign)
        self.assertNotIn('Có thể tạo khách mới', assign)
        self.assertNotIn('value="contact"', assign)
        self.assertEqual((2, reroute), views.notice_summary(self.db, 'manager', 'lead', NOW))
        self.assertIn('2 chờ rà soát', views.desk(self.db, 'manager', 'lead', NOW))

    def test_search_pagination_and_navigation_use_scoped_records(self):
        self.configure()
        with self.db:
            self.db.execute("INSERT INTO customers(name,phone,owner) VALUES('Khách hiện có','0901234567','an')")
        first = self.receive()
        self.receive(name='Riêng quốc tế', lang='en', phone='0123456789', email='other@example.org')
        with self.assertRaises(PermissionError):
            self.page({'id': [str(first)]}, 'binh')
        self.assertNotIn('Riêng quốc tế', self.page(who='an'))
        self.assertNotIn('Đức', self.page({'market': ['export']}))
        self.assertNotIn('Riêng quốc tế', self.page({'owner': ['an']}))
        self.assertNotIn('Riêng quốc tế', self.page({'q': ['duc']}))
        for key in ('duc', 'thao moc', 'WEb-000001', 'xuan & tet'):
            self.assertIn('Đức &lt;Anh&gt;', self.page({'q': [key]}))
        self.assertNotIn('onfocus="', self.page({'q': ['" onfocus="bad']}))
        for _ in range(views.PAGE_SIZE):
            self.receive()
        filtered = dict(q=['duc'], status=['pending'], page=['2'], owner=['an'])
        page = self.page(filtered)
        self.assertIn('Trang 2/2', page)
        self.assertIn('Trang trước', page)
        self.assertEqual(1, page.count('class="wl-row"'))
        self.assertIn(f'?id={first}&amp;q=duc', page)
        detail = self.page(dict(filtered, id=[str(first)]))
        self.assertIn('q=duc&amp;status=pending&amp;owner=an&amp;page=2', detail)
        self.assertIn(f'Yêu cầu khác của khách ({views.PAGE_SIZE})', detail)
        self.assertIn('Không có yêu cầu phù hợp', self.page(dict(status=['converted'])))

    def test_site_filter_search_and_navigation_keep_owner_scope(self):
        self.configure()
        first, second = leads.SITES
        self.receive(name='Khách thứ nhất')
        mine = self.receive(site=second, name='Khách thứ hai')
        other = self.receive(site=second, name='Khách riêng', lang='en', phone='0123456789', email='other@example.org')
        own = self.page(who='an')
        for site in leads.SITES:
            self.assertIn(f'<small>{site}</small>', own)
        for query in ({'q': ['GIACONGTHUC']}, {'q': [second]}, {'site': [second]}):
            filtered = self.page(query, 'an')
            self.assertIn('Tất cả · 1', filtered)
            self.assertIn('Khách thứ hai', filtered)
            self.assertNotIn('Khách thứ nhất', filtered)
            self.assertNotIn('Khách riêng', filtered)
        self.assertIn(f'<option value="{second}" selected>', filtered)
        self.assertIn(f'?id={mine}&amp;site={second}', filtered)
        self.assertIn(f'?status=unanswered&amp;site={second}', filtered)
        self.assertIn('Tất cả · 2', self.page(dict(site=[second])))
        self.assertIn('Không có yêu cầu phù hợp', self.page(dict(site=[first], q=[second]), 'an'))
        self.assertNotIn('<script>', self.page(dict(site=['<script>']), 'an'))
        detail = self.page(dict(id=[str(mine)], site=[second]), 'an')
        self.assertIn(f'?site={second}">← Hộp thư', detail)
        self.assertIn(f'Chờ liên hệ · {second}', detail)
        self.assertIn(f'Chờ liên hệ · {first}', detail)
        with self.assertRaises(PermissionError):
            self.page(dict(id=[str(other)], site=[second]), 'an')

    def test_configuration_distinguishes_keys_from_deliveries_and_is_manager_only(self):
        first, second = leads.SITES
        for query in ({}, {'settings': ['1']}):
            partial = self.page(query, connected=(first, 'ignored-value'))
            self.assertIn(f'{first} · <strong>đã có khóa</strong>', partial)
            self.assertIn(f'{second} · <strong>chưa có khóa</strong>', partial)
            self.assertIn('Khóa chỉ cho biết cấu hình phía ERP', partial)
            self.assertNotIn('ignored-value', partial)
            self.assertEqual(2, self.page(query, connected=leads.SITES).count('đã có khóa'))
            self.assertEqual(2, self.page(query, connected=()).count('chưa có khóa'))
        self.assertIn('Chưa có yêu cầu', self.page(connected=leads.SITES))
        self.assertIn('Chưa bật kết nối website', self.page(connected=()))
        self.assertNotIn('có khóa', self.page(who='an', connected=(first,)))

    def test_existing_crm_owner_and_private_prospect_have_distinct_disclosures(self):
        self.configure()
        with self.db:
            self.db.execute("INSERT INTO customers(name,phone,owner) VALUES('Hồ sơ CRM','0901234567','binh')")
        identity = self.receive()
        query = dict(id=[str(identity)])
        with self.assertRaises(PermissionError):
            self.page(query, 'an')
        existing = self.page(query, 'binh')
        self.assertIn('Đã có trong CRM · KH-000001 · Hồ sơ CRM', existing)
        self.assertNotIn('hộp thư riêng', existing)
        leads.act(self.db, 'sales', 'binh', dict(action='contact', id=str(identity), note='Đã gọi'), NOW)
        form = self.page(query, 'binh')
        self.assertIn('Thông tin khách hiện tại giữ nguyên', form)
        self.assertIn('name="confirm_need" value="1" required', form)
        self.assertNotIn('CRM sẽ thấy tên, số điện thoại', form)
        private = self.receive(phone='0901234568', email='other@example.org')
        private_query = dict(id=[str(private)])
        manager = self.page(private_query)
        self.assertIn('value="assign"', manager)
        self.assertIn('value="recheck"', manager)
        self.assertIn('hộp thư riêng', manager)
        leads.act(self.db, 'sales', 'an', dict(action='close', id=str(private), note='Dừng tư vấn'), NOW)
        self.assertIn('chưa được liên kết với CRM', self.page(private_query, 'an'))
        self.assertEqual(1, self.db.execute('SELECT count(*) FROM customers').fetchone()[0])

    def test_owner_guidance_and_manager_connection_banner_do_not_change_state(self):
        self.configure()
        identity = self.receive()
        query = dict(id=[str(identity)])
        rows_changed = self.db.total_changes
        self.assertIn('Chưa bật kết nối website', self.page(connected=False))
        self.assertNotIn('Chưa bật kết nối website', self.page(connected=True))
        own = self.page(query, 'an', connected=False)
        self.assertNotIn('Chưa bật kết nối website', own)
        self.assertIn('<details class="wl-coaching"><summary>Gợi ý cuộc gọi đầu</summary>', own)
        self.assertIn('R&amp;D', own)
        self.assertIn('giờ hẹn trao đổi tiếp', own)
        self.assertNotIn('Gợi ý cuộc gọi đầu', self.page(query))
        self.assertEqual(rows_changed, self.db.total_changes)
        leads.act(self.db, 'sales', 'an', dict(action='contact', id=str(identity), note='Đã gọi'), NOW)
        self.assertNotIn('Gợi ý cuộc gọi đầu', self.page(query, 'an'))
        self.assertIn('Chỉ tạo cơ hội', self.page(query, 'an'))
        with self.db:
            self.db.execute("UPDATE users SET active=0 WHERE username='an'")
        self.assertIn('WEB-000001', self.page(dict(status=['review'])))
        self.assertNotIn('WEB-000001', self.page(dict(status=['unanswered'])))
        self.assertNotIn('WEB-000001', self.page(dict(status=['alerts'])))
        self.assertEqual((0, 0), views.notice_summary(self.db, 'manager', 'lead', NOW))

    def test_reminders_and_controls_stop_on_first_contact_and_links_follow_permissions(self):
        self.configure()
        identity = self.receive()
        owner = self.db, 'sales', 'an'
        manager = self.db, 'manager', 'lead'
        query = dict(id=[str(identity)])
        self.assertEqual((1, identity), views.notice_summary(*owner, NOW))
        self.assertEqual((0, 0), views.notice_summary(*manager, NOW + timedelta(minutes=29)))
        self.assertEqual((1, identity), views.notice_summary(*manager, NOW + timedelta(minutes=30)))
        self.assertIn('Nhắc liên hệ', views.notifications(*owner, NOW + timedelta(minutes=15)))
        urgent = NOW + timedelta(hours=2)
        notice = views.notifications(*manager, urgent)
        self.assertIn(f'/crm/web-leads?id={identity}', notice)
        self.assertIn('Ưu tiên khẩn', notice)
        self.assertNotIn('Đức', notice)
        self.assertNotIn('example.org', notice)
        self.assertIn('1 ưu tiên khẩn', views.desk(*manager, urgent))
        self.assertNotIn('Đức', self.page(dict(status=['alerts'])))
        detail = self.page(query, 'an')
        self.assertIn('href="tel:0901234567"', detail)
        self.assertIn('href="mailto:an@example.org"', detail)
        self.assertIn('08:00–17:00', detail)
        self.assertIn('Trang ghi nhận nguồn', detail)
        self.assertNotIn('Trang đầu tiên', detail)
        self.assertIn('hộp thư riêng', detail)
        self.assertNotIn('Đối chiếu trong CRM', detail)
        self.assertNotIn('/crm?q=KH-', detail)
        self.assertIn('Xin giá &lt;script&gt;', detail)
        self.assertIn('value="contact"', detail)
        self.assertNotIn('value="convert"', detail)
        self.assertNotIn('name="confirm_need"', detail)
        self.assertNotIn('value="assign"', detail)
        self.assertEqual(detail.count('method="post"'), detail.count('name="csrf" value="csrf&amp;"'))
        fields = dict(action='contact', id=str(identity), note='</textarea><b>Thử</b>')
        retry = self.page(who='an', error='Cần kiểm tra', draft=fields)
        self.assertEqual(1, retry.count('&lt;/textarea&gt;'))
        leads.act(*owner, fields, urgent)
        self.assertEqual((0, 0), views.notice_summary(*manager, urgent))
        self.assertEqual('', views.notifications(*owner, urgent))
        contacted = self.page(query, 'an')
        self.assertIn('value="convert"', contacted)
        self.assertIn('type="checkbox" name="confirm_need" value="1" required', contacted)
        self.assertIn('Tôi đã xác nhận nhu cầu và sản phẩm với khách', contacted)
        self.assertNotIn(' checked', contacted)
        self.assertIn('người có quyền CRM sẽ thấy tên, số điện thoại, email của khách và sản phẩm', contacted)
        self.assertEqual(0, self.db.execute('SELECT count(*) FROM customers').fetchone()[0])
        self.assertNotIn('value="contact"', contacted)
        self.assertIn('Liên hệ sau 120 phút', contacted)
        leads.act(*owner, dict(action='convert', id=str(identity), product='Sản phẩm',
                               market='domestic', confirm_need='1'), urgent)
        converted = self.page(query, 'an')
        self.assertIn('Khi bàn giao để báo giá', converted)
        self.assertNotIn('hộp thư riêng', converted)
        self.assertNotIn('CRM sẽ thấy tên, số điện thoại', converted)
        self.assertNotIn('Chỉ tạo cơ hội', converted)
        self.assertIn('/crm?q=KH-000001#customer-1', converted)
        self.assertIn('/crm#opportunity-1', converted)
        self.assertNotIn('method="post"', converted)
        self.assertNotIn('name="confirm_need"', converted)
        self.assertNotIn('/quotations/', converted)
        self.assertIn('/quotations/new?opportunity=1', self.page(query, 'an', linked_quotes={}))
        existing = self.page(query, 'an', linked_quotes={1: 9})
        self.assertNotIn('/quotations/new', existing)
        self.assertIn('/quotations/9', existing)
