import sqlite3
import unittest

from dashboard import GROUPS, MODULES
from operations import operations_csv, report_rows, report_scope, work_items
from records import initialize_records


class OperationsReportTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        initialize_records(self.db, MODULES)
        self.db.executemany("""
            INSERT INTO work_records (module,title,description,stage,status,progress,owner,due_date,kind)
            VALUES (?,?,'','Sản xuất',?,50,'Điều phối',?,?)
        """, [
            ('production', 'Theo dõi đang chờ', 'Chờ duyệt', '2026-11-30', 'live'),
            ('production', '=Báo cáo quá hạn', 'Đang xử lý', '2026-11-28', 'live'),
            ('production', 'Kế hoạch lịch sử', 'Đang xử lý', '2026-11-27', 'historical'),
            ('finance', 'Báo cáo tài chính', 'Chờ duyệt', '2026-11-28', 'live'),
        ])

    def test_operations_prioritizes_live_work_and_filters_permissions(self):
        _, _, visible = report_scope(GROUPS, {'production'}, 'Phòng Nhân sự – Kế toán')
        items = work_items(self.db, visible)
        counts, rows = report_rows(items, '2026-11-29', 'active')
        self.assertEqual(counts, {'overdue': 1, 'approval': 1, 'soon': 1, 'active': 2})
        self.assertEqual([row.title for row in rows], ['=Báo cáo quá hạn', 'Theo dõi đang chờ'])
        _, due = report_rows(items, '2026-11-29', 'overdue')
        self.assertEqual([row.title for row in due], ['=Báo cáo quá hạn'])

    def test_csv_escapes_formula_prefix_and_excludes_other_departments(self):
        report = operations_csv(self.db, GROUPS, MODULES, {'production'}, '', 'all')
        self.assertIn("'=Báo cáo quá hạn", report)
        self.assertNotIn('Báo cáo tài chính', report)
        self.assertNotIn('Kế hoạch lịch sử', report)
