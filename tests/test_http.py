import re
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, build_opener

from app import create_server, member_modules
from auth import add_user
from dashboard import MODULES


class CRMHTTPTest(unittest.TestCase):
    def test_legacy_quality_permission_follows_department(self):
        self.assertEqual(member_modules('crm,quality', 'qa'), {'crm', 'qa'})
        self.assertEqual(member_modules('quality', 'qc'), {'qc'})
        self.assertEqual(member_modules('quality', 'production'), {'qa', 'qc'})

    def test_create_customer_and_update_opportunity_through_http(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'test.sqlite3', 0) as server:
                with closing(sqlite3.connect(server.database)) as db:
                    add_user(db, 'admin', 'admin-test-password', 'admin')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_app(f'http://127.0.0.1:{server.server_port}')
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_app(self, url):
        def browser():
            return build_opener(HTTPCookieProcessor(CookieJar())).open

        def sign_in(open_page, username, password):
            with open_page(url + '/', timeout=5) as page:
                login_page = page.read().decode()
                self.assertIn('Đăng nhập ERP', login_page)
                self.assertNotIn('Tổng quan điều hành', login_page)
            nonce = re.search(r'name="csrf" value="([^"]+)"', login_page)[1]
            with open_page(url + '/login', urlencode(dict(username=username, password=password, csrf=nonce)).encode(), timeout=5) as page:
                self.assertIn('<h1>Tổng quan điều hành</h1>', page.read().decode())

        urlopen = browser()
        sign_in(urlopen, 'admin', 'admin-test-password')
        with urlopen(url + '/account', timeout=5) as page:
            csrf = re.search(r'name="csrf" value="([^"]+)"', page.read().decode())[1]
        profile = dict(full_name='Nguyễn Tùng Lâm', department='qa', position='Trưởng Phòng QA')
        qc_profile = dict(full_name='Nhân viên QC', department='qc', position='Kiểm nghiệm viên')
        data = urlencode(dict(username='member', password='member-test-password', csrf=csrf, allow_qc='1', **qc_profile)).encode()
        with urlopen(url + '/account/members', data, timeout=5) as page:
            self.assertEqual(page.status, 201)
        member = browser()
        sign_in(member, 'member', 'member-test-password')
        with member(url + '/module/qc', timeout=5) as page:
            self.assertIn('QC-048', page.read().decode())
        with self.assertRaises(HTTPError) as blocked:
            member(url + '/module/qa', timeout=5)
        self.assertEqual(blocked.exception.code, 403)
        with member(url + '/account', timeout=5) as page:
            account = page.read().decode()
        self.assertNotIn('Tạo thành viên', account)
        member_csrf = re.search(r'name="csrf" value="([^"]+)"', account)[1]
        with self.assertRaises(HTTPError) as forbidden:
            member(url + '/account/members', urlencode(dict(username='other', password='other-test-password', csrf=member_csrf)).encode(), timeout=5)
        self.assertEqual(forbidden.exception.code, 403)
        employee = browser()
        with employee(url + '/register', timeout=5) as page:
            registration = page.read().decode()
        nonce = re.search(r'name="csrf" value="([^"]+)"', registration)[1]
        with employee(url + '/login', timeout=5) as page:
            page.read()
        fields = dict(username='employee', password='employee-test-password', csrf=nonce, intent='register', role='admin', allow_finance='1', **profile)
        with self.assertRaises(HTTPError) as expired:
            browser()(url + '/login', urlencode(fields).encode(), timeout=5)
        self.assertEqual(expired.exception.code, 422)
        self.assertIn('Biểu mẫu đã hết hạn', expired.exception.read().decode())
        with employee(url + '/login', urlencode(fields).encode(), timeout=5) as page:
            self.assertIn('chờ quản trị viên duyệt', page.read().decode())
        with employee(url + '/login', timeout=5) as page:
            pending_nonce = re.search(r'name="csrf" value="([^"]+)"', page.read().decode())[1]
        credentials = urlencode(dict(username='employee', password='employee-test-password', csrf=pending_nonce)).encode()
        with employee(url + '/login', credentials, timeout=5) as page:
            pending = page.read().decode()
            self.assertIn('Tài khoản đang chờ quản trị viên duyệt', pending)
            self.assertNotIn('Tổng quan điều hành', pending)
            self.assertNotIn('erp_session=', page.headers.get('Set-Cookie', ''))
        with urlopen(url + '/account/approve', timeout=5) as page:
            panel = page.read().decode()
            self.assertIn('employee', panel)
            self.assertIn('Nguyễn Tùng Lâm · Phòng QA · Trưởng Phòng QA', panel)
        with urlopen(url + '/module/hr', timeout=5) as page:
            directory = page.read().decode()
            self.assertIn('Nhân viên QC', directory)
            self.assertNotIn('Nguyễn Tùng Lâm', directory)
        with self.assertRaises(HTTPError) as forbidden:
            member(url + '/account/approve', urlencode(dict(username='employee', csrf=member_csrf)).encode(), timeout=5)
        self.assertEqual(forbidden.exception.code, 403)
        with member(url + '/logout', urlencode(dict(csrf=member_csrf)).encode(), timeout=5) as page:
            self.assertIn('Đăng nhập ERP', page.read().decode())
        approval = urlencode(dict(username='employee', csrf=csrf, allow_qa='1', **profile)).encode()
        with urlopen(url + '/account/approve', approval, timeout=5) as page:
            self.assertIn('Đã kích hoạt', page.read().decode())
        sign_in(employee, 'employee', 'employee-test-password')
        with employee(url + '/account', timeout=5) as page:
            self.assertNotIn('Tạo thành viên', page.read().decode())
        with employee(url + '/module/qa', timeout=5) as page:
            self.assertIn('QA-026', page.read().decode())
        for path in ('/crm', '/module/finance', '/account/approve', '/module/qc', '/module/hr'):
            with self.assertRaises(HTTPError) as blocked:
                employee(url + path, timeout=5)
            self.assertEqual(blocked.exception.code, 403)
        filters = urlencode(dict(department='qa', q='nguyen tung lam'))
        with urlopen(url + '/module/hr?' + filters, timeout=5) as page:
            directory = page.read().decode()
            self.assertIn('Nguyễn Tùng Lâm', directory)
            self.assertIn('Trưởng Phòng QA', directory)
            self.assertNotIn('Nhân viên QC', directory)
        with employee(url + '/', timeout=5) as page:
            dashboard = page.read().decode()
            self.assertNotIn('href="/crm', dashboard)
            self.assertIn('href="/module/qa', dashboard)
            self.assertNotIn('href="/module/qc', dashboard)
        change = urlencode(dict(username='employee', csrf=csrf, allow_crm='1', **profile)).encode()
        with urlopen(url + '/account/edit', change, timeout=5) as page:
            self.assertIn('Đã lưu thông tin và quyền', page.read().decode())
        with employee(url + '/crm', timeout=5) as page:
            self.assertEqual(page.status, 200)
        with self.assertRaises(HTTPError) as revoked:
            employee(url + '/module/qa', timeout=5)
        self.assertEqual(revoked.exception.code, 403)
        with urlopen(url, timeout=5) as page:
            dashboard = page.read().decode()
            self.assertIn('<h1>Tổng quan điều hành</h1>', dashboard)
            self.assertIn('aria-label="Các bước đơn gia công"', dashboard)
            self.assertIn('Phân hệ theo phòng ban', dashboard)
            self.assertIn('BOD – Ban Tổng giám đốc', dashboard)
            self.assertIn('Phòng KHVT – Kho', dashboard)
            self.assertIn('Việc cần xử lý', dashboard)
            self.assertIn('href="/module/design"', dashboard)
            self.assertIn('aria-label="Nghiên cứu, sản xuất và kiểm nghiệm"', dashboard)
        with urlopen(url + '/life-gift-logo.jpg', timeout=5) as logo:
            self.assertEqual(logo.headers.get_content_type(), 'image/jpeg')
            self.assertTrue(logo.read(2).startswith(b'\xff\xd8'))
        for key, (title, _, _, _) in MODULES.items():
            if key != 'crm':
                with urlopen(url + '/module/' + key, timeout=5) as page:
                    self.assertIn('<h1>' + title + '</h1>', page.read().decode())
        query = urlencode({'status': 'Chờ duyệt'})
        with urlopen(url + '/module/production?' + query, timeout=5) as page:
            content = page.read().decode()
            self.assertIn('LSX-027', content)
            self.assertNotIn('LSX-026', content)
        with urlopen(url + '/crm', timeout=5) as page:
            content = page.read().decode()
        csrf = re.search(r'name="csrf" value="([^"]+)"', content)[1]

        def submit(path, **fields):
            data = urlencode(fields).encode()
            with urlopen(url + path, data, timeout=5) as page:
                return page.read().decode()

        with self.assertRaises(HTTPError) as forbidden:
            submit('/customers', name='No token', email='no@example.com')
        self.assertEqual(forbidden.exception.code, 403)
        content = submit('/customers', csrf=csrf, name='Khách & Mẫu', email='demo@example.com', address='12 A & B')
        self.assertIn('KH-000001', content)
        self.assertIn('Khách &amp; Mẫu', content)
        self.assertIn('Địa chỉ: 12 A &amp; B', content)
        submit('/opportunities', csrf=csrf, customer='1', product='Mẫu A', market='export', order_type='repeat', stage='new')
        with self.assertRaises(HTTPError) as invalid:
            submit('/opportunities/stage', csrf=csrf, id='1', stage='paused')
        self.assertEqual(invalid.exception.code, 422)
        content = submit('/opportunities/stage', csrf=csrf, id='1', stage='paused', follow_up='2027-01-01')
        self.assertIn('Mẫu A', content)
        self.assertIn('class="badge">Tạm dừng', content)
