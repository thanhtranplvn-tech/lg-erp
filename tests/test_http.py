import json
import re
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from contextlib import closing
from pathlib import Path
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener

from app import EXTRA_PERMISSIONS, create_server, member_modules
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

        def sign_in(open_page, username, password, heading):
            with open_page(url + '/', timeout=5) as page:
                login_page = page.read().decode()
                self.assertIn('Đăng nhập ERP', login_page)
                self.assertIn('Kết nối sức mạnh nội sinh', login_page)
                self.assertNotIn('Tổng quan điều hành', login_page)
            nonce = re.search(r'name="csrf" value="([^"]+)"', login_page)[1]
            with open_page(url + '/login', urlencode(dict(username=username, password=password, csrf=nonce)).encode(), timeout=5) as page:
                self.assertIn(f'<h1>{heading}</h1>', page.read().decode())

        urlopen = browser()
        with urlopen(url + '/login', timeout=5) as page:
            nonce = re.search(r'name="csrf" value="([^"]+)"', page.read().decode())[1]
        with patch('app.login', side_effect=sqlite3.OperationalError('database or disk is full')):
            with self.assertRaises(HTTPError) as response:
                urlopen(url + '/login', urlencode(dict(csrf=nonce)).encode(), timeout=5)
            with response.exception as page:
                self.assertEqual(page.code, 503)
                self.assertIn('chưa thể tạo phiên đăng nhập', page.read().decode())
                self.assertNotIn('erp_session=', page.headers.get('Set-Cookie', ''))
        sign_in(urlopen, 'admin', 'admin-test-password', 'Tổng quan điều hành')
        with urlopen(url + '/account', timeout=5) as page:
            csrf = re.search(r'name="csrf" value="([^"]+)"', page.read().decode())[1]
        profile = dict(full_name='Nguyễn Tùng Lâm', department='qa', position='Trưởng Phòng QA')
        qc_profile = dict(full_name='Nhân viên QC', department='qc', position='Kiểm nghiệm viên')
        data = urlencode(dict(username='member', password='member-test-password', csrf=csrf, allow_qc='1', **qc_profile)).encode()
        with urlopen(url + '/account/members', data, timeout=5) as page:
            self.assertEqual(page.status, 201)
        member = browser()
        sign_in(member, 'member', 'member-test-password', 'Việc của tôi')
        with member(url + '/module/qc', timeout=5) as page:
            self.assertIn('QC-048', page.read().decode())
        with self.assertRaises(HTTPError) as blocked:
            member(url + '/module/qa', timeout=5)
        self.assertEqual(blocked.exception.code, 403)
        with member(url + '/account', timeout=5) as page:
            account = page.read().decode()
        self.assertNotIn('Tạo thành viên', account)
        self.assertNotIn('Quyền quản lý và phê duyệt', account)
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
            self.assertIn('<strong>Nguyễn Tùng Lâm</strong><span>Phòng QA · Trưởng Phòng QA', panel)
        pending_form = re.search(r'<form method="post" action="/account/approve">(.*?)</form>', panel, re.S)[1]
        self.assertIn('Phân hệ theo phòng ban', pending_form)
        self.assertIn('Quyền quản lý và phê duyệt', pending_form)
        self.assertIn('Quyền phối hợp theo phân công', pending_form)
        self.assertIn('Gợi ý tick QA – Đảm bảo chất lượng · Công việc &amp; thông báo', pending_form)
        self.assertRegex(pending_form, r'permission-suggested" data-departments="qa">\s*<input[^>]+name="allow_qa"')
        self.assertNotRegex(pending_form, r'<input[^>]+type="checkbox"[^>]+checked')
        self.assertCountEqual(re.findall(r'name="allow_([^"]+)"', pending_form), (*MODULES, *EXTRA_PERMISSIONS))
        with urlopen(url + '/module/hr', timeout=5) as page:
            directory = page.read().decode()
            self.assertNotIn('Nhân viên QC', directory)
            self.assertNotIn('class="hr-person"', directory)
            self.assertIn('href="/module/hr?department=all#hr-directory"', directory)
        with urlopen(url + '/module/hr?department=all', timeout=5) as page:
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
            panel = page.read().decode()
            self.assertIn('Đã kích hoạt', panel)
            self.assertEqual(re.findall(r'name="allow_qa" value="1" checked', panel), ['name="allow_qa" value="1" checked'])
        sign_in(employee, 'employee', 'employee-test-password', 'Tổng quan phòng')
        with employee(url + '/account', timeout=5) as page:
            self.assertNotIn('Tạo thành viên', page.read().decode())
        with employee(url + '/module/qa', timeout=5) as page:
            module = page.read().decode()
            self.assertIn('QA-026', module)
            self.assertIn('href="/departments#department-qa"', module)
        with employee(url + '/departments', timeout=5) as page:
            directory = page.read().decode()
            self.assertIn('id="department-qa"', directory)
            self.assertIn('href="/module/qa"', directory)
            self.assertNotIn('id="department-qc"', directory)
            self.assertNotIn('href="/module/qc"', directory)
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
        member_filters = urlencode({'view': 'active', 'q': 'Nguyễn Tùng Lâm', 'department': 'qa'})
        with urlopen(url + '/account/approve?' + member_filters, timeout=5) as page:
            edit_form = re.search(r'<form method="post" action="/account/edit">(.*?)</form>',
                                  page.read().decode(), re.S)[1]
        change = urlencode(dict(username='employee', csrf=csrf, allow_crm='1',
                                return_q='Nguyễn Tùng Lâm', return_department='qa', **profile)).encode()
        with urlopen(url + '/account/edit', change, timeout=5) as page:
            destination = urlsplit(page.url)
            self.assertEqual(destination.path, '/account/approve')
            self.assertEqual(parse_qs(destination.query), {
                'view': ['active'], 'saved': ['1'], 'q': ['Nguyễn Tùng Lâm'], 'department': ['qa'],
            })
            saved_directory = page.read().decode()
        self.assertIn('Đã lưu thông tin và quyền', saved_directory)
        self.assertIn('<details><summary><strong>Nguyễn Tùng Lâm</strong>', saved_directory)
        self.assertIn('name="return_q" value="Nguyễn Tùng Lâm"', edit_form)
        self.assertIn('name="return_department" value="qa"', edit_form)
        with employee(url + '/crm', timeout=5) as page:
            self.assertEqual(page.status, 200)
        with self.assertRaises(HTTPError) as revoked:
            employee(url + '/module/qa', timeout=5)
        self.assertEqual(revoked.exception.code, 403)
        with urlopen(url, timeout=5) as page:
            dashboard = page.read().decode()
            self.assertIn('<h1>Tổng quan điều hành</h1>', dashboard)
            self.assertIn('Chờ tôi quyết định', dashboard)
            self.assertIn('href="/departments"', dashboard)
            self.assertNotIn('<h2>Phân hệ theo phòng ban</h2>', dashboard)
            self.assertIn('Xem hồ sơ vận hành theo phòng', dashboard)
            self.assertIn('href="/workplace/queue?work=decisions#desk-queue"', dashboard)
            self.assertIn('href="/module/design"', dashboard)
            self.assertNotIn('Tải báo cáo CSV', dashboard)
            self.assertIn('class="erp-home-tab" href="/workplace/queue"', dashboard)
            self.assertNotIn('Công cụ dùng chung', dashboard)
            self.assertIn('href="/module/assistant"', dashboard)
            self.assertIn('Cảnh báo vận hành', dashboard)
            self.assertIn('Lô cần xử lý chất lượng', dashboard)
            self.assertNotIn('Dữ liệu mẫu', dashboard)
            self.assertIn('<span>Chất lượng</span></summary>', dashboard)
            self.assertIn('href="/records/quality-lots"', dashboard)
            self.assertIn('>Đảm bảo chất lượng</a>', dashboard)
            self.assertIn('>Kiểm tra chất lượng</a>', dashboard)
            self.assertIn('>Quản lý khách hàng</a>', dashboard)
            self.assertNotIn('<span>TH</span>', dashboard)
        with urlopen(url + '/style.css', timeout=5) as stylesheet:
            styles = stylesheet.read().decode()
            self.assertIn('font-family: "Segoe UI", Arial, sans-serif', styles)
            self.assertNotIn('life-gift-lab.jpg', styles)
        with urlopen(url + '/reports/operations.csv', timeout=5) as report:
            self.assertEqual(report.headers.get_content_type(), 'text/csv')
            self.assertIn('Người phụ trách', report.read().decode('utf-8-sig'))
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
        with urlopen(url + '/module/production', timeout=5) as page:
            production = page.read().decode()
        for markup in (dashboard, production):
            self.assertEqual(markup.count('<small>Kết nối sức mạnh nội sinh</small>'), 2)
            self.assertNotIn('<small>Dược phẩm Việt Nam</small>', markup)
            self.assertEqual(markup.count('class="erp-home-command-nav"'), 1)
            self.assertEqual(markup.count('id="notification-badge"'), 1)
            self.assertIn('/ui.css?v=', markup)
            self.assertIn('/workflow.css?v=', markup)
            self.assertIn('/ui.js?v=', markup)
        work_token = re.search(r'name="csrf" value="([^"]+)"', production)[1]
        update = dict(csrf=work_token, stage='Sản xuất', status='Đang xử lý', progress='25', owner='Đội sản xuất')
        draft = dict(update, title='Hồ sơ thử nghiệm', project='TEST-01', extra_1='Dây chuyền 02')
        with urlopen(url + '/records/production', urlencode(draft).encode(), timeout=5) as page:
            detail_url = page.url
            detail = page.read().decode()
        self.assertIn('Dây chuyền 02', detail)
        self.assertIn('href="#record-update"', detail)
        self.assertIn('href="#record-history"', detail)
        self.assertLess(detail.index('id="record-update"'), detail.index('id="record-history"'))
        boundary = 'erp-test-boundary'

        def multipart(path, fields, filename, data):
            parts = [
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
                for name, value in fields.items()
            ]
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="{filename}"\r\n\r\n'.encode())
            body = b''.join(parts) + data + f'\r\n--{boundary}--\r\n'.encode()
            return Request(path, data=body, headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})

        fields = dict(update, note='Đã kiểm tra tiến độ', progress='55', extra_1='Dây chuyền 03')
        file_data = b'Report\r\n' * 3000
        request = multipart(detail_url, fields, 'report.txt', file_data)
        with urlopen(request, timeout=5) as page:
            detail = page.read().decode()
        self.assertIn('Đã kiểm tra tiến độ', detail)
        self.assertIn('55%', detail)
        self.assertIn('Dây chuyền 03', detail)
        attachment = re.search(r'href="(/records/production/[^"]+/files/\d+)"', detail)[1]
        with urlopen(url + attachment, timeout=5) as page:
            self.assertEqual(page.read(), file_data)
            self.assertTrue(page.headers['Content-Disposition'].startswith('attachment;'))
        with self.assertRaises(HTTPError) as denied:
            employee(url + attachment, timeout=5)
        self.assertEqual(denied.exception.code, 403)
        with urlopen(url + '/?view=phong-ban', timeout=5) as page:
            self.assertIn('Hồ sơ thử nghiệm', page.read().decode())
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
        self.assertIn('href="/customers/1/edit"', content)
        with urlopen(url + '/customers/1/edit', timeout=5) as page:
            self.assertIn('value="12 A &amp; B"', page.read().decode())
        content = submit('/customers/1/edit', csrf=csrf, name='Khách đã sửa', email='demo@example.com', address='16 A')
        self.assertIn('KH-000001', content)
        self.assertIn('Địa chỉ: 16 A', content)
        content = submit('/opportunities', csrf=csrf, customer='1', product='Mẫu A', market='export', country='Nhật Bản', order_type='repeat', stage='new')
        self.assertIn('Quốc tế · Nhật Bản', content)
        content = submit('/opportunities/market', csrf=csrf, id='1', market='export', country='Singapore')
        self.assertIn('Quốc tế · Singapore', content)
        with self.assertRaises(HTTPError) as invalid:
            submit('/opportunities/stage', csrf=csrf, id='1', stage='paused')
        self.assertEqual(invalid.exception.code, 422)
        content = submit('/opportunities/stage', csrf=csrf, id='1', stage='paused', follow_up='2027-01-01')
        self.assertIn('Mẫu A', content)
        self.assertIn('class="badge">Tạm dừng', content)
        source = dict(key='test-1', name='Khách từ Drive', contact='', company='', product='Mẫu B', channel='', status='Active', note='', request='', url='https://docs.google.com/spreadsheets/d/test/edit')
        data = json.dumps(dict(crm=[source], roadmap=[])).encode()
        path = url + '/records/import-drive'
        with self.assertRaises(HTTPError) as denied:
            employee(multipart(path, {}, 'data.json', data), timeout=5)
        self.assertEqual(denied.exception.code, 403)
        for expected in (1, 0):
            with urlopen(multipart(path, dict(csrf=csrf), 'data.json', data), timeout=5) as page:
                self.assertIn(f'Dòng CRM đã lưu: {expected}', page.read().decode())
        with urlopen(url + '/crm', timeout=5) as page:
            content = page.read().decode()
            self.assertIn('Khách từ Drive', content)
            self.assertIn('Mở dòng nguồn', content)
