from html import escape

from auth import DEPARTMENT_PERMISSION, DEPARTMENTS, user_departments
from dashboard import MODULES, NAV_SHORTCUTS
from document_submissions import SIGN_PERMISSION, can_sign
from leave_requests import review_scope
from manufacturing_orders import PERMISSIONS as MANUFACTURING_PERMISSIONS, scope_for as manufacturing_scope
from production_plans import plan_role
from qc import can_assign_qc
from quality import PERMISSIONS as QUALITY_PERMISSIONS, scope_for as quality_scope
from quality_incidents import (
    PERMISSIONS as INCIDENT_PERMISSIONS, can_approve_qa as can_approve_incidents, can_assign as can_assign_incidents,
)
from quotations import QUOTE_FINANCE_PERMISSION, is_finance_reviewer
from training import ASSIGNED_PERMISSION as TRAINING_PERMISSION, scope_for as training_scope


PERMISSION_PREVIEW_URL = '/account/permissions/preview'


MODULE_GUIDANCE = {
    'orders': (('sales', 'planning'), 'Kinh doanh và KHVT – Kho khi theo dõi hồ sơ gia công.'),
    'products': ((), 'Kinh doanh sản phẩm thương hiệu, Kho và QC theo nhiệm vụ quản lý sản phẩm hoặc lô hàng.'),
    'crm': (('sales',), 'Kinh doanh quản lý khách hàng, cơ hội và tạo đơn bán hàng.'),
    'sales': (('sales',), 'Kinh doanh xử lý báo giá và hợp đồng.'),
    'rnd': (('rnd',), 'Nhân viên R&D theo dõi yêu cầu và hồ sơ nghiên cứu.'),
    'design': (('design',), 'Nhân viên Thiết kế theo dõi bản thiết kế và các lần chỉnh sửa.'),
    'ra': (('ra',), 'Nhân viên phụ trách hồ sơ pháp lý, công bố và nhãn.'),
    'purchasing': (('planning',), 'KHVT – Kho phụ trách mua hàng, nhà cung cấp và dự chi.'),
    'warehouse': (('planning',), 'KHVT – Kho phụ trách nhập kho, vật tư, lô và tồn kho.'),
    'production': (('production',), 'Sản xuất theo dõi kế hoạch, lệnh và tiến độ từng lô.'),
    'qa': (('qa',), 'QA rà soát hồ sơ chất lượng và kết quả do QC chuyển sang.'),
    'qc': (('qc',), 'QC lấy mẫu, kiểm nghiệm và ghi nhận kết quả.'),
    'maintenance': (('maintenance',), 'Cơ điện theo dõi sự cố thiết bị và lịch bảo trì.'),
    'delivery': ((), 'Kho hoặc nhân viên phụ trách giao nhận và theo dõi lô xuất.'),
    'finance': (('finance-hr',), 'Nhân sự – Kế toán phụ trách thu, chi và đối chiếu công nợ.'),
    'hr': (('finance-hr',), 'Nhân sự – Kế toán quản lý hồ sơ nhân viên và theo dõi nghỉ phép.'),
    'tasks': (tuple(DEPARTMENTS), 'Dùng chung để nhận việc, theo dõi và chuyển việc trên Bàn làm việc.'),
    'reports': (('management',), 'BOD và trưởng/phó phòng cần xem báo cáo trong phạm vi phụ trách.'),
    'assistant': ((), 'Có thể cấp cho nhân viên cần hỏi đáp hoặc tra cứu.'),
}

MANAGEMENT_GUIDANCE = {
    'department_assignment': ('Giao việc đích danh trong phòng',
                              'Trưởng/phó phòng quản lý phòng chính. Tick thêm Công việc & thông báo.'),
    'executive_assignment': ('Giao việc đích danh toàn công ty',
                             'Tổng giám đốc hoặc lãnh đạo BOD được ủy quyền. Tick thêm Công việc & thông báo.'),
    'quote_final_approval': ('Duyệt cuối báo giá',
                             'Người được giao duyệt ký thuộc BOD. Tick thêm Báo cáo điều hành và Công việc & thông báo.'),
    SIGN_PERMISSION: ('Xác nhận hồ sơ trình đã ký', 'Lãnh đạo BOD được giao ký. Tổng giám đốc có quyền theo chức danh.'),
    'rnd_plan': ('Tạo kế hoạch nghiên cứu',
                 'Trưởng phòng trở lên được giao lập kế hoạch. Tick thêm Nghiên cứu & phát triển.'),
    'production_plan': ('Lập kế hoạch sản xuất',
                        'Trưởng phòng KHVT – Kho. Tick thêm Kế hoạch & mua hàng hoặc Kho & vật tư.'),
    TRAINING_PERMISSION: ('Lên lịch đào tạo cho phòng phụ trách',
                          'Người được giao quản lý lịch đào tạo. Trưởng/phó phòng đã có quyền lập lịch cho phòng chính.'),
    'qc_assignment': ('Phân công lấy mẫu và kiểm mẫu',
                      'Trưởng/phó phòng QC. Tick thêm phân hệ QC.'),
}

WORKFLOW_GUIDANCE = {
    'manufacturing_planning_review': 'Trưởng KHVT – Kho hoặc người được giao duyệt. Tick Kế hoạch & mua hàng hoặc Kho & vật tư.',
    'manufacturing_qa_assign': 'Trưởng/phó QA hoặc người được giao phân công kiểm tra. Tick phân hệ QA.',
    'manufacturing_qa_review': 'Trưởng QA hoặc người được giao duyệt kết quả kiểm tra. Tick phân hệ QA.',
    'manufacturing_final_review': 'Lãnh đạo BOD được giao duyệt cuối và phát hành lệnh sản xuất.',
    'quality_material_release': 'Trưởng QC hoặc người được giao xác nhận xuất dùng nguyên liệu. Tick phân hệ QC.',
    'quality_qa_disposition': 'Trưởng QA hoặc người được giao quyết định chất lượng lô. Tick phân hệ QA.',
    'quality_incident_assign': 'Cho phép người được giao của QA tiếp nhận và phân công hồ sơ. Trưởng/phó QA có quyền theo chức danh.',
    'quality_incident_review': 'Cấp cho người được giao duyệt cấp QA, kể cả khi QA là phòng kiêm nhiệm.',
}

LEAD_RECOMMENDATIONS = {
    'department_assignment': tuple(team for team in DEPARTMENTS if team != 'management'),
    'rnd_plan': ('rnd',),
    'production_plan': ('planning',),
    'qc_assignment': ('qc',),
    'manufacturing_planning_review': ('planning',),
    'manufacturing_qa_assign': ('qa',),
    'manufacturing_qa_review': ('qa',),
    'quality_material_release': ('qc',),
    'quality_qa_disposition': ('qa',),
    'quality_incident_assign': ('qa',),
    'quality_incident_review': ('qa',),
}
EXECUTIVE_RECOMMENDATIONS = {'executive_assignment', 'quote_final_approval', SIGN_PERMISSION, 'manufacturing_final_review'}


def permissions_preview(user, allowed, assignment):
    manufacturing = manufacturing_scope(user, allowed)
    quality = quality_scope(user, allowed)
    review, _ = review_scope(user)
    modules = [module[0] for key, module in MODULES.items() if key in allowed]
    modules.extend(label for key, (_, label) in NAV_SHORTCUTS.items() if key in allowed)
    actions = [label for active, label in (
        (review in ('hr', 'ceo'), 'Duyệt đơn nghỉ phép và đề xuất ứng lương'),
        (assignment == '*' and 'tasks' in allowed, MANAGEMENT_GUIDANCE['executive_assignment'][0]),
        (assignment == user[4] and 'tasks' in allowed, MANAGEMENT_GUIDANCE['department_assignment'][0]),
        ('sales' in user_departments(user) and {'sales','tasks'} <= allowed,
         'Chọn người nhận, phối hợp và theo dõi khi tạo yêu cầu Kinh doanh'),
        (manufacturing['director'], 'Duyệt xuất hàng và ngoại lệ công nợ'),
        (manufacturing['finance'], 'Đối chiếu công nợ trước và sau giao hàng'),
        (quality['qa_disposition'], 'Xác nhận chất lượng lô trước giao hàng'),
        (quality['warehouse'], 'Xuất kho theo phiếu giao hàng đã duyệt'),
        (can_sign(user), MANAGEMENT_GUIDANCE[SIGN_PERMISSION][0]),
        (is_finance_reviewer(user), 'Kiểm tra báo giá KT–NS theo phân công'),
        (plan_role(user, allowed) == 'planning_lead', 'Lập kế hoạch sản xuất'),
        ('qc' in allowed and can_assign_qc(user), MANAGEMENT_GUIDANCE['qc_assignment'][0]),
        (training_scope(user).can_schedule, 'Lên lịch đào tạo trong phạm vi phụ trách'),
        (manufacturing['planning_review'], MANUFACTURING_PERMISSIONS['manufacturing_planning_review']),
        (manufacturing['qa_assign'], MANUFACTURING_PERMISSIONS['manufacturing_qa_assign']),
        (manufacturing['qa_review'], MANUFACTURING_PERMISSIONS['manufacturing_qa_review']),
        (manufacturing['director'], MANUFACTURING_PERMISSIONS['manufacturing_final_review']),
        (quality['qc_release'], QUALITY_PERMISSIONS['quality_material_release']),
        (quality['qa_disposition'], QUALITY_PERMISSIONS['quality_qa_disposition']),
        (can_assign_incidents(user), INCIDENT_PERMISSIONS['quality_incident_assign']),
        (can_approve_incidents(user), INCIDENT_PERMISSIONS['quality_incident_review']),
    ) if active]
    return {'modules': list(dict.fromkeys(modules)),
            'departments': [DEPARTMENTS[team] for team in user_departments(user)], 'actions': actions}


def permission_checkbox(key, label, selected, note='', *, teams=(), department=''):
    suggested = ' permission-suggested' if department in teams else ''
    data = f' data-departments="{" ".join(teams)}"' if teams else ''
    tag = '<small class="permission-tag">Gợi ý</small>' if teams else ''
    description = f'<small class="permission-note">{escape(note)}</small>' if note else ''
    checked = ' checked' if key in selected else ''
    return f"""<label class="permission-option{suggested}"{data}>
<input type="checkbox" name="allow_{key}" value="1"{checked}>
<span><span class="permission-name">{escape(label)}</span> {tag}{description}</span></label>"""


def permission_group(title, note, fields, *, modules=False):
    marker = ' data-member-modules' if modules else ''
    status = ' data-permission-summary role="status"' if modules else ''
    return f"""<fieldset class="permissions member-permissions"{marker}><legend>{escape(title)}</legend>
<p class="permission-intro"{status}>{escape(note)}</p>{''.join(fields)}</fieldset>"""


def recommendation_teams(key):
    return ('management',) if key in EXECUTIVE_RECOMMENDATIONS else LEAD_RECOMMENDATIONS.get(key, ())


def permission_inputs(selected, department=''):
    modules = []
    suggested = []
    for key, module in MODULES.items():
        teams, note = MODULE_GUIDANCE.get(key, ((), ''))
        if department in teams:
            suggested.append(module[0])
        modules.append(permission_checkbox(key, module[0], selected, note, teams=teams, department=department))
    module_note = 'Gợi ý tick ' + ' · '.join(suggested) if suggested else 'Chọn phòng ban để xem các phân hệ gợi ý.'
    management = [permission_checkbox(key, label, selected, note, teams=recommendation_teams(key))
                  for key, (label, note) in MANAGEMENT_GUIDANCE.items()]
    management.extend(permission_checkbox(key, label, selected, WORKFLOW_GUIDANCE.get(key, ''),
                                          teams=recommendation_teams(key))
                      for key, label in (MANUFACTURING_PERMISSIONS | QUALITY_PERMISSIONS | INCIDENT_PERMISSIONS).items())
    coordination = (
        permission_checkbox('production_plan_view', 'Xem kế hoạch sản xuất liên phòng đã phát hành', selected,
                            'Cấp thêm cho người cần theo dõi kế hoạch khi phân hệ đang dùng chưa có quyền xem.'),
        permission_checkbox(QUOTE_FINANCE_PERMISSION, 'Kiểm tra báo giá KT–NS', selected,
                            'Nhân sự – Kế toán được phân công kiểm tra từng hồ sơ báo giá.'),
    )
    memberships = (permission_checkbox(DEPARTMENT_PERMISSION + key, label, selected)
                   for key, label in DEPARTMENTS.items())
    preset = '''<section class="permissions" data-permission-preset hidden>
<label>Gợi ý theo vai trò<select data-permission-role>
<option value="staff">Nhân viên theo phòng ban</option>
<option value="lead">Trưởng hoặc phó phòng</option>
<option value="executive">Lãnh đạo Ban Tổng giám đốc</option></select></label>
<p data-permission-preset-message></p>
<button class="secondary" type="button" data-permission-apply>Tick thêm phân hệ cơ bản của phòng chính</button>
</section>'''
    preview = f'''<section class="permissions" data-permission-preview="{PERMISSION_PREVIEW_URL}" hidden>
<strong>Xem lại trước khi lưu</strong>
<dl class="profile-fields">
<div><dt>Phân hệ đã tick</dt><dd data-permission-modules>—</dd></div>
<div><dt>Phòng kiêm nhiệm đã tick</dt><dd data-permission-memberships>—</dd></div>
<div><dt>Quyền bổ sung đã tick</dt><dd data-permission-actions>—</dd></div></dl>
<button class="secondary" type="button" data-permission-check>Kiểm tra quyền thực tế</button>
<p data-permission-result-status role="status"></p>
<div data-permission-result hidden><dl class="profile-fields">
<div><dt>Phân hệ có thể mở</dt><dd data-effective-modules></dd></div>
<div><dt>Phòng chính và phòng kiêm nhiệm</dt><dd data-effective-departments></dd></div>
<div><dt>Quyền xử lý theo hồ sơ</dt><dd data-effective-actions></dd></div></dl></div>
</section>'''
    return (
        preset + permission_group('Phân hệ theo phòng ban', module_note, modules, modules=True)
        + permission_group('Quyền quản lý và phê duyệt',
                           'Cấp thêm quyền theo phạm vi phụ trách. Điền đúng phòng ban và chức danh để ERP nhận diện người duyệt nghỉ phép, ứng lương.', management)
        + permission_group('Quyền phối hợp theo phân công',
                           'Cấp cho người cần tham gia hồ sơ liên phòng theo nhiệm vụ.', coordination)
        + permission_group('Phòng ban kiêm nhiệm',
                           'Ví dụ nhân viên QC kiêm RA thì chọn RA ở đây và tick thêm Hồ sơ & nhãn RA ở phần phân hệ.', memberships)
        + preview
    )
