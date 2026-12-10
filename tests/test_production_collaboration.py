import sqlite3
import unittest

from auth import initialize_auth
from crm import initialize as initialize_crm
from production_plans import create_plan, get_plan, initialize_plans, update_plan
import production_collaboration as collaboration
from workplace import initialize_workplace


class ProductionCollaborationTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        initialize_crm(self.db)
        initialize_auth(self.db)
        initialize_workplace(self.db)
        initialize_plans(self.db)
        collaboration.initialize(self.db)
        people = {
            'director': ('management', 'Tổng Giám đốc'),
            'qa': ('qa', 'Trưởng phòng'),
            'sales': ('sales', 'Nhân viên'),
            'warehouse': ('planning', 'Nhân viên'),
            'outsider': ('', 'Nhân viên'),
        }
        self.users = {name: (name, 'member', '', name.title(), *profile) for name, profile in people.items()}
        self.users['legacy-all'] = ('legacy-all', 'member', None, 'Tài khoản cũ', '', '')
        self.users['legacy-qc'] = ('legacy-qc', 'member', 'quality', 'Kiểm nghiệm', '', '')
        with self.db:
            self.db.executemany(
                """INSERT INTO users (username,role,modules,full_name,department,position,password_hash)
                   VALUES (?,?,?,?,?,?,'unused')""",
                self.users.values(),
            )
        self.source = dict(product='Sản phẩm thử', quantity='500', unit='hộp', lot='LOT-01', line='Chuyền 2',
                           start='2099-01-10', finish='2099-01-11', delivery='2099-01-14', response_due='2099-01-09')
        self.plan = create_plan(self.db, 'factory', self.source)

    def publish(self, revision=0):
        for offset, (action, actor, role) in enumerate((
            ('submit', 'factory', 'production'),
            ('approve', 'director', 'management'),
            ('publish', 'factory', 'production'),
        )):
            update_plan(self.db, self.plan, actor, role, str(revision + offset), dict(action=action))

    def post(self, actor, action, *, version='1', target='team-qa', revision='0', **fields):
        return collaboration.post_collaboration(
            self.db, self.plan, self.users[actor],
            dict(action=action, version=version, target=target, revision=revision, **fields),
        )

    def test_named_sales_assignee_can_report_without_changing_official_qa_state(self):
        with self.assertRaises(PermissionError):
            self.post('director', 'assign_collaborator', assignee='sales')
        self.publish()
        candidates = {person[0] for person in collaboration.eligible_people(self.db, get_plan(self.db, self.plan))}
        self.assertTrue({'legacy-all', 'legacy-qc'} <= candidates)
        self.assertNotIn('outsider', candidates)
        with self.assertRaises(PermissionError):
            self.post('qa', 'assign_collaborator', assignee='sales')
        with self.assertRaises(PermissionError):
            self.post('director', 'assign_collaborator', target='../team-qa', assignee='sales')
        with self.assertRaises(ValueError):
            self.post('director', 'assign_collaborator', assignee='outsider')
        self.assertEqual(self.post('director', 'assign_collaborator', assignee='sales'), (1, 'team-qa'))
        event = collaboration.notices(self.db, 'sales')[0]
        self.assertEqual(tuple(event[1:]), (self.plan, 1, 'team-qa', 'Sản phẩm thử', 'assign_collaborator'))
        self.assertIsNone(collaboration.read_notices(self.db, 'qa', event[0]))
        with self.db:
            self.assertEqual(collaboration.read_notices(self.db, 'sales', event[0]), (self.plan, 1, 'team-qa'))
        self.assertFalse(collaboration.notices(self.db, 'sales'))
        with self.assertRaises(PermissionError):
            self.post('qa', 'report_collaboration', revision='1', status='blocked', note='Chờ hồ sơ')
        with self.assertRaises(ValueError):
            self.post('sales', 'report_collaboration', revision='1', status='blocked')
        self.post('sales', 'report_collaboration', revision='1', status='blocked', note='Chờ thông tin nhãn')
        self.assertEqual(collaboration.notices(self.db, 'director')[0][-1], 'collaboration_blocked')
        assignment = collaboration.assignments(self.db, get_plan(self.db, self.plan))['team-qa']
        self.assertEqual((assignment['username'], assignment['status'], assignment['note'], assignment['revision']),
                         ('sales', 'blocked', 'Chờ thông tin nhãn', 2))
        self.assertEqual([item[0] for item in assignment['history']], ['blocked', 'assigned'])
        result = self.db.execute("SELECT result,actor FROM production_coordination WHERE department='qa'").fetchone()
        self.assertEqual(result, ('waiting', ''))

    def test_reassignment_and_replacement_expire_old_pending_actions(self):
        self.publish()
        self.post('director', 'assign_collaborator', target='milestone-release', assignee='sales')
        old_notice = collaboration.notices(self.db, 'sales')[0][0]
        self.post('director', 'assign_collaborator', target='milestone-release', revision='1', assignee='warehouse')
        self.assertIsNone(collaboration.read_notices(self.db, 'sales', old_notice))
        with self.assertRaises(PermissionError):
            self.post('sales', 'report_collaboration', target='milestone-release', revision='2', status='complete')
        with self.assertRaises(ValueError):
            self.post('warehouse', 'report_collaboration', target='milestone-release', revision='1', status='complete')
        with self.db:
            self.db.execute("UPDATE users SET locked=1 WHERE username='warehouse'")
        self.assertFalse(collaboration.notices(self.db, 'warehouse'))
        with self.assertRaises(PermissionError):
            self.post('warehouse', 'report_collaboration', target='milestone-release', revision='2', status='complete')

        with self.db:
            self.db.execute("UPDATE users SET locked=0 WHERE username='warehouse'")
        update_plan(self.db, self.plan, 'factory', 'production', '3',
                    dict(self.source, action='revise', change_reason='Đổi lịch giao'))
        self.assertEqual(len(collaboration.notices(self.db, 'warehouse')), 1)
        self.publish(revision=4)
        self.assertFalse(collaboration.notices(self.db, 'warehouse'))
        with self.assertRaises(ValueError):
            self.post('warehouse', 'report_collaboration', target='milestone-release', revision='2', status='complete')
        self.assertFalse(collaboration.assignments(self.db, get_plan(self.db, self.plan)))
        self.assertIn('milestone-release', collaboration.assignments(
            self.db, get_plan(self.db, self.plan, version=1)))
        self.assertEqual(self.db.execute('SELECT count(*) FROM production_roadmap').fetchone()[0], 0)
