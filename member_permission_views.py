from html import escape

from auth import DEPARTMENT_PERMISSION, DEPARTMENTS
from dashboard import MODULES
from document_submissions import SIGN_PERMISSION
from manufacturing_orders import PERMISSIONS as MANUFACTURING_PERMISSIONS
from quality import PERMISSIONS as QUALITY_PERMISSIONS
from quotations import QUOTE_FINANCE_PERMISSION
from training import ASSIGNED_PERMISSION as TRAINING_PERMISSION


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
}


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


def permission_inputs(selected, department=''):
    modules = []
    suggested = []
    for key, module in MODULES.items():
        teams, note = MODULE_GUIDANCE.get(key, ((), ''))
        if department in teams:
            suggested.append(module[0])
        modules.append(permission_checkbox(key, module[0], selected, note, teams=teams, department=department))
    module_note = 'Gợi ý tick ' + ' · '.join(suggested) if suggested else 'Chọn phòng ban để xem các phân hệ gợi ý.'
    management = [permission_checkbox(key, label, selected, note)
                  for key, (label, note) in MANAGEMENT_GUIDANCE.items()]
    management.extend(permission_checkbox(key, label, selected, WORKFLOW_GUIDANCE.get(key, ''))
                      for key, label in (MANUFACTURING_PERMISSIONS | QUALITY_PERMISSIONS).items())
    coordination = (
        permission_checkbox('production_plan_view', 'Xem kế hoạch sản xuất liên phòng đã phát hành', selected,
                            'Cấp thêm cho người cần theo dõi kế hoạch khi phân hệ đang dùng chưa có quyền xem.'),
        permission_checkbox(QUOTE_FINANCE_PERMISSION, 'Kiểm tra báo giá KT–NS', selected,
                            'Nhân sự – Kế toán được phân công kiểm tra từng hồ sơ báo giá.'),
    )
    memberships = (permission_checkbox(DEPARTMENT_PERMISSION + key, label, selected)
                   for key, label in DEPARTMENTS.items())
    return (
        permission_group('Phân hệ theo phòng ban', module_note, modules, modules=True)
        + permission_group('Quyền quản lý và phê duyệt',
                           'Cấp thêm quyền theo phạm vi phụ trách. Điền đúng phòng ban và chức danh để ERP nhận diện người duyệt nghỉ phép, ứng lương.', management)
        + permission_group('Quyền phối hợp theo phân công',
                           'Cấp cho người cần tham gia hồ sơ liên phòng theo nhiệm vụ.', coordination)
        + permission_group('Phòng ban kiêm nhiệm',
                           'Ví dụ nhân viên QC kiêm RA thì chọn RA ở đây và tick thêm Hồ sơ & nhãn RA ở phần phân hệ.', memberships)
    )
