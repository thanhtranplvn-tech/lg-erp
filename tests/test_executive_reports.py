import unittest
from datetime import date, timedelta

import test_quality_lots
from auth import add_user, login
from quality import today


class ExecutiveReportsTest(unittest.TestCase):
    def test_home_report_and_decision_queue_agree_and_finance_stays_scoped(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        add_user(fixture.db, 'director', 'test-director-password',
                 profile=('Giám đốc thử nghiệm', 'management', 'Tổng Giám đốc'),
                 modules='tasks,reports,finance,products')
        fixture.tokens['director'] = login(fixture.db, 'director', 'test-director-password')
        raw = fixture.receive('NL-REPORT')
        fixture.action('qc-staff', raw, 'test', 0, code='QC-REPORT', standard='TCCS-REPORT',
                       result='fail', conclusion='QA cần rà soát')
        fixture.published_order('TP-REPORT')
        fixture.published_order('TP-REPORT-PENDING')
        fixture.published_order('TP-REPORT-COORDINATION')
        current = today()
        due = (date.fromisoformat(current) + timedelta(days=2)).isoformat()
        with fixture.db:
            plan, implicit, coordination = [identity for identity, in fixture.db.execute(
                'SELECT plan_id FROM manufacturing_orders ORDER BY id'
            )]
            fixture.db.execute('UPDATE production_plan_versions SET delivery=? WHERE plan_id IN (?,?)', (due, plan, implicit))
            fixture.db.executemany("""INSERT INTO production_roadmap(plan_id,milestone,state,expected_end)
                                      VALUES (?,?,?,?)""", ((plan, 'finished_test', 'blocked', due),
                                                          (plan, 'release', 'pending', due)))
            task = fixture.db.execute("""INSERT INTO workplace_tasks(title,description,origin,department,due)
                                         VALUES ('Phối hợp mẫu','','production','qa','')""").lastrowid
            fixture.db.execute("""INSERT INTO production_coordination(task_id,plan_id,version,department,result)
                                  VALUES (?,?,1,'qa','blocked')""", (task, coordination))
            supplier = fixture.db.execute("INSERT INTO suppliers(name,phone,email,address) VALUES ('NCC báo cáo','','','')").lastrowid
            debt = fixture.db.execute("""INSERT INTO supplier_obligations(supplier,doc_ref,doc_key,total)
                                         VALUES (?,'HD-TEST','hd-test',5000000)""", (supplier,)).lastrowid
            fixture.db.executemany("""INSERT INTO supplier_payment_requests(obligation,creator,amount,due,reason,state)
                                      VALUES (?,'warehouse',?,?,?,?)""",
                                   ((debt, 1000000, due, 'Chờ phê duyệt', 'ceo'), (debt, 2500000, due, 'Chờ chi', 'approved')))
        _, home = fixture.request('director', '/')
        self.assertIn('Chờ tôi quyết định', home)
        self.assertIn('2.500.000', home)
        self.assertIn('work=decisions', home)
        self.assertIn(raw, home)
        alerts = home.split('class="home-panel home-alerts"', 1)[1].split('</section>', 1)[0]
        self.assertEqual(alerts.count(f'/production-plans/{plan}#milestone-finished_test'), 1)
        self.assertIn(f'/production-plans/{implicit}#milestone-delivery', alerts)

        _, production = fixture.request('director', '/module/reports?section=production&state=risk')
        self.assertIn('Có nguy cơ trễ', production)
        self.assertIn('3 hồ sơ', production)
        self.assertIn('Kiểm nghiệm thành phẩm', production)
        self.assertIn(f'/production-plans/{coordination}#team-qa', production)
        self.assertNotIn('Bảng sản xuất tháng', production)
        _, filtered = fixture.request('director', f'/module/reports?section=production&state=risk&to={current}')
        self.assertNotIn(f'/production-plans/{plan}#milestone-finished_test', filtered)
        fixture.request('qa-lead', '/module/reports?section=finance', expected=403)
        fixture.request('qa-staff', '/module/reports', expected=403)
        self.assertIn(raw, fixture.request('qa-lead', '/module/reports?section=quality&state=hold')[1])
        _, finance = fixture.request('director', '/module/reports?section=finance&state=due&q=TT-000002')
        self.assertIn('2.500.000', finance)
        self.assertNotIn('Chờ phê duyệt', finance)
        _, queue = fixture.request('director', '/workplace/queue?work=decisions')
        self.assertIn('NCC báo cáo', queue)
        self.assertNotIn('Xác nhận đã nhận lệnh', queue)

    def test_production_detail_uses_actual_lot_shipments_with_source_permissions(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        add_user(fixture.db, 'sales-lead', 'test-sales-lead-password',
                 profile=('Kinh doanh mẫu', 'sales', 'Trưởng phòng Kinh doanh'), modules='crm,sales,reports,tasks')
        fixture.tokens['sales-lead'] = login(fixture.db, 'sales-lead', 'test-sales-lead-password')
        with fixture.db:
            customer = fixture.db.execute("INSERT INTO customers(name,owner) VALUES ('Khách mẫu','sales-lead')").lastrowid
        order, case = fixture.enable_order_lot('TP-DISPATCH', customer=customer)
        raw = fixture.release_material('NL-DISPATCH')
        fixture.action('warehouse', case, 'allocate', 0, material_case_id=raw.split('/')[-1], quantity='2')
        fixture.action('production', case, 'start', 1)
        fixture.action('production', case, 'finish', 2, manufactured='2025-06-01', expiry='2099-06-01', output='15')
        fixture.action('qc-staff', case, 'test', 3, code='QC-DISPATCH', standard='TCCS-REPORT',
                       result='pass', conclusion='Đạt')
        fixture.action('qa-lead', case, 'release_finished', 4, note='Đã rà hồ sơ lô')
        path, _, _ = fixture.approve_delivery(case, 'sales-lead')
        fixture.action('warehouse', path, 'ship', 4, dispatch_ref='PX-REPORT')
        production = '/module/reports?section=production'
        _, output = fixture.request('admin', production + '&state=output')
        self.assertIn('15 / 20 hộp thực tế / kế hoạch', output)
        _, dispatched = fixture.request('admin', production + '&state=dispatch')
        self.assertIn('PX-REPORT', dispatched)
        self.assertIn('6 hộp', dispatched)
        fixture.request('sales-lead', order)
        _, scoped = fixture.request('sales-lead', production + '&state=dispatch')
        self.assertNotIn('PX-REPORT', scoped)
