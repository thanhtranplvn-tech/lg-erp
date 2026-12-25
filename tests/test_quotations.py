import re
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
from auth import add_user, fingerprint, initialize_auth, login
from crm import initialize
from quotations import create_quote, get_quote, initialize_quotes, result_visible, update_quote
from workplace import initialize_workplace, task_list


class QuotationTest(unittest.TestCase):
    def test_http_entry_points_and_visibility(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'quotes.sqlite3'
            with create_server(path, 0) as server, closing(sqlite3.connect(path)) as db:
                credentials = {}
                for name, department, modules in (
                    ('seller', 'sales', 'crm,sales,tasks'),
                    ('project-seller', 'sales', 'sales,tasks'),
                    ('planner', 'planning', 'purchasing,tasks'),
                    ('other', 'qa', 'qa,tasks'),
                    ('director', 'management', 'tasks,reports,quote_final_approval'),
                    ('manager', 'management', 'tasks,reports'),
                ):
                    add_user(db, name, 'test-password-only', profile=(name, department, 'Staff'), modules=modules)
                    credentials[name] = login(db, name, 'test-password-only')
                add_user(db, 'admin', 'test-password-only', 'admin')
                credentials['admin'] = login(db, 'admin', 'test-password-only')
                db.execute("INSERT INTO customers(id,name) VALUES (800,'Test customer')")
                db.execute("""
                    INSERT INTO opportunities(id,customer_id,product,stage,market,order_type)
                    VALUES (800,800,'Test product','new','domestic','new')
                """)
                db.commit()
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_routes(server.server_port, credentials, db)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_routes(self, port, credentials, db):
        base = f'http://127.0.0.1:{port}'

        def request(actor, path, *, attachment=None, more_files=(), download=False, **fields):
            token = credentials[actor]
            values = dict(csrf=fingerprint(token), **fields)
            data = urlencode(values).encode() if fields else None
            headers = {'Cookie': 'erp_session=' + token}
            if attachment:
                boundary = 'quote-result-upload'
                parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                         for key, value in values.items()]
                for name, payload in (attachment, *more_files):
                    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="{name}"\r\n\r\n'.encode()
                                 + payload + b'\r\n')
                parts.append(f'--{boundary}--\r\n'.encode())
                data = b''.join(parts)
                headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
            with urlopen(Request(base + path, data=data, headers=headers), timeout=20) as page:
                raw = page.read()
                return page.url.removeprefix(base), raw if download else raw.decode()

        self.assertIn('/quotations/new?opportunity=800', request('seller', '/crm')[1])
        self.assertIn('/quotations/new?customer=800', request('seller', '/crm')[1])
        self.assertIn('Tạo yêu cầu báo giá', request('seller', '/module/sales')[1])
        document_url = '/records/document-submissions'
        sales_home = request('seller', '/module/sales')[1]
        self.assertIn(f'{document_url}/new?kind=contract&amp;origin=sales', sales_home)
        self.assertIn(f'{document_url}?box=mine', sales_home)
        sales_record, sales_detail = request('seller', '/records/sales', title='Hồ sơ hợp đồng mẫu',
                                             description='Tài liệu mẫu để trình ký',
                                             stage='Tiếp nhận', status='Mới', progress='0',
                                             attachment=('hop-dong.txt', b'Contract'), more_files=(('phu-luc.txt', b'Appendix'),))
        self.assertIn('hop-dong.txt', sales_detail)
        self.assertIn('phu-luc.txt', sales_detail)
        appendix = re.search(r'href="(' + sales_record + r'/attachments/\d+)\?preview=1"', sales_detail)[1]
        self.assertEqual(request('seller', appendix, download=True)[1], b'Appendix')
        with self.assertRaises(HTTPError) as no_file:
            request('other', appendix)
        self.assertEqual(no_file.exception.code, 403)
        record_id = sales_record.rsplit('/', 1)[-1]
        entry = f'{document_url}/new?kind=contract&origin=sales&sales_record={record_id}'
        self.assertIn(entry.replace('&', '&amp;'), sales_detail)
        prefilled = request('seller', entry)[1]
        self.assertIn('Hồ sơ hợp đồng mẫu', prefilled)
        self.assertIn('Tài liệu mẫu để trình ký', prefilled)
        self.assertIn('href="/module/sales"', prefilled)
        with self.assertRaises(HTTPError) as outside_sales:
            request('other', entry)
        self.assertEqual(outside_sales.exception.code, 403)
        for list_path in ('/quotations', '/quotations/'):
            self.assertIn('<h1>Yêu cầu báo giá</h1>', request('seller', list_path)[1])
            with self.assertRaises(HTTPError) as forbidden_list:
                request('other', list_path)
            self.assertEqual(forbidden_list.exception.code, 403)
        from_customer = request('seller', '/quotations/new?customer=800')[1]
        self.assertIn('value="800" selected', from_customer)
        self.assertIn('KH-000800 · Test customer', from_customer)
        from_opportunity = request('seller', '/quotations/new?opportunity=800')[1]
        self.assertIn('value="Test product"', from_opportunity)
        self.assertIn('name="customer_id" value="800"', from_opportunity)
        self.assertIn('ERP tự cấp mã BG khi lưu', from_opportunity)
        self.assertIn('15 MB mỗi tệp, tổng 50 MB', from_opportunity)
        limit = 15 * 1024 * 1024
        self.assertIn(f'data-file-size-limit="{limit}"', from_opportunity)
        self.assertIn(f'data-size-limit="{50 * 1024 * 1024}"', from_opportunity)
        design = b'%PDF-1.4\n' + b'x' * (limit - len(b'%PDF-1.4\n'))
        with self.assertRaises(HTTPError) as too_large:
            request('seller', '/quotations/new', action='save_draft', attachment=('over.pdf', design + b'x'))
        self.assertEqual(too_large.exception.code, 422)
        self.assertIn('15 MB mỗi tệp', too_large.exception.read().decode())
        demo = b'\xff\xd8\xff' + b'x' * (round(10.8 * 1024 * 1024) - 5) + b'\xff\xd9'
        draft, _ = request('seller', '/quotations/new', action='save_draft', attachment=('demo.jpg', demo))
        draft_file = '/quotations/drafts/' + draft.split('=')[-1] + '/files/1?preview=1'
        self.assertEqual(request('seller', draft_file, download=True)[1], demo)
        path, created = request('seller', '/quotations/new', opportunity_id='800', customer_id='800', product='Test product',
                                specification='Test spec', quantity='5000', due='2099-01-01',
                                market_comparison='Căn cứ thử nghiệm',
                                attachment=('design-01.pdf', design),
                                more_files=(('design-02.txt', b'<script>text</script>'), ('design-03.csv', b'item,quantity')))
        identity = int(path.rsplit('/', 1)[-1])
        code = f'BG-{identity:06d}'
        # A persisted quotation predating the signing and finance workflow flags.
        with db:
            db.execute('DELETE FROM quotation_signing_workflows WHERE quotation_id=?', (identity,))
            db.execute('DELETE FROM quotation_finance_workflows WHERE quotation_id=?', (identity,))
            db.execute("UPDATE quotation_versions SET market_comparison='' WHERE quotation_id=?", (identity,))
        self.assertIn(code, created)
        self.assertIn('KH-000800', created)
        self.assertIn(f'href="{path}/files/1/3?preview=1"', created)
        self.assertIn('design-03.csv', created)
        self.assertIn('design-02.txt', request('planner', path)[1])
        self.assertEqual(request('planner', path + '/files/1/3', download=True)[1], b'item,quantity')
        text_preview = request('planner', path + '/files/1/2?preview=1')[1]
        self.assertIn('&lt;script&gt;text&lt;/script&gt;', text_preview)
        self.assertNotIn('<script>text</script>', text_preview)
        self.assertIn(f'href="{path}/files/1/2" download', text_preview)
        self.assertIn('/quote-file-preview.css', text_preview)
        self.assertIn('Tài liệu yêu cầu', text_preview)
        self.assertIn(f'href="{path}"', text_preview)
        request_pdf = request('planner', path + '/files/1?preview=1')[1]
        self.assertIn('Tài liệu yêu cầu', request_pdf)
        self.assertIn(f'{path}/files/1?preview=inline', request_pdf)
        self.assertEqual(request('planner', path + '/files/1?preview=inline', download=True)[1], design)
        with self.assertRaises(HTTPError) as forbidden_preview:
            request('other', path + '/files/1/2?preview=1')
        self.assertEqual(forbidden_preview.exception.code, 403)
        self.assertIn(f'Mở báo giá {code}', request('seller', '/crm')[1])
        self.assertIn('KH-000800', request('seller', '/quotations')[1])
        task = path.replace('/quotations/', '/workplace/')
        self.assertIn(f'href="{task}"', request('planner', '/workplace/mine')[1])
        self.assertEqual(request('planner', task)[0], path)
        with self.assertRaises(HTTPError) as forbidden:
            request('other', path)
        self.assertEqual(forbidden.exception.code, 403)
        with self.assertRaises(HTTPError) as bypass:
            request('planner', task, action='receive', revision='0')
        self.assertEqual(bypass.exception.code, 403)
        reply = request('planner', path, action='receive', revision='0')[1]
        self.assertIn('Tệp kết quả báo giá', reply)
        self.assertIn('value="project-seller"', reply)
        payload = design[:10 * 1024 * 1024]
        request('planner', path, action='return', revision='1', prices='Public price', internal_cost='Secret cost',
                valid_until='2099-01-02', lead_time='15 ngày', result_recipient='project-seller',
                attachment=('result.pdf', payload))
        self.assertIn(f'href="{task}"', request('project-seller', '/workplace/mine')[1])
        result_path = path + '/result-files/1'
        self.assertEqual(request('project-seller', result_path, download=True)[1], payload)
        result_preview = request('project-seller', result_path + '?preview=1')[1]
        self.assertIn('Kết quả báo giá', result_preview)
        self.assertIn('Phiên bản 1', result_preview)
        self.assertIn(f'{result_path}?preview=inline', result_preview)
        self.assertEqual(request('project-seller', result_path + '?preview=inline', download=True)[1], payload)
        self.assertIn('Bổ sung tệp kết quả', request('planner', path)[1])
        with self.assertRaises(HTTPError) as denied_file:
            request('other', result_path, download=True)
        self.assertEqual(denied_file.exception.code, 403)
        with self.assertRaises(HTTPError) as denied_inline:
            request('other', result_path + '?preview=inline', download=True)
        self.assertEqual(denied_inline.exception.code, 403)
        sales_page = request('seller', path)[1]
        self.assertIn('Public price', sales_page)
        self.assertIn('Secret cost', sales_page)
        self.assertIn('Secret cost', request('project-seller', path)[1])
        with self.assertRaises(HTTPError) as confidential:
            request('other', path)
        self.assertEqual(confidential.exception.code, 403)
        self.assertIn('Secret cost', request('planner', path)[1])
        self.assertIn('Trình Tổng giám đốc duyệt cuối', sales_page)
        self.assertNotIn('Xác nhận đã gửi khách', sales_page)
        with self.assertRaises(HTTPError) as too_large:
            request('planner', path, action='attach_result', revision='2', attachment=('over-limit.pdf', payload + b'x'))
        self.assertEqual(too_large.exception.code, 422)
        self.assertIn('10 MB', too_large.exception.read().decode())
        with self.assertRaises(HTTPError) as premature:
            request('seller', path, action='sent', revision='2')
        self.assertEqual(premature.exception.code, 403)
        with self.assertRaises(HTTPError) as crm_bypass:
            request('seller', '/opportunities/stage', id='800', stage='quoted')
        self.assertEqual(crm_bypass.exception.code, 422)
        request('planner', path, action='attach_result', revision='2', attachment=('updated.pdf', b'%PDF-updated'))
        self.assertEqual(request('project-seller', result_path, download=True)[1], b'%PDF-updated')
        with self.assertRaises(HTTPError) as unexplained:
            request('seller', path, action='submit_final', revision='3', sales_price='Giá đề xuất')
        self.assertEqual(unexplained.exception.code, 422)
        request('seller', path, action='submit_final', revision='3', note='Duyệt lần cuối',
                sales_price='Giá đề xuất', market_comparison='Đối chiếu thị trường và biên lợi nhuận 28%')
        decision = request('director', path)[1]
        for value in ('Public price', 'Secret cost', 'Giá đề xuất', 'Đối chiếu thị trường và biên lợi nhuận 28%'):
            self.assertIn(value, decision)
        self.assertIn('Đồng ý duyệt', decision)
        self.assertIn('Từ chối và yêu cầu chỉnh sửa', decision)
        self.assertIn('Ghi chú quyết định (bắt buộc khi từ chối)', decision)
        self.assertIn('Tài khoản cần quyền Duyệt cuối báo giá', request('manager', path)[1])
        self.assertIn(f'href="{task}"', request('director', '/workplace/mine')[1])
        self.assertIn('Báo giá · Test product', request('director', '/notifications')[1])
        with self.assertRaises(HTTPError) as bad_approver:
            request('manager', path, action='approve_final', revision='4')
        self.assertEqual(bad_approver.exception.code, 403)
        with self.assertRaises(HTTPError) as missing_note:
            request('director', path, action='return_final', revision='4')
        self.assertEqual(missing_note.exception.code, 422)
        request('director', path, action='return_final', revision='4', note='Kiểm tra thời gian giao')
        request('seller', path, action='submit_final', revision='5')
        request('director', path, action='approve_final', revision='6')
        self.assertIn(f'href="{task}"', request('project-seller', '/workplace/mine')[1])
        self.assertIn('Duyệt cuối báo giá · director', request('seller', path)[1])
        self.assertIn('<strong>Đơn giá báo khách đã duyệt</strong> Giá đề xuất', request('seller', path)[1])
        request('seller', path, action='sent', revision='7')
        self.assertIn('Đã gửi báo giá', request('seller', '/crm')[1])
        self.assertIn('Xóa báo giá', request('admin', path)[1])
        self.assertNotIn('Xóa báo giá', request('seller', path)[1])
        with self.assertRaises(HTTPError) as denied_delete:
            request('seller', path, action='delete_quote', confirm_code=code, revision='8')
        self.assertEqual(denied_delete.exception.code, 403)
        with self.assertRaises(HTTPError) as wrong_code:
            request('admin', path, action='delete_quote', confirm_code='BG-000000', revision='8')
        self.assertEqual(wrong_code.exception.code, 422)
        self.assertEqual(request('admin', path, action='delete_quote', confirm_code=code, revision='8')[0], '/quotations')
        for removed in (path, task):
            with self.assertRaises(HTTPError) as missing:
                request('admin', removed)
            self.assertEqual(missing.exception.code, 404)
        new_path, _ = request('seller', '/quotations/new', opportunity_id='800', customer_id='800', product='Replacement',
                              specification='Test spec', quantity='5000', due='2099-01-01', market_comparison='Căn cứ thử nghiệm')
        self.assertNotEqual(new_path, path)

    def test_workflow(self):
        with sqlite3.connect(':memory:') as db:
            initialize(db)
            initialize_auth(db)
            initialize_workplace(db)
            initialize_quotes(db)
            add_user(db, 'planner', 'test-password-only', profile=('Planner', 'planning', 'Staff'), modules='tasks')
            db.execute("INSERT INTO customers(name) VALUES ('Test customer')")
            db.commit()
            sales = ('seller', 'member', '', '', 'sales', '')
            manager = ('manager', 'member', 'department_assignment', '', 'planning', '')
            planner = ('planner', 'member', 'tasks', '', 'planning', '')
            admin = ('admin', 'admin', None, '', '', '')
            fields = dict(customer_id='1', product='Hộp mẫu', specification='Hộp 30 viên', quantity='5000',
                          due='2099-01-01', market_comparison='Căn cứ mẫu')
            identity = create_quote(db, sales, fields)
            with db:
                db.execute('DELETE FROM quotation_signing_workflows WHERE quotation_id=?', (identity,))
                db.execute('DELETE FROM quotation_finance_workflows WHERE quotation_id=?', (identity,))
            self.assertEqual(task_list(db, 'planning')[0][4], 'planning')
            with self.assertRaises(PermissionError):
                update_quote(db, identity, sales, '0', dict(action='receive'))
            update_quote(db, identity, manager, '0', dict(action='assign', owner='planner'))
            self.assertEqual(task_list(db, 'planning', assignee='planner')[0][8], 'planner')
            update_quote(db, identity, planner, '1', dict(action='receive'))
            update_quote(db, identity, planner, '2', dict(action='clarify', note='Cần xác nhận quy cách'))
            update_quote(db, identity, sales, '3', dict(action='reply', note='Xác nhận hộp 30 viên'))
            update_quote(db, identity, planner, '4', dict(action='receive'))
            update_quote(db, identity, planner, '5', dict(action='return', prices='5000: 12000 VND', internal_cost='9500',
                                                         valid_until='2099-01-02', lead_time='15 ngày', approval='1'),
                         attachment=('result.pdf', b'%PDF-test'))
            self.assertFalse(result_visible(get_quote(db, identity), 1, 'sales'))
            update_quote(db, identity, admin, '6', dict(action='approve'))
            self.assertTrue(result_visible(get_quote(db, identity), 1, 'sales'))
            unrelated = ('other-seller', 'member', 'sales,tasks', '', 'sales', '')
            with self.assertRaises(PermissionError):
                update_quote(db, identity, unrelated, '7', dict(fields, action='revise'))
            update_quote(db, identity, sales, '7', dict(action='submit_final', market_comparison='Giá phù hợp thị trường'))
            update_quote(db, identity, admin, '8', dict(action='approve_final'))
            update_quote(db, identity, sales, '9', dict(action='sent'))
            update_quote(db, identity, sales, '10', dict(fields, action='revise', quantity='6000'))
            quote = get_quote(db, identity)
            self.assertEqual((quote['state'], quote['version'], quote['quantity']), ('waiting', 2, '6000'))
            self.assertEqual(db.execute('SELECT prices FROM quotation_versions WHERE version=1').fetchone()[0], '5000: 12000 VND')
