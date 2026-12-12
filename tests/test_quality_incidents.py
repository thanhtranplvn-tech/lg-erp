import json
import unittest
from datetime import datetime, timedelta, timezone

from auth import add_user, login, session_user
import test_quality_lots


URL = '/records/quality-incidents'


class QualityIncidentTest(unittest.TestCase):
    def setUp(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.db, self.request, self.tokens = fixture.db, fixture.request, fixture.tokens
        for username, department, title, modules in (
            ('qa-deputy', 'qa', 'Phó phòng QA', 'qa,tasks'),
            ('director', 'management', 'Tổng giám đốc', 'reports,tasks'),
        ):
            password = 'test-quality-incident-password'
            add_user(self.db, username, password, profile=(username, department, title), modules=modules)
            self.tokens[username] = login(self.db, username, password)

    def user(self, username):
        return session_user(self.db, self.tokens[username])

    def action(self, actor, path, action, revision, **fields):
        return self.request(actor, path, action=action, revision=str(revision), **fields)

    def test_capa_needs_follow_up_before_final(self):
        case, _ = self.request('sales', URL + '/new', action='save_draft', kind='deviation', description='Sai nhãn')
        self.action('sales', case, 'submit', 0)
        self.action('qa-deputy', case, 'assign', 1, assignee='qa-staff')
        self.action('qa-staff', case, 'submit_review', 2, summary='Đã kiểm tra')
        self.action('qa-lead', case, 'approve_qa', 3, effect='failed', note='Chưa đạt', expected=422)
        follow = dict(assignee='qa-staff', note='Lặp lại lỗi nhãn')
        self.action('qa-lead', case, 'follow_up', 3, follow_due='2020-12-31', expected=422, **follow)
        _, page = self.action('qa-lead', case, 'follow_up', 3, follow_due='2099-12-31', **follow)
        self.assertIn('Lặp lại lỗi nhãn', page)
        self.action('director', case, 'approve_final', 4, expected=403)
        self.action('qa-staff', case, 'submit_review', 4, summary='Kiểm tra lại')
        self.action('qa-lead', case, 'approve_qa', 5, effect='effective', note='Bằng chứng QA-02')
        self.action('director', case, 'approve_final', 6)

    def test_department_intake_to_board_approval_with_workplace_report(self):
        self.assertIn(f'{URL}/new', self.request('warehouse', URL)[1])
        self.assertIn(f'{URL}/new', self.request('sales', URL)[1])
        case, page = self.request('warehouse', URL + '/new', action='save_draft', kind='deviation',
                                  description='Nhãn thành phẩm sai nội dung cần kiểm tra')
        self.assertRegex(case, rf'^{URL}/[1-9]\d*$')
        self.assertIn('Nhãn thành phẩm sai nội dung cần kiểm tra', page)
        self.request('qa-lead', case, expected=(403, 404))
        self.request('director', case, expected=(403, 404))
        self.action('warehouse', case, 'save_draft', 0, kind='complaint',
                    description='Khách phản ánh nhãn thành phẩm sai')
        _, submitted = self.action('warehouse', case, 'submit', 1)
        self.assertIn('Khách phản ánh nhãn thành phẩm sai', submitted)
        self.assertIn(case, self.request('qa-deputy', URL)[1])
        self.assertIn(case, self.request('qa-deputy', '/workplace/queue?module=quality-incidents')[1])
        self.assertIn(case, self.request('director', URL)[1])
        self.assertNotIn(case, self.request('sales', URL)[1])
        self.request('sales', case, expected=(403, 404))
        self.assertIn('Sự cố, sai lệch và khiếu nại', self.request('director', '/notifications')[1])
        notice = json.loads(self.request('director', '/notifications/count')[1])['quality_incident']
        self.assertGreater(notice, 0)
        self.request('sales', '/notifications/quality-incident', event=str(notice), expected=(403, 404))
        self.assertEqual(case, self.request('director', '/notifications/quality-incident', event=str(notice))[0])
        self.assertEqual(json.loads(self.request('director', '/notifications/count')[1])['quality_incident'], 0)
        self.action('director', case, 'approve_final', 2, expected=403)
        self.action('qa-staff', case, 'assign', 2, assignee='qa-staff', expected=403)
        self.action('qa-deputy', case, 'assign', 2, assignee='sales', expected=422)
        self.action('qa-deputy', case, 'assign', 2, assignee='qa-staff')

        assignment = dict(assignee='qc-lead', task_description='Đối chiếu hình nhãn với mẫu lưu', task_due='2099-08-04')
        self.action('qa-staff', case, 'add_task', 3, **dict(assignment, assignee='qc-staff'), expected=422)
        self.action('qa-staff', case, 'add_task', 3, **assignment)
        self.action('qa-staff', case, 'add_task', 3, **assignment, expected=422)
        task_id, owner, department, status, due = self.db.execute(
            'SELECT id,owner,department,status,due FROM workplace_tasks WHERE description=?',
            (assignment['task_description'],)).fetchone()
        self.assertEqual((owner, department, status, due), ('qc-lead', 'qc', 'waiting', '2099-08-04'))
        child = f'/workplace/{task_id}'
        self.assertIn(child, self.request('qc-lead', '/workplace/queue')[1])

        summary = 'QA tổng hợp đối chiếu và đã hoàn thiện hồ sơ giấy'
        self.action('qa-staff', case, 'submit_review', 4, summary=summary, expected=422)
        self.action('qa-staff', child, 'complete', 0, note='QA giả lập kết quả', expected=403)
        self.action('admin', child, 'receive', 0, expected=403)
        self.action('qc-lead', child, 'receive', 0)
        self.action('admin', child, 'update', 1, progress='50', note='Kết quả ngoài phân công', expected=403)
        self.action('qc-lead', child, 'complete', 1, expected=422)
        self.action('qc-lead', child, 'complete', 1, note='QC đã đối chiếu với mẫu lưu')
        self.action('qa-staff', case, 'submit_review', 4, summary=summary)
        self.action('qa-staff', case, 'approve_qa', 5, expected=403)
        self.action('director', case, 'approve_final', 5, expected=403)
        self.action('qa-lead', case, 'approve_qa', 5, effect='effective', note='QA đã kiểm tra chứng từ')
        board = self.request('director', case)[1]
        for text in ('Khách phản ánh nhãn thành phẩm sai', assignment['task_description'],
                     'QC đã đối chiếu với mẫu lưu', summary, 'QA đã kiểm tra chứng từ'):
            self.assertIn(text, board)
        _, completed = self.action('director', case, 'approve_final', 6, note='Đồng ý hoàn tất hồ sơ')
        self.assertIn('Đồng ý hoàn tất hồ sơ', completed)

        import quality_incidents as incidents

        record, = incidents.rows(self.db, self.user('warehouse'), int(case.rsplit('/', 1)[-1]))
        self.assertEqual(record['state'], 'complete')
        self.action('director', case, 'approve_final', 7, expected=403)

    def test_draft_evidence_add_replace_remove_and_review(self):
        create = URL + '/new'
        form = self.request('warehouse', create)[1]
        self.assertIn('enctype="multipart/form-data"', form)
        self.assertIn('data-attachment-removal', form)
        fields = dict(kind='incident', description='Kiểm tra minh chứng')
        case, detail = self.request('warehouse', create, action='save_draft', **fields,
                                    files=[('first.txt', b'original'), ('second.txt', b'keep')])
        files = case + '/files/'
        self.assertIn(files + '1?preview=1', detail)
        self.assertEqual(self.request('warehouse', files + '2')[1], 'keep')
        self.request('qa-lead', files + '1?preview=1', expected=404)
        self.action('warehouse', case, 'save_draft', 0, remove_file_999='1', **fields, expected=422)
        self.action('warehouse', case, 'save_draft', 0, **fields, expected=422,
                    files=[(f'{index}.txt', b'over count') for index in range(4)])
        self.action('warehouse', case, 'save_draft', 0, **fields, expected=422,
                    files=[('large.txt', b'x' * (10 * 1024 * 1024 + 1))])
        self.action('warehouse', case, 'save_draft', 0, remove_file_1='1', **fields,
                    files=[('blocked.exe', b'invalid')], expected=422)
        self.assertEqual(self.request('warehouse', files + '1')[1], 'original')
        self.action('warehouse', case, 'save_draft', 0, remove_file_1='1', **fields,
                    files=[('new.txt', b'replacement')])
        self.request('warehouse', files + '1', expected=404)
        self.action('warehouse', case, 'save_draft', 0, remove_file_2='1', **fields, expected=422)
        self.action('warehouse', case, 'save_draft', 1, remove_file_2='1', **fields)
        self.request('warehouse', files + '2', expected=404)
        self.action('warehouse', case, 'submit', 2)
        self.assertIn('replacement', self.request('qa-lead', files + '3?preview=1')[1])
        self.request('sales', files + '3', expected=404)
        self.action('warehouse', case, 'save_draft', 3, remove_file_3='1', **fields, expected=403)
        self.assertIn('new.txt', self.request('director', case)[1])

    def test_deadlines_use_submission_and_assignment_timestamps(self):
        import quality_incidents as incidents

        start = datetime(2026, 12, 10, 15, 45, tzinfo=timezone.utc)
        assignee = self.user('qa-deputy')
        reporter = self.user('warehouse')
        for kind in ('incident', 'deviation', 'complaint', 'change'):
            with self.subTest(kind=kind):
                case = incidents.save(self.db, reporter, None, {
                    'action': 'save_draft', 'kind': kind, 'description': 'Nội dung kiểm thử hạn xử lý',
                }, now=start - timedelta(hours=6))
                incidents.save(self.db, reporter, case, {'action': 'submit', 'revision': '0'}, now=start)
                pending, = incidents.rows(self.db, reporter, case)
                self.assertEqual(pending['kind'], kind)
                self.assertEqual(pending['state'], 'assignment')
                self.assertEqual(datetime.fromisoformat(pending['due']), start + timedelta(hours=3))

                assigned_at = start + timedelta(minutes=20)
                incidents.save(self.db, assignee, case, {
                    'action': 'assign', 'revision': '1', 'assignee': 'qa-staff',
                }, now=assigned_at)
                processing, = incidents.rows(self.db, reporter, case)
                self.assertEqual(processing['state'], 'processing')
                self.assertEqual(processing['owner'], 'qa-staff')
                self.assertEqual(datetime.fromisoformat(processing['due']), assigned_at + timedelta(days=1))

    def test_qa_handover_moves_actions_and_restarts_processing_deadline(self):
        import quality_incidents as incidents

        case, _ = self.request('sales', URL + '/new', action='save_draft', kind='change',
                               description='Đề nghị đổi nhãn sản phẩm')
        self.action('sales', case, 'submit', 0)
        self.action('qa-deputy', case, 'assign', 1, assignee='qa-staff')
        self.action('qa-staff', case, 'reassign', 2, assignee='qa-deputy', expected=403)
        self.action('qa-lead', case, 'reassign', 2, assignee='qa-staff', expected=422)

        self.action('qa-staff', case, 'add_task', 2, assignee='qc-lead',
                    task_description='Kiểm tra phương án đổi nhãn', task_due='2099-08-04')
        identity = int(case.rsplit('/', 1)[-1])
        job, = incidents.children(self.db, identity)
        child = f'/workplace/{job["id"]}'
        original, = incidents.rows(self.db, self.user('sales'), identity)
        moved_at = datetime.fromisoformat(original['due']) - timedelta(hours=22)
        incidents.save(self.db, self.user('qa-lead'), identity, {
            'action': 'reassign', 'revision': '3', 'assignee': 'qa-deputy',
        }, now=moved_at)
        reassigned, = incidents.rows(self.db, self.user('sales'), identity)
        self.assertEqual((reassigned['owner'], reassigned['state']), ('qa-deputy', 'processing'))
        self.assertEqual(datetime.fromisoformat(reassigned['due']), moved_at + timedelta(days=1))
        self.assertIn(case, self.request('qa-deputy', '/workplace/queue?module=quality-incidents')[1])
        summary = 'QA tiếp quản đã tổng hợp và hoàn thiện hồ sơ'
        self.action('qa-staff', case, 'submit_review', 4, summary=summary, expected=403)
        self.action('qa-deputy', case, 'submit_review', 4, summary=summary, expected=422)
        self.action('qc-lead', child, 'receive', 0)
        self.action('qc-lead', child, 'complete', 1, note='Đã đối chiếu phương án mới')
        notifications = self.request('qa-deputy', '/notifications')[1]
        self.assertIn(f'Đã hoàn thành · {incidents.code(identity)}', notifications)
        self.action('qa-deputy', case, 'submit_review', 4, summary=summary)
        self.action('qa-lead', case, 'reassign', 5, assignee='qa-staff', expected=403)
        handover = next(event for event in incidents.history(self.db, identity) if event['action'] == 'reassign')
        self.assertEqual(handover['actor'], 'qa-lead')
        self.assertIn('qa-staff', handover['note'])
        self.assertIn('qa-deputy', handover['note'])

    def test_secondary_qa_reviewer_requires_delegation_and_receives_review_notice(self):
        for username, modules in (
            ('qa-delegate', 'reports,tasks,department_membership_qa,quality_incident_review'),
            ('qa-observer', 'reports,tasks,qa,department_membership_qa'),
            ('outside-qa', 'reports,tasks,qa,quality_incident_review'),
        ):
            password = 'test-qa-delegation-password'
            add_user(self.db, username, password, profile=(username, 'management', 'Cố vấn'), modules=modules)
            self.tokens[username] = login(self.db, username, password)

        case, _ = self.request('sales', URL + '/new', action='save_draft', kind='deviation',
                               description='Hồ sơ cần người được ủy quyền QA duyệt')
        self.action('sales', case, 'submit', 0)
        self.action('qa-deputy', case, 'assign', 1, assignee='qa-staff')
        self.action('qa-staff', case, 'submit_review', 2, summary='Hồ sơ đã được kiểm tra')
        for username in ('qa-observer', 'outside-qa'):
            self.assertNotIn('Trình Trưởng phòng QA', self.request(username, '/notifications')[1])
            self.action(username, case, 'approve_qa', 3, note='Đã xem', expected=403)

        notices = self.request('qa-delegate', '/notifications')[1]
        self.assertIn('Trình Trưởng phòng QA', notices)
        self.assertIn(case, self.request('qa-delegate', '/workplace/queue?module=quality-incidents')[1])
        _, delegated = self.action('qa-delegate', case, 'approve_qa', 3, effect='na', note='Duyệt theo phân quyền QA')
        self.assertIn('Duyệt theo phân quyền QA', delegated)
        self.assertIn('Chờ Ban Giám đốc duyệt', delegated)
