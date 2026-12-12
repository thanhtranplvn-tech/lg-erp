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
from purchase_budgets import amount_values
from quotation_costing import material_choices, item_spec


class PurchaseBudgetTest(unittest.TestCase):
    def test_vat_is_rounded_per_line(self):
        self.assertEqual(amount_values(dict(quantity='2,5', unit_price='10001', vat='8'))[-3:],
                         (25003, 2000, 27003))
        with self.assertRaises(ValueError):
            amount_values(dict(quantity='1', unit_price='500', vat='101'))
        with self.assertRaises(ValueError):
            amount_values(dict(quantity='-1', unit_price='500', vat='8'))

    def test_buyers_and_finance_track_multiple_suppliers(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(Path(directory) / 'erp.sqlite3', 0) as server, closing(sqlite3.connect(server.database)) as db:
                tokens = {}
                for user, team, modules in (('buyer', 'planning', 'purchasing'), ('accountant', 'finance-hr', 'finance'),
                                            ('outsider', 'qa', 'qa'), ('warehouse', 'planning', 'warehouse'),
                                            ('lead', 'planning', 'purchasing,warehouse'), ('admin', 'management', 'purchasing')):
                    position = 'Trưởng phòng KHVT – Kho' if user == 'lead' else 'Nhân viên'
                    add_user(db, user, 'budget-test-only', 'admin' if user == 'admin' else 'member',
                             profile=(user, team, position), modules=modules)
                    tokens[user] = login(db, user, 'budget-test-only')
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_budget(server.server_port, db, tokens)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_budget(self, port, db, tokens):
        base = f'http://127.0.0.1:{port}'

        def request(actor, path, **fields):
            token = tokens[actor]
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            request = Request(base + path, data=data, headers={'Cookie': f'erp_session={token}'})
            with urlopen(request, timeout=5) as page:
                return page.url.removeprefix(base), page.read().decode()

        self.assertIn('/purchase-budgets/new', request('buyer', '/module/purchasing')[1])
        self.assertIn('/purchase-budgets', request('accountant', '/module/finance')[1])
        self.assertIn('/suppliers', request('buyer', '/module/purchasing')[1])
        hub = request('buyer', '/module/purchasing')[1]
        self.assertIn('/purchase-materials/new', hub)
        self.assertIn('/suppliers/new', hub)
        raw_path, raw_page = request('buyer', '/purchase-materials/new', name='Nguyên liệu mẫu', kind='material', unit='kg', pack='Bao 25 kg')
        self.assertIn('NL-000001', raw_page)
        self.assertIn(raw_path, request('warehouse', '/purchase-materials')[1])
        lot = dict(action='receive', lot='LOT-NL-01', quantity='2,5', manufactured='2025-01-01', expiry='2099-03-01')
        with self.assertRaises(HTTPError) as wrong_date:
            request('warehouse', raw_path, **dict(lot, expiry='2024-12-31'))
        self.assertEqual(wrong_date.exception.code, 422)
        with self.assertRaises(HTTPError) as no_warehouse:
            request('buyer', raw_path, **lot)
        self.assertEqual(no_warehouse.exception.code, 403)
        self.assertIn('2099-03-01', request('warehouse', raw_path, **lot)[1])
        updated = request('warehouse', raw_path, **dict(lot, lot='LOT-NL-02', expiry='2099-08-01'))[1]
        for value in ('LOT-NL-01', 'LOT-NL-02', '2025-01-01', '2099-08-01', '2,5 kg'):
            self.assertIn(value, updated)
        _, pack_page = request('buyer', '/purchase-materials/new', name='Hộp mẫu', kind='packaging', unit='hộp')
        self.assertIn('BB-000002', pack_page)
        new_form = request('buyer', '/purchase-materials/new')[1]
        for label in ('Nguyên liệu', 'Tá dược', 'Vỏ nang', 'Túi hút ẩm', 'Bao bì cấp 1', 'Bao bì cấp 2', 'Đơn giá vốn trước VAT'):
            self.assertIn(label, new_form)
        fields = dict(name='Túi thử', catalog_group='desiccant', unit='túi', price='1.250')
        with self.assertRaises(HTTPError) as invalid_price:
            request('buyer', '/purchase-materials/new', **dict(fields, price='1.25'))
        self.assertEqual(invalid_price.exception.code, 422)
        self.assertIsNone(db.execute('SELECT id FROM purchase_materials WHERE name=?', (fields['name'],)).fetchone())
        bag_path, page = request('buyer', '/purchase-materials/new', **fields)
        key = bag_path.split('/')[-1]
        self.assertIn('1.250 ₫/túi', page)
        self.assertNotIn('1.250 ₫/túi', request('warehouse', bag_path)[1])
        line = item_spec(dict(material=key, quantity='1', basis='pack'), material_choices(db))
        self.assertEqual((line['kind'], line['group'], line['price']), ('packaging', 'desiccant', 1250))
        for label in ('Màng nhôm phủ vỉ', 'Tem niêm phong', 'Nắp và nút', 'Tờ hướng dẫn', 'Thùng', 'Keo và băng keo'):
            self.assertIn(label, new_form)
        self.assertIn('Túi thử', request('buyer', '/purchase-materials?q=goi+hut+am')[1])
        shell = dict(catalog_group='capsule', unit='viên', name='Vỏ nang', pack='Số 00')
        _, page = request('buyer', '/purchase-materials/new', **shell)
        self.assertIn('Số 00', page)
        self.assertIn('Số 00', request('buyer', '/purchase-materials?q=vien+nang')[1])
        _, page = request('buyer', '/purchase-materials/new', **dict(shell, pack='Số 0'))
        self.assertIn('Số 0', page)
        for duplicate in ('Viên nang', 'VỎ VIÊN NANG'):
            with self.assertRaises(HTTPError) as conflict:
                request('buyer', '/purchase-materials/new', **dict(shell, name=duplicate))
            self.assertEqual(conflict.exception.code, 422)
        bag = dict(name='Gói hút ẩm', catalog_group='desiccant', unit='gói', pack='1 g')
        alias_path, _ = request('buyer', '/purchase-materials/new', **bag)
        with self.assertRaises(HTTPError) as conflict:
            request('buyer', '/purchase-materials/new', **dict(bag, name='Túi hút ẩm', unit='túi'))
        self.assertEqual(conflict.exception.code, 422)
        with self.assertRaises(HTTPError) as conflict:
            request('buyer', bag_path, name='Túi hút ẩm', pack='1 g')
        self.assertEqual(conflict.exception.code, 422)
        request('buyer', alias_path, name='Túi hút ẩm', pack='1 g')
        with self.assertRaises(HTTPError) as overwrite:
            request('buyer', bag_path, **dict(fields, price='1'))
        self.assertEqual(overwrite.exception.code, 422)
        self.assertEqual(material_choices(db)[key]['price'], 1250)
        # Old codes can receive their first classification and price without replacing the stock item.
        request('buyer', raw_path, name='Nguyên liệu mẫu', catalog_group='excipient', price='0', pack='Bao 25 kg')
        self.assertEqual(material_choices(db)['1']['group'], 'excipient')
        self.assertEqual(material_choices(db)['1']['price'], 0)
        with self.assertRaises(HTTPError) as wrong_family:
            request('buyer', raw_path, name='Nguyên liệu mẫu', catalog_group='secondary')
        self.assertEqual(wrong_family.exception.code, 422)
        path, draft = request('buyer', '/purchase-budgets/new', product='Sản phẩm mẫu')
        self.assertIn('class="action-panel" open><summary>Thêm nhà cung cấp', draft)
        directory_a, profile = request('buyer', '/suppliers/new', name='Nhà cung cấp A', tax_code='0123456789')
        self.assertIn('NCC-000001', profile)
        self.assertIn('Sửa thông tin nhà cung cấp', profile)
        _, profile = request('buyer', directory_a, name='Nhà cung cấp A', tax_code='0123456789', address='Kho số 8')
        self.assertIn('Kho số 8', profile)
        self.assertNotIn('Sửa thông tin nhà cung cấp', request('accountant', directory_a)[1])
        back, selected = request('buyer', '/suppliers/new', name='Nhà cung cấp B', budget=path.split('/')[-1])
        self.assertEqual(back, path + '?supplier=2')
        self.assertIn('value="2" selected', selected)
        _, added = request('buyer', path, action='supplier', supplier_ref='1', arrival='2099-01-10')
        self.assertIn('class="action-panel" open><summary>Thêm nguyên liệu hoặc bao bì', added)
        request('buyer', path, action='supplier', supplier_ref='2', arrival='2099-01-12')
        supplier_a, supplier_b = [str(row[0]) for row in db.execute(
            'SELECT id FROM purchase_budget_suppliers ORDER BY id')]
        request('buyer', path, action='item', supplier=supplier_a, material_ref='1', quantity='10', unit_price='1000', vat='8')
        request('buyer', path, action='item', supplier=supplier_a, material_ref='2', quantity='25', unit_price='400', vat='10')
        request('buyer', path, action='item', supplier=supplier_b, material_ref='1', quantity='5', unit_price='300', vat='0')
        page = request('accountant', path)[1]
        for expected in ('23.300 ₫', '21.800 ₫', '1.500 ₫', '2099-01-10', '2099-01-12', 'Hộp mẫu', 'Tiền VAT',
                         '15 kg · 12.300 ₫', 'Tổng hợp theo mã vật tư'):
            self.assertIn(expected, page)
        history = request('accountant', raw_path)[1]
        self.assertIn('Nhà cung cấp A', history)
        self.assertIn('Nhà cung cấp B', history)
        self.assertNotIn('Nhà cung cấp A', request('warehouse', raw_path)[1])
        with self.assertRaises(HTTPError) as edit_material:
            request('accountant', raw_path, name='Tên thử', unit='g')
        self.assertEqual(edit_material.exception.code, 403)
        self.assertNotIn('Thêm nhà cung cấp', page)
        with self.assertRaises(HTTPError) as read_only:
            request('accountant', path, action='supplier', supplier_name='Blocked', arrival='2099-01-12')
        self.assertEqual(read_only.exception.code, 403)
        with self.assertRaises(HTTPError) as private:
            request('outsider', path)
        self.assertEqual(private.exception.code, 403)
        another, _ = request('buyer', '/purchase-budgets/new', product='Hồ sơ khác')
        request('buyer', another, action='supplier', supplier_ref='1', arrival='2099-01-15')
        self.assertNotIn('Hồ sơ khác', request('warehouse', '/purchase-budgets')[1])
        with self.assertRaises(HTTPError) as no_receivable_items:
            request('warehouse', another)
        self.assertEqual(no_receivable_items.exception.code, 404)
        delivery_supplier = str(db.execute('SELECT id FROM purchase_budget_suppliers WHERE budget_id=?',
                                          (another.rsplit('/', 1)[1],)).fetchone()[0])
        request('buyer', another, action='item', supplier=delivery_supplier, material_ref='1',
                quantity='4', unit_price='875', vat='8')
        item = str(db.execute('SELECT id FROM purchase_budget_items WHERE supplier_id=?', (delivery_supplier,)).fetchone()[0])
        self.exercise_receiving(request, db, another, path, item, delivery_supplier)
        supplier_page = request('accountant', directory_a)[1]
        self.assertIn('Sản phẩm mẫu', supplier_page)
        self.assertIn('Hồ sơ khác', supplier_page)
        self.assertIn('NCC-000001', request('accountant', '/suppliers?q=NCC-000001')[1])
        with self.assertRaises(HTTPError) as other_budget:
            request('buyer', another, action='supplier', supplier=supplier_a, supplier_name='Blocked', arrival='2099-01-12')
        self.assertEqual(other_budget.exception.code, 403)
        with self.assertRaises(HTTPError) as duplicate:
            request('buyer', '/suppliers/new', name='Tên khác', tax_code='0123-456789')
        self.assertEqual(duplicate.exception.code, 422)
        db.execute('UPDATE purchase_budget_suppliers SET supplier_ref=NULL, name=? WHERE id=?', ('Tên nhập tay', supplier_b))
        db.commit()
        self.assertIn('Chưa liên kết mã NCC', request('buyer', path)[1])
        request('lead', path, action='supplier', supplier=supplier_b, supplier_ref='2', arrival='2099-01-12')
        self.assertIn('15 kg · 12.300 ₫', request('buyer', path)[1])
        self.assertIn('Sản phẩm mẫu', request('accountant', '/suppliers/2')[1])
        self.assertIn('NL-000001', request('accountant', '/suppliers/2')[1])
        self.assertNotIn('Chỉnh sửa thông tin hồ sơ', request('buyer', path)[1])
        self.assertIn('Chỉnh sửa thông tin hồ sơ', request('lead', path)[1])
        self.assertNotIn('Xóa hồ sơ dự chi', request('lead', path)[1])
        with self.assertRaises(HTTPError) as not_lead:
            request('buyer', path, action='details', product='Không có quyền')
        self.assertEqual(not_lead.exception.code, 403)
        _, updated = request('lead', path, action='details', product='Dự chi đã sửa')
        self.assertIn('Sản phẩm mẫu → Dự chi đã sửa', updated)
        self.assertIn('Chỉnh sửa · lead', updated)
        with self.assertRaises(HTTPError) as not_admin:
            request('lead', path, action='delete', confirm_delete='1')
        self.assertEqual(not_admin.exception.code, 403)
        with self.assertRaises(HTTPError) as needs_confirmation:
            request('admin', path, action='delete')
        self.assertEqual(needs_confirmation.exception.code, 422)
        self.assertIn('Xóa hồ sơ dự chi', request('admin', path)[1])
        self.assertEqual(request('admin', path, action='delete', confirm_delete='1')[0], '/purchase-budgets')
        self.assertEqual(db.execute("SELECT actor,event FROM purchase_budget_history WHERE event='Xóa'").fetchone(), ('admin', 'Xóa'))
        self.assertIn('NCC-000001', request('buyer', directory_a)[1])
        self.assertIn('NL-000001', request('buyer', raw_path)[1])

        record, _ = request('buyer', '/records/purchasing', title='Yêu cầu mua mẫu',
                            stage='Tiếp nhận', status='Mới', progress='0')
        with self.assertRaises(HTTPError) as record_forbidden:
            request('buyer', record, action='edit_purchase', title='Không có quyền')
        self.assertEqual(record_forbidden.exception.code, 403)
        self.assertIn('Chỉnh sửa hồ sơ', request('lead', record)[1])
        _, edited = request('lead', record, action='edit_purchase', title='Yêu cầu đã chỉnh')
        self.assertIn('Yêu cầu mua mẫu → Yêu cầu đã chỉnh', edited)
        self.assertIn('lead', edited)
        self.assertEqual(request('admin', record, action='delete_purchase', confirm_delete='1')[0], '/module/purchasing')
        with self.assertRaises(HTTPError) as removed:
            request('admin', record)
        self.assertEqual(removed.exception.code, 404)

        warehouse_id, = db.execute(
            "SELECT id FROM work_records WHERE module='warehouse' AND code='NL-2408'"
        ).fetchone()
        warehouse_path = f'/records/warehouse/{warehouse_id}'
        self.assertIn(warehouse_path, request('warehouse', '/module/warehouse')[1])
        self.assertNotIn('Chỉnh sửa hồ sơ', request('warehouse', warehouse_path)[1])
        self.assertNotIn('Xóa hồ sơ', request('lead', warehouse_path)[1])
        with self.assertRaises(HTTPError) as edit_forbidden:
            request('warehouse', warehouse_path, action='edit_purchase', title='Không có quyền')
        self.assertEqual(edit_forbidden.exception.code, 403)
        _, warehouse_record = request('lead', warehouse_path, action='edit_purchase', title='Lô kho đã chỉnh')
        self.assertIn('Nguyên liệu lô NL-2408 → Lô kho đã chỉnh', warehouse_record)
        self.assertIn('lead', warehouse_record)
        with self.assertRaises(HTTPError) as delete_forbidden:
            request('lead', warehouse_path, action='delete_purchase', confirm_delete='1')
        self.assertEqual(delete_forbidden.exception.code, 403)
        with self.assertRaises(HTTPError) as missing_confirmation:
            request('admin', warehouse_path, action='delete_purchase')
        self.assertEqual(missing_confirmation.exception.code, 422)
        self.assertIn('Xóa hồ sơ', request('admin', warehouse_path)[1])
        self.assertEqual(request('admin', warehouse_path, action='delete_purchase', confirm_delete='1')[0],
                         '/module/warehouse')
        database = db.execute('PRAGMA database_list').fetchone()[2]
        with create_server(Path(database), 0):
            self.assertIsNone(db.execute("SELECT 1 FROM work_records WHERE module='warehouse' AND code='NL-2408'").fetchone())
        self.assertIn('LOT-NL-01', request('warehouse', raw_path)[1])

    def exercise_receiving(self, request, db, budget, other_budget, item, supplier):
        self.assertIn('Nhận hàng theo dự chi', request('warehouse', '/module/warehouse')[1])
        listing = request('warehouse', '/purchase-budgets')[1]
        self.assertIn('Hồ sơ khác', listing)
        self.assertNotIn('3.780 ₫', listing)
        page = request('warehouse', budget)[1]
        self.assertIn('Nhà cung cấp A', page)
        self.assertIn('2099-01-15', page)
        self.assertIn('Nhập lô từ dòng mua', page)
        self.assertNotIn('Đơn giá trước VAT', page)
        self.assertNotIn('3.780 ₫', page)
        fields = dict(action='receive_item', item=item, material_ref='1', supplier_ref='1',
                      lot='NL-PARTIAL-1', quantity='1,5', manufactured='2025-01-01', expiry='2099-01-01')
        for actor, path, expected in (
            ('buyer', budget, 403), ('accountant', budget, 403), ('warehouse', other_budget, 403),
        ):
            with self.assertRaises(HTTPError) as denied:
                request(actor, path, **fields)
            self.assertEqual(denied.exception.code, expected)
        _, received = request('warehouse', budget, **fields)
        self.assertIn('Đã nhận 1,5 kg', received)
        self.assertIn('Còn 2,5 kg', received)
        self.assertIn('NL-PARTIAL-1', received)
        for invalid in (fields, dict(fields, lot='NL-PARTIAL-2', quantity='3'),
                        dict(fields, lot='NL-PARTIAL-2', quantity='2,5', material_ref='2')):
            with self.assertRaises(HTTPError) as denied:
                request('warehouse', budget, **invalid)
            self.assertEqual(denied.exception.code, 422)
        request('warehouse', budget, **dict(fields, lot='NL-PARTIAL-2', quantity='2,5'))
        page = request('lead', budget)[1]
        self.assertIn('Đã nhận 4 kg', page)
        self.assertNotIn('Nhập lô từ dòng mua', page)
        self.assertIn('3.780 ₫', page)
        self.assertEqual(db.execute("""SELECT a.expected_arrival,l.lot,l.quantity,q.supplier_id,q.status
            FROM purchase_budget_receipts a JOIN material_lots l ON l.id=a.material_lot_id
            JOIN quality_lots q ON q.material_lot_id=l.id WHERE a.item_id=? ORDER BY l.lot
        """, (item,)).fetchall(), [
            ('2099-01-15', 'NL-PARTIAL-1', '1.5', 1, 'testing'),
            ('2099-01-15', 'NL-PARTIAL-2', '2.5', 1, 'testing'),
        ])
        with self.assertRaises(HTTPError) as denied:
            request('lead', budget, action='item', supplier=supplier, item=item, material_ref='1',
                    quantity='3', unit_price='875', vat='8')
        self.assertEqual(denied.exception.code, 422)
        with self.assertRaises(HTTPError) as denied:
            request('admin', budget, action='delete', confirm_delete='1')
        self.assertEqual(denied.exception.code, 422)
