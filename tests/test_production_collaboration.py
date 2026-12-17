import sqlite3
import unittest

from auth import initialize_auth
from crm import handover_customer, initialize as initialize_crm
from dashboard_actions import production_coordination_actions
from production_plans import create_plan, get_plan, initialize_plans, report_readiness, update_plan
import production_collaboration as collaboration
from workplace import incoming_notices, initialize_workplace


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

    def link_customer(self, owner='sales'):
        with self.db:
            self.db.execute("UPDATE users SET modules='tasks,crm' WHERE username='sales'")
            self.db.executemany("""INSERT INTO users(username,role,department,modules,password_hash)
                VALUES (?,'member',?,?,'unused')""", [('factory', 'production', 'production'),
                ('other', 'sales', 'tasks'), ('backup', 'qc', 'department_membership_sales,crm')])
            customer = self.db.execute("INSERT INTO customers(name,owner) VALUES ('Khách mẫu',?)", (owner,)).lastrowid
            self.db.execute('UPDATE production_plan_versions SET customer_id=? WHERE plan_id=?', (customer, self.plan))
        return customer

    def test_crm_owner_receives_both_sales_steps_and_director_can_override_one(self):
        customer = self.link_customer()
        self.assertFalse(collaboration.notices(self.db, 'sales'))
        self.publish()
        assigned = collaboration.assignments(self.db, get_plan(self.db, self.plan))
        self.assertEqual(set(assigned), {'team-sales', 'milestone-sales_confirm'})
        self.assertTrue(all(row['username'] == 'sales' and row['from_crm'] for row in assigned.values()))
        self.assertEqual(len(collaboration.notices(self.db, 'sales')), 2)
        self.assertFalse(incoming_notices(self.db, 'sales', ('sales',)))
        self.assertFalse(incoming_notices(self.db, 'other', ('sales',)))
        def queue(name):
            return list(production_coordination_actions(self.db, collaboration.active_user(self.db, name), 'sales'))
        self.assertTrue(queue('sales'))
        self.assertFalse(queue('other'))
        self.post('director', 'assign_collaborator', target='team-sales', revision='1', assignee='other')
        self.assertFalse(queue('sales'))
        self.assertTrue(queue('other'))
        self.assertEqual(self.db.execute('SELECT owner FROM customers WHERE id=?', (customer,)).fetchone()[0], 'sales')
        handover_customer(self.db, customer, 'director', dict(current_owner='sales', owner='backup', note='Bàn giao'))
        self.assertFalse(collaboration.notices(self.db, 'sales'))
        self.assertEqual([n[3] for n in collaboration.notices(self.db, 'other')], ['team-sales'])
        self.assertEqual([n[3] for n in collaboration.notices(self.db, 'backup')], ['milestone-sales_confirm'])
        self.assertFalse(collaboration.assignments(self.db, get_plan(self.db, self.plan))['team-sales']['from_crm'])
        with self.assertRaises(PermissionError):
            self.post('sales', 'report_collaboration', target='team-sales', revision='2', status='complete')

    def test_handover_keeps_work_started_and_does_not_duplicate_notifications(self):
        customer = self.link_customer()
        self.publish()
        self.post('sales', 'report_collaboration', target='milestone-sales_confirm', revision='1', status='working')
        handover_customer(self.db, customer, 'director', dict(current_owner='sales', owner='backup', note='Bàn giao'))
        with self.db:
            collaboration.sync_sales(self.db)
        assigned = collaboration.assignments(self.db, get_plan(self.db, self.plan))
        self.assertEqual(assigned['milestone-sales_confirm']['username'], 'sales')
        self.assertEqual(assigned['team-sales']['username'], 'backup')
        self.assertEqual(len(collaboration.notices(self.db, 'backup')), 1)

    def test_completed_response_stays_with_original_employee_and_next_version_uses_new_customer(self):
        customer = self.link_customer()
        self.publish()
        sales = collaboration.active_user(self.db, 'sales')
        task = self.db.execute("SELECT task_id FROM production_coordination WHERE department='sales'").fetchone()[0]
        report_readiness(self.db, self.plan, 'sales', 'sales', task, '0', dict(result='ready'))
        self.assertEqual([entry[0] for entry in collaboration.sales_followups(self.db, sales)],
                         [f'/production-plans/{self.plan}?version=1#milestone-sales_confirm'])
        handover_customer(self.db, customer, 'director', dict(current_owner='sales', owner='backup', note='Bàn giao'))
        with self.db:
            other = self.db.execute("INSERT INTO customers(name,owner) VALUES ('Khách khác','other')").lastrowid
        update_plan(self.db, self.plan, 'factory', 'production', '3',
                    dict(self.source, action='revise', change_reason='Đổi khách hàng', customer_id=str(other)))
        self.publish(revision=4)
        original = collaboration.assignments(self.db, get_plan(self.db, self.plan, version=1))
        self.assertEqual(original['team-sales']['username'], 'sales')
        self.assertFalse(collaboration.notices(self.db, 'backup'))
        self.assertFalse(collaboration.notices(self.db, 'sales'))
        self.assertEqual([entry[2] for entry in collaboration.notices(self.db, 'other')], [2, 2])

    def test_wrong_department_never_receives_crm_assignment(self):
        self.link_customer('qa')
        self.publish()
        self.assertFalse(collaboration.notices(self.db, 'qa'))
        self.assertFalse(collaboration.assignments(self.db, get_plan(self.db, self.plan)))
        self.assertTrue(incoming_notices(self.db, 'sales', ('sales',)))

    def test_locked_crm_owner_falls_back_to_department_and_upgrade_skips_finished_step(self):
        self.link_customer()
        with self.db:
            self.db.execute("UPDATE users SET locked=1 WHERE username='sales'")
        self.publish()
        self.assertFalse(collaboration.assignments(self.db, get_plan(self.db, self.plan)))
        self.assertTrue(incoming_notices(self.db, 'other', ('sales',)))
        with self.db:
            self.db.execute("UPDATE users SET locked=0 WHERE username='sales'")
            self.db.execute("INSERT INTO production_roadmap(plan_id,milestone,state) VALUES (?,'sales_confirm','done')",
                            (self.plan,))
            self.db.execute('ALTER TABLE production_collaborators DROP COLUMN from_crm')
        collaboration.initialize(self.db)
        collaboration.initialize(self.db)
        self.assertEqual([n[3] for n in collaboration.notices(self.db, 'sales')], ['team-sales'])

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
