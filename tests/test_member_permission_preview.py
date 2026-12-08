import json
import unittest

from app import allowed_modules, assignment_scope
from member_permission_views import PERMISSION_PREVIEW_URL, permission_inputs, permissions_preview
import test_quality_lots


class MemberPermissionPreviewTest(unittest.TestCase):
    def test_uses_effective_departments_modules_and_workflow_permissions(self):
        user = ('preview', 'member', 'qc,ra,department_membership_ra,quality_material_release',
                '', 'qc', 'Nhân viên kiểm nghiệm')
        result = permissions_preview(user, allowed_modules(user), assignment_scope(user))
        self.assertEqual(result['departments'], ['Phòng QC', 'RA'])
        self.assertIn('Chất lượng theo lô', result['modules'])
        self.assertIn('Công việc & thông báo', result['modules'])
        self.assertIn('Xác nhận xuất dùng lô nguyên liệu (QC)', result['actions'])

        mismatched = ('preview', 'member', 'quality_material_release,document_sign', '', 'sales', 'Nhân viên')
        self.assertEqual(permissions_preview(mismatched, allowed_modules(mismatched), assignment_scope(mismatched))['actions'], [])

    def test_guidance_does_not_select_permissions(self):
        markup = permission_inputs({'ra'}, 'qc')
        self.assertIn('data-permission-preset', markup)
        self.assertIn('data-permission-preview', markup)
        self.assertRegex(markup, r'name="allow_ra" value="1" checked')
        self.assertRegex(markup, r'name="allow_qc" value="1">')
        self.assertRegex(markup, r'name="allow_quality_material_release" value="1">')

    def test_preview_requires_admin_and_does_not_save_selection(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fields = dict(department='qc', position='Trưởng phòng QC', allow_qc='1', allow_department_membership_ra='1')
        before = fixture.db.execute('SELECT username,department,position,modules FROM users ORDER BY username').fetchall()
        fixture.request('qc-lead', PERMISSION_PREVIEW_URL, expected=403, **fields)
        fixture.request('admin', PERMISSION_PREVIEW_URL, expected=422, **dict(fields, department='unknown'))
        _, response = fixture.request('admin', PERMISSION_PREVIEW_URL, **fields)
        preview = json.loads(response)
        self.assertEqual(preview['departments'], ['Phòng QC', 'RA'])
        self.assertIn('Xác nhận xuất dùng lô nguyên liệu (QC)', preview['actions'])
        self.assertEqual(fixture.db.execute('SELECT username,department,position,modules FROM users ORDER BY username').fetchall(), before)
