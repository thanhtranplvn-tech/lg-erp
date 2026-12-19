import re
import unittest

import records
import test_quality_lots
from auth import add_user, login
from delivery_requests import URL
from workplace import incoming_notices


class DeliveryRequestTest(unittest.TestCase):
    def setUp(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.db, self.request = fixture.db, fixture.request
        with self.db:
            self.db.execute("UPDATE users SET modules=modules||',delivery' WHERE username='sales'")
            self.db.execute("UPDATE users SET modules=modules||',tasks' WHERE username='warehouse'")
        add_user(self.db, 'helper', 'test-delivery-helper', profile=('Hoàng', 'planning', 'Nhân viên'),
                 modules='warehouse,delivery,tasks')
        fixture.tokens['helper'] = login(self.db, 'helper', 'test-delivery-helper')
        self.form = dict(title='Nhận ALA và Green Coffee', kind='materials', department='planning',
                         project='Khách hàng mẫu', due='2099-06-01', token='a' * 32)

    def test_no_lot_named_owner_and_collaborator_receive_one_request(self):
        for actor in ('sales', 'warehouse'):
            page = self.request(actor, '/deliveries')[1]
            self.assertIn(f'href="{URL}"', page)
        self.assertIn('Chưa có lô mới đủ điều kiện giao', self.request('sales', '/deliveries')[1])
        form = self.request('sales', URL)[1]
        self.assertIn('class="recipient-summary"', form)
        self.assertIn('data-assignee', form)
        self.assertIn('value="planning" selected', form)
        token = re.search('name="token" value="([a-f0-9]+)"', form)[1]
        values = dict(self.form, token=token, assignee='warehouse', collaborator_helper='1')
        path, page = self.request('sales', URL, files=[('bao-giao.txt', b'test')], **values)
        self.assertIn('không tự nhập hoặc xuất kho', page)
        self.assertIn('bao-giao.txt', page)
        self.assertIn('Khách hàng mẫu', page)
        self.assertEqual(path, self.request('sales', URL, **values)[0])
        waiting = self.request('warehouse', path)[1]
        self.assertLess(waiting.index('value="receive"'), waiting.index('id="discussion"'))
        task = int(path.rsplit('/', 1)[1])
        for name in ('warehouse', 'helper'):
            self.assertEqual([task], [n[1] for n in incoming_notices(self.db, name, 'planning')])
            self.assertIn(self.form['title'], self.request(name, '/notifications')[1])
            self.assertIn(path, self.request(name, '/deliveries')[1])
        self.assertNotIn(self.form['title'], self.request('qa-lead', '/deliveries')[1])
        self.request('qa-staff', path, expected=404)
        self.assertIn(path, self.request('sales', '/workplace/sent')[1])
        self.assertEqual(self.db.execute('SELECT count(*) FROM deliveries').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM delivery_requests').fetchone()[0], 1)
        self.request('warehouse', path, action='receive', revision='0')
        self.assertIn('Đang xử lý', self.request('sales', '/deliveries')[1])

    def test_planning_can_coordinate_without_access_to_dispatch_or_old_files(self):
        with self.db:
            self.db.execute("UPDATE users SET modules='purchasing,tasks' WHERE username='helper'")
        self.assertIn(URL, self.request('helper', '/deliveries')[1])
        self.request('helper', '/deliveries/new/1', expected=403)
        self.request('helper', '/deliveries/1', expected=403)
        self.request('helper', URL + '?record=40', expected=403)
        self.request('helper', URL, expected=403, record='40', **self.form)
        path, _ = self.request('helper', URL, **self.form)
        self.assertIn(path, self.request('warehouse', '/deliveries')[1])
        self.assertIn(path, self.request('helper', '/deliveries')[1])

    def test_team_assignment_permissions_and_unreachable_recipients(self):
        self.request('qa-staff', URL, expected=403)
        self.request('qa-staff', URL, expected=403, **self.form)
        self.request('warehouse', URL, expected=403, assignee='helper', **self.form)
        for wrong in (dict(assignee='Anh Hưng'), dict(assignee='qa-staff'), dict(department='person:helper'),
                      dict(collaborator_helper='1'), dict(kind='dispatch'), dict(token='')):
            self.request('sales', URL, expected=422, **(self.form | wrong))
        with self.db:
            self.db.execute("UPDATE users SET active=0 WHERE username IN ('warehouse','helper')")
        self.request('sales', URL, expected=422, **self.form)
        with self.db:
            self.db.execute("UPDATE users SET active=1 WHERE username='warehouse'")
        self.request('sales', URL, expected=422, assignee='helper', **self.form)
        path, _ = self.request('sales', URL, **self.form)
        self.assertIn(path, self.request('warehouse', '/workplace/mine')[1])
        self.assertEqual(self.db.execute('SELECT owner FROM workplace_tasks WHERE id=?',
                                        (path.split('/')[-1],)).fetchone(), ('',))
        self.assertEqual(len(incoming_notices(self.db, 'warehouse', 'planning')), 1)

    def test_legacy_prefill_checks_access_and_prevents_repeated_routing(self):
        old = dict(title=self.form['title'], project='KH cũ', description='Nhận hàng ngày mai',
                   status='Mới', stage='Tiếp nhận', progress='0', owner='Anh Hưng, Anh Hoàng', extra_1='2 kiện')
        record = records.create_record(self.db, 'delivery', old, author='sales')
        detail = f'/records/delivery/{record}'
        start = f'{URL}?record={record}'
        self.assertIn(URL, self.request('sales', '/module/delivery')[1])
        self.assertIn('Chọn', self.request('sales', '/records/delivery', expected=422, **old)[1])
        self.assertIn(start, self.request('sales', detail)[1])
        page = self.request('sales', start)[1]
        self.assertIn('KH cũ', page)
        self.assertIn('2 kiện', page)
        self.assertNotIn('Anh Hưng', page)
        other = records.create_record(self.db, 'sales', old, author='sales')
        self.request('sales', URL + '?record=' + str(other), expected=404)
        self.request('sales', URL, expected=404, record=str(other), **self.form)
        path, _ = self.request('sales', URL, record=str(record), assignee='warehouse', **self.form)
        self.assertEqual(self.request('sales', start)[0], path)
        self.assertIn(path, self.request('sales', detail)[1])
        self.request('warehouse', path, action='receive', revision='0')
        self.assertIn('Đang xử lý', self.request('sales', detail)[1])
        self.request('sales', detail, status='Mới', stage='Tiếp nhận', progress='0', note='Đã chuyển')
        self.request('sales', URL, expected=422, record=str(record), **dict(self.form, token='b' * 32))
        self.assertEqual(self.db.execute('SELECT count(*) FROM delivery_requests').fetchone()[0], 1)
        self.assertEqual(self.db.execute('SELECT owner FROM work_records WHERE id=?', (record,)).fetchone()[0], old['owner'])
