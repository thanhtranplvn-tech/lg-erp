import sqlite3
import unittest

from auth import add_user, login
from crm import add_customer
import test_quality_lots


class QuoteSigningTest(unittest.TestCase):
    def test_new_quote_goes_from_finance_to_named_signer_and_back_to_sales(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name, team, title, modules in (
            ('planner', 'planning', 'Nhân viên KHVT', 'purchasing,tasks'),
            ('accountant', 'finance-hr', 'Kế toán', 'finance,tasks,quote_finance_review'),
            ('signer', 'management', 'Tổng Giám đốc', 'reports,tasks,quote_final_approval'),
            ('other-director', 'management', 'Giám đốc', 'reports,tasks,quote_final_approval'),
            ('other-sales', 'sales', 'Nhân viên', 'crm,sales,tasks'),
        ):
            add_user(fixture.db, name, 'quote-signing-test-only', profile=(name, team, title), modules=modules)
            fixture.tokens[name] = login(fixture.db, name, 'quote-signing-test-only')
        visit = fixture.request
        customer = add_customer(fixture.db, dict(name='Khách hàng ký báo giá mẫu', phone='0912345678'), actor='sales')
        path, _ = visit('sales', '/quotations/new', customer_id=str(customer), product='Sản phẩm mẫu',
                        specification='Hộp 20 đơn vị', quantity='1000 hộp', due='2099-05-10',
                        market_comparison='Theo giá đã trao đổi với khách', files=(('formula.txt', b'Formula'),))
        visit('other-sales', path + '/files/1', expected=404)
        self.assertNotIn('Hộp 20 đơn vị', visit('other-sales', path)[1])
        visit('planner', path, action='receive', revision='0')
        price = dict(action='return', prices='12000 đồng/hộp', internal_cost='Chi phí mẫu',
                     valid_until='2099-05-30', lead_time='20 ngày', finance_reviewer='accountant')
        self.assertIn('Chờ KT–NS kiểm tra', visit('planner', path, revision='1', **price)[1])
        visit('accountant', path, action='finance_approve', revision='2', expected=422)
        page = visit('accountant', path, action='finance_approve', revision='2', signer='signer')[1]
        self.assertIn('Chờ ký báo giá', page)
        self.assertEqual(visit('signer', path + '/files/1')[1], 'Formula')
        visit('other-director', path + '/files/1?preview=1', expected=404)
        self.assertNotIn('formula.txt', visit('other-director', path)[1])
        self.assertIn(path, visit('signer', '/workplace/queue?module=quotations')[1])
        identity = path.rsplit('/', 1)[1]
        event = fixture.db.execute('SELECT max(id) FROM workplace_events WHERE task_id=?', (identity,)).fetchone()[0]
        self.assertIn(f'name="event" value="{event}"', visit('signer', '/notifications')[1])
        self.assertEqual(visit('signer', '/notifications', action='open', event=str(event))[0], path)
        visit('sales', path, action='sent', revision='3', expected=403)
        visit('other-director', path, action='approve_final', revision='3', expected=403)
        visit('signer', path, action='approve_final', revision='3', expected=422)
        with self.assertRaises(sqlite3.IntegrityError), fixture.db:
            fixture.db.execute("UPDATE quotations SET state='final_approved' WHERE id=?", (identity,))

        visit('signer', path, action='return_final', revision='3', note='Điều chỉnh thời gian giao')
        self.assertIn('Người ký yêu cầu chỉnh sửa', visit('planner', path)[1])
        result = (('du-thao-bao-gia.pdf', b'%PDF-1.4\n'),)
        page = visit('planner', path, revision='4', files=result, **dict(price, lead_time='25 ngày'))[1]
        self.assertIn('Phiên bản 2', page)
        visit('accountant', path, action='finance_approve', revision='5', signer='signer')
        self.assertIn(path + '/result-files/2?viewer=1', visit('signer', path)[1])
        signed = (('bao-gia-ky.pdf', b'%PDF-1.4\n'),)
        page = visit('signer', path, action='approve_final', revision='6', files=signed)[1]
        self.assertIn('Đã ký · Chờ gửi khách', page)
        self.assertEqual(visit('signer', path + '/files/2')[1], 'Formula')
        self.assertIn('bao-gia-ky.pdf', visit('sales', path)[1])
        self.assertIn('%PDF-1.4', visit('sales', path + '/signed-files/2')[1])
        visit('other-sales', path + '/signed-files/2', expected=404)
        visit('other-sales', path, action='sent', revision='7', expected=403)
        self.assertIn('Đã gửi khách', visit('sales', path, action='sent', revision='7', channel='Email')[1])
