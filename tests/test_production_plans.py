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
from auth import add_user, fingerprint, login
from production_plans import ROADMAP, TEAMS, create_plan, get_plan, initialize_plans, report_readiness, save_milestone, update_plan
from workplace import initialize_workplace, task_list

import test_quality_lots


class ProductionPlanTest(unittest.TestCase):
    def test_applied_plan_reports_live_quality_status(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        with fixture.db:
            customer = fixture.db.execute("INSERT INTO customers(name) VALUES ('Audit customer')").lastrowid
        order, lot = fixture.enable_order_lot('TP-PLAN', customer=customer)
        plan, = fixture.db.execute('SELECT plan_id FROM manufacturing_orders WHERE id=?', (order.split('/')[-1],)).fetchone()
        published = f'/production-plans/{plan}'
        page = fixture.request('qa-lead', published)[1]
        self.assertRegex(page, r'<details\b[^>]*\bid="plan-lots"')
        self.assertIn('Tiến độ thực tế theo lô', page)
        self.assertIn('0/1 lô đã duyệt xuất xưởng', page)
        self.assertIn(f'href="{lot}"', page)
        with fixture.db:
            fixture.db.execute("UPDATE quality_lots SET status='retest' WHERE id=?", (lot.rsplit('/', 1)[1],))
        review_page = fixture.request('qa-lead', published)[1]
        next_step = review_page.split('plan-next-step', 1)[1].split('plan-detail-layout', 1)[0]
        self.assertIn('Có vướng mắc', next_step)
        self.assertIn(f'href="{lot}"', next_step)
        sales_page = fixture.request('sales', published)[1]
        self.assertIn('0/1 lô đã duyệt xuất xưởng', sales_page)
        self.assertNotIn(f'href="{lot}"', sales_page)

    def test_http_access_and_workplace_handoff(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'plan.sqlite3'
            with create_server(path, 0) as server, closing(sqlite3.connect(path)) as db:
                credentials = {}
                for actor, department, modules in (
                    ('factory', 'production', 'production,tasks'),
                    ('director', 'management', 'reports'),
                    ('ceo', 'management', 'tasks'),
                    ('deputy', 'management', 'tasks'),
                    ('quality', 'qa', 'tasks'),
                    ('thao', 'qc', 'qc,department_membership_ra'),
                    ('qc-reader', 'qc', ''),
                    ('research-reader', 'rnd', ''),
                    ('sales-reader', 'sales', ''),
                    ('planner', 'planning', 'warehouse,tasks,production_plan'),
                    ('warehouse-staff', 'planning', 'purchasing,tasks'),
                    ('accountant', 'finance-hr', 'finance'),
                    ('observer', 'maintenance', 'production_plan_view'),
                    ('other', '', 'tasks'),
                ):
                    position = {'ceo': 'Tổng Giám đốc', 'deputy': 'Phó Tổng Giám đốc',
                                'thao': 'Trưởng phòng QC'}.get(actor, 'Test')
                    add_user(db, actor, 'test-password-only', profile=(actor, department, position), modules=modules)
                    credentials[actor] = login(db, actor, 'test-password-only')
                db.execute("INSERT INTO customers(id,name) VALUES (800,'CRM customer'), (801,'Other customer')")
                db.execute("""
                    INSERT INTO opportunities(id,customer_id,product,stage,market,order_type)
                    VALUES (800,800,'Ordered product','contracted','domestic','new')
                """)
                db.execute("INSERT INTO contract_orders(id,opportunity_id,quantity,unit) VALUES (800,800,100,'hộp')")
                db.commit()
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    self.exercise_http(server.server_port, db, credentials)
                finally:
                    server.shutdown()
                    thread.join()

    def exercise_http(self, port, db, credentials):
        base = f'http://127.0.0.1:{port}'

        def request(actor, path, **fields):
            token = credentials[actor]
            data = urlencode(dict(csrf=fingerprint(token), **fields)).encode() if fields else None
            with urlopen(Request(base + path, data=data, headers={'Cookie': 'erp_session=' + token}), timeout=5) as page:
                return page.url.removeprefix(base), page.read().decode()

        self.assertIn('/production-plans/new', request('factory', '/module/production')[1])
        ceo_home = request('ceo', '/')[1]
        self.assertIn('Sản xuất và cung ứng</span></summary><div><a href="/production-plans">', ceo_home)
        self.assertIn('Tổng quan kế hoạch', request('ceo', '/production-plans')[1])
        self.assertNotIn('href="/production-plans/new"', ceo_home)
        self.assertIn('Tổng quan kế hoạch', request('deputy', '/production-plans')[1])
        warehouse = request('planner', '/module/warehouse')[1]
        self.assertIn('/production-plans/new', warehouse)
        home = request('planner', '/')[1]
        self.assertRegex(home, r'<details class="nav-section" open><summary>[^\n]*<span>Sản xuất và cung ứng</span></summary>')
        self.assertIn('/production-plans/new', home)
        self.assertNotIn('/production-plans/new', request('warehouse-staff', '/module/purchasing')[1])
        spec = dict(product='Sample batch', quantity='100', unit='hộp', lot='B-01', line='Chuyền 1',
                    response_due='2099-01-01', start='2099-01-02', finish='2099-01-03', delivery='2099-01-04')
        with self.assertRaises(HTTPError) as denied:
            request('warehouse-staff', '/production-plans/new', **spec)
        self.assertEqual(denied.exception.code, 403)
        form = request('planner', '/production-plans/new')[1]
        self.assertIn('KH-000800 · CRM customer', form)
        self.assertIn('Về dashboard sản xuất', form)
        self.assertEqual(form.count('class="planning-stage"'), 3)
        for field in ('research_expected_start', 'research_actual_end', 'sample_ready_actual_end',
                      'design_primary_expected_end', 'primary_delivery_actual_end', 'production_process_expected_start',
                      'finished_test_actual_end', 'manufacture_state'):
            self.assertIn(f'name="{field}"', form)
        worksheet = {f'{key}_{column}': '' for key in ROADMAP
                     for column in ('expected_start', 'expected_end', 'actual_start', 'actual_end')}
        worksheet.update(research_expected_start='2099-01-01', research_actual_end='2099-01-02', research_state='done')
        path, _ = request('planner', '/production-plans/new', **spec, dosage='Viên nang', packaging='30 viên/hộp',
                          customer_id='800', **worksheet)
        self.assertIn('KH-000800 · CRM customer', request('planner', path)[1])
        self.assertIn('TT 2099-01-02', request('planner', '/production-plans?q=Sample&view=full')[1])
        qc_list = request('thao', '/production-plans?view=&q=&state=')[1]
        self.assertNotIn('Sample batch', qc_list)
        self.assertIn('Chưa có kế hoạch để theo dõi', qc_list)
        overview = request('planner', '/production-plans?q=Sample')[1]
        self.assertIn('Tổng quan kế hoạch', overview)
        self.assertIn('plan-compact-cards', overview)
        self.assertIn('view=full', overview)
        self.assertNotIn('production-tracking.js', overview)
        draft, _ = request('planner', '/production-plans/new', product='Early draft', quantity='10', unit='hộp')
        with self.assertRaises(HTTPError) as incomplete:
            request('planner', draft, action='submit', revision='0')
        self.assertEqual(incomplete.exception.code, 422)
        self.assertIn('Mã lô hoặc lệnh sản xuất', incomplete.exception.read().decode())
        pending = request('planner', draft)[1]
        editor = next(form for form in pending.split('</form>') if 'name="plan_form"' in form)
        self.assertIn('name="action" value="save"', editor)
        self.assertIn('name="action" value="submit"', editor)
        revised = dict(spec, product='Nháp chuyển duyệt', lot='LOT-UPDATED', note='Cập nhật trước khi trình')
        with self.assertRaises(HTTPError) as missing_delivery:
            request('planner', draft, action='submit', plan_form='1', revision='0', **dict(revised, delivery=''))
        self.assertEqual(missing_delivery.exception.code, 422)
        retry = missing_delivery.exception.read().decode()
        self.assertIn('bổ sung: Ngày giao thành phẩm dự kiến.', retry)
        self.assertIn('value="LOT-UPDATED"', retry)
        self.assertIn('<details open><summary>Thông tin cần trước khi trình duyệt', retry)
        self.assertIn('Early draft', request('planner', draft)[1])
        _, submitted = request('planner', draft, action='submit', plan_form='1', revision='0', **revised)
        self.assertIn('Nháp chuyển duyệt', submitted)
        self.assertIn('LOT-UPDATED', submitted)
        self.assertIn('>Duyệt kế hoạch</button>', request('ceo', draft)[1])
        order_path, second = request('planner', '/production-plans/new', **dict(spec, product='Ordered product'), source='order:800')
        self.assertIn('KH-000800 · CRM customer', second)
        self.assertIn('Ordered product', request('planner', '/production-plans?q=KH-000800')[1])
        self.assertIn('Sample batch', request('planner', '/production-plans?q=KH-000800')[1])
        with self.assertRaises(HTTPError) as mismatch:
            request('planner', '/production-plans/new', **spec, source='order:800', customer_id='801')
        self.assertEqual(mismatch.exception.code, 422)
        with self.assertRaises(HTTPError) as draft:
            request('quality', path)
        self.assertEqual(draft.exception.code, 404)
        self.assertIn('class="home-panel home-pipeline"', request('observer', '/')[1])
        self.assertIn('Kế hoạch sản xuất liên phòng', request('accountant', '/module/finance')[1])
        with self.assertRaises(HTTPError) as private_draft:
            request('accountant', path)
        self.assertEqual(private_draft.exception.code, 404)
        request('factory', path, action='submit', revision='0')
        self.assertIn('Duyệt kế hoạch sản xuất · Sample batch', request('ceo', '/notifications')[1])
        self.assertNotIn('Duyệt kế hoạch sản xuất · Sample batch', request('quality', '/notifications')[1])
        event = db.execute("SELECT max(id) FROM production_plan_events WHERE action='submit'").fetchone()[0]
        with self.assertRaises(HTTPError) as private_notice:
            request('quality', '/notifications', action='open_production_plan', event=str(event))
        self.assertEqual(private_notice.exception.code, 404)
        self.assertEqual(request('ceo', '/notifications', action='open_production_plan', event=str(event))[0], path)
        self.assertNotIn('Duyệt kế hoạch sản xuất · Sample batch', request('ceo', '/notifications')[1])
        self.assertIn('Sample batch', request('director', '/')[1])
        self.assertIn('Duyệt kế hoạch sản xuất', request('director', '/')[1])
        self.assertIn('>Duyệt kế hoạch</button>', request('ceo', path)[1])
        self.assertNotIn('Duyệt kế hoạch sản xuất', request('quality', '/')[1])
        for collaborator in ('deputy', 'quality', 'thao', 'qc-reader', 'research-reader', 'sales-reader', 'accountant'):
            self.assertIn('Sample batch', request(collaborator, '/production-plans?view=full')[1])
            preview = request(collaborator, path)[1]
            self.assertIn('Chờ Ban Tổng giám đốc duyệt', preview)
            self.assertIn('Kiểm nghiệm thành phẩm', preview)
            self.assertIn('Duyệt xuất xưởng', preview)
            self.assertNotIn('Lưu công đoạn', preview)
            self.assertNotIn('>Duyệt kế hoạch</button>', preview)
        with self.assertRaises(HTTPError) as deputy:
            request('deputy', path, action='approve', revision='1')
        self.assertEqual(deputy.exception.code, 403)
        with self.assertRaises(HTTPError) as draft_only:
            request('qc-reader', order_path)
        self.assertEqual(draft_only.exception.code, 404)
        with self.assertRaises(HTTPError) as outsider:
            request('other', path)
        self.assertEqual(outsider.exception.code, 403)
        with self.assertRaises(HTTPError) as forbidden:
            request('factory', path, action='approve', revision='1')
        self.assertEqual(forbidden.exception.code, 403)
        request('ceo', path, action='approve', revision='1')
        self.assertNotIn('Duyệt kế hoạch sản xuất · Sample batch', request('ceo', '/notifications')[1])
        self.assertIn('Phát hành kế hoạch sản xuất · Sample batch', request('planner', '/notifications')[1])
        publish_queue = '/workplace/queue?module=production-plans'
        for publisher in ('factory', 'planner'):
            queue = request(publisher, publish_queue)[1]
            self.assertIn('Phát hành kế hoạch sản xuất', queue)
            self.assertIn('Sample batch', queue)
        self.assertNotIn('Sample batch', request('thao', publish_queue)[1])
        waiting = request('planner', '/production-plans?state=approved')[1]
        self.assertIn('Sample batch', waiting)
        self.assertIn('Đã duyệt, chờ phát hành', waiting)
        self.assertNotIn('Nháp chuyển duyệt', waiting)
        self.assertIn('Đã duyệt, chờ phát hành', request('thao', path)[1])
        approved = request('planner', path)[1]
        self.assertIn('plan-detail-header', approved)
        header = approved.split('plan-detail-header', 1)[1].split('</header>', 1)[0]
        for label in ('Sample batch', 'CRM customer', '100 hộp', '04/01/2099', 'Đã duyệt, chờ phát hành'):
            self.assertIn(label, header)
        self.assertLess(approved.index('plan-detail-header'), approved.index('value="publish"'))
        self.assertEqual(approved.count('<h1'), 1)
        request('factory', path, action='publish', revision='2')
        for view in ('', 'full'):
            self.assertIn('Sample batch', request('thao', '/production-plans?view=' + view)[1])
        qc_detail = request('thao', path)[1]
        self.assertIn('plan-next-step', qc_detail)
        next_step = qc_detail.split('plan-next-step', 1)[1].split('plan-detail-layout', 1)[0]
        self.assertIn('Việc tiếp theo', next_step)
        self.assertIn('href="#team-qc"', next_step)
        self.assertRegex(qc_detail, r'<details\b[^>]*\bid="plan-coordination"')
        self.assertIn('Kiểm nghiệm thành phẩm', qc_detail)
        self.assertIn('Duyệt xuất xưởng', qc_detail)
        self.assertNotIn('Phát hành kế hoạch sản xuất', request('planner', publish_queue)[1])
        request('thao', path, action='milestone', milestone='ra_confirm', revision='0',
                state='done', note='Đã rà nhãn')
        self.assertIn('Đã rà nhãn', request('thao', path)[1])
        with self.assertRaises(HTTPError) as unrelated_stage:
            request('thao', path, action='milestone', milestone='design_primary', revision='0', state='done')
        self.assertEqual(unrelated_stage.exception.code, 403)
        for viewer in ('accountant', 'observer'):
            page = request(viewer, path)[1]
            self.assertIn('Sample batch', page)
            self.assertNotIn('Lưu công đoạn', page)
            with self.assertRaises(HTTPError) as read_only:
                request(viewer, path, action='milestone', milestone='manufacture', revision='0', state='done')
            self.assertEqual(read_only.exception.code, 403)
        self.assertIn('30 viên/hộp', request('planner', path)[1])
        self.assertIn('Kiểm nghiệm thành phẩm', request('planner', path)[1])
        with self.assertRaises(HTTPError) as invalid_milestone:
            request('factory', path, action='milestone', milestone='production_process', revision='0',
                    actual_start='2099-01-04', actual_end='2099-01-03', state='doing', note='Tiếp tục nhập')
        self.assertEqual(invalid_milestone.exception.code, 422)
        retry = invalid_milestone.exception.read().decode()
        self.assertIn('class="plan-milestone-editor" open', retry)
        self.assertIn('Tiếp tục nhập', retry)
        request('factory', path, action='milestone', milestone='production_process', revision='0',
                expected_start='2099-01-02', expected_end='2099-01-06', actual_start='2099-01-03', state='blocked',
                note='Chờ thiết bị')
        table = request('planner', '/production-plans?q=Sample&view=full')[1]
        for label in ('THỜI GIAN R&D', 'CHỐT FILE THIẾT KẾ', 'QUÁ TRÌNH SẢN XUẤT', 'TÌNH TRẠNG SẢN XUẤT',
                      'TT 2099-01-03', '30 viên/hộp'):
            self.assertIn(label, table)
        self.assertNotIn('Sample batch', request('planner', '/production-plans?state=done')[1])
        self.assertIn('Sample batch', request('planner', '/production-plans?state=blocked_any')[1])
        overview = request('planner', '/production-plans?state=blocked_any')[1]
        self.assertIn(f'{path}#milestone-production_process', overview)
        self.assertIn('Chờ thiết bị', overview)
        detail = request('planner', path)[1]
        self.assertIn('Có nguy cơ trễ giao', detail)
        self.assertEqual(len(re.findall(r'<details\b[^>]*\bclass="plan-roadmap-stage\b', detail)), 6)
        self.assertIn('plan-next-step', detail)
        next_step = detail.split('plan-next-step', 1)[1].split('plan-detail-layout', 1)[0]
        self.assertIn('Có vướng mắc', next_step)
        self.assertIn('href="#milestone-production_process"', next_step)
        self.assertIn('Chờ thiết bị', next_step)
        for panel in ('plan-history', 'plan-info'):
            self.assertRegex(detail, rf'<details\b(?=[^>]*\bid="{panel}")(?![^>]*\sopen\b)[^>]*>')
        milestone = detail.split('id="milestone-production_process"', 1)[1].split('</li>', 1)[0]
        self.assertRegex(milestone, r'<details\b[^>]*\bclass="plan-milestone[^"\n]*"[^>]*\sopen\b')
        expected, actual = milestone.split('Thực tế', 1)
        self.assertIn('Kế hoạch', expected)
        self.assertIn('02/01/2099', expected)
        self.assertIn('03/01/2099', actual)
        request('planner', path, action='milestone', milestone='delivery', revision='0',
                expected_end='2099-01-04', actual_end='2099-01-05', state='done')
        delivered = request('director', path)[1]
        self.assertIn('2099-01-05', delivered)
        self.assertNotIn('Có nguy cơ trễ giao', delivered)
        self.assertIn(f'{path}#milestone-production_process', request('director', '/')[1])
        self.assertNotIn(f'{path}#milestone-production_process', request('other', '/')[1])
        self.assertNotIn('Ordered product', request('planner', '/production-plans?state=blocked_any')[1])
        task = db.execute("SELECT task_id FROM production_coordination WHERE department='qa'").fetchone()[0]
        self.assertIn(f'/workplace/{task}', request('quality', '/workplace/mine')[1])
        actual, page = request('quality', f'/workplace/{task}')
        self.assertEqual(actual, path + '?version=1#team-qa')
        self.assertIn('Phản hồi của phòng', page)
        with self.assertRaises(HTTPError) as unrelated:
            request('other', path)
        self.assertEqual(unrelated.exception.code, 403)
        with self.assertRaises(HTTPError) as invalid_response:
            request('quality', path, action='report', task=str(task), revision='0', result='blocked',
                    note='Cần kiểm thêm hồ sơ')
        self.assertEqual(invalid_response.exception.code, 422)
        retry = invalid_response.exception.read().decode()
        self.assertRegex(retry, r'<details\b(?=[^>]*\bid="plan-coordination")(?=[^>]*\sopen\b)[^>]*>')
        self.assertIn('Cần kiểm thêm hồ sơ', retry)
        request('quality', path, action='report', task=str(task), revision='0', result='ready', note='Đã kiểm tra hồ sơ lô')
        self.assertIn('Đã kiểm tra hồ sơ lô', request('director', path)[1])
        self.assertNotIn(f'/workplace/{task}', request('quality', '/workplace/mine')[1].split('Hoàn tất')[0])
        request('planner', path, action='revise', revision='3', change_reason='Đổi lịch thử',
                **dict(spec, product='Phiên bản điều chỉnh'))
        self.assertIn('Sample batch', request('qc-reader', path)[1])
        with self.assertRaises(HTTPError) as hidden_revision:
            request('qc-reader', path + '?version=2')
        self.assertEqual(hidden_revision.exception.code, 404)
        request('planner', path, action='submit', revision='4')
        preview = request('qc-reader', path)[1]
        self.assertIn('Phiên bản điều chỉnh', preview)
        self.assertIn(f'href="{path}?version=1">V1 · Đang áp dụng', preview)
        self.assertIn('Sample batch', request('qc-reader', path + '?version=1')[1])
        self.assertIn(f'{path}?version=1#milestone-production_process', request('research-reader', '/')[1])
        request('ceo', path, action='return', revision='5', note='Cần xác minh lịch')
        self.assertIn('Sample batch', request('qc-reader', path)[1])

    def test_publish_and_replace_without_losing_confirmations(self):
        with sqlite3.connect(':memory:') as db:
            initialize_workplace(db)
            initialize_plans(db)
            source = dict(product='Sản phẩm thử', quantity='5000', unit='hộp', lot='LOT-01',
                          line='Chuyền 2', start='2099-01-10', finish='2099-01-11',
                          delivery='2099-01-14', response_due='2099-01-09')
            identity = create_plan(db, 'producer', source)
            with self.assertRaises(PermissionError):
                update_plan(db, identity, 'producer', 'production', '0', dict(action='publish'))
            update_plan(db, identity, 'producer', 'production', '0', dict(action='submit'))
            update_plan(db, identity, 'director', 'management', '1', dict(action='return', note='Kiểm tra lịch'))
            update_plan(db, identity, 'producer', 'production', '2', dict(source, action='save'))
            update_plan(db, identity, 'producer', 'production', '3', dict(action='submit'))
            update_plan(db, identity, 'director', 'management', '4', dict(action='approve'))
            update_plan(db, identity, 'producer', 'production', '5', dict(action='publish'))
            self.assertEqual({row[0] for row in db.execute('SELECT department FROM production_coordination')}, set(TEAMS))
            task_id = task_list(db, 'qa', assignee='qa-user')[0][0]
            with self.assertRaises(PermissionError):
                report_readiness(db, identity, 'qc-user', 'qc', task_id, '0', dict(result='ready'))
            report_readiness(db, identity, 'qa-user', 'qa', task_id, '0',
                             dict(result='blocked', note='Chờ hồ sơ', expected='2099-01-09'))
            report_readiness(db, identity, 'qa-user', 'qa', task_id, '1', dict(result='ready', note='Đã kiểm tra'))
            update_plan(db, identity, 'producer', 'production', '6',
                        dict(source, action='revise', start='2099-01-11', change_reason='Đổi ngày chạy'))
            self.assertEqual(get_plan(db, identity, published=True)['version'], 1)
            save_milestone(db, identity, 'planning_lead', 'planner',
                           dict(milestone='research', revision='0', expected_start='2099-01-01', state='done'))
            with self.assertRaises(PermissionError):
                save_milestone(db, identity, 'qc', 'qc-user',
                               dict(milestone='research', revision='1', state='done'))
            save_milestone(db, identity, 'rnd', 'researcher',
                           dict(milestone='research', revision='1', actual_end='2099-01-02', state='done'))
            self.assertEqual(db.execute("SELECT expected_start,actual_end,state FROM production_roadmap").fetchone(),
                             ('2099-01-01', '2099-01-02', 'done'))
            update_plan(db, identity, 'producer', 'production', '7', dict(action='submit'))
            update_plan(db, identity, 'director', 'management', '8', dict(action='approve'))
            update_plan(db, identity, 'producer', 'production', '9', dict(action='publish'))
            self.assertEqual(get_plan(db, identity, published=True)['version'], 2)
            submission = dict(milestone='ra_submit', revision='0', actual_end='2099-01-05', state='done')
            with self.assertRaises(PermissionError):
                save_milestone(db, identity, 'qa', 'qa-user', submission, attachment=('receipt.txt', b'proof'))
            save_milestone(db, identity, 'ra', 'ra-user', submission, attachment=('receipt.txt', b'proof'))
            self.assertEqual(db.execute("SELECT milestone,data FROM production_ra_files").fetchone(), ('ra_submit', b'proof'))
            self.assertEqual(db.execute("SELECT state FROM production_roadmap").fetchone()[0], 'done')
            self.assertEqual(db.execute('SELECT result FROM production_coordination WHERE task_id=?', (task_id,)).fetchone()[0], 'ready')
            with self.assertRaises(PermissionError):
                report_readiness(db, identity, 'qa-user', 'qa', task_id, '2', dict(result='blocked'))
