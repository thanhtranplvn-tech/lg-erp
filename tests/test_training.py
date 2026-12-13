import json
import re
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from unittest.mock import patch
from zipfile import ZipFile

from app import create_server
from auth import add_user, fingerprint, login
from drive_links import presentation


class TrainingTest(unittest.TestCase):
    def test_only_recognized_slide_links_become_frames(self):
        slides = 'https://docs.google.com/presentation/d/'
        for link, expected in (
            (slides + 'deck_1/edit?usp=sharing#slide=id.4', slides + 'deck_1/preview#slide=id.4'),
            ('https://docs.google.com/presentation/u/0/d/abc/present', slides + 'abc/preview'),
            (slides + 'e/deck_1/pub?start=true', slides + 'e/deck_1/embed?start=false&loop=false'),
            ('https://drive.google.com/file/d/demo/view?usp=sharing&resourcekey=abc-12',
             'https://drive.google.com/file/d/demo/preview?resourcekey=abc-12'),
            ('https://drive.google.com/open?id=demo-2', 'https://drive.google.com/file/d/demo-2/preview'),
        ):
            self.assertEqual(presentation(link).src, expected)
        for link in ('', 'http://docs.google.com/presentation/d/id/edit',
                     'https://docs.google.com.example/presentation/d/id/edit',
                     'https://evil@drive.google.com/file/d/id/view', 'https://meet.google.com/abc-def',
                     'https://docs.google.com/document/d/abc/edit', slides + '../edit',
                     'https://example.org/file.pptx', 'https://[invalid', 'https://drive.google.com/drive/folders/abc'):
            self.assertIsNone(presentation(link))

    def test_proposals_training_invitations_and_private_materials(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'training.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                tokens = {}
                for username, department, position in (
                    ('seller', 'sales', 'Nhân viên'), ('sales-lead', 'sales', 'Trưởng phòng'),
                    ('sales-peer', 'sales', 'Nhân viên'), ('qa-lead', 'qa', 'Trưởng phòng QA'),
                    ('qc-worker', 'qc', 'Nhân viên QC'), ('director', 'management', 'Tổng Giám đốc'),
                ):
                    permissions = 'tasks' if username == 'director' else ''
                    add_user(db, username, 'training-fixture-only', profile=(username, department, position), modules=permissions)
                    tokens[username] = login(db, username, 'training-fixture-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, tokens):
        root = '/records/training'

        def visit(username, path, expected=200, *, file=None, files=(), **fields):
            token = tokens[username]
            headers = {'Cookie': f'erp_session={token}'}
            form = dict(fields, csrf=fingerprint(token))
            data = urlencode(form).encode() if fields else None
            attachments = (file,) if file else files
            if attachments:
                boundary = 'training-fixture-boundary'
                parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
                         for name, value in form.items()]
                for filename, content in attachments:
                    parts.extend(((f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="{filename}"\r\n'
                                   'Content-Type: application/octet-stream\r\n\r\n').encode(), content, b'\r\n'))
                parts.append(f'--{boundary}--\r\n'.encode())
                data = b''.join(parts)
                headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
            try:
                response = urlopen(Request(f'http://127.0.0.1:{port}{path}', data=data, headers=headers), timeout=8)
            except HTTPError as error:
                response = error
            with response:
                self.assertEqual(response.code, expected)
                return response.read().decode(errors='replace')

        with BytesIO() as deck:
            with ZipFile(deck, 'w') as archive:
                archive.writestr('ppt/slides/slide1.xml', '<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:t>Slide fixture read-ahead</a:t></p:sld>')
            slides = deck.getvalue()

        self.assertIn(root, visit('seller', '/meetings'))
        home = visit('seller', '/')
        self.assertIn('class="dashboard-training-empty"', home)
        self.assertIn('class="erp-home-tab" href="/workplace/queue"', home)
        tab = f'href="{root}">Lịch đào tạo</a>'
        self.assertIn('href="/meetings">Lịch của tôi</a>', visit('seller', '/workplace/queue'))
        self.assertIn(tab, visit('seller', '/meetings'))
        self.assertNotIn('<a class="account-link" href="/meetings"', home)
        self.assertIn(f'href="{root}" aria-current="page">Lịch đào tạo</a>', visit('seller', root))
        self.assertNotIn('Công cụ dùng chung', visit('director', '/departments'))
        visit('seller', root+'/new', 403)
        director_form = visit('director', root+'/new')
        self.assertIn('<option value="all" selected>', director_form)
        self.assertIn('name="company_selected" value="1" checked', director_form)
        sales_form = visit('sales-lead', root+'/new')
        self.assertIn('<option value="sales" selected>', sales_form)
        self.assertIn('data-training-find-company', sales_form)
        proposal = dict(department='sales', title='Đào tạo sản phẩm', agenda='Luyện kiến thức tư vấn')
        visit('seller', root+'/propose', 403, **dict(proposal, department='qa'))
        self.assertIn('Đào tạo sản phẩm', visit('seller', root+'/propose', file=('slides.pptx', slides), **proposal))
        converted_form = visit('director', root+'/new?proposal=1')
        self.assertIn('<option value="sales" selected>', converted_form)
        self.assertNotIn('name="company_selected" value="1" checked', converted_form)
        self.assertIn('Đào tạo sản phẩm', visit('sales-lead', '/notifications'))
        visit('qa-lead', root+'/1', 404)
        visit('qc-worker', root+'/1/files/1?preview=1', 404)
        visit('sales-lead', root+'/1', action='return', revision='0', note='Bổ sung đối tượng học')
        self.assertIn('Bổ sung đối tượng học', visit('seller', root+'/1'))
        visit('seller', root+'/1', action='resubmit', revision='1', **dict(proposal, agenda='Bổ sung nội dung cho đội bán hàng'))
        session = dict(title=proposal['title'], agenda=proposal['agenda'], department='sales',
                       reference_url='https://docs.google.com/presentation/d/abc-demo/edit?usp=sharing',
                       start='2099-03-01T13:00', end='2099-03-01T15:00', location='Phòng họp', trainer='Chuyên viên')
        visit('seller', root+'/new', 403, **session)
        visit('sales-lead', root+'/new', 403, **dict(session, department='qa'))
        visit('sales-lead', root+'/new', 422, **dict(session, attendee_seller='1', **{'guest_qc-worker': '1'}))
        saved = visit('sales-lead', root+'/new', **dict(session, proposal_id='1', **{'attendee_sales-peer': '1', 'guest_qa-lead': '1'}))
        self.assertIn('Dự thính', saved)
        self.assertIn('slides.pptx', saved)
        self.assertIn('src="https://docs.google.com/presentation/d/abc-demo/preview"', saved)
        self.assertIn('Toàn màn hình', saved)
        self.assertIn('Mở liên kết tài liệu', saved)
        self.assertNotIn('<iframe', visit('qa-lead', root))
        visit('qc-worker', root+'/2', 404)
        for suffix in ('/2', ''):
            request = Request(f'http://127.0.0.1:{port}{root}{suffix}',
                              headers={'Cookie': 'erp_session=' + tokens['qa-lead']})
            with urlopen(request, timeout=8) as response:
                policy = response.headers['Content-Security-Policy']
                self.assertEqual('frame-src https://docs.google.com' in policy, bool(suffix))
                self.assertNotIn('drive.google.com', policy)
                self.assertIn("frame-ancestors 'none'", policy)
        self.assertIn('Đã lên lịch', visit('seller', root+'/1'))
        self.assertIn('Đào tạo sản phẩm', visit('seller', '/meetings'))
        self.assertIn('Đào tạo sản phẩm', visit('sales-peer', '/meetings'))
        self.assertIn('Phản hồi lời mời đào tạo', visit('sales-peer', '/workplace/queue?module=training'))
        preview = re.search(r'href="(/records/training/2/files/\d+\?preview=1)"', saved)[1]
        self.assertIn('Slide fixture read-ahead', visit('qa-lead', preview))
        visit('qa-lead', root+'/1/files/1?preview=1', 404)
        visit('qc-worker', preview, 404)
        self.assertGreater(json.loads(visit('qa-lead', '/notifications/count'))['training'], 0)
        visit('qa-lead', root+'/2', action='read')
        self.assertEqual(json.loads(visit('qa-lead', '/notifications/count'))['training'], 0)
        self.assertIn('Đã xác nhận', visit('qa-lead', root+'/2', action='accept', revision='0'))
        visit('qa-lead', root+'/2', 403, action='cancel', revision='0', note='Không có quyền')
        visit('sales-lead', root+'/2', file=('read-first.pdf', b'%PDF-1.4'), action='materials', revision='0')
        self.assertIn('read-first.pdf', visit('qa-lead', root+'/2'))
        visit('sales-lead', root+'/2', **dict(session, action='edit', revision='0', start='2099-03-02T13:00', end='2099-03-02T15:00'))
        self.assertIn('Chờ phản hồi', visit('qa-lead', root+'/2'))
        visit('qa-lead', root+'/2', 422, action='accept', revision='0')
        visit('sales-lead', root+'/2', action='cancel', revision='1', note='Dời sang đợt sau')
        self.assertNotIn('Đào tạo sản phẩm', visit('qa-lead', '/meetings'))
        visit('director', root+'/new', **dict(session, title='Đào tạo toàn công ty', department='all'))
        self.assertIn('Đào tạo toàn công ty', visit('qc-worker', '/meetings'))
        visit('qa-lead', root+'/new', **dict(session, title='Chia sẻ SOP toàn công ty', department='all'))
        self.assertIn('Chia sẻ SOP toàn công ty', visit('sales-peer', '/meetings'))
        form = visit('seller', root+'/propose')
        self.assertIn('10 MB mỗi tệp', form)
        file_data = b'A' * (10 * 1024 * 1024)
        updated = visit('qa-lead', root+'/4', files=(('first.txt', file_data), ('second.txt', file_data)),
                        action='materials', revision='0')
        self.assertIn('first.txt', updated)
        self.assertIn('second.txt', updated)
        rejected = visit('qa-lead', root+'/4', 422, file=('too-big.txt', file_data + b'A'), action='materials', revision='0')
        self.assertIn('10 MB mỗi tệp', rejected)
        self.assertNotIn('too-big.txt', visit('qa-lead', root+'/4'))

        for title, start, end in (
            ('Lịch xa hơn', '2099-03-04T13:00', '2099-03-04T15:00'),
            ('Lịch đã kết thúc', '2099-03-01T09:00', '2099-03-01T11:00'),
            ('SOP <b>nội bộ</b>', '2099-03-01T10:00', '2099-03-01T12:30'),
        ):
            visit('qa-lead', root+'/new', **dict(session, title=title, start=start, end=end, department='qa',
                                                **{'guest_sales-lead': '1'}))
        with patch('training.local_now', return_value='2099-03-01T12:00'):
            director = visit('director', '/')
            qa = visit('qa-lead', '/')
            seller = visit('seller', '/')

        calendar = re.search(r'<section[^>]+id="dashboard-training".*?</section>', director, re.S)
        self.assertIsNotNone(calendar, 'The dashboard should have a training calendar')
        content = calendar[0]
        self.assertIn('datetime="2099-03-01"', content)
        self.assertIn(f'href="{root}"', content)
        self.assertIn(f'href="{root}/7"', content)
        self.assertIn('SOP &lt;b&gt;nội bộ&lt;/b&gt;', qa)
        self.assertIn('Đào tạo toàn công ty', seller)
        self.assertNotIn('SOP &lt;b&gt;nội bộ&lt;/b&gt;', seller)
        self.assertNotIn('Lịch đã kết thúc', content)
        self.assertNotIn('Lịch xa hơn', content)
        self.assertNotIn('Đào tạo sản phẩm', content)
        self.assertLess(content.index('SOP &lt;b&gt;nội bộ&lt;/b&gt;'), content.index('Đào tạo toàn công ty'))

        selected = visit('director', root+'/new', **dict(session, department='all', title='Đào tạo nhóm chọn tên',
                                                       company_selected='1', attendee_seller='1'))
        self.assertIn('Người học (1)', selected)
        self.assertIn('name="company_selected" value="1" checked', selected)
        self.assertIn('Đào tạo nhóm chọn tên', visit('seller', root+'/8'))
        visit('qc-worker', root+'/8', 404)
        visit('director', root+'/8', action='invite', revision='0', company_selected='1', **{'attendee_qc-worker': '1'})
        self.assertIn('Đào tạo nhóm chọn tên', visit('qc-worker', '/notifications'))
        visit('sales-peer', root+'/8', 404)
        retry = visit('director', root+'/new', 422, **dict(session, department='all', company_selected='1'))
        self.assertIn('Chọn ít nhất một người tham gia.', retry)
        retry = visit('director', root+'/new', 422, **dict(session, location='', department='all',
                                                          company_selected='1', attendee_seller='1'))
        self.assertIn('name="attendee_seller" value="1" checked', retry)
        fields = dict(action='assess', revision='0', student='seller', result='pass', evidence='Đề kiểm tra SOP-08')
        visit('director', root+'/8', 422, **fields)
        with patch('training.local_now', return_value='2099-04-01T00:00'), patch('training_views.local_now', return_value='2099-04-01T00:00'):
            visit('seller', root+'/8', 403, **fields)
            visit('director', root+'/8', **fields)
            self.assertIn('Đạt đánh giá', visit('seller', root+'/8'))
            self.assertNotIn('SOP-08', visit('qc-worker', root+'/8'))
            visit('director', root+'/8', **dict(fields, revision='1', result='retry', evidence='Kiểm tra lại'))
            self.assertIn('Bản trước', visit('seller', root+'/8'))
            self.assertIn('Cần đào tạo lại', visit('seller', root+'/8'))
