import re
import sqlite3
import unittest

import chat_storage
import test_quality_lots
from community_chat import CHAT_URL, change_chat
from workplace import create_task


class ChatStorageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = test_quality_lots.QualityLotTest()
        cls.addClassCleanup(cls.fixture.doCleanups)
        cls.fixture.setUp()
        cls.seed = sqlite3.connect(':memory:')
        cls.addClassCleanup(cls.seed.close)
        cls.fixture.db.backup(cls.seed)

    def setUp(self):
        self.db = self.fixture.db
        self.seed.backup(self.db)
        self.request = self.fixture.request
        self.thread = change_chat(self.db, None, 'sales', dict(action='group', title='Thử nghiệm',
                                                             member_1='admin', member_2='warehouse'), None)
        self.room = f'{CHAT_URL}/{self.thread}'

    def send(self, days=40):
        change_chat(self.db, self.thread, 'sales', dict(action='message', body='Tin riêng', work_link='/workplace/1'),
                    ('tai-lieu.txt', b'data'))
        key = self.db.execute('SELECT max(id) FROM community_messages').fetchone()[0]
        with self.db:
            self.db.execute("UPDATE community_messages SET sent_at=datetime('now',?) WHERE id=?",
                            (f'-{days} days', key))
        return key

    def read(self, actor, key):
        self.request(actor, self.room, action='read', through=str(key))

    def expire(self):
        with self.db:
            self.db.execute("UPDATE community_file_pending SET expires=datetime('now','-1 minute')")
        chat_storage.sweep(self.db)

    def test_only_read_unprotected_chat_files_expire_with_notice(self):
        saved, old, fresh = self.send(), self.send(), self.send(2)
        self.read('admin', fresh)
        storage = chat_storage.STORAGE
        self.request('sales', storage, expected=403)
        self.request('warehouse', storage, action='enable', confirm='yes', expected=403)
        self.request('admin', storage, action='enable', expected=422)
        self.assertFalse(chat_storage.enabled(self.db))
        self.request('admin', storage, action='enable', confirm='yes')
        self.assertNotIn('Tin riêng', self.request('admin', storage)[1])
        chat_storage.sweep(self.db)
        self.assertEqual(chat_storage.totals(self.db), (3, 12, 0, 0, 0))
        self.read('warehouse', fresh)
        chat_storage.sweep(self.db)
        self.assertEqual(chat_storage.totals(self.db), (3, 12, 2, 8, 2))
        self.assertIn('Lưu tin để giữ tệp', self.request('warehouse', self.room)[1])
        self.request('admin', self.room, action='save', message_id=str(saved))
        self.assertIn('Tin riêng', self.request('admin', chat_storage.SAVED)[1])
        self.assertNotIn('Tin riêng', self.request('warehouse', chat_storage.SAVED)[1])
        self.expire()
        self.assertEqual(chat_storage.totals(self.db), (2, 8, 0, 0, 0))
        self.request('admin', f'{self.room}/file/{old}', expected=404)
        self.assertIn('Tệp đã hết hạn', self.request('sales', self.room)[1])
        self.assertEqual(('Tin riêng', '/workplace/1', None), self.db.execute(
            'SELECT body,work_link,content FROM community_messages WHERE id=?', (old,)).fetchone())
        self.assertEqual('data', self.request('warehouse', f'{self.room}/file/{saved}')[1])
        self.request('admin', self.room, action='unsave', message_id=str(saved))
        chat_storage.sweep(self.db)
        self.request('admin', storage, action='disable')
        self.expire()
        self.assertEqual(chat_storage.totals(self.db), (2, 8, 1, 4, 0))

    def test_shared_bytes_survive_chat_recall_without_exposing_private_data(self):
        import attachment_store
        payload = b'Test storage' * 5000
        change_chat(self.db, self.thread, 'sales', dict(action='message', body='Tin riêng'),
                    ('chat.txt', payload))
        key = self.db.execute('SELECT max(id) FROM community_messages').fetchone()[0]
        task = create_task(self.db, 'admin', 'management', dict(title='Hồ sơ kiểm tra', department='sales',
                           due='2099-01-01'), attachment=[('attachment.txt', payload)])
        self.assertEqual(chat_storage.totals(self.db)[1], len(payload))
        link = self.db.execute('SELECT file_data FROM workplace_task_files WHERE task_id=?', (task,)).fetchone()[0]
        self.assertIsInstance(link, int)
        self.assertEqual(self.db.execute('SELECT refs FROM attachment_objects WHERE id=?', (link,)).fetchone()[0], 2)
        self.request('sales', self.room, action='recall', message_id=str(key))
        self.assertEqual(self.db.execute('SELECT refs FROM attachment_objects WHERE id=?', (link,)).fetchone()[0], 1)
        self.assertEqual(attachment_store.load(self.db, link), payload)
        attachment_store.verify(self.db)

    def test_task_and_event_files_survive_cleanup_and_recall(self):
        key = self.send()
        task = create_task(self.db, 'admin', 'management', dict(title='Hồ sơ thử', department='sales',
                          due='2099-01-01'), attachment=[('tai-lieu.txt', b'data'), ('old.txt', b'old')])
        url = f'{self.room}/archive/{key}'
        self.assertIn('Hồ sơ thử', self.request('admin', url)[1])
        self.request('qc-staff', url, expected=404)
        self.request('warehouse', url, task=str(task), expected=403)
        self.request('admin', url, task='99999', expected=403)
        self.request('admin', url, task=str(task))
        self.request('admin', url, task=str(task))
        self.read('admin', key)
        self.read('warehouse', key)
        self.request('admin', chat_storage.STORAGE, action='enable', confirm='yes')
        chat_storage.sweep(self.db)
        self.expire()
        self.request('admin', url, expected=404)
        self.request('admin', url, task=str(task), expected=404)
        self.request('sales', self.room, action='recall', message_id=str(key))
        self.assertEqual([(b'data',)], self.db.execute('SELECT file_data FROM workplace_task_files').fetchall())
        self.assertEqual([(b'old',), (b'data',)], self.db.execute(
            'SELECT file_data FROM workplace_event_files ORDER BY id').fetchall())
        self.assertNotIn('Tin riêng', self.request('admin', f'/workplace/{task}')[1])

    def test_saves_respect_recall_membership_and_light_sync(self):
        key = self.send()
        poll = self.room + '?refresh=1'
        stamp = re.search('data-chat-sync="([a-f0-9]+)"', self.request('admin', poll)[1])[1]
        self.request('admin', poll + '&since=' + stamp, expected=204)
        self.request('admin', self.room, action='save', message_id=str(key))
        self.assertIn('Tin đã lưu', self.request('admin', poll + '&since=' + stamp)[1])
        self.request('sales', self.room, action='member_remove', person='admin')
        self.request('admin', poll + '&since=' + stamp, expected=404)
        self.assertNotIn('Tin riêng', self.request('admin', chat_storage.SAVED)[1])
        self.request('sales', self.room, action='member_add', person='admin')
        self.request('admin', self.room, action='save', message_id=str(key), expected=404)
        self.request('admin', f'{self.room}/archive/{key}', expected=404)
        self.request('warehouse', self.room, action='save', message_id=str(key))
        self.request('sales', self.room, action='recall', message_id=str(key))
        self.assertNotIn('Tin riêng', self.request('warehouse', chat_storage.SAVED)[1])
        self.assertEqual(0, self.db.execute('SELECT count(*) FROM community_saved_messages').fetchone()[0])
