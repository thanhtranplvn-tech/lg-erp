import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import create_server
from auth import add_user, fingerprint, initialize_auth, login
from crm import initialize
from meetings import MEETING_SCHEMA, create_meeting, get_meeting, initialize_meetings, notifications, update_meeting


class MeetingTest(unittest.TestCase):
    def test_existing_customer_meetings_survive_migration(self):
        with sqlite3.connect(':memory:') as db:
            initialize(db)
            initialize_auth(db)
            db.execute(MEETING_SCHEMA.format(table='customer_meetings').replace('customer INTEGER REFERENCES',
                                                                               'customer INTEGER NOT NULL REFERENCES'))
            db.execute("""
                CREATE TABLE meeting_invitees (
                    meeting INTEGER NOT NULL REFERENCES customer_meetings(id), username TEXT NOT NULL,
                    response TEXT NOT NULL DEFAULT 'pending', note TEXT NOT NULL DEFAULT '', PRIMARY KEY(meeting,username)
                )
            """)
            db.execute("INSERT INTO customers(id,name) VALUES (1,'Existing customer')")
            db.execute("""
                INSERT INTO customer_meetings(id,customer,organizer,title,start,end,location,agenda,support)
                VALUES (15,1,'seller','Existing meeting','2099-01-01T09:00','2099-01-01T10:00','Office','Agenda','')
            """)
            db.execute("INSERT INTO meeting_invitees VALUES (15,'director','accept','Confirmed')")
            db.commit()
            initialize_meetings(db)
            initialize_meetings(db)
            self.assertEqual(get_meeting(db, 15, 'director')['my_response'], 'accept')
            self.assertEqual(get_meeting(db, 15, 'director')['customer_name'], 'Existing customer')
            self.assertEqual(db.execute('PRAGMA foreign_keys').fetchone()[0], 1)
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_crm_and_workplace_routes(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'meetings.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                tokens = {}
                for username, team, modules in (
                    ('seller', 'sales', 'crm,tasks'), ('director', 'management', 'tasks'), ('other', 'qa', 'tasks')
                ):
                    add_user(db, username, 'meeting-test-only', profile=(username, team, 'Test'), modules=modules)
                    tokens[username] = login(db, username, 'meeting-test-only')
                add_user(db, 'admin', 'meeting-test-only', 'admin')
                tokens['admin'] = login(db, 'admin', 'meeting-test-only')
                db.execute("INSERT INTO customers(id,name) VALUES (800,'Sample customer')")
                db.commit()
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_routes(server.server_port, tokens, db)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_routes(self, port, tokens, db):
        base = f'http://127.0.0.1:{port}'

        def request(user, path, **fields):
            token = tokens[user]
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            with urlopen(Request(base + path, data=data, headers={'Cookie': f'erp_session={token}'}), timeout=5) as page:
                return page.url.removeprefix(base), page.read().decode()

        self.assertIn('/meetings/new?customer=800', request('seller', '/crm')[1])
        form = request('seller', '/meetings/new?customer=800')[1]
        self.assertIn('value="800" selected', form)
        self.assertIn('Mời người tham gia', form)
        self.assertIn('name="invite_other"', form)
        self.assertIn('Tạo khách hàng mới', form)
        _, draft = request('seller', '/meetings/new', action='create_customer', new_name='Khách mới',
                           new_email='meeting-customer@example.test', title='Meeting test', invite_director='1')
        new_id = db.execute("SELECT id FROM customers WHERE email='meeting-customer@example.test'").fetchone()[0]
        self.assertIn(f'value="{new_id}" selected', draft)
        self.assertIn('value="Meeting test"', draft)
        self.assertIn('name="invite_director" value="1" checked', draft)
        self.assertEqual(db.execute('SELECT count(*) FROM customer_meetings').fetchone()[0], 0)
        with self.assertRaises(HTTPError) as duplicate:
            request('seller', '/meetings/new', action='create_customer', new_name='Khách trùng',
                    new_email='meeting-customer@example.test')
        self.assertEqual(duplicate.exception.code, 422)
        path, _ = request('seller', '/meetings/new', customer=str(new_id), invite_director='1', title='Meeting test',
                          start='2099-05-01T09:00', end='2099-05-01T10:00', location='https://example.com/meeting',
                          agenda='Trao đổi sản phẩm', support='Hỗ trợ thương lượng')
        self.assertIn('Lời mời họp khách hàng · Meeting test', request('director', '/notifications')[1])
        self.assertIn('Phản hồi lời mời họp', request('director', '/workplace/queue?module=meetings')[1])
        self.assertNotIn('Thông báo lịch họp', request('director', '/meetings')[1])
        self.assertIn('"unread": 1', request('director', '/notifications/count')[1])
        self.assertIn('Mở link họp', request('director', path)[1])
        with self.assertRaises(HTTPError) as private:
            request('other', path)
        self.assertEqual(private.exception.code, 404)
        request('director', path, action='accept', revision='0')
        with patch('training.local_now', return_value='2099-05-01T08:00'):
            _, director_home = request('director', '/')
            _, other_home = request('other', '/')
        self.assertIn('<time class="home-time" datetime="2099-05-01T09:00">09:00</time>', director_home)
        self.assertIn(f'class="home-row" href="{path}"', director_home)
        self.assertNotIn(f'class="home-row" href="{path}"', other_home)
        self.assertIn('Xác nhận tham dự · Meeting test', request('seller', '/notifications')[1])
        self.assertIn('"unread": 0', request('director', '/notifications/count')[1])
        self.assertNotIn('Meeting test', request('director', '/workplace/queue?module=meetings')[1])
        with self.assertRaises(HTTPError) as invite_denied:
            request('director', path, action='invite', revision='1', invite_other='1')
        self.assertEqual(invite_denied.exception.code, 403)
        self.assertIn('Mời thêm người', request('seller', path)[1])
        request('seller', path, action='invite', revision='1', invite_other='1')
        self.assertIn('Lời mời họp khách hàng · Meeting test', request('other', '/notifications')[1])
        self.assertIn('director · Xác nhận tham dự', request('other', path)[1])
        db.execute("UPDATE customer_meetings SET start='2020-05-01T09:00',end='2020-05-01T10:00'")
        db.commit()
        request('seller', path, action='complete', revision='2', outcome='Đã thống nhất quy cách', next_step='Gửi báo giá')
        self.assertIn('Đã thống nhất quy cách', request('director', path)[1])
        internal_form = request('other', '/meetings/new')[1]
        self.assertIn('Họp nội bộ', internal_form)
        self.assertNotIn('name="customer"', internal_form)
        internal, _ = request('other', '/meetings/new', kind='internal', invite_director='1', title='Họp nội bộ QA',
                              start='2099-06-01T09:00', end='2099-06-01T10:00', location='Phòng họp',
                              agenda='Kế hoạch tuần')
        self.assertIn('Lời mời họp nội bộ · Họp nội bộ QA', request('director', '/notifications')[1])
        self.assertIn('Họp nội bộ', request('director', internal)[1])
        self.assertIn('Họp nội bộ QA', request('admin', '/meetings?scope=all')[1])
        self.assertIn('Sửa lịch họp', request('admin', internal)[1])
        request('admin', internal, action='edit', revision='0', title='Họp nội bộ QA', agenda='Kế hoạch tuần',
                start='2099-06-01T14:00', end='2099-06-01T15:00', location='Phòng họp')
        self.assertIn('01/06/2099 14:00', request('director', internal)[1])
        self.assertIn('Lịch họp đã thay đổi', request('other', '/notifications')[1])
        with self.assertRaises(HTTPError) as forbidden_delete:
            request('other', internal, action='delete', revision='1', confirm_code='LH-000002')
        self.assertEqual(forbidden_delete.exception.code, 403)
        with self.assertRaises(HTTPError) as wrong_code:
            request('admin', internal, action='delete', revision='1', confirm_code='LH-000000')
        self.assertEqual(wrong_code.exception.code, 422)
        self.assertIsNone(db.execute('SELECT customer FROM customer_meetings WHERE id=?', (internal.split('/')[-1],)).fetchone()[0])
        with self.assertRaises(HTTPError) as denied:
            request('other', '/meetings/new', customer='800', title='Họp khách')
        self.assertEqual(denied.exception.code, 403)
        code = f'LH-{int(internal.split("/")[-1]):06d}'
        request('admin', internal, action='delete', revision='1', confirm_code=code)
        with self.assertRaises(HTTPError) as deleted:
            request('director', internal)
        self.assertEqual(deleted.exception.code, 404)
        self.assertNotIn('Họp nội bộ QA', request('director', '/notifications')[1])

    def test_invitation_and_reschedule(self):
        with sqlite3.connect(':memory:') as db:
            initialize(db)
            initialize_auth(db)
            initialize_meetings(db)
            add_user(db, 'director', 'meeting-test-only', profile=('Director', 'management', 'BOD'), modules='tasks')
            db.execute("INSERT INTO customers(name) VALUES ('Sample')")
            db.commit()
            fields = dict(customer='1', title='Họp khách', start='2099-05-01T09:00', end='2099-05-01T10:00',
                          location='Văn phòng', agenda='Trao đổi sản phẩm', support='Hỗ trợ thương lượng',
                          **{'invite_director': '1'})
            meeting = create_meeting(db, 'seller', fields)
            self.assertIsNone(get_meeting(db, meeting, 'unrelated'))
            self.assertEqual(len(notifications(db, 'director')), 1)
            with self.assertRaises(PermissionError):
                update_meeting(db, meeting, 'unrelated', dict(action='accept', revision='0'))
            with self.assertRaises(PermissionError):
                update_meeting(db, meeting, 'director', dict(action='cancel', revision='0'))
            update_meeting(db, meeting, 'director', dict(action='reschedule', revision='0', note='Dời sang buổi chiều'))
            self.assertEqual(len(notifications(db, 'seller')), 1)
            update_meeting(db, meeting, 'seller',
                           dict(fields, action='edit', revision='1', start='2099-05-01T15:00', end='2099-05-01T16:00'))
            with self.assertRaises(ValueError):
                update_meeting(db, meeting, 'director', dict(action='accept', revision='1'))
            update_meeting(db, meeting, 'director', dict(action='accept', revision='2'))
            self.assertEqual(get_meeting(db, meeting, 'director')['start'], '2099-05-01T15:00')
            update_meeting(db, meeting, 'seller', dict(action='cancel', revision='3', note='Khách hủy lịch'))
            self.assertEqual(get_meeting(db, meeting, 'director')['state'], 'cancelled')
