import json
from datetime import date

import quotation_briefs
import quotation_products
from quotation_costing import LETTER_LANGUAGES, describe_number, money, text
from quotation_products import QuoteFieldError, checked_field
from records import MAX_ATTACHMENTS, MAX_FILE, validated_attachments


SUPPLY = quotation_products.SUPPLY
REQUEST_TYPES = {'new': 'Đơn mới', 'repeat': 'Đặt lại', 'transfer': 'Chuyển nhà máy', 'change': 'Đổi công thức / quy cách'}
from quotation_tariff import MODES

CONTACT_LABEL = 'Người liên hệ phía khách hàng'
CONTACT_LIMIT = 120
REQUEST_FILE_MB = 15
REQUEST_FILE_LIMIT = REQUEST_FILE_MB * 1024 * 1024
# Keep the same multipart budget as the other batch routes (50 MB + form fields).
REQUEST_BATCH_LIMIT = MAX_ATTACHMENTS * MAX_FILE


def request_files(attachment):
    return checked_field('attachment', validated_attachments, attachment,
                         max_size=REQUEST_FILE_LIMIT, max_total=REQUEST_BATCH_LIMIT)


INPUTS = (
    ('intake_sale_unit', 'Đơn vị bán', 24), ('intake_lot_quantity', 'Số lượng lô đầu', quotation_products.LOT_INPUT_LENGTH),
    ('intake_pack_size', 'Số đơn vị trực tiếp mỗi thành phẩm', 7), ('intake_inner_unit', 'Đơn vị trực tiếp', 24),
    ('intake_grams', 'Khối lượng tịnh theo gam', 20),
    ('intake_alternative_quantities', 'Mức số lượng báo thêm', quotation_products.ALTERNATIVES_INPUT_LENGTH),
    ('intake_material_source', 'Bên cấp nguyên liệu', 20), ('intake_packaging_source', 'Bên cấp bao bì', 20),
    ('intake_required_delivery', 'Ngày khách cần nhận hàng', 10), ('intake_request_type', 'Loại yêu cầu', 20),
    ('intake_contact', CONTACT_LABEL, CONTACT_LIMIT), ('intake_dosage_form', 'Dạng bào chế', 100),
    ('intake_formula', 'Nguồn và mã công thức', 160), ('intake_market', 'Thị trường / Nước đến', 100),
    ('intake_material_note', 'Vật tư khách cấp hoặc dành riêng', 350), ('intake_delivery_note', 'Điểm nhận và phương án giao', 240),
    ('intake_letter_language', 'Ngôn ngữ thư báo giá', 5),
    ('intake_quote_mode', 'Phạm vi báo giá', 8),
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


def input_text(fields, key, label, limit, *, required=False):
    value = fields.get(key, '')
    if required and isinstance(value, str) and not value.strip():
        raise QuoteFieldError(key, f'Nhập {label.lower()}.')
    return checked_field(key, text, fields, key, label, limit, required=required)


def read(fields):
    if fields.get('quotation_products'):
        values = {key: input_text(fields, key, label, limit) for key, label, limit in COMMON_INPUTS}
        validate_common(values)
        return dict(inputs=values, products=quotation_products.read(fields['quotation_products']))
    values = {key: input_text(fields, key, label, limit) for key, label, limit in INPUTS}
    if not any(values.values()):
        return None
    validate_common(values)
    if not any(values[key] for key, _, _ in INPUTS[:8]):
        return dict(inputs=values, quantity_note=input_text(fields, 'quantity', 'Số lượng', 100, required=True))
    for key, label in (('intake_sale_unit', 'đơn vị bán'), ('intake_inner_unit', 'đơn vị đóng gói trực tiếp')):
        if not values[key]:
            raise QuoteFieldError(key, f'Nhập {label} để quy đổi lô đầu.')
    lot, *alternatives = quotation_products.requested_quantities(
        values['intake_lot_quantity'], values['intake_alternative_quantities'], values['intake_sale_unit'],
        lot_field='intake_lot_quantity', alternatives_field='intake_alternative_quantities')
    values['intake_lot_quantity'] = str(lot)
    values['intake_alternative_quantities'] = ' '.join(map(str, alternatives))
    pack = checked_field('intake_pack_size', quotation_products.quantity, values['intake_pack_size'],
                         'Số đơn vị trực tiếp mỗi thành phẩm')
    direct = lot * pack
    grams = (checked_field('intake_grams', quotation_products.measurement, values['intake_grams'], 'g', 'Khối lượng tịnh theo gam')
             if values['intake_grams'] else 0)
    if values['intake_grams'] and not grams:
        raise QuoteFieldError('intake_grams', 'Nhập khối lượng tịnh lớn hơn 0 g, ví dụ 2,5.')
    for key, label in (('intake_material_source', 'nguyên liệu'), ('intake_packaging_source', 'bao bì')):
        if values[key] not in SUPPLY:
            raise QuoteFieldError(key, f'Chọn bên cấp {label}. Nếu chưa rõ, chọn Chờ xác nhận.')
    return dict(inputs=values, lot=lot, pack_size=pack, direct_quantity=direct,
                net_kg=describe_number(direct * grams / 1000) if grams else '', alternatives=alternatives,
                quantity_note=input_text(fields, 'quantity', 'Thông tin thêm về số lượng', 100))


def draft_payload(fields):
    values = {key: input_text(fields, key, label, limit) for key, label, limit in INPUTS if key in fields}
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
    if values.get('intake_letter_language') and values['intake_letter_language'] not in LETTER_LANGUAGES:
        raise QuoteFieldError('intake_letter_language', 'Chọn ngôn ngữ thư báo giá trong danh sách.')
    if values.get('intake_quote_mode') and values['intake_quote_mode'] not in MODES:
        raise QuoteFieldError('intake_quote_mode', 'Chọn phạm vi báo giá.')
    if values['intake_request_type'] and values['intake_request_type'] not in REQUEST_TYPES:
        raise QuoteFieldError('intake_request_type', 'Chọn loại yêu cầu trong danh sách.')
    if values['intake_required_delivery']:
        try:
            values['intake_required_delivery'] = date.fromisoformat(values['intake_required_delivery']).isoformat()
        except ValueError as error:
            raise QuoteFieldError('intake_required_delivery', 'Chọn ngày khách cần nhận hàng hoặc nhập theo ngày/tháng/năm.') from error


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


def save(db, identity, version, intake, files=()):
    import hashlib
    if intake is not None:
        file_ordinals = {}
        digests = {}
        for ordinal, (name, _) in enumerate(files, 1):
            file_ordinals.setdefault(name, []).append(ordinal)
        for number, item in enumerate(intake.get('products', ()), 1):
            linked = {}
            for key, label in quotation_briefs.DOCUMENT_FIELDS.items():
                if filename := item['values'].get(key):
                    matches = file_ordinals.get(filename, ())
                    if len(matches) != 1:
                        message = f'{label} cần khớp với một tệp đính kèm có tên riêng trong phiên bản này.'
                        raise quotation_products.ProductInputError(number, message, key)
                    linked[key] = matches[0]
            if linked:
                item['document_ordinals'] = linked
                for pos in linked.values():
                    if pos not in digests:
                        digests[pos] = hashlib.sha256(files[pos - 1][1]).hexdigest()
                item['document_digests'] = {key: digests[pos] for key, pos in linked.items()}
        quotation_briefs.resolve(intake, db)
        db.execute('INSERT INTO quotation_intakes(quotation_id,version,data) VALUES (?,?,?)',
                   (identity, version, json.dumps(intake, ensure_ascii=False)))


def copy(db, identity, previous, version):
    db.execute('''INSERT INTO quotation_intakes(quotation_id,version,data)
                  SELECT quotation_id,?,data FROM quotation_intakes WHERE quotation_id=? AND version=?''',
               (version, identity, previous))
