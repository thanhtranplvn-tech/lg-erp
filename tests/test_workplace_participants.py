import json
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


class WorkplaceParticipantsTest(unittest.TestCase):
    def test_cross_department_participation(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'erp.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                accounts = {
                    'directive-user': ('management', 'Tổng Giám đốc', 'tasks,executive_assignment'),
                    'qa-primary': ('qa', 'Nhân viên', 'tasks'),
                    'qc-helper': ('qc', 'Nhân viên', 'tasks'),
                    'qc-colleague': ('qc', 'Nhân viên', 'tasks'),
                    'sales-observer': ('sales', 'Nhân viên', 'tasks'),
                    'sales-requester': ('sales', 'Nhân viên', 'tasks,sales'),
                    'rnd-unassigned': ('rnd', 'Nhân viên', 'tasks'),
                    'qa-supervisor': ('qa', 'Trưởng phòng', 'tasks,department_assignment'),
                }
                tokens = {}
                for username, (department, position, modules) in accounts.items():
                    password = 'participants-test-only'
                    add_user(db, username, password, profile=(username, department, position), modules=modules)
                    tokens[username] = login(db, username, password)
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, tokens, db)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, tokens, db):
        base = f'http://127.0.0.1:{port}'
        director, primary = 'directive-user', 'qa-primary'
        helper, watcher = 'qc-helper', 'sales-observer'
        outsider, supervisor = 'rnd-unassigned', 'qa-supervisor'

        def request(actor, path, *, attachments=(), **fields):
            token = tokens[actor]
            headers = {'Cookie': 'erp_session=' + token}
            if fields:
                fields = dict(csrf=fingerprint(token), **fields)
            data = urlencode(fields).encode() if fields else None
            if attachments:
                headers['Content-Type'] = 'multipart/form-data; boundary=erp-test-participants'
                data = b''.join(
                    f'--erp-test-participants\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                    for key, value in fields.items()
                )
                for name, content in attachments:
                    data += (
                        f'--erp-test-participants\r\nContent-Disposition: form-data; name="attachment"; '
                        f'filename="{name}"\r\n\r\n'.encode() + content + b'\r\n'
                    )
                data += b'--erp-test-participants--\r\n'
            with urlopen(Request(base + path, data=data, headers=headers), timeout=5) as response:
                return response.url.removeprefix(base), response.read().decode()

        def denied(actor, path, code, **fields):
            with self.assertRaises(HTTPError) as result:
                request(actor, path, **fields)
            self.assertEqual(result.exception.code, code)

        title = 'Đối chiếu hồ sơ giữa QA, QC và Kinh doanh'
        named = dict(title=title, description='Kiểm tra hồ sơ đóng lô', department=f'person:{primary}', due='2099-05-08')
        collaboration = {f'collaborator_{helper}': '1', f'watcher_{watcher}': '1'}

        denied(director, '/workplace', 422, **dict(named, department='qa', **collaboration))
        denied(director, '/workplace', 422, **dict(named, **collaboration, **{f'watcher_{helper}': '1'}))
        denied(director, '/workplace', 422, **dict(named, **{f'collaborator_{primary}': '1'}))
        denied(supervisor, '/workplace', 403, **dict(named, **collaboration))

        path, detail = request(director, '/workplace', **dict(named, **collaboration))
        identity = path.rsplit('/', 1)[-1]
        self.assertTrue(identity.isdigit(), path)
        self.assertIn('Người chịu trách nhiệm chính', detail)
        self.assertIn('Người phối hợp', detail)
        self.assertIn('Người theo dõi', detail)
        self.assertIn(helper, detail)
        self.assertIn(watcher, detail)

        def state():
            return db.execute('SELECT department,owner,status,progress,revision FROM workplace_tasks WHERE id=?',
                              (identity,)).fetchone()

        for actor in (primary, helper, watcher):
            self.assertIn(title, request(actor, path)[1])
            self.assertIn(f'href="{path}"', request(actor, '/workplace/mine')[1])
            self.assertIn(title, request(actor, '/notifications')[1])
            self.assertGreater(json.loads(request(actor, '/notifications/count')[1])['unread'], 0)
        denied(outsider, path, 404)
        self.assertNotIn(title, request(outsider, '/notifications')[1])
        self.assertIn(f'href="{path}"', request(helper, '/workplace/queue')[1])
        self.assertNotIn(f'href="{path}"', request(watcher, '/workplace/queue')[1])
        notice = re.search(r'name="event" value="([0-9]+)"', request(watcher, '/notifications')[1])
        self.assertIsNotNone(notice)
        self.assertEqual(request(watcher, '/notifications', action='open', event=notice[1])[0], path)
        self.assertEqual(json.loads(request(watcher, '/notifications/count')[1])['unread'], 0)

        revision = state()[-1]
        denied(watcher, path, 403, action='collaborator_receive', revision=str(revision))
        denied(watcher, path, 403, action='comment', note='Người theo dõi không gửi báo cáo')
        denied(helper, path, 403, action='receive', revision=str(revision))
        request(primary, path, action='receive', revision=str(revision))
        request(primary, path, action='update', revision=str(state()[-1]), progress='40', note='QA đã kiểm tra hồ sơ')
        before = state()
        self.assertEqual(before[:4], ('qa', primary, 'working', 40))
        self.assertIn('Tiếp nhận phần việc', request(helper, path)[1])
        request(helper, path, action='collaborator_receive', revision=str(before[-1]))
        self.assertEqual(state()[:4], before[:4])

        attachment_path = f'/records/workplace-upload/{identity}'
        denied(helper, attachment_path, 422, action='collaborator_update', revision=str(before[-1]),
               progress='60', note='Bản cũ')
        denied(helper, attachment_path, 422, action='collaborator_update', revision=str(state()[-1]),
               progress='101', note='Vượt phạm vi tiến độ')
        _, progress = request(helper, attachment_path, attachments=(('ket-qua.txt', b'QC ket qua rieng'),),
                              action='collaborator_update', revision=str(state()[-1]), progress='60',
                              note='QC đã soát dữ liệu kiểm nghiệm')
        self.assertEqual(state()[:4], before[:4])
        self.assertIn('QC đã soát dữ liệu kiểm nghiệm', progress)
        self.assertIn('60%', progress)
        link = re.search(r'href="([^"]+/updates/files/[0-9]+)"', progress)
        self.assertIsNotNone(link)
        file_path = link[1]
        self.assertEqual(request(watcher, file_path)[1], 'QC ket qua rieng')
        denied(outsider, file_path, 404)
        denied('qc-colleague', path, 404)
        self.assertIn(f'href="{path}"', request(helper, '/workplace/queue')[1])

        request(helper, attachment_path, action='collaborator_update', revision=str(state()[-1]), progress='100',
                note='QC đã bàn giao kết quả')
        self.assertNotIn(f'href="{path}"', request(helper, '/workplace/queue')[1])
        self.assertEqual(state()[:4], before[:4])

        request(director, path, action='set_participants', revision=str(state()[-1]))
        denied(helper, path, 404)
        denied(watcher, file_path, 404)
        history = request(director, path)[1]
        self.assertIn('QC đã soát dữ liệu kiểm nghiệm', history)
        self.assertIn('QC đã bàn giao kết quả', history)
        self.assertEqual(request(primary, file_path)[1], 'QC ket qua rieng')

        upload_new = '/records/workplace-upload/new'
        board = request(director, '/workplace')[1]
        self.assertIn(f'action="{upload_new}" enctype="multipart/form-data"', board)
        self.assertIn('Tệp giao việc · tối đa 4 tệp, 10 MB mỗi tệp', board)
        title = 'Xác nhận số lượng đặt hàng'
        to_sales = dict(title=title, department=f'person:{watcher}', due='2099-05-09')
        attachments = (('yeu-cau.txt', b'Yeu cau dat hang'), ('mau-so-luong.txt', b'Mau so luong'))
        denied(supervisor, upload_new, 403, attachments=attachments, **to_sales)
        denied(director, upload_new, 422, **to_sales)
        path, _ = request(director, upload_new, attachments=attachments, **to_sales)
        detail = request(watcher, path)[1]
        context = detail.split('Thông tin công việc', 1)[1].split('</aside>', 1)[0]
        self.assertIn('Tệp giao việc', context)
        self.assertIn('Xem yêu cầu chi tiết trong tài liệu đính kèm.', context)
        links = []
        for name, data in attachments:
            file_path = re.search(r'href="([^"]+)\?preview=1" title="Xem trước">' + re.escape(name), context)[1]
            links.append(file_path)
            self.assertEqual(request(watcher, file_path)[1], data.decode())
            self.assertIn(data.decode(), request(watcher, file_path + '?preview=1')[1])
            denied(outsider, file_path + '?preview=1', 404)
            denied(outsider, file_path, 404)
        self.assertEqual(len(set(links)), len(attachments))
        self.assertIn(title, request(watcher, '/notifications')[1])
        denied(outsider, path, 404)

        delegated, _ = request('sales-requester', '/workplace', title='Duyệt mẫu theo yêu cầu', description='Soát mẫu',
                               department='qa', assignee=supervisor, due='2099-05-08',
                               **{f'collaborator_{helper}': '1', f'watcher_{watcher}': '1'})
        denied('sales-requester', delegated, 403, action='assign', assignee=primary, revision='0')
        request(supervisor, delegated, action='receive', revision='0')
        request(supervisor, delegated, action='assign', revision='1', assignee=primary)
        self.assertIn(delegated, request(supervisor, '/workplace/mine?role=delegated')[1])
        request(primary, delegated, action='receive', revision='2')
        request(primary, delegated, action='complete', revision='3', note='Đã kiểm tra')
        self.assertIn('Duyệt mẫu theo yêu cầu', request(supervisor, '/notifications')[1])
