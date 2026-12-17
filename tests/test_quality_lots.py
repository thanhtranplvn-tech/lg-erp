import json
import re
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import create_server
from auth import add_user, fingerprint, login
from quality import available_inputs


class QualityLotTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.server = create_server(Path(directory.name) / 'quality.sqlite3', 0)
        self.addCleanup(self.server.server_close)
        self.db = sqlite3.connect(self.server.database)
        self.addCleanup(self.db.close)
        self.tokens = {}
        for name, team, position, modules in (
            ('warehouse', 'planning', 'Nhân viên', 'warehouse,purchasing,products,delivery'),
            ('qc-staff', 'qc', 'Nhân viên', 'qc,tasks'),
            ('qc-lead', 'qc', 'Trưởng phòng QC', 'qc,tasks'),
            ('qa-lead', 'qa', 'Trưởng phòng QA', 'qa,tasks,products'),
            ('qa-staff', 'qa', 'Nhân viên', 'qa,tasks'),
            ('production', 'production', 'Nhân viên', 'production,tasks'),
            ('sales', 'sales', 'Nhân viên', 'crm,tasks,sales,products'),
            ('admin', 'management', 'Quản trị', ''),
        ):
            add_user(self.db, name, 'test-quality-password', 'admin' if name == 'admin' else 'member',
                     profile=(name, team, position), modules=modules)
            self.tokens[name] = login(self.db, name, 'test-quality-password')
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.thread.start()
        self.addCleanup(self.thread.join)
        self.addCleanup(self.server.shutdown)
        self.material, _ = self.request('warehouse', '/purchase-materials/new', name='Nguyên liệu kiểm tra',
                                        kind='material', unit='kg', pack='Bao')

    def request(self, actor, path, *, files=(), expected=200, **fields):
        token = self.tokens[actor]
        base = f'http://127.0.0.1:{self.server.server_port}'
        headers = {'Cookie': f'erp_session={token}'}
        values = dict(csrf=fingerprint(token), **fields)
        data = urlencode(values).encode() if fields else None
        if files:
            boundary = 'quality-lot-test'
            parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                     for key, value in values.items()]
            parts.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="{name}"\r\n\r\n'.encode()
                         + payload + b'\r\n' for name, payload in files)
            data = b''.join(parts) + f'--{boundary}--\r\n'.encode()
            headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
        request = Request(base + path, data=data, headers=headers)
        try:
            response = urlopen(request, timeout=10)
        except HTTPError as error:
            response = error
        with closing(response):
            if isinstance(expected, tuple):
                self.assertIn(response.status, expected)
                return response.status, response.read().decode()
            self.assertEqual(response.status, expected, (actor, path, fields.get('action')))
            return response.url.removeprefix(base), response.read().decode()

    def receive(self, lot, *, expiry='2099-01-01'):
        path, page = self.request('warehouse', self.material, action='receive', lot=lot, quantity='10,5',
                                  manufactured='2025-01-01', expiry=expiry)
        self.assertEqual(path, self.material)
        self.assertIn('Cách ly', page)
        return re.search(r'href="(/records/quality-lots/\d+)">' + lot, page)[1]

    def test_warehouse_registers_legacy_material_with_counted_stock(self):
        material = int(self.material.rsplit('/', 1)[1])
        with self.db:
            legacy = self.db.execute("""INSERT INTO material_lots
                (material_id,lot,manufactured,expiry,quantity,received_by)
                VALUES (?,'NL-CU','2025-01-01','2099-01-01','25','warehouse')
            """, (material,)).lastrowid
        self.assertIn('Chuyển lô cũ sang QC', self.request('warehouse', self.material)[1])
        fields = dict(action='enroll_existing_lot', material_lot_id=str(legacy), available_quantity='6,5')
        self.request('qa-lead', self.material, expected=403, **fields)
        self.request('warehouse', self.material, expected=422, **dict(fields, available_quantity='26'))
        _, page = self.request('warehouse', self.material, **fields)
        self.assertNotIn('Chuyển lô cũ sang QC', page)
        case = re.search(r'href="(/records/quality-lots/\d+)">NL-CU', page)[1]
        self.assertIn(case, self.request('qc-staff', '/workplace/queue')[1])
        saved = self.db.execute("""SELECT q.status,q.material_opening_quantity,r.quantity
            FROM quality_lots q JOIN material_lots r ON r.id=q.material_lot_id WHERE r.id=?
        """, (legacy,)).fetchall()
        self.assertEqual(saved, [('testing', '6.5', '25')])
        self.request('warehouse', self.material, expected=422, **fields)
        self.assertEqual(list(available_inputs(self.db, 0)), [])
        self.action('qc-staff', case, 'test', 0, code='QC-NL-CU', standard='TCCS-01',
                    result='pass', conclusion='Đạt')
        self.action('qa-lead', case, 'review', 1)
        self.action('qc-lead', case, 'release', 2)
        self.assertEqual([str(row[3]) for row in available_inputs(self.db, 0)], ['6.5'])

    def action(self, actor, case, action, revision, **fields):
        return self.request(actor, case, action=action, revision=str(revision), **fields)[1]

    def test_receipt_qc_qa_and_retest_preserve_evidence_permissions_and_notices(self):
        case = self.receive('NL-TEST')
        self.assertIn(case, self.request('qc-staff', '/workplace/queue')[1])
        self.assertIn('Chờ QC', self.request('qc-staff', '/notifications')[1])
        notice = json.loads(self.request('qc-staff', '/notifications/count')[1])['quality']
        self.assertGreater(notice, 0)
        self.request('sales', '/notifications', action='open_quality', quality_event=str(notice), expected=404)
        self.assertEqual(case, self.request('qc-staff', '/notifications', action='open_quality',
                                            quality_event=str(notice))[0])
        self.assertEqual(json.loads(self.request('qc-staff', '/notifications/count')[1])['quality'], 0)
        self.assertIn(case, self.request('qc-staff', '/workplace/queue?module=quality-lots')[1])
        self.request('sales', case, expected=403)
        self.action('qa-lead', case, 'test', 0, expected=403, result='pass')
        self.action('qc-staff', case, 'test', 0, code='QC-NL-TEST', standard='TCCS-01',
                    result='fail', conclusion='Chỉ tiêu A không đạt',
                    files=(('result.txt', b'evidence'), ('report.pdf', b'%PDF-test')))
        self.assertIn(case, self.request('qa-lead', '/workplace/queue')[1])
        self.assertIn('Không đạt', self.request('warehouse', case)[1])
        self.action('qc-staff', case, 'test', 1, expected=403, result='pass', conclusion='Mẫu đạt')
        page = self.request('qa-lead', case)[1]
        link = re.search(r'href="(' + case + r'/files/\d+)\?preview=1" title="Xem trước">result.txt', page)[1]
        self.assertEqual(self.request('qa-lead', link)[1], 'evidence')
        self.request('sales', link, expected=403)
        self.action('qa-lead', case, 'retest', 1, expected=422)
        self.action('qa-lead', case, 'retest', 1, note='QA phê duyệt kiểm lại có lý do')
        self.action('qc-staff', case, 'test', 2, result='pass', conclusion='Kết quả lần hai đạt')
        self.action('qa-lead', case, 'review', 2, expected=422)
        self.action('qa-staff', case, 'review', 3, expected=403)
        self.action('qa-lead', case, 'review', 3, note='Đã xem cả hai lần thử')
        self.action('admin', case, 'release', 4, expected=403)
        self.action('qc-staff', case, 'release', 4, expected=403)
        released = self.action('qc-lead', case, 'release', 4)
        for fragment in ('Được xuất dùng', 'Lần 1', 'Lần 2', 'Chỉ tiêu A không đạt', 'report.pdf', 'qc-lead'):
            self.assertIn(fragment, released)
        qc_record = self.db.execute("SELECT id FROM work_records WHERE code='QC-NL-TEST'").fetchone()[0]
        self.request('qc-lead', f'/records/qc/{qc_record}', expected=403, action='details', revision='2', code='REWRITE')
        self.assertNotIn(case, self.request('qc-lead', '/workplace/queue')[1])

    def test_double_submission_records_one_result_and_expired_lot_stays_quarantined(self):
        case = self.receive('NL-EXPIRED', expiry='2025-06-01')

        def report(_):
            return self.request('qc-staff', case, expected=(200, 422), action='test', revision='0',
                                code='QC-EXPIRED', standard='TCCS-02', result='pass', conclusion='Kết quả đã ghi')

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(report, range(2)))
        self.assertEqual(self.db.execute('SELECT count(*) FROM qc_attempts').fetchone()[0], 1)
        self.assertEqual(sorted(status for status, _ in responses), [200, 422])
        self.action('qa-lead', case, 'review', 1)
        page = self.action('qc-lead', case, 'release', 2, expected=422)
        self.assertIn('hết hạn', page.lower())

    def published_order(self, lot, *, customer=None, line=None, source='manual'):
        with self.db:
            plan = self.db.execute("""INSERT INTO production_plans(author,state,published_version)
                                      VALUES ('warehouse','published',1)""").lastrowid
            self.db.execute("""INSERT INTO production_plan_versions
                (plan_id,number,source,product,quantity,unit,lot,line,start,finish,delivery,response_due,note)
                VALUES (?,1,?,'Sản phẩm mẫu',20,'hộp','','','','','','','')
            """, (plan, source))
            order = self.db.execute("""INSERT INTO manufacturing_orders
                (code,plan_id,customer_id,line_id,product,dosage,packaging,unit,note,creator,state,submitted)
                VALUES (?,?,?,?,'Sản phẩm mẫu','','','hộp','','warehouse','published',1)
            """, (f'MO-{lot}-01.01', plan, customer, line)).lastrowid
            self.db.execute('INSERT INTO manufacturing_lots(order_id,code,quantity) VALUES (?,?,20)', (order, lot))
        return f'/records/manufacturing-orders/{order}'

    def enable_order_lot(self, lot, *, sku='', customer=None, line=None):
        order = self.published_order(lot, customer=customer, line=line)
        _, page = self.request('production', order, action='quality_enable', revision='0', lot=lot, own_sku_id=sku)
        return order, re.search(r'href="(/records/quality-lots/\d+)">Theo dõi chất lượng lô', page)[1]

    def release_material(self, lot='NL-RELEASE'):
        case = self.receive(lot)
        self.action('qc-staff', case, 'test', 0, code=f'QC-{lot}', standard='TCCS-01',
                    result='pass', conclusion='Đạt')
        self.action('qa-lead', case, 'review', 1)
        self.action('qc-lead', case, 'release', 2)
        return case

    def test_existing_stock_needs_explicit_owner_before_new_allocations(self):
        raw = self.release_material()
        with self.db:
            self.db.execute('DELETE FROM quality_stock_tags')
            customer = self.db.execute("INSERT INTO customers(name) VALUES ('KH mẫu')").lastrowid
        _, case = self.enable_order_lot('TP-TAG', customer=customer)
        fields = dict(material_case_id=raw.split('/')[-1], quantity='1')
        self.action('warehouse', case, 'allocate', 0, expected=422, **fields)
        self.action('production', raw, 'tag_stock', 3, expected=403, note='Phiếu nhập', owner_id='')
        self.action('warehouse', raw, 'tag_stock', 3, expected=422, owner_id='')
        self.action('warehouse', raw, 'tag_stock', 3, note='Phiếu nhập', owner_id=customer)
        self.action('warehouse', raw, 'tag_stock', 4, expected=403, note='Phiếu nhập', owner_id='')
        self.action('warehouse', case, 'allocate', 0, **fields)

    def test_lot_requirements_owner_artwork_split_and_shortages(self):
        with self.db:
            one = self.db.execute("INSERT INTO customers(name) VALUES ('Một')").lastrowid
            two = self.db.execute("INSERT INTO customers(name) VALUES ('Hai')").lastrowid
        _, case = self.enable_order_lot('TP-01', customer=one)
        pack, page = self.request('warehouse', '/purchase-materials/new', name='Hộp in', kind='packaging', unit='hộp')
        self.assertIn('Phiên bản bao bì', page)
        receipt = dict(action='receive', quantity='20', manufactured='2025-01-01', expiry='2099-01-01')
        self.request('warehouse', pack, lot='A1', expected=422, **receipt)
        self.request('warehouse', pack, lot='A1', artwork='V2', owner_id='9999', expected=422, **receipt)
        for lot, owner, label in [('A1', one, 'V1'), ('A2', two, 'V2'), ('A3', one, 'V2')]:
            _, page = self.request('warehouse', pack, lot=lot, owner_id=owner, artwork=label, **receipt)
            path = re.search(r'href="(/records/quality-lots/\d+)">' + lot, page)[1]
            self.action('qc-staff', path, 'test', 0, code=f'QC-{lot}', standard='TCCS', result='pass', conclusion='Đạt')
            self.action('qa-lead', path, 'review', 1)
            self.action('qc-lead', path, 'release', 2)
        raw = self.release_material('NL-1')
        raw2 = self.release_material('NL-2')
        self.action('warehouse', case, 'spec_line', 0, material='1', required_quantity='12')
        self.action('warehouse', case, 'spec_line', 1, material='2', required_quantity='20', artwork='V2')
        self.action('warehouse', case, 'spec_submit', 2, document='DM-1')
        self.assertIn(case, self.request('qa-lead', '/workplace/queue')[1])
        self.action('warehouse', case, 'spec_sign', 3, expected=403)
        self.action('qa-lead', case, 'spec_return', 3, note='Kiểm tra phiên bản')
        self.action('warehouse', case, 'spec_submit', 4, document='DM-2')
        self.action('qa-lead', case, 'spec_sign', 5)
        self.assertEqual(self.db.execute('SELECT state FROM quality_specs ORDER BY version').fetchall(),
                         [('returned',), ('approved',)])
        self.action('warehouse', case, 'spec_remove', 6, material='2', expected=403)
        for lot, error in [('A1', 'phiên bản V2'), ('A2', 'khách hàng khác'), ('A3', '')]:
            source, = self.db.execute("""SELECT q.id FROM quality_lots q JOIN material_lots r
                                         ON r.id=q.material_lot_id WHERE r.lot=?""", (lot,)).fetchone()
            page = self.action('warehouse', case, 'allocate', 6, material_case_id=source,
                               quantity='20', expected=422 if error else 200)
            self.assertIn(error, page)
        self.assertIn('Nguyên liệu kiểm tra', self.action('production', case, 'start', 7, expected=422))
        self.assertIn(case, self.request('warehouse', '/workplace/queue')[1])
        self.assertNotIn(case, self.request('production', '/workplace/queue')[1])
        self.action('warehouse', case, 'allocate', 7, material_case_id=raw.split('/')[-1], quantity='10')
        self.action('warehouse', case, 'allocate', 8, material_case_id=raw2.split('/')[-1], quantity='3', expected=422)
        self.action('warehouse', case, 'allocate', 8, material_case_id=raw2.split('/')[-1], quantity='2')
        self.action('production', case, 'start', 9)
        self.action('qa-lead', case, 'spec_return', 10, expected=403, note='Không được sửa')

    def approve_delivery(self, case, sales='sales'):
        for actor, team, title, modules in (('accounts', 'finance-hr', 'Kế toán', 'finance,tasks'),
                                            ('ceo', 'management', 'Tổng Giám đốc', 'tasks')):
            add_user(self.db, actor, 'test-delivery-password', profile=(actor,team,title), modules=modules)
            self.tokens[actor] = login(self.db, actor, 'test-delivery-password')
        new = '/deliveries/new/' + case.split('/')[-1]
        self.assertIn(new, self.request(sales, '/deliveries')[1])
        fields = dict(quantity='6', due='2098-01-01', phone='123456', recipient='Người nhận', address='Địa chỉ')
        path, _ = self.request(sales, new, action='create', **fields)
        self.assertNotIn(new, self.request(sales, '/deliveries')[1])
        self.action('warehouse', path, 'ship', 1, expected=403, dispatch_ref='PX-EARLY')
        self.action('qa-staff', path, 'qa', 1, expected=403)
        self.action('qa-lead', path, 'qa', 1)
        money = dict(contract='HD-01', amount='500.000.000', paid='350000000', overdue='20000000', terms='exception')
        self.action('accounts', path, 'finance', 2, **money)
        self.assertIn('150.000.000 đ', self.request('ceo', path)[1])
        self.assertNotIn('350.000.000', self.request('warehouse', path)[1])
        self.assertIn(path, self.request('ceo','/workplace/queue')[1])
        self.action('ceo', path, 'approve', 3, expected=403)
        self.action('ceo', path, 'except', 3, expected=422)
        self.action('ceo', path, 'except', 3, note='Có cam kết thanh toán')
        return path, fields, money

    def test_controlled_order_lot_requires_released_inputs_and_qa_before_delivery(self):
        with self.db:
            customer = self.db.execute("INSERT INTO customers(name) VALUES ('Khách mẫu')").lastrowid
            po = self.db.execute("""INSERT INTO customer_pos(customer_id,number,delivery,creator)
                                    VALUES (?,'PO-GMP','','warehouse')""", (customer,)).lastrowid
            line = self.db.execute("""INSERT INTO customer_po_lines
                (po_id,source,product,dosage,packaging,unit,quantity) VALUES (?,'manual','Sản phẩm mẫu','','','hộp',20)
            """, (po,)).lastrowid
        order, case = self.enable_order_lot('TP-GMP', customer=customer, line=line)
        self.request('production', order, expected=422, action='lot_status', lot='TP-GMP', status='finished')
        self.action('production', case, 'start', 0, expected=422)
        raw = self.receive('NL-PENDING')
        self.action('warehouse', case, 'allocate', 0, expected=422, material_case_id=raw.split('/')[-1], quantity='2')
        raw = self.release_material()
        self.action('production', case, 'allocate', 0, expected=403, material_case_id=raw.split('/')[-1], quantity='2')
        self.action('warehouse', case, 'allocate', 0, material_case_id=raw.split('/')[-1], quantity='8,25')
        self.assertIn(case, self.request('warehouse', raw)[1])
        _, second = self.enable_order_lot('TP-SECOND', customer=customer)
        self.action('warehouse', second, 'allocate', 0, expected=422, material_case_id=raw.split('/')[-1], quantity='2,5')
        _, third = self.enable_order_lot('TP-THIRD', customer=customer)

        def concurrent_allocation(path):
            return self.request('warehouse', path, expected=(200, 422), action='allocate', revision='0',
                                material_case_id=raw.split('/')[-1], quantity='2')

        with ThreadPoolExecutor(max_workers=2) as pool:
            allocations = list(pool.map(concurrent_allocation, (second, third)))
        self.assertEqual(sorted(status for status, _ in allocations), [200, 422])
        self.assertIn('0.25 kg', self.request('warehouse', raw)[1])
        self.action('production', case, 'start', 1)
        self.action('production', case, 'finish', 2, manufactured='2025-06-01', expiry='2099-06-01', output='15')
        self.assertIn('Đã lên lệnh 15', self.request('warehouse', f'/records/customer-pos/{po}')[1])
        self.assertIn(case, self.request('qc-staff', '/workplace/queue')[1])
        self.action('warehouse', case, 'ship', 3, expected=403, quantity='1', dispatch_ref='PX-1')
        self.action('qc-staff', case, 'test', 3, code='QC-TP-GMP', standard='TCCS-TP', result='pass', conclusion='Đạt')
        self.action('qa-lead', case, 'release_finished', 4, note='Đã rà soát hồ sơ lô')
        self.action('warehouse', case, 'ship', 5, expected=422, quantity='16', dispatch_ref='PX-1')
        path, fields, money = self.approve_delivery(case)
        self.action('warehouse', case, 'ship', 5, expected=422, quantity='6', dispatch_ref='PX-1')
        self.action('warehouse', path, 'ship', 3, expected=422, dispatch_ref='PX-1')
        shipped = self.action('warehouse', path, 'ship', 4, quantity='10', dispatch_ref='PX-1')
        self.action('warehouse', path, 'ship', 4, expected=403, dispatch_ref='PX-1')
        self.action('warehouse', path, 'handover', 5, expected=422)
        self.action('warehouse', path, 'handover', 5, files=(('delivery.txt', b'delivered'),))
        self.action('accounts', path, 'reconcile', 6, **(money | dict(paid='500000000', terms='ok', overdue='0')))
        from products import today
        received = dict(received_on=today(), received_quantity='4', receipt_ref='BN-01')
        self.action('sales', path, 'confirm', 7, expected=422, **received)
        self.action('sales', path, 'confirm', 7, expected=422, **dict(received, received_quantity='7'))
        self.action('sales', path, 'confirm', 7, note='Chờ phần còn lại', **received)
        self.action('sales', path, 'confirm', 8, expected=422, **dict(received, received_quantity='2'))
        self.assertIn('Đã nhận hàng', self.action('sales', path, 'confirm', 8, received_on=today(),
                                                received_quantity='2', receipt_ref='BN-02'))
        path2, _ = self.request('sales', '/deliveries/new/' + case.split('/')[-1], action='create', **fields)
        self.action('qa-lead', path2, 'qa', 1)
        self.action('accounts', path2, 'finance', 2, **(money | dict(terms='ok', overdue='0')))
        self.action('ceo', path2, 'approve', 3)
        self.assertIn('PX-1', shipped)
        self.assertIn('Khách mẫu', shipped)
        events = self.db.execute('SELECT count(*) FROM quality_lot_events').fetchone()
        preview = self.request('qa-lead', raw)[1]
        self.assertIn('Đã xuất 6 · Còn chưa xuất 9 hộp', preview)
        self.assertIn('Khách đã nhận 6 · Chờ xác nhận 0', preview)
        drill = self.request('qa-lead', '/factory-controls?tab=trace&lot='+raw.split('/')[-1])[1]
        self.assertIn('PX-1 · Xuất 6 · Nhận 6',drill)
        # Simulate a completed delivery from before receipt tracking.
        with self.db:
            self.db.execute('DELETE FROM delivery_receipts')
        self.assertIn('Đối chiếu ngày thực nhận',self.request('sales','/deliveries')[1])
        self.action('warehouse',path,'verify_receipt',9,expected=403,**received)
        self.action('sales',path,'verify_receipt',9,**dict(received,received_quantity='6'))
        self.assertNotIn('Đối chiếu ngày thực nhận',self.request('sales','/deliveries')[1])
        self.assertIn('PX-1', preview)
        self.assertEqual(self.db.execute('SELECT count(*) FROM quality_lot_events').fetchone(), events)
        self.action('qa-lead', raw, 'hold', 3, note='Tạm giữ để xem lại hồ sơ nhà cung cấp')
        held = self.request('warehouse', case)[1]
        self.action('warehouse', path2, 'ship', 4, expected=422, dispatch_ref='PX-HELD')
        self.assertEqual(self.db.execute('SELECT sum(quantity) FROM quality_dispatches').fetchone()[0], 6)
        self.assertIn('Tạm giữ do nguyên liệu liên quan', held)
        self.action('warehouse', case, 'ship', 7, expected=403, quantity='1', dispatch_ref='PX-2')
        self.action('qa-lead', case, 'reject', 7, note='Loại phần thành phẩm còn giữ sau khi đối chiếu lô.')
        self.assertIn('Đã lên lệnh 6', self.request('warehouse', f'/records/customer-pos/{po}')[1])

    def test_own_brand_uses_existing_inventory_and_rechecks_a_reserved_lot(self):
        with self.db:
            sku = self.db.execute("""INSERT INTO own_skus(sku,name,pack,target)
                                     VALUES ('LG-000001','Sản phẩm mẫu','Hộp',30)""").lastrowid
            wrong = self.db.execute("""INSERT INTO own_skus(sku,name,pack,target)
                                       VALUES ('LG-000002','Sản phẩm khác','Hộp',30)""").lastrowid
        order = self.published_order('Lô-LG', source=f'sku:{sku}')
        self.request('production', order, expected=422, action='quality_enable', revision='0', lot='Lô-LG', own_sku_id=str(wrong))
        _, page = self.request('production', order, action='quality_enable', revision='0', lot='Lô-LG', own_sku_id=str(sku))
        case = re.search(r'href="(/records/quality-lots/\d+)">Theo dõi chất lượng lô', page)[1]
        self.request('warehouse', '/products/lot', expected=422, sku_id=str(sku), lot='lÔ-lg',
                     manufactured='2025-06-01', expiry='2099-06-01', quantity='20')
        raw = self.release_material('NL-LG')
        self.action('warehouse', case, 'allocate', 0, material_case_id=raw.split('/')[-1], quantity='2')
        self.action('production', case, 'start', 1)
        self.action('production', case, 'finish', 2, manufactured='2025-06-01', expiry='2099-06-01', output='10')
        own_lot, = self.db.execute('SELECT id FROM own_lots WHERE sku_id=?', (sku,)).fetchone()
        self.request('qa-lead', '/products/quality', expected=422, sku_id=str(sku), id=str(own_lot), decision='release')
        self.action('qc-staff', case, 'test', 3, code='QC-TP-LG', standard='TCCS-02', result='pass', conclusion='Đạt')
        reservation = dict(sku_id=str(sku), customer='Đại lý mẫu', channel='Đại lý', quantity='4', price='100')
        self.request('sales', '/products/reserve', expected=422, **reservation)
        self.action('qa-lead', case, 'release_finished', 4, note='Đã kiểm tra quyết định xuất xưởng')
        self.request('sales', '/products/reserve', **reservation)
        sale, = self.db.execute('SELECT id FROM own_orders').fetchone()
        self.action('qa-lead', raw, 'hold', 3, note='Tạm giữ lô nguyên liệu để rà soát')
        self.request('warehouse', '/products/ship', expected=422, sku_id=str(sku), id=str(sale))
        self.request('sales', '/products/reserve', expected=422, **reservation)
        self.assertEqual(self.db.execute('SELECT status FROM own_orders WHERE id=?', (sale,)).fetchone()[0], 'reserved')
