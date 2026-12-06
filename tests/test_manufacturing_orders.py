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


class ManufacturingOrdersTest(unittest.TestCase):
    def test_po_repeat_supplement_and_department_approvals(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'manufacturing.sqlite3'
            with create_server(database, 0) as server, closing(sqlite3.connect(database)) as db:
                tokens = {}
                people = (
                    ('seller', 'sales', 'Nhân viên', 'crm,sales'),
                    ('outsider', 'sales', 'Nhân viên', 'crm,sales'),
                    ('sales-lead', 'sales', 'Trưởng phòng', 'crm,sales'),
                    ('planner', 'planning', 'Trưởng phòng', 'purchasing,tasks'),
                    ('planner-staff', 'planning', 'Nhân viên', 'purchasing,tasks'),
                    ('qa-lead', 'qa', 'Trưởng phòng', 'qa,tasks'),
                    ('qa-worker', 'qa', 'Nhân viên', 'qa,tasks'),
                    ('ceo', 'management', 'Tổng Giám đốc', 'reports,tasks'),
                    ('factory', 'production', 'Trưởng phòng', 'production,tasks'),
                )
                for username, department, position, modules in people:
                    add_user(db, username, 'manufacturing-fixture-only', profile=(username, department, position), modules=modules)
                    tokens[username] = login(db, username, 'manufacturing-fixture-only')
                db.execute("INSERT INTO customers(id,name,owner) VALUES (800,'Khách thử','seller')")
                db.execute("""INSERT INTO opportunities(id,customer_id,product,stage,market,order_type)
                              VALUES (800,800,'Mẫu sản phẩm','contracted','domestic','new')""")
                db.commit()
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise(server.server_port, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise(self, port, tokens):
        po = '/records/customer-pos'
        order = '/records/manufacturing-orders'

        def visit(actor, path, expected=200, *, document=False, **fields):
            token = tokens[actor]
            encoded = urlencode(dict(fields, csrf=fingerprint(token))).encode() if fields else None
            headers = {'Cookie': f'erp_session={token}'}
            if document:
                boundary = 'fixture-manufacturing-boundary'
                parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
                         for key, value in dict(fields, csrf=fingerprint(token)).items()]
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="order.pdf"\r\n'
                             f'Content-Type: application/pdf\r\n\r\n%PDF-1.4\r\n--{boundary}--\r\n')
                encoded = ''.join(parts).encode()
                headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
            try:
                response = urlopen(Request(f'http://127.0.0.1:{port}{path}', data=encoded, headers=headers), timeout=8)
            except HTTPError as error:
                response = error
            with response:
                self.assertEqual(response.code, expected)
                return response.read().decode()

        self.assertIn(f'{po}/new?customer=800', visit('seller', '/crm'))
        sales_form = visit('seller', f'{po}/new?opportunity=800')
        self.assertIn('Mẫu sản phẩm', sales_form)
        self.assertIn('Tạo đơn bán hàng', sales_form)
        self.assertIn('Số PO khách gửi (nếu có)', sales_form)
        fields = dict(action='create', customer_id='800', number='PO-TEST-01', delivery='2099-01-01',
                      source='op:800', product='Mẫu sản phẩm', dosage='Bột', packaging='Quy cách A',
                      unit='Hộp', quantity='100', product_2='Mẫu hai', unit_2='Hộp', quantity_2='50')
        visit('outsider', f'{po}/new', 403, **fields)
        first_sale = visit('seller', f'{po}/new', **fields)
        self.assertIn('Mẫu hai', first_sale)
        self.assertIn('SO-000001', first_sale)
        self.assertIn('PO-TEST-01', first_sale)
        visit('seller', f'{po}/new', 422, **fields)
        self.assertIn('Mẫu sản phẩm', visit('seller', f'{po}/new?repeat=1'))
        visit('outsider', f'{po}/1', 404)
        visit('seller', f'{po}/new', **dict(fields, number='PO-TEST-02', source='po:1'))
        without_reference = {key: value for key, value in fields.items() if key != 'number'}
        self.assertIn('SO-000003', visit('seller', f'{po}/new', **without_reference))
        self.assertIn('Mẫu sản phẩm', visit('planner', f'{order}/new?line=1'))
        draft = dict(action='create', line_id='1', code='MO-SP-001-01.01', lot='L001', quantity='60',
                     lot_2='L002', quantity_2='20')
        self.assertIn('L002', visit('planner', f'{order}/new', **draft))
        first = f'{order}/1'
        visit('planner-staff', first, 403, action='submit_to_qa', revision='0')
        visit('planner', first, action='edit', revision='0', code=draft['code'], lot='L001', quantity='60',
              lot_2='L002', quantity_2='15')
        self.assertIn('Lịch sử chỉnh sửa (1 lần)', visit('planner', first))
        visit('planner', first, action='edit', revision='1', code=draft['code'], lot='L001', quantity='60',
              lot_2='L002', quantity_2='15')
        self.assertIn('Lịch sử chỉnh sửa (1 lần)', visit('planner', first))
        visit('planner', first, 422, action='edit', revision='0', code=draft['code'], lot='L001', quantity='60')
        visit('planner', f'{order}/new', 422, **dict(draft, code='MO-SP-001-01.02', lot='L003', quantity='30', lot_2='', quantity_2=''))
        visit('planner', first, 422, action='submit_to_qa', revision='1')
        visit('planner', first, document=True, action='edit', revision='1', code=draft['code'], lot='L001',
              quantity='60', lot_2='L002', quantity_2='15')
        visit('planner', first, document=True, action='edit', revision='2', code=draft['code'], lot='L001',
              quantity='60', lot_2='L002', quantity_2='15')
        self.assertIn('Lịch sử chỉnh sửa (2 lần)', visit('planner', first))
        self.assertIn('Chờ QA phân công', visit('planner', first, action='submit_to_qa', revision='2'))
        self.assertIn(first, visit('qa-lead', '/workplace/queue'))
        self.assertIn('MO-SP-001-01.01', visit('qa-lead', '/notifications'))
        visit('qa-lead', first, action='assign', revision='3', assignee='qa-lead')
        visit('qa-lead', first, 422, action='check', revision='4')
        checklist = dict.fromkeys(('product_code','lot_size','expiry','materials','packaging','coa','lot_code','quantity'), '1')
        visit('qa-lead', first, action='check', revision='4', **checklist)
        visit('qa-lead', first, action='qa_approve', revision='5')
        visit('qa-lead', first, 403, action='publish', revision='6')
        self.assertIn('Đã phát hành', visit('ceo', first, action='publish', revision='6'))
        self.assertIn('Đã nhận', visit('factory', first, action='ack', department='production'))
        self.assertIn('Đã nhận', visit('sales-lead', first, action='ack', department='sales'))
        visit('outsider', first, 404)
        self.assertIn('Đang sản xuất', visit('factory', first, action='lot_status', lot='L001', status='running'))
        visit('planner', first, 403, action='edit', revision='7', code=draft['code'], lot='L001', quantity='60')
        supplement = dict(draft, parent_id='1', code='MO-SP-001-01.03', lot='L003', quantity='25', lot_2='', quantity_2='')
        self.assertIn('Lệnh bổ sung', visit('planner', f'{order}/new', **supplement))
        self.assertIn('PO-TEST-01', visit('factory', first))
        visit('planner', f'{order}/new', 422, **dict(supplement, parent_id='', line_id='3', code='MO-SP-001-01.04', lot='L001'))
        repeat = dict(supplement, parent_id='', line_id='3', code='MO-SP-001-01.04', lot='L004')
        visit('planner-staff', f'{order}/new', document=True, **repeat)
        third = f'{order}/3'
        visit('planner-staff', third, action='submit', revision='0')
        visit('planner', third, action='return_author', revision='1', note='Điều chỉnh lô')
        self.assertIn('Điều chỉnh lô', visit('planner-staff', third))
        visit('planner-staff', third, action='submit', revision='2')
        visit('planner', third, action='plan_approve', revision='3')
        visit('qa-lead', third, action='assign', revision='4', assignee='qa-worker')
        visit('qa-worker', third, action='request_fix', revision='5', note='Bổ sung hồ sơ lệnh')
        self.assertIn('KHVT – Kho cần bổ sung', visit('planner', third))
        self.assertIn('PO-TEST-02', visit('planner', third))

    def test_work_calendar(self):
        from datetime import datetime
        from manufacturing_orders import working_deadline

        friday = datetime.fromisoformat('2026-12-04T12:00:00+07:00')
        self.assertEqual(working_deadline(friday, 'cutoff', {'2026-12-07'}), '2026-12-08T12:00:00+07:00')
        self.assertEqual(working_deadline(friday, 'next-day', set()), '2026-12-07T12:00:00+07:00')
