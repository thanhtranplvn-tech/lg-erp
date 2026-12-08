from datetime import date

from purchase_budgets import material_code
from quotation_costing import MAX_COMPONENTS, decimal, describe_number, text, whole


FORMULA_SOURCES = {
    'customer': 'Công thức khách cung cấp',
    'life-gift': 'Công thức Life Gift có sẵn',
    'develop': 'Cần R&D phát triển',
    'pending': 'Chưa xác nhận',
}
CATALOG_URL = '/quotations/request-materials'
MATERIAL_LABEL_LIMIT = 210
MATERIAL_KINDS = {'material': 'Nguyên liệu', 'packaging': 'Bao bì'}
BRIEF_FIELDS = (
    ('formula_ref', 'Mã phiên bản / Tài liệu công thức', 240),
    ('registration', 'Hồ sơ công bố / Nhãn hiện có', 260),
    ('bb1', 'Quy cách bao bì cấp 1', 220),
    ('bb2', 'Quy cách bao bì cấp 2', 220),
    ('target_price', 'Ngân sách / Giá mục tiêu của khách', 160),
    ('pending_evidence', 'Tài liệu gửi kèm / Việc còn thiếu', 260),
)


def catalog(db):
    return {
        str(identity): dict(label=f'{material_code(identity, kind)} · {name}', name=name,
                            code=material_code(identity, kind), kind=kind, unit=unit)
        for identity, kind, name, unit in db.execute(
            'SELECT id,kind,name,unit FROM purchase_materials ORDER BY kind,name,id')
    }


def material_line(raw, supply):
    values = {key: text(raw, key, label, limit) for key, label, limit in (
        ('label', 'Mã hoặc tên vật tư', MATERIAL_LABEL_LIMIT),
        ('kind', 'Nhóm vật tư', 16),
        ('supplier', 'Bên cấp vật tư', 16),
        ('material_id', 'Mã vật tư', 18),
        ('amount', 'Số lượng dự kiến', 20),
        ('unit', 'Đơn vị vật tư', 24),
        ('expected_date', 'Ngày giao vật tư dự kiến', 10),
        ('evidence', 'Tài liệu chất lượng / tham chiếu', 180),
        ('requirement', 'Yêu cầu hoặc quy cách vật tư', 260),
    )}
    if not (values['label'] or values['material_id']):
        raise ValueError('Nhập mã hoặc tên vật tư.')
    if values['kind'] not in MATERIAL_KINDS:
        raise ValueError('Chọn nhóm nguyên liệu hoặc bao bì cho dòng vật tư.')
    values['supplier'] = values['supplier'] or 'pending'
    if values['supplier'] not in supply:
        raise ValueError('Chọn bên cấp vật tư.')
    if values['material_id']:
        values['material_id'] = str(whole(values['material_id'], 'Mã vật tư', 999_999_999_999_999_999))
    if values['amount']:
        amount = decimal(values, 'amount', 'Số lượng vật tư dự kiến', 1_000_000_000)
        if not amount or not values['unit']:
            raise ValueError('Nhập số lượng dự kiến lớn hơn 0 kèm đơn vị vật tư.')
        values['amount'] = describe_number(amount)
    if values['expected_date']:
        try:
            values['expected_date'] = date.fromisoformat(values['expected_date']).isoformat()
        except ValueError as error:
            raise ValueError('Ngày giao vật tư dự kiến không hợp lệ.') from error
    return values


def read(raw, supply):
    values = {key: text(raw, key, label, limit) for key, label, limit in BRIEF_FIELDS}
    source = text(raw, 'formula_source', 'Nguồn công thức', 20) or 'pending'
    if source not in FORMULA_SOURCES:
        raise ValueError('Chọn nguồn công thức hợp lệ.')
    values['formula_source'] = source
    rows = raw.get('material_requests', [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('Kiểm tra danh sách vật tư.')
    if len(rows) > MAX_COMPONENTS:
        raise ValueError(f'Phiếu hỗ trợ tối đa {MAX_COMPONENTS} dòng vật tư.')
    values['material_requests'] = [material_line(row, supply) for row in rows]
    return values


def resolve(intake, db):
    if not intake.get('products'):
        return
    rows = [row for item in intake['products'] for row in item['values'].get('material_requests', [])]
    if not rows:
        return
    choices = catalog(db)
    aliases = {item[key].casefold(): identity for identity, item in choices.items() for key in ('code', 'label')}
    for row in rows:
        identity = row['material_id'] or aliases.get(row['label'].casefold())
        selected = choices.get(identity)
        if selected:
            row.update(material_id=identity, label=selected['name'], kind=selected['kind'], code=selected['code'])
        elif row['material_id']:
            if not row['label']:
                raise ValueError('Mã vật tư không còn trong danh mục. Nhập tên để KHVT tra cứu.')
            row['material_id'] = ''


def items_to_confirm(values, request_type):
    # Older intakes gain the fields on their next Sales revision.
    if 'formula_source' not in values:
        return []
    needed = []
    source = values['formula_source']
    if values['scope'] != 'pack':
        if source == 'pending':
            needed.append('Nguồn công thức')
        elif source in ('customer', 'life-gift') and not values.get('formula_ref'):
            needed.append('Mã hoặc tài liệu công thức')
    if not values.get('bb1') and not values.get('bb2'):
        needed.append('Quy cách bao bì')
    parties = (values['materials'], values['packaging'])
    if 'pending' in parties:
        needed.append('Bên cấp nguyên liệu hoặc bao bì')
    if any(party in ('customer', 'mixed') for party in parties) and not (
        values.get('material_requests') or values.get('supply_note')
    ):
        needed.append('Chi tiết vật tư khách cấp')
    if request_type in ('repeat', 'transfer') and not values.get('registration'):
        needed.append('Hồ sơ công bố hoặc nhãn hiện có')
    return needed
