import re
import unittest

import test_quality_lots
from auth import add_user, login
from operations import work_items, report_rows
from records import RA_PHASES, RA_STATES


class RegulatoryRecordsTest(unittest.TestCase):
    def test_registration_attachments_and_assignment(self):
        f = test_quality_lots.QualityLotTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        for name in ('ra-one', 'ra-two'):
            add_user(f.db, name, 'test-ra-only-password', profile=(name, 'ra', 'Nhân viên'), modules='ra,tasks')
            f.tokens[name] = login(f.db, name, 'test-ra-only-password')
        visit = f.request
        page = visit('ra-one', '/module/ra')[1]
        for choice in (*RA_PHASES, *RA_STATES):
            self.assertIn('>' + choice + '</option>', page)
        self.assertIn('<label>Hồ sơ<input', page)
        self.assertIn('value="ra-two"', page)
        self.assertNotIn('value="warehouse"', page)
        data = dict(title='Hồ sơ thử RA', stage='Làm mẫu', status='Đang xử lý', progress='15',
                    owner='ra-two', extra_0='Công văn thay đổi', due_date='2025-01-02')
        for invalid in (dict(owner='sales'), dict(stage='Sản xuất'), dict(status='Mới')):
            visit('ra-one', '/records/ra', expected=422, **(data | invalid))
        path, page = visit('ra-one', '/records/ra', files=[('one.txt', b'one'), ('two.txt', b'two')], **data)
        self.assertIn('02/01/2025', page)
        register = visit('ra-one', '/module/ra')[1].split('class="record-results"', 1)[1]
        for text in ('Làm mẫu', 'ra-two', '02/01/2025', 'Đang xử lý'):
            self.assertIn(text, register)
        self.assertIn('Công văn thay đổi', page)
        self.assertIn('one.txt', page)
        self.assertIn('two.txt', page)
        file = re.search(r'href="(/records/ra/\d+/attachments/\d+)', page)[1]
        self.assertEqual(visit('ra-two', file)[1], 'two')
        visit('sales', file, expected=403)
        notices = visit('ra-two', '/notifications')[1]
        self.assertIn('Hồ sơ RA được giao', notices)
        event = re.search(r'name="research_event" value="(\d+)"', notices)[1]
        visit('ra-two', '/notifications', action='open_research', research_event=event, expected=403)
        self.assertEqual(visit('ra-two', '/notifications', action='open_ra', research_event=event)[0], path)
        data.update(note='Đã gửi', stage='Nộp hồ sơ', status='Chờ duyệt')
        visit('ra-two', path, files=[('three.txt', b'new')], **data)
        self.assertNotIn('Hồ sơ RA được giao', visit('ra-two', '/notifications')[1])
        data.update(status='Hoàn thành')
        detail = visit('ra-two', path, **data)[1]
        for name in ('one.txt', 'two.txt', 'three.txt', 'Hoàn thành · 100%'):
            self.assertIn(name, detail)
        self.assertEqual(report_rows(work_items(f.db, ['ra']), '2026-12-18', 'overdue')[0]['overdue'], 0)
        self.assertIn(path, visit('ra-one', '/module/ra?status=Ho%C3%A0n%20th%C3%A0nh')[1])
        with f.db:
            f.db.execute("UPDATE work_records SET stage='Hồ sơ và nhãn',status='Mới',owner='Người cũ' WHERE id=?",
                         (path.split('/')[-1],))
        page = visit('ra-one', path)[1]
        self.assertIn('Người cũ', page)
        self.assertIn('Hồ sơ và nhãn', page)
        self.assertIn('Đã hủy', visit('ra-one', path, **dict(data, status='Đã hủy'))[1])
        self.assertEqual(report_rows(work_items(f.db, ['ra']), '2026-12-18', 'active')[0]['active'], 0)
