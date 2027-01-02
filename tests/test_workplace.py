import sqlite3
import re
import tempfile
import threading
import unittest
from unittest.mock import patch
from contextlib import closing
from base64 import b64decode
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import create_server
from auth import add_user, fingerprint, login
from workplace import create_task, incoming_notices, initialize_workplace, move_task, task_list


class WorkplaceTest(unittest.TestCase):
    def assert_assignment_open(self, html, expected):
        assignment = re.search(r'<details\b[^>]*\bid="assign-task"[^>]*>', html)
        self.assertIsNotNone(assignment)
        self.assertEqual(bool(re.search(r'\sopen(?:[\s=>])', assignment[0])), expected)

    def test_recipient_can_close_with_reason_and_creator_can_finish_unaccepted_work(self):
        with sqlite3.connect(':memory:') as db:
            initialize_workplace(db)
            fields = dict(title='Soạn báo cáo', description='Chuẩn bị tài liệu', department='qa', due='2099-01-01')
            task = create_task(db, 'director', 'management', fields)
            move_task(db, task, 'qa-user', 'qa', 0, {'action': 'receive'})
            move_task(db, task, 'qa-user', 'qa', 1, {'action': 'update', 'progress': '60', 'note': 'Đang soạn'})
            with self.assertRaises(ValueError):
                move_task(db, task, 'qa-user', 'qa', 2, {'action': 'close'})
            with self.assertRaises(PermissionError):
                move_task(db, task, 'qa-peer', 'qa', 2, {'action': 'close', 'note': 'Hủy'})
            move_task(db, task, 'qa-user', 'qa', 2, {'action': 'close', 'note': 'Tạm dừng dự án'})
            self.assertEqual(task_list(db, 'management', task)[0][6:8], ('closed', 60))
            self.assertIn('Đã kết thúc · Soạn báo cáo', [row[2] for row in incoming_notices(db, 'director', 'management')])
            with self.assertRaises(PermissionError):
                move_task(db, task, 'director', 'management', 3, {'action': 'complete'})
            earlier = create_task(db, 'director', 'management', fields)
            move_task(db, earlier, 'director', 'management', 0, {'action': 'complete'})
            self.assertEqual(task_list(db, 'management', earlier)[0][6:8], ('complete', 100))

    def test_handoff_is_visible_and_only_new_department_can_receive(self):
        with sqlite3.connect(':memory:') as db:
            initialize_workplace(db)
            task = create_task(db, 'sales-user', 'sales', {
                'title': 'Rà soát yêu cầu', 'description': 'Cần nhận xét',
                'department': 'rnd', 'due': '2099-01-01',
            })
            self.assertEqual(len(task_list(db, 'sales')), 1)
            self.assertEqual(len(task_list(db, 'rnd')), 1)
            self.assertEqual(task_list(db, 'qc'), [])
            with self.assertRaises(PermissionError):
                move_task(db, task, 'sales-user', 'sales', 0, {'action': 'receive'})
            move_task(db, task, 'rd-user', 'rnd', 0, {'action': 'receive'})
            move_task(db, task, 'rd-user', 'rnd', 1, {'action': 'forward', 'department': 'qc', 'note': 'Chuyển kiểm tra'})
            self.assertEqual(len(task_list(db, 'rnd')), 1)
            self.assertEqual(len(task_list(db, 'qc')), 1)
            with self.assertRaises(ValueError):
                move_task(db, task, 'qc-user', 'qc', 1, {'action': 'receive'})
            move_task(db, task, 'qc-user', 'qc', 2, {'action': 'receive'})
            move_task(db, task, 'qc-user', 'qc', 3, {'action': 'complete', 'note': 'Đã xong'})
            self.assertEqual(db.execute('SELECT status, progress FROM workplace_tasks').fetchone(), ('complete', 100))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM workplace_events').fetchone()[0], 5)

    def test_http_department_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'workplace.sqlite3', 0) as server:
                with closing(sqlite3.connect(server.database)) as db:
                    keys = {}
                    for department in ('sales', 'qa', 'qc'):
                        add_user(db, department + '-user', 'workplace-test-only', profile=(department, department, 'Nhân viên'), modules='tasks')
                        keys[department] = login(db, department + '-user', 'workplace-test-only')
                    add_user(db, 'director-user', 'workplace-test-only',
                             profile=('Tổng Giám đốc', 'management', 'Tổng Giám đốc'), modules='tasks,executive_assignment')
                    add_user(db, 'qa-colleague', 'workplace-test-only',
                             profile=('Nhân viên QA', 'qa', 'Nhân viên'), modules='tasks')
                    add_user(db, 'qa-manager', 'workplace-test-only',
                             profile=('Trưởng phòng QA', 'qa', 'Trưởng phòng'), modules='tasks,department_assignment')
                    keys['director'] = login(db, 'director-user', 'workplace-test-only')
                    keys['colleague'] = login(db, 'qa-colleague', 'workplace-test-only')
                    keys['manager'] = login(db, 'qa-manager', 'workplace-test-only')
                    add_user(db, 'admin-test', 'workplace-test-only', role='admin')
                    keys['admin'] = login(db, 'admin-test', 'workplace-test-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_http(server.server_port, keys)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_http(self, port, keys):
        base = f'http://127.0.0.1:{port}'

        def request(team, path, **fields):
            token = keys[team]
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            return urlopen(Request(base + path, data=data, headers={'Cookie': 'erp_session=' + token}), timeout=5)

        with request('sales', '/workplace') as page:
            assignment = page.read().decode().split('id="assign-task"', 1)[1].split('</form>', 1)[0]
            self.assertIn('href="/workplace/sent">Xem việc tôi giao</a>', assignment)
        with request('sales', '/workplace', title='Rà soát hồ sơ', description='Kiểm tra phiên bản', department='qa', due='2099-01-01') as page:
            path = page.url.removeprefix(base)
            self.assertIn('Chờ tiếp nhận', page.read().decode())
        with self.assertRaises(HTTPError) as forbidden:
            request('qc', path)
        self.assertEqual(forbidden.exception.code, 404)
        with request('qa', path, action='receive', revision='0') as page:
            self.assertIn('qa-user', page.read().decode())
        with request('sales', path, action='comment', note='Bổ sung biên bản') as page:
            body = page.read().decode()
            self.assertIn('Bổ sung biên bản', body)
            self.assertIn('Đang xử lý · 0%', body)
        with request('qa', '/notifications') as page:
            self.assertIn('Trao đổi · Rà soát hồ sơ', page.read().decode())
        with self.assertRaises(HTTPError) as unrelated:
            request('colleague', path, action='comment', note='Không phụ trách')
        self.assertEqual(unrelated.exception.code, 403)
        with request('qa', path, action='comment', note='Đã bổ sung biên bản') as page:
            discussion = page.read().decode()
            self.assertLess(discussion.index('Đã bổ sung biên bản'), discussion.index('Bổ sung biên bản'))
            self.assertLess(discussion.index('id="discussion"'), discussion.index('Thông tin công việc'))
            self.assertIn('class="discussion-comment discussion-latest"', discussion)
            self.assertIn('<summary>Viết phản hồi</summary>', discussion)
        with request('sales', '/notifications') as page:
            self.assertIn('Trao đổi · Rà soát hồ sơ', page.read().decode())
        with request('sales', '/notifications', action='read_all'):
            pass
        with request('sales', '/notifications') as page:
            self.assertNotIn('Trao đổi · Rà soát hồ sơ', page.read().decode())
        with request('qa', path, action='forward', revision='1', department='qc', note='Kiểm tra lại chứng từ') as page:
            self.assertIn('Kiểm tra lại chứng từ', page.read().decode())
        with request('qc', '/workplace') as page:
            self.assertIn('Rà soát hồ sơ', page.read().decode())
        changes = dict(action='edit', revision='2', title='Hồ sơ đã sửa', description='Bản mới', due='2099-02-01')
        with self.assertRaises(HTTPError) as denied_edit:
            request('qc', path, **changes)
        self.assertEqual(denied_edit.exception.code, 403)
        with request('sales', path, **changes) as page:
            updated = page.read().decode()
            self.assertIn('Hồ sơ đã sửa', updated)
            self.assertIn('Hạn xử lý trước khi sửa', updated)
        with request('qc', '/notifications') as page:
            self.assertIn('Đã sửa công việc · Hồ sơ đã sửa', page.read().decode())
        with request('sales', path) as page:
            waiting = page.read().decode()
            self.assertLess(waiting.index('<summary>Hoàn thành</summary>'), waiting.index('id="discussion"'))
            self.assertLess(waiting.index('<summary>Kết thúc có lý do</summary>'), waiting.index('id="discussion"'))
        with request('sales', path, action='close', revision='3', note='Hồ sơ ngừng triển khai') as page:
            closed = page.read().decode()
            self.assertIn('Đã kết thúc · 0%', closed)
            self.assertIn('Hồ sơ ngừng triển khai', closed)
            self.assertNotIn('<summary>Hoàn thành</summary>', closed)
        with request('sales', '/workplace/sent') as page:
            sent = page.read().decode()
            self.assertIn('Lịch sử công việc · 1', sent)
            self.assertIn('Hồ sơ đã sửa', sent.split('Lịch sử công việc', 1)[1])

        with request('admin', '/') as page:
            self.assertRegex(page.read().decode(), r'href="/workplace#assign-task">[^\n]*<span>Giao việc</span></a>')
        with request('admin', '/workplace') as page:
            form = page.read().decode()
            self.assert_assignment_open(form, False)
            self.assertIn('value="person:qa-user"', form)
            self.assertIn('value="person:qc-user"', form)
        with request('director', '/workplace') as page:
            self.assertIn('Giao đích danh nhân viên', page.read().decode())
        named = dict(title='Rà soát lô', description='Gửi nhận xét', department='person:qa-user', due='2099-01-01')
        with request('admin', '/workplace', **named) as page:
            self.assertIn('Chỉ định người nhận: qa-user', page.read().decode())
        with self.assertRaises(HTTPError) as forbidden:
            request('sales', '/workplace', **named)
        self.assertEqual(forbidden.exception.code, 403)
        with request('director', '/workplace', **named) as page:
            direct_path = page.url.removeprefix(base)
            self.assertIn('Người được chỉ định', page.read().decode())
        with request('qa', '/') as page:
            self.assertIn('class="erp-home-tab" href="/workplace/queue"', page.read().decode())
        with request('qa', '/workplace/mine') as page:
            self.assertIn(f'href="{direct_path}"', page.read().decode())
        with request('colleague', '/workplace/mine') as page:
            self.assertNotIn(f'href="{direct_path}"', page.read().decode())
        with self.assertRaises(HTTPError) as forbidden:
            request('colleague', direct_path, action='receive', revision='0')
        self.assertEqual(forbidden.exception.code, 403)
        with request('qa', direct_path, action='receive', revision='0') as page:
            self.assertIn('Đang xử lý', page.read().decode())
        with request('qa', direct_path, action='update', revision='1', progress='60', note='Đã kiểm tra hồ sơ') as page:
            self.assertIn('Đang xử lý · 60%', page.read().decode())
        with request('qa', '/workplace/mine') as page:
            self.assertIn('60%', page.read().decode())
        with request('qa', direct_path, action='complete', revision='2', note='Đã gửi kết quả') as page:
            self.assertIn('Hoàn tất · 100%', page.read().decode())
        with request('director', direct_path) as page:
            report = page.read().decode()
            self.assertIn('Đã kiểm tra hồ sơ', report)
            self.assertIn('Đã gửi kết quả', report)

        with request('manager', '/workplace') as page:
            form = page.read().decode()
            self.assertIn('value="person:qa-colleague"', form)
            self.assertNotIn('value="person:qc-user"', form)
        with self.assertRaises(HTTPError) as forbidden:
            request('manager', '/workplace', **dict(named, department='person:qc-user'))
        self.assertEqual(forbidden.exception.code, 403)
        with request('manager', '/workplace', **dict(named, department='person:qa-colleague')) as page:
            self.assertIn('Chỉ định người nhận: qa-colleague', page.read().decode())
        with request('admin', '/account/edit', username='qc-user', full_name='Thảo', department='qc',
                     position='Nhân viên', allow_qc='1', allow_department_membership_ra='1') as page:
            self.assertIn('Phòng ban kiêm nhiệm', page.read().decode())
        with request('director', '/workplace') as page:
            self.assertIn('value="qc-user" data-team="ra"', page.read().decode())
        with request('director', '/workplace', **dict(named, title='Việc RA của Thảo', department='ra', assignee='qc-user')) as page:
            ra_path = page.url.removeprefix(base)
            self.assertIn('Chỉ định người nhận: qc-user', page.read().decode())
        with request('qc', '/workplace/mine') as page:
            self.assertIn(ra_path, page.read().decode())
        with request('qc', '/notifications') as page:
            self.assertIn('Việc RA của Thảo', page.read().decode())
        with request('qc', ra_path) as page:
            detail = page.read().decode()
            self.assertIn('<summary>Hoàn thành</summary>', detail)
            self.assertEqual(detail.count('name="attachment"'), 2)
            self.assertIn('10 MB mỗi tệp', detail)
        with request('director', '/workplace/sent') as page:
            sent = page.read().decode()
            self.assertIn('aria-current="page">Việc tôi giao', sent)
            self.assertIn('Việc RA của Thảo', sent)
        with request('qc', '/workplace/sent') as page:
            self.assertNotIn('Việc RA của Thảo', page.read().decode())
        with request('qc', ra_path, action='receive', revision='0') as page:
            self.assertIn('Đang xử lý', page.read().decode())
        pixel = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a/lkAAAAASUVORK5CYII=')
        token = keys['qc']
        fields = {'csrf': fingerprint(token), 'action': 'comment', 'note': 'Tài liệu thử nghiệm'}
        body = b''.join(f'--wk\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                        for key, value in fields.items())
        report_data = b'x' * (10 * 1024 * 1024)
        for filename, data in (('anh.png', pixel), ('report.txt', report_data)):
            body += f'--wk\r\nContent-Disposition: form-data; name="attachment"; filename="{filename}"\r\n\r\n'.encode()
            body += data + b'\r\n'
        upload = Request(base + ra_path.replace('/workplace/', '/records/workplace-upload/'),
                         data=body + b'--wk--\r\n',
                         headers={'Cookie': f'erp_session={token}', 'Content-Type': 'multipart/form-data; boundary=wk'})
        with urlopen(upload, timeout=20) as page:
            content = page.read().decode()
            image, report = re.findall(r'href="([^"]+/updates/files/\d+)"', content)
        with request('director', image + '?preview=1') as photo:
            self.assertEqual(photo.headers['Content-Type'], 'image/png')
            self.assertEqual(photo.read(), pixel)
        with request('director', report) as document:
            self.assertEqual(document.read(), report_data)
        with self.assertRaises(HTTPError) as forbidden_attachment:
            request('sales', report)
        self.assertEqual(forbidden_attachment.exception.code, 404)
        with request('director', ra_path) as page:
            self.assertIn('<summary>Hoàn thành</summary>', page.read().decode())
        with request('director', ra_path, action='complete', revision='1', note='Đã xác nhận kết quả') as page:
            completed = page.read().decode()
            self.assertIn('Hoàn tất · 100%', completed)
            self.assertNotIn('<summary>Hoàn thành</summary>', completed)
        with self.assertRaises(HTTPError) as no_membership:
            request('director', '/workplace', **dict(named, department='ra', assignee='qa-user'))
        self.assertEqual(no_membership.exception.code, 422)
        invalid_assignment = no_membership.exception.read().decode()
        self.assert_assignment_open(invalid_assignment, True)
        title_field = re.search(r'<input\b[^>]*\bname="title"[^>]*>', invalid_assignment)
        self.assertIsNotNone(title_field)
        self.assertIn(f'value="{named["title"]}"', title_field[0])
        plan = '/workplace/plans'
        fields = {'action': 'create', 'title': 'Kế hoạch kiểm tra', 'starts': '2099-01-01', 'due': '2099-01-10',
                  'invite_qa-user': '1', 'invite_qc-user': '1'}
        with request('sales', plan, **fields) as page:
            self.assertIn('Chờ phản hồi', page.read().decode())
        with request('qa', '/notifications') as page:
            self.assertIn('value="open_personal_plan">Kế hoạch kiểm tra</button>', page.read().decode())
        with self.assertRaises(HTTPError) as private_invite:
            request('manager', '/notifications', action='open_personal_plan', plan='1')
        self.assertEqual(private_invite.exception.code, 404)
        with request('qa', '/notifications', action='open_personal_plan', plan='1') as page:
            self.assertTrue(page.url.endswith('/workplace/plans#personal-plan-1'))
            self.assertIn('Kế hoạch kiểm tra', page.read().decode())
        with request('qa', '/notifications') as page:
            self.assertNotIn('value="open_personal_plan">Kế hoạch kiểm tra</button>', page.read().decode())
        with self.assertRaises(HTTPError) as outsider:
            request('manager', plan, action='accepted', plan='1')
        self.assertEqual(outsider.exception.code, 403)
        with request('qa', plan, action='accepted', plan='1') as page:
            self.assertIn('Kế hoạch kiểm tra', page.read().decode())
        with request('qc', plan, action='declined', plan='1') as page:
            self.assertNotIn('Kế hoạch kiểm tra', page.read().decode())
        with request('sales', plan, action='progress', plan='1', progress='50') as page:
            result = page.read().decode()
            for detail in ('Đã chấp nhận', 'Đã từ chối', '50%', 'value="complete">Hoàn thành', 'Kết thúc có lý do'):
                self.assertIn(detail, result)
        with request('sales', plan, action='close', plan='1', note='Đổi kế hoạch tuần') as page:
            self.assertTrue(page.url.endswith('?history=1#personal-plan-1'))
            archived = page.read().decode()
            self.assertIn('Lịch sử kế hoạch · 1', archived)
            self.assertIn('Đổi kế hoạch tuần', archived)
            self.assertIn('Đã kết thúc</strong> · 50%', archived)
            self.assertNotIn('value="complete">Hoàn thành', archived)
        with request('qa', plan) as page:
            self.assertIn('Đổi kế hoạch tuần', page.read().decode())

        self.exercise_task_filters(request)

    def exercise_task_filters(self, request):
        def assign(title, due):
            with patch('products.today', return_value='2000-01-01'), request('director', '/workplace', title=title, description='Đối chiếu dữ liệu',
                         department='ra', assignee='qc-user', due=due) as page:
                return '/workplace/' + page.url.rsplit('/', 1)[1]

        overdue = 'Kiểm tra biên bản đối chiếu'
        finished = 'Xác nhận biên bản lưu trữ'
        closed = 'Biên bản điều chỉnh đã dừng'
        upcoming = 'Rà danh sách kiểm tra tháng tới'
        assign(overdue, '2000-01-01')
        completed = assign(finished, '2000-01-01')
        with request('director', completed, action='complete', revision='0'):
            pass
        closed_task = assign(closed, '2000-01-01')
        with request('director', closed_task, action='close', revision='0', note='Dừng theo đề xuất'):
            pass
        assign(upcoming, '2099-02-01')

        # The assignee is named Thảo on the account. None of these titles contains that name.
        search = urlencode({'q': 'THAO', 'status': 'overdue'})
        for actor, path in (('qc', '/workplace'), ('qc', '/workplace/mine'), ('director', '/workplace/sent')):
            with self.subTest(actor=actor, path=path), request(actor, f'{path}?{search}') as page:
                filtered = page.read().decode()
                self.assertIn(overdue, filtered)
                self.assertNotIn(finished, filtered)
                self.assertNotIn(closed, filtered)
                self.assertNotIn(upcoming, filtered)
        for actor, path in (('sales', '/workplace'), ('qc', '/workplace/sent')):
            with self.subTest(actor=actor, path=path), request(actor, f'{path}?{search}') as page:
                self.assertNotIn(overdue, page.read().decode())

        search = urlencode({'q': 'bien ban doi chieu'})
        with request('qc', f'/workplace/mine?{search}') as page:
            filtered = page.read().decode()
            self.assertIn(overdue, filtered)
            self.assertNotIn(upcoming, filtered)
