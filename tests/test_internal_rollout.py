import json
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
from community_chat import CHAT_URL
from customer_handover_views import HANDOVER_URL
from legal_documents import LEGAL_URL
from production_plans import create_plan, update_plan


class InternalRolloutTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        path = Path(cls.directory.name) / 'erp.sqlite3'
        cls.server = create_server(path, 0)
        cls.addClassCleanup(cls.server.server_close)
        cls.db = sqlite3.connect(path)
        cls.addClassCleanup(cls.db.close)
        cls.tokens = {}
        for actor, name, department, position, modules in (
            ('ceo', 'Giám đốc', 'management', 'Tổng Giám đốc', 'tasks'),
            ('seller', 'Đỗ Kinh Doanh', 'sales', 'Nhân viên', 'crm'),
            ('backup', 'Nhân viên mới', 'qc', 'Nhân viên', 'department_membership_sales,crm'),
            ('outside', 'Ngoài nhóm', '', 'Nhân viên', ''),
        ):
            add_user(cls.db, actor, 'test-pass-internal-only', profile=(name, department, position), modules=modules)
            cls.tokens[actor] = login(cls.db, actor, 'test-pass-internal-only')
        cls.thread = threading.Thread(target=cls.server.serve_forever)
        cls.thread.start()
        cls.addClassCleanup(cls.thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def request(self, actor, path, *, fields=None, file=None, file_data=b'Test file body'):
        headers = {'Cookie': f'erp_session={self.tokens[actor]}'}
        data = None
        if fields is not None:
            fields = {'csrf': fingerprint(self.tokens[actor]), **fields}
            if file:
                headers['Content-Type'] = 'multipart/form-data; boundary=integration-test'
                parts = [f'--integration-test\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
                         for key, value in fields.items()]
                upload = (''.join(parts) + '--integration-test\r\nContent-Disposition: form-data; name="attachment"; '
                          f'filename="{file}"\r\n\r\n').encode()
                data = upload + file_data + b'\r\n--integration-test--\r\n'
            else:
                data = urlencode(fields).encode()
        base = f'http://127.0.0.1:{self.server.server_port}'
        with urlopen(Request(base + path, data=data, headers=headers), timeout=20) as response:
            return response.url.removeprefix(base), response.read().decode()

    def assert_denied(self, code, actor, path, **kwargs):
        with self.assertRaises(HTTPError) as error:
            self.request(actor, path, **kwargs)
        self.assertEqual(code, error.exception.code)
        error.exception.close()

    def test_z_library_downloads_approved_packet(self):
        from io import BytesIO
        from zipfile import ZipFile
        path, page = self.request('ceo', LEGAL_URL, fields={
            'action':'upload','section':'company','category':'Hồ sơ năng lực',
            'title':'Giới thiệu Life Gift','sharing':'external','video':'https://youtu.be/AbCd-12_345',
        },file='HSNL.pdf')
        doc = path.rsplit('/',1)[1]
        version = self.db.execute('SELECT id FROM legal_document_versions WHERE document=?',(doc,)).fetchone()[0]
        self.assertIn('Duyệt phiên bản',page)
        self.assertIn('www.youtube-nocookie.com/embed/AbCd-12_345', page)
        base = f'http://127.0.0.1:{self.server.server_port}'
        for suffix in (path, LEGAL_URL):
            request = Request(base + suffix, headers={'Cookie': f'erp_session={self.tokens["ceo"]}'})
            with urlopen(request, timeout=20) as response:
                policy = response.headers['Content-Security-Policy']
                self.assertEqual('frame-src https://www.youtube-nocookie.com' in policy, suffix == path)
                self.assertIn("frame-ancestors 'none'", policy)
        self.request('ceo',path,fields={'action':'approve','version':version})
        self.assertIn('Giới thiệu Life Gift',self.request('seller',LEGAL_URL+'?mode=share')[1])
        preview = f'{path}/file/{version}?preview=1'
        self.assertIn(preview, self.request('seller', LEGAL_URL)[1])
        viewer = self.request('seller', preview)[1]
        self.assertIn('Quay lại hồ sơ', viewer)
        edit_link = f'{path}?edit_expiry={version}'
        self.assertIn(edit_link, self.request('ceo', LEGAL_URL)[1])
        self.assertNotIn(edit_link, self.request('seller', LEGAL_URL)[1])
        correction = {'action':'correct_expiry','version':version,'last_change':'0','expires':'2095-12-31'}
        self.assert_denied(403,'seller',path,fields=correction)
        self.assertIn('31/12/2095',self.request('ceo',path,fields=correction)[1])
        self.assertIn('HSNL.pdf', viewer)
        title_edit = f'{path}?edit_title={version}'
        self.assertIn(title_edit, self.request('ceo', path)[1])
        self.assertNotIn('Sửa tên hồ sơ', self.request('seller', path)[1])
        self.assertIn(f'id="ten-{version}" open', self.request('ceo', title_edit)[1])
        rename = dict(action='correct_title', version=version, last_change=0, title='Tên hồ sơ đã sửa')
        self.assert_denied(403, 'seller', path, fields=rename)
        self.assert_denied(422, 'ceo', path, fields=dict(rename, title='   '))
        _, renamed = self.request('ceo', path, fields=rename)
        self.assertIn('Đã lưu tên hồ sơ', renamed)
        self.assertIn('Lịch sử sửa tên (1)', renamed)
        self.assertIn('<h1>Tên hồ sơ đã sửa</h1>', self.request('seller', path)[1])
        self.assertIn('Tên hồ sơ đã sửa', self.request('seller', preview)[1])
        self.assert_denied(422, 'ceo', path, fields=rename)
        packet = f'http://127.0.0.1:{self.server.server_port}{LEGAL_URL}/bundle?v={version}'
        with urlopen(Request(packet,headers={'Cookie':f'erp_session={self.tokens["seller"]}'}),timeout=20) as response:
            self.assertEqual(response.headers.get_content_type(),'application/zip')
            with ZipFile(BytesIO(response.read())) as archive:
                self.assertEqual(archive.read(f'HS-{doc}/v1/1-HSNL.pdf'),b'Test file body')
        self.request('ceo',path,fields={'action':'revoke','version':version})
        self.assert_denied(422,'seller',f'{LEGAL_URL}/bundle?v={version}')
        self.assert_denied(404,'seller',preview)
        self.assertIn('Sửa để phát hành lại',self.request('ceo',path)[1])
        correction = dict(action='revise',base=version,title='GPKD đã sửa',category='Đăng ký doanh nghiệp',
                          expires='2096-12-31',sharing='external',reference='GPKD-02')
        _, pending = self.request('ceo',path,fields=correction,file='GPKD-moi.pdf')
        self.assertIn('Duyệt phát hành lại',pending)
        new = self.db.execute('SELECT max(id) FROM legal_document_versions WHERE document=?',(doc,)).fetchone()[0]
        self.assert_denied(404,'seller',f'{path}/file/{new}')
        self.request('ceo',path,fields={'action':'approve','version':new})
        for actor in ('ceo', 'seller'):
            revised_viewer = self.request(actor, f'{path}/file/{new}?preview=1')[1]
            self.assertIn('<h1>GPKD đã sửa</h1>', revised_viewer)
            self.assertIn('GPKD-moi.pdf', revised_viewer)
            self.assertIn('<h1>GPKD đã sửa</h1>', self.request(actor, path)[1])
            self.assertIn('GPKD đã sửa', self.request(actor, LEGAL_URL)[1])
        self.assert_denied(404,'seller',preview)

    def test_crm_owner_and_company_plan_access(self):
        self.request('seller', '/customers', fields={'name': 'Khách Đức', 'phone': '0123456789'})
        customer, owner = self.db.execute("SELECT id,owner FROM customers WHERE name='Khách Đức'").fetchone()
        self.assertEqual(owner, 'seller')
        self.assertIn('Khách Đức', self.request('seller', '/crm?q=khach+duc')[1])
        self.assertIn(f'id="customer-{customer}"', self.request('seller', '/crm?mine=1')[1])
        self.assertNotIn(f'id="customer-{customer}"', self.request('seller', '/crm?q=zzz')[1])
        handover = f'{HANDOVER_URL}/{customer}'
        transfer = {'owner': 'backup', 'current_owner': 'seller', 'note': 'Đổi đầu mối'}
        self.assert_denied(403, 'seller', handover, fields=transfer)
        self.assert_denied(422, 'ceo', handover, fields={**transfer, 'owner': 'outside'})
        self.assertIn('seller → backup', self.request('ceo', handover, fields=transfer)[1])
        self.assert_denied(422, 'ceo', handover, fields=transfer)
        self.assertIn('Nhân viên mới', self.request('seller', '/crm')[1])
        self.assertNotIn(f'id="customer-{customer}"', self.request('seller', '/crm?mine=1')[1])
        customer_record = self.request('backup', '/crm?mine=1')[1]
        self.assertIn(f'id="customer-{customer}"', customer_record)
        self.assertIn('Mở hồ sơ khách hàng', customer_record)
        notices = self.request('backup', '/notifications')[1]
        self.assertIn('Đổi đầu mối', notices)
        event = self.db.execute("SELECT id FROM customer_owner_events WHERE next_owner='backup'").fetchone()[0]
        self.assert_denied(404, 'seller', '/notifications', fields={'action': 'open_handover', 'handover_event': event})
        self.request('backup', '/notifications', fields={'action': 'open_handover', 'handover_event': event})
        self.assertNotIn('Khách hàng được bàn giao', self.request('backup', '/notifications')[1])

        spec = dict(product='Sản phẩm công bố', quantity='100', unit='Hộp', lot='A1', line='L1',
                    response_due='2099-01-01', start='2099-01-02', finish='2099-01-03', delivery='2099-01-04',
                    customer_id=str(customer), company_view='1')
        shared = create_plan(self.db, 'factory', spec)
        private = create_plan(self.db, 'factory', {**spec, 'product': 'Nội bộ phòng', 'company_view': '0'})
        self.assert_denied(403, 'outside', '/production-plans')
        for identity in (shared, private):
            for revision, role, action in (
                ('0', 'production', 'submit'), ('1', 'management', 'approve'), ('2', 'production', 'publish'),
            ):
                update_plan(self.db, identity, 'factory', role, revision, {'action': action})
        self.assertNotIn('Nội bộ phòng', self.request('outside', '/production-plans')[1])
        shared_path = f'/production-plans/{shared}'
        self.assertIn('Nhân viên mới', self.request('outside', shared_path)[1])
        self.assert_denied(404, 'outside', f'/production-plans/{private}')
        self.assert_denied(403, 'outside', shared_path, fields={'action': 'approve', 'revision': '3'})
        update_plan(self.db, shared, 'factory', 'production', '3',
                    {**spec, 'action': 'revise', 'change_reason': 'Thu hẹp', 'company_view': '0'})
        self.assertIn('Phiên bản 1', self.request('outside', shared_path)[1])
        self.assert_denied(404, 'outside', shared_path + '?version=2')
        for revision, role, action in (
            ('4', 'production', 'submit'), ('5', 'management', 'approve'), ('6', 'production', 'publish'),
        ):
            update_plan(self.db, shared, 'factory', role, revision, {'action': action})
        self.assert_denied(403, 'outside', shared_path)

    def test_legal_versions_and_private_chat_attachments(self):
        upload = {'action': 'upload', 'title': 'Giấy chứng nhận', 'category': 'Pháp lý'}
        path, _ = self.request('ceo', LEGAL_URL, fields=upload, file='license.pdf')
        self.assert_denied(404, 'seller', path)
        version = self.db.execute('SELECT id FROM legal_document_versions').fetchone()[0]
        link = f'{path}/file/{version}'
        self.assert_denied(404, 'seller', link)
        self.assert_denied(403, 'seller', path, fields={'action': 'approve', 'version': version})
        self.request('ceo', path, fields={'action': 'approve', 'version': version})
        self.assertEqual('Test file body', self.request('seller', link)[1])
        self.assert_denied(403, 'outside', link)
        self.request('ceo', path, fields={'action': 'upload'}, file='update.pdf')
        self.assertIn('license.pdf', self.request('seller', path)[1])
        self.assertNotIn('update.pdf', self.request('seller', path)[1])

        thread, _ = self.request('seller', CHAT_URL, fields={'action': 'direct', 'person': 'backup'})
        same, _ = self.request('backup', CHAT_URL, fields={'action': 'direct', 'person': 'seller'})
        self.assertEqual(thread, same)
        attachment = b'x' * (10 * 1024 * 1024)
        self.request('seller', thread, fields={'action': 'message', 'body': 'Tài liệu kiểm tra <b>'}, file='report.pdf', file_data=attachment)
        self.assertIn('1 tin mới', self.request('backup', CHAT_URL)[1])
        self.assertNotIn('1 tin mới', self.request('seller', CHAT_URL)[1])
        self.assertIn(f'href="{thread}"', self.request('backup', '/notifications')[1])
        self.assertNotIn(f'href="{thread}"', self.request('outside', '/notifications')[1])
        counts = json.loads(self.request('backup', '/notifications/count')[1])
        self.assertEqual(counts['chat_unread'], 1)
        self.assertGreater(counts['chat'], 0)
        self.assertGreaterEqual(counts['unread'], 1)
        self.assertIn('&lt;b&gt;', self.request('backup', f'{thread}?q=tai+lieu')[1])
        fragment = self.request('backup', f'{thread}?refresh=1')[1]
        self.assertIn('data-chat-latest="', fragment)
        self.assertNotIn('data-chat-compose', fragment)
        chat = self.request('seller', thread)[1]
        self.assertIn('chat-sent', chat)
        self.assertLess(chat.index('class="chat-room"'), chat.index('class="chat-sidebar"'))
        self.assertIn('data-chat-tab="unread"', chat)
        self.assertIn('data-chat-count', chat)
        self.assertIn('aria-label="Liên kết công việc"', chat)
        self.assertNotIn('{home_icon(', chat)
        self.assertIn('data-chat-emoji-picker', chat)
        self.assertIn('aria-label="Chèn emoji"', chat)
        message = self.db.execute('SELECT id FROM community_messages').fetchone()[0]
        self.assertEqual(attachment.decode(), self.request('backup', f'{thread}/file/{message}')[1])
        self.assert_denied(404, 'outside', thread)
        self.assert_denied(404, 'outside', f'{thread}?refresh=1')
        self.assert_denied(404, 'outside', f'{thread}/file/{message}')
        self.assert_denied(404, 'ceo', thread, fields={'action': 'message', 'body': 'Test'})
        _, response = self.request('backup', thread, fields={'action': 'read', 'through': message, 'background': '1'})
        self.assertEqual(response, '')
        self.assertIn('0 tin mới', self.request('backup', CHAT_URL)[1])
        self.assertEqual(json.loads(self.request('backup', '/notifications/count')[1])['chat_unread'], 0)
        group, _ = self.request('backup', CHAT_URL, fields={'action': 'group', 'title': 'Cùng xử lý',
                                                           'member_seller': 'seller', 'member_ceo': 'ceo'})
        self.assertIn('Cùng xử lý', self.request('ceo', group)[1])
        self.request('backup', group, fields={'action': 'message', 'body': '😊❤️'})
        self.assertIn('<p class="chat-message-text">😊❤️</p>', self.request('ceo', group)[1])
        self.assert_denied(404, 'outside', group)
        self.request('ceo', '/notifications', fields={'action': 'read_all'})
        self.assertEqual(json.loads(self.request('ceo', '/notifications/count')[1])['chat_unread'], 0)
        self.assertEqual(json.loads(self.request('seller', '/notifications/count')[1])['chat_unread'], 1)

    def test_manage_group_members_and_own_messages(self):
        room, page = self.request('seller', CHAT_URL, fields={'action': 'group', 'title': 'Theo dõi dự án',
                                                             'member_backup': 'backup'})
        self.assertIn('Quản lý thành viên', page)
        self.assertNotIn('Quản lý thành viên', self.request('backup', room)[1])
        self.request('seller', room, fields={'action': 'message', 'body': 'Tài liệu trước khi thêm người'}, file='early.txt')
        thread = int(room.rsplit('/', 1)[1])
        early = self.db.execute('SELECT max(id) FROM community_messages WHERE thread=?', (thread,)).fetchone()[0]
        self.assert_denied(403, 'backup', room, fields={'action': 'member_add', 'person': 'outside'})
        self.assert_denied(422, 'seller', room, fields={'action': 'member_remove', 'person': 'seller'})
        self.request('seller', room, fields={'action': 'member_add', 'person': 'outside'})
        self.assertNotIn('Tài liệu trước khi thêm người', self.request('outside', room)[1])
        self.assert_denied(404, 'outside', f'{room}/file/{early}')
        self.assert_denied(404, 'outside', room, fields={'action': 'react', 'message_id': early, 'reaction': 'love'})

        self.request('seller', room, fields={'action': 'message', 'body': 'Tin nhắn mới cho cả nhóm'}, file='recent.txt')
        recent = self.db.execute('SELECT max(id) FROM community_messages WHERE thread=?', (thread,)).fetchone()[0]
        fragment = self.request('seller', f'{room}?refresh=1')[1]
        self.assertIn(f'data-chat-latest="{recent}"', fragment)
        self.assertIn('Tin nhắn mới cho cả nhóm', self.request('outside', room)[1])
        fields = {'action': 'react', 'message_id': recent, 'reaction': 'love'}
        self.request('backup', room, fields=fields)
        reacted = self.request('seller', f'{room}?refresh=1')[1]
        self.assertNotEqual(reacted, fragment)
        self.assertIn('Yêu thích · 1', reacted)
        self.assertIn('value="clear" aria-label="Yêu thích" title="Yêu thích" aria-pressed="true"',
                      self.request('backup', room)[1])
        self.request('backup', room, fields=fields)
        self.assertEqual(reacted, self.request('seller', f'{room}?refresh=1')[1])
        self.request('backup', room, fields={**fields, 'reaction': 'sad'})
        self.assertIn('Buồn · 1', self.request('seller', room)[1])
        self.request('backup', room, fields={**fields, 'reaction': 'clear'})
        self.assertNotIn('Buồn · 1', self.request('seller', room)[1])
        self.assert_denied(422, 'backup', room, fields={**fields, 'reaction': 'invalid'})
        for action in ('recall', 'delete'):
            self.assert_denied(403, 'backup', room, fields={'action': action, 'message_id': recent})

        self.request('seller', room, fields={'action': 'recall', 'message_id': recent})
        recalled = self.request('backup', room)[1]
        self.assertIn('Tin nhắn đã được thu hồi', recalled)
        self.assertNotIn('Tin nhắn mới cho cả nhóm', recalled)
        self.assert_denied(404, 'backup', f'{room}/file/{recent}')
        self.assert_denied(404, 'backup', room, fields=fields)
        self.assertNotIn('Tin nhắn mới cho cả nhóm', self.request('backup', f'{room}?q=tin+nhan+moi')[1])

        self.request('seller', room, fields={'action': 'delete', 'message_id': early})
        self.assertNotIn('Tài liệu trước khi thêm người', self.request('seller', room)[1])
        self.assert_denied(404, 'seller', f'{room}/file/{early}')
        self.assertIn('Tài liệu trước khi thêm người', self.request('backup', room)[1])
        self.assertEqual('Test file body', self.request('backup', f'{room}/file/{early}')[1])

        self.request('seller', room, fields={'action': 'member_remove', 'person': 'backup'})
        self.assert_denied(404, 'backup', room)
        self.assert_denied(404, 'backup', f'{room}/file/{early}')
        self.assert_denied(404, 'backup', room, fields={'action': 'message', 'body': 'Đã rời nhóm'})
        self.assertNotIn('Theo dõi dự án', self.request('backup', CHAT_URL)[1])
        self.request('seller', room, fields={'action': 'member_add', 'person': 'backup'})
        self.assertNotIn('Tài liệu trước khi thêm người', self.request('backup', room)[1])
        self.assert_denied(404, 'backup', f'{room}/file/{early}')

        direct, _ = self.request('seller', CHAT_URL, fields={'action': 'direct', 'person': 'backup'})
        self.assert_denied(403, 'seller', direct, fields={'action': 'member_add', 'person': 'outside'})
