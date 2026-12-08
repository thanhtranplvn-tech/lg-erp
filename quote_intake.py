import json
from datetime import date

import quotation_briefs
import quotation_products
from quotation_costing import MAX_QUANTITY_LEVELS, decimal, describe_number, money, text, whole


SUPPLY = quotation_products.SUPPLY
REQUEST_TYPES = {'new': 'Đơn mới', 'repeat': 'Đặt lại', 'transfer': 'Chuyển nhà máy', 'change': 'Đổi công thức / quy cách'}
CONTACT_LABEL = 'Người liên hệ phía khách hàng'
CONTACT_LIMIT = 120
INPUTS = (
    ('intake_sale_unit', 'Đơn vị bán', 24), ('intake_lot_quantity', 'Số lượng lô đầu', 10),
    ('intake_pack_size', 'Số đơn vị trực tiếp mỗi thành phẩm', 7), ('intake_inner_unit', 'Đơn vị trực tiếp', 24),
    ('intake_grams', 'Khối lượng tịnh theo gam', 20), ('intake_alternative_quantities', 'Sản lượng báo riêng', 64),
    ('intake_material_source', 'Bên cấp nguyên liệu', 20), ('intake_packaging_source', 'Bên cấp bao bì', 20),
    ('intake_required_delivery', 'Ngày khách cần nhận hàng', 10), ('intake_request_type', 'Loại yêu cầu', 20),
    ('intake_contact', CONTACT_LABEL, CONTACT_LIMIT), ('intake_dosage_form', 'Dạng bào chế', 100),
    ('intake_formula', 'Nguồn và mã công thức', 160), ('intake_market', 'Thị trường / Nước đến', 100),
    ('intake_material_note', 'Vật tư khách cấp hoặc dành riêng', 350), ('intake_delivery_note', 'Điểm nhận và phương án giao', 240),
    ('intake_services', 'Dịch vụ, hồ sơ hoặc thông tin cần bổ sung', 350),
)


COMMON_INPUTS = tuple(field for field in INPUTS[8:] if field[0] not in
                      ('intake_dosage_form', 'intake_formula', 'intake_material_note'))


def initialize(db):
    quotation_products.initialize(db)
    db.execute("""CREATE TABLE IF NOT EXISTS quotation_intakes (
        quotation_id INTEGER NOT NULL, version INTEGER NOT NULL, data TEXT NOT NULL,
        PRIMARY KEY (quotation_id,version),
        FOREIGN KEY (quotation_id,version) REFERENCES quotation_versions(quotation_id,version) ON DELETE CASCADE
    )""")


def read(fields):
    if fields.get('quotation_products'):
        values = {key: text(fields, key, label, limit) for key, label, limit in COMMON_INPUTS}
        validate_common(values)
        return dict(inputs=values, products=quotation_products.read(fields['quotation_products']))
    values = {key: text(fields, key, label, limit) for key, label, limit in INPUTS}
    if not any(values.values()):
        return None
    validate_common(values)
    if not any(values[key] for key, _, _ in INPUTS[:8]):
        return dict(inputs=values, quantity_note=text(fields, 'quantity', 'Số lượng', 100, required=True))
    for key in ('intake_sale_unit', 'intake_inner_unit'):
        if not values[key]:
            raise ValueError('Nhập đơn vị bán và đơn vị đóng gói trực tiếp để quy đổi lô đầu.')
    lot = whole(values['intake_lot_quantity'], 'Số lượng lô đầu', 1_000_000_000)
    pack = whole(values['intake_pack_size'], 'Số đơn vị trực tiếp mỗi thành phẩm', 1_000_000)
    direct = lot * pack
    grams = decimal(values, 'intake_grams', 'Khối lượng tịnh theo gam', 1_000_000, blank=0)
    if values['intake_grams'] and not grams:
        raise ValueError('Khối lượng tịnh phải lớn hơn 0 g nếu có quy đổi theo gam.')
    alternatives = [whole(amount, 'Sản lượng báo riêng', 1_000_000_000)
                    for amount in values['intake_alternative_quantities'].split()]
    if len(alternatives) >= MAX_QUANTITY_LEVELS or len(set([lot, *alternatives])) != len(alternatives) + 1:
        raise ValueError(f'Nhập tối đa {MAX_QUANTITY_LEVELS} mức số lượng khác nhau, gồm cả lô đầu.')
    for key in ('intake_material_source', 'intake_packaging_source'):
        if values[key] not in SUPPLY:
            raise ValueError('Chọn bên cấp nguyên liệu và bên cấp bao bì.')
    return dict(inputs=values, lot=lot, pack_size=pack, direct_quantity=direct,
                net_kg=describe_number(direct * grams / 1000) if grams else '', alternatives=alternatives,
                quantity_note=text(fields, 'quantity', 'Thông tin thêm về số lượng', 100))


def draft_payload(fields):
    values = {key: text(fields, key, label, limit) for key, label, limit in INPUTS if key in fields}
    mode = fields.get('intake_mode')
    if mode in ('legacy', 'structured'):
        values['intake_mode'] = mode
    if payload := fields.get('quotation_products'):
        products = quotation_products.input_rows(payload, draft=True)
        try:
            data = json.dumps(products, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            data.encode('utf-8')
            values['quotation_products'] = data
        except (ValueError, RecursionError) as error:
            raise ValueError('Danh sách sản phẩm bản nháp không hợp lệ.') from error
    return values


def validate_common(values):
    if values['intake_request_type'] and values['intake_request_type'] not in REQUEST_TYPES:
        raise ValueError('Chọn loại yêu cầu hợp lệ.')
    if values['intake_required_delivery']:
        try:
            values['intake_required_delivery'] = date.fromisoformat(values['intake_required_delivery']).isoformat()
        except ValueError as error:
            raise ValueError('Ngày khách cần nhận hàng không hợp lệ.') from error


def quantity_text(intake):
    if 'products' in intake:
        return f'{len(intake["products"])} dòng sản phẩm · {sum(len(item["quantities"]) for item in intake["products"])} mức số lượng'
    if 'lot' not in intake:
        return intake['quantity_note']
    unit = intake['inputs']['intake_sale_unit']
    lot = f'{money(intake["lot"])} {unit}'
    if intake['alternatives']:
        other = ', '.join(money(amount) for amount in intake['alternatives'])
        lot += f' · Mức khác {other} {unit}'
    note = intake.get('quantity_note', '')
    return f'{lot} · {note}' if note else lot


def fields_for_revision(intake):
    if 'products' in intake:
        return intake['inputs'] | {'quotation_products': json.dumps([item['values'] for item in intake['products']], ensure_ascii=False)}
    return intake['inputs'] | {'quantity': intake.get('quantity_note', '')}


def load(db, identity, version):
    row = db.execute('SELECT data FROM quotation_intakes WHERE quotation_id=? AND version=?', (identity, version)).fetchone()
    return json.loads(row[0]) if row else None


def save(db, identity, version, intake):
    if intake is not None:
        quotation_briefs.resolve(intake, db)
        db.execute('INSERT INTO quotation_intakes(quotation_id,version,data) VALUES (?,?,?)',
                   (identity, version, json.dumps(intake, ensure_ascii=False)))


def copy(db, identity, previous, version):
    db.execute('''INSERT INTO quotation_intakes(quotation_id,version,data)
                  SELECT quotation_id,?,data FROM quotation_intakes WHERE quotation_id=? AND version=?''',
               (version, identity, previous))
