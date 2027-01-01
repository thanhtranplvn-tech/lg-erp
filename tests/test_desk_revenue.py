import sqlite3
import unittest
from contextlib import closing

import desk_revenue as revenue
import test_quality_lots
from products import today


ADMIN = ('root', 'admin', '', 'Quản trị', '', '')
FINANCE = ('manager', 'member', 'finance', 'Phòng kế toán', 'finance-hr', 'Trưởng phòng KT-NS')
STAFF = ('staff', 'member', 'finance', 'Kế toán viên', 'finance-hr', 'Nhân viên')


def form(db, day):
    fields = {'confirm': 'yes'}
    for month, (version, actual, target, _) in revenue.series(db, day).items():
        fields['version_' + month] = str(version)
        fields['actual_' + month] = revenue.money(actual)
        fields['target_' + month] = revenue.money(target)
    return fields


class RevenueTest(unittest.TestCase):
    def test_closed_months_and_partial_history(self):
        day = '2027-03-02'
        self.assertEqual(revenue.months(day), ['2026-09', '2026-10', '2026-11', '2026-12', '2027-01', '2027-02'])
        self.assertTrue(revenue.can_publish(('ceo', 'member', '', 'GĐ', 'management', 'Tổng giám đốc')))
        self.assertFalse(revenue.can_publish(STAFF))
        with closing(sqlite3.connect(':memory:')) as db:
            revenue.initialize(db)
            draft = form(db, day) | {'actual_2026-12': '0', 'actual_2027-02': '8.400.000.000',
                                    'target_2027-02': '8000000000'}
            with self.assertRaises(PermissionError):
                revenue.publish(db, STAFF, day, draft)
            with self.assertRaises(ValueError):
                revenue.publish(db, FINANCE, day, draft | {'target_2027-02': '0'})
            with self.assertRaises(ValueError):
                revenue.publish(db, FINANCE, day, draft | {'actual_2027-02': '8.4'})
            self.assertEqual(db.execute('SELECT count(*) FROM desk_revenue_publications').fetchone()[0], 0)
            revenue.publish(db, FINANCE, day, draft)
            panel = revenue.monitor(revenue.series(db, day), False)
            self.assertIn('105% kế hoạch', panel)
            self.assertIn('data-amount="0"', panel)
            self.assertEqual(panel.count('data-point='), 2)
            self.assertNotIn('polyline', panel)
            self.assertIn('stroke-dasharray', panel)
            with self.assertRaises(ValueError):
                revenue.publish(db, ADMIN, day, draft | {'actual_2027-02': '2'})
            revenue.publish(db, ADMIN, day, form(db, day) | {'withdraw_2027-02': 'yes'})
            self.assertNotIn('8.400.000.000', revenue.page(db, STAFF, day, 'test'))
            self.assertIn('8.400.000.000', revenue.page(db, ADMIN, day, 'test'))
            self.assertEqual(revenue.percent(99999999, 100000000), '<100%')

    def test_statement_is_separate_from_monthly_series(self):
        from revenue_sources import statement
        day = '2026-12-13'
        fields = dict(action='publish_statement', period='2026-09', net='8.100.000.000',
                      prior='7.200.000.000', statement_version='0', confirm='yes')
        with closing(sqlite3.connect(':memory:')) as db:
            revenue.initialize(db)
            with self.assertRaises(PermissionError):
                revenue.publish(db, STAFF, day, fields)
            with self.assertRaises(ValueError):
                revenue.publish(db, FINANCE, day, dict(fields, period='2026-12'))
            revenue.publish(db, FINANCE, day, fields)
            data = revenue.series(db, day)
            self.assertTrue(all(row[1] is None for row in data.values()))
            desk = revenue.monitor(data, False, statement(db))
            self.assertIn('Lũy kế T01–09/2026', desk)
            self.assertNotIn('data-period-label', desk)
            self.assertIn('8.100.000.000', revenue.page(db, STAFF, day, 'token'))
            self.assertNotIn('data-import-statement', revenue.page(db, STAFF, day, 'token'))
            with self.assertRaises(ValueError):
                revenue.publish(db, ADMIN, day, fields)
            revenue.publish(db, ADMIN, day, form(db, day) | {'actual_2026-10':'800000000'})
            self.assertIn('data-period-label', revenue.monitor(revenue.series(db, day), False, statement(db)))
            revenue.publish(db, ADMIN, day, dict(fields, action='withdraw_statement', statement_version='1'))
            self.assertNotIn('8.100.000.000', revenue.page(db, STAFF, day, 'token'))
            self.assertIn('8.100.000.000', revenue.page(db, ADMIN, day, 'token'))

    def test_pdf_picker_is_local_and_statement_errors_preserve_inputs(self):
        day = '2026-12-13'
        with closing(sqlite3.connect(':memory:')) as db:
            revenue.initialize(db)
            fields = dict(action='publish_statement', period='2026-09', net='4.250.000',
                          prior='4.000.000', statement_version='0')
            with self.assertRaises(ValueError):
                revenue.publish(db, FINANCE, day, fields)
            html = revenue.page(db, FINANCE, day, 'test', draft=fields, error='Cần xác nhận')
            self.assertIn('type="file" accept=".pdf,.json" data-import-statement>', html)
            self.assertIn('value="2026-09" selected', html)
            self.assertIn('name="net" value="4.250.000"', html)
            self.assertIn('name="prior" value="4.000.000"', html)
            self.assertIn('quyền đọc', revenue.page(db, STAFF, day, 'test'))
            revenue.publish(db, FINANCE, day, dict(fields, confirm='yes'))
            stale = revenue.page(db, FINANCE, day, 'test', draft=fields, error='Đã thay đổi')
            self.assertNotIn('name="net" value="4.250.000"', stale)

    def test_authenticated_employee_sees_only_published_totals(self):
        f = test_quality_lots.QualityLotTest()
        self.addCleanup(f.doCleanups)
        f.setUp()
        day = today()
        period = revenue.months(day)[-1]
        draft = form(f.db, day) | {'actual_' + period: '14.500.000.000', 'target_' + period: '15000000000'}
        self.assertIn('Chờ công bố', f.request('sales', '/workplace/queue')[1])
        f.request('qc-staff', revenue.URL, expected=403, **draft)
        f.request('admin', revenue.URL, expected=422, **(draft | {'confirm': ''}))
        f.request('admin', revenue.URL, **draft)
        page = f.request('qc-staff', '/workplace/queue')[1]
        banner = page.split('class="order-banner desk-hero"', 1)[1].split('</header>', 1)[0]
        self.assertIn('Cùng nhau phát triển', banner)
        self.assertNotIn('14,5', banner)
        self.assertNotIn('data-trend', banner)
        self.assertEqual(page.count('data-trend'), 1)
        self.assertIn('Chưa đủ dữ liệu · Đã công bố 1/6 tháng', page)
        self.assertIn('14,5', page)
        self.assertIn('96,7% kế hoạch', page)
        self.assertIn('/desk-revenue.js?v=', page)
        public = f.request('sales', revenue.URL)[1]
        self.assertIn('14.500.000.000', public)
        self.assertNotIn('Lịch sử cập nhật', public)
        self.assertNotIn('name="confirm"', public)
        f.request('admin', revenue.URL, expected=422, **draft)
        f.request('admin', revenue.URL, **(form(f.db, day) | {'actual_' + period: '15000000000'}))
        self.assertIn('100% kế hoạch', f.request('sales', '/workplace/queue')[1])
