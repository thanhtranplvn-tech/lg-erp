import hashlib
import json
import re
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from purchase_budgets import can_edit_purchase, material_code
from quotation_labor import positive_integer, read_rates
from records import validated_attachment


LIBRARY_URL = '/quotations/cost-library'
LABOR_LIBRARY_URL = LIBRARY_URL + '?view=labor'
COSTING_ROUTE = re.compile(r'/quotations/([1-9][0-9]{0,17})/costing')
PDF_ROUTE = re.compile(r'/quotations/([1-9][0-9]{0,17})/approval-pdf/([1-9][0-9]{0,8})')
MAX_INPUT = 160000
MAX_PRODUCTS = 10
MAX_COMPONENTS = 50
MAX_QUANTITY_LEVELS = 6
DEFAULT_VALIDITY_DAYS = 15
BASES = {'piece': 'Đơn vị gia công', 'package': 'Bao bì trực tiếp', 'pack': 'Thành phẩm',
         'net': 'Kg hoặc lít tịnh', 'lot': 'Lô sản xuất'}
COMPONENT_GROUPS = {
    'ingredient': ('Nguyên liệu', 'material'),
    'excipient': ('Tá dược', 'material'),
    'primary': ('Bao bì cấp 1', 'packaging'),
    'secondary': ('Bao bì cấp 2', 'packaging'),
    'carton': ('Thùng', 'packaging'),
    'adhesive': ('Keo và băng keo', 'packaging'),
    'packaging': ('Bao bì chưa phân cấp', 'packaging'),
    'other': ('Vật tư khác', ''),
}
UNIT_GROUPS = {
    'mg': ('weight', Decimal('0.000001')), 'g': ('weight', Decimal('0.001')), 'kg': ('weight', Decimal(1)),
    'ml': ('volume', Decimal('0.001')), 'l': ('volume', Decimal(1)),
}
COUNT_UNITS = {'cái', 'chiếc', 'tem', 'nhãn', 'chai', 'hũ', 'lọ', 'bộ', 'thùng', 'hộp', 'cuộn', 'gói', 'viên', 'túi', 'túilọc', 'vỉ'}
MAX_MONEY = 999_999_999_999_999


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS quotation_labor_catalog (
            id INTEGER PRIMARY KEY, filename TEXT NOT NULL, sheet TEXT NOT NULL, rates TEXT NOT NULL,
            actor TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS quotation_component_prices (
            material_id INTEGER PRIMARY KEY REFERENCES purchase_materials(id),
            price INTEGER NOT NULL CHECK(price>=0), actor TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS quotation_cost_estimates (
            quotation_id INTEGER NOT NULL, version INTEGER NOT NULL,
            snapshot TEXT NOT NULL, filename TEXT, pdf BLOB,
            PRIMARY KEY (quotation_id,version),
            FOREIGN KEY (quotation_id,version) REFERENCES quotation_versions(quotation_id,version) ON DELETE CASCADE
        );
        CREATE TRIGGER IF NOT EXISTS quotation_cost_pdf_required
        BEFORE UPDATE OF state,version ON quotations
        WHEN NEW.state='final_review' AND EXISTS (
            SELECT 1 FROM quotation_cost_estimates e WHERE e.quotation_id=NEW.id AND e.version=NEW.version AND e.pdf IS NULL
        ) BEGIN SELECT RAISE(ABORT,'quotation PDF is required'); END;
        CREATE TRIGGER IF NOT EXISTS quotation_cost_pdf_delivery
        BEFORE INSERT ON quotation_signatures
        WHEN EXISTS (SELECT 1 FROM quotation_cost_estimates e WHERE e.quotation_id=NEW.quotation_id AND e.version=NEW.version)
          AND NOT EXISTS (SELECT 1 FROM quotation_cost_estimates e WHERE e.quotation_id=NEW.quotation_id AND e.version=NEW.version
                          AND e.filename=NEW.name AND e.pdf=NEW.data)
        BEGIN SELECT RAISE(ABORT,'quotation PDF does not match the reviewed version'); END;
        CREATE TRIGGER IF NOT EXISTS quotation_cost_repricing_required
        BEFORE UPDATE OF version ON quotations
        WHEN NEW.version>OLD.version AND NEW.state='pricing'
          AND EXISTS (SELECT 1 FROM quotation_cost_estimates e WHERE e.quotation_id=OLD.id AND e.version=OLD.version)
          AND NOT EXISTS (SELECT 1 FROM quotation_cost_estimates e WHERE e.quotation_id=NEW.id AND e.version=NEW.version)
        BEGIN SELECT RAISE(ABORT,'quotation cost estimate is required'); END;
    """)


def text(values, key, label, limit, *, required=False):
    raw = values.get(key, '')
    if not isinstance(raw, str):
        raise ValueError(f'{label} không hợp lệ.')
    value = raw.strip()
    if len(value) > limit or (required and not value) or any(
        0xD800 <= ord(c) <= 0xDFFF or ord(c) < 32 and c not in '\r\n\t' for c in value
    ):
        raise ValueError(f'Kiểm tra {label} (tối đa {limit} ký tự).')
    return value


def decimal(values, key, label, ceiling, *, blank=None):
    value = text(values, key, label, 20).replace(',', '.')
    if not value and blank is not None:
        return Decimal(blank)
    if not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,6})?', value) or Decimal(value) > ceiling:
        raise ValueError(f'{label} phải là số trong phạm vi cho phép. Nhập liền phần nghìn.')
    return Decimal(value)


def whole(value, label, ceiling=9_999_999_999, *, zero=False):
    if value == '0' and zero:
        return 0
    return positive_integer(value, label, ceiling)


def material_choices(db):
    return {str(key): dict(code=material_code(key, kind), kind=kind, name=name, unit=unit, pack=pack, price=price)
            for key, kind, name, unit, pack, price in db.execute("""SELECT m.id,m.kind,m.name,m.unit,m.pack,p.price
                FROM purchase_materials m LEFT JOIN quotation_component_prices p ON p.material_id=m.id
                ORDER BY m.kind,m.name,m.id""")}


def rate_books(db):
    return {str(key): dict(filename=name, sheet=sheet, profiles=json.loads(rates), actor=actor, created_at=stamp)
            for key, name, sheet, rates, actor, stamp in db.execute("""SELECT id,filename,sheet,rates,actor,created_at
                FROM quotation_labor_catalog ORDER BY id DESC""")}


def save_library(db, user, fields, attachment):
    if not can_edit_purchase(user):
        raise PermissionError
    action = fields.get('action')
    if action == 'import':
        filename, data = validated_attachment(attachment)
        if not filename or not filename.lower().endswith('.xlsx'):
            raise ValueError('Chọn tệp bảng chi phí gia công định dạng XLSX.')
        sheet = text(fields, 'sheet', 'Tên tab', 31, required=True)
        rates = read_rates(data, sheet)
        with db:
            db.execute('INSERT INTO quotation_labor_catalog(filename,sheet,rates,actor) VALUES (?,?,?,?)',
                       (filename, sheet, json.dumps(rates, ensure_ascii=False), user[0]))
    elif action == 'rate':
        key = whole(fields.get('material', ''), 'Vật tư', 999_999_999_999_999_999)
        price = whole(fields.get('price', ''), 'Đơn giá vốn', zero=True)
        with db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM purchase_materials WHERE id=?', (key,)).fetchone():
                raise ValueError('Chọn vật tư trong danh mục.')
            db.execute("""INSERT INTO quotation_component_prices(material_id,price,actor) VALUES (?,?,?)
                ON CONFLICT(material_id) DO UPDATE SET price=excluded.price,actor=excluded.actor,updated_at=CURRENT_TIMESTAMP""",
                (key, price, user[0]))
    elif action == 'packaging_preset':
        from quotation_products import save_preset
        save_preset(db, user[0], fields)
    else:
        raise ValueError('Chọn thao tác với bảng giá.')


def parse(payload):
    if not isinstance(payload, str) or len(payload.encode('utf-8')) > MAX_INPUT:
        raise ValueError('Bảng tính vượt dung lượng cho phép.')
    try:
        values = json.loads(payload)
    except (ValueError, RecursionError) as error:
        raise ValueError('Bảng tính giá không hợp lệ.') from error
    products = values.get('products') if isinstance(values, dict) else None
    if not isinstance(products, list) or not 1 <= len(products) <= MAX_PRODUCTS:
        raise ValueError(f'Bảng tính phải có từ 1 đến {MAX_PRODUCTS} sản phẩm.')
    count = 0
    for product in products:
        components = product.get('components') if isinstance(product, dict) else None
        if not isinstance(components, list) or any(not isinstance(item, dict) for item in components):
            raise ValueError('Kiểm tra danh sách vật tư theo sản phẩm.')
        count += len(components)
    if count > MAX_COMPONENTS:
        raise ValueError(f'Bảng tính hỗ trợ tối đa {MAX_COMPONENTS} dòng vật tư.')
    return values


def normalize_unit(name):
    normalized = name.strip().casefold().replace(' ', '')
    return {'gram': 'g', 'gr': 'g', 'gam': 'g', 'lít': 'l', 'lit': 'l'}.get(normalized, normalized)


def conversion(usage, purchase):
    usage, purchase = normalize_unit(usage), normalize_unit(purchase)
    if not usage or usage == purchase:
        return Decimal(1)
    left, right = UNIT_GROUPS.get(usage), UNIT_GROUPS.get(purchase)
    if left and right and left[0] == right[0]:
        return left[1] / right[1]
    raise ValueError(f'Không quy đổi được {usage} sang {purchase}. Kiểm tra đơn vị định mức.')


def item_spec(values, materials):
    material = materials.get(text(values, 'material', 'Vật tư', 18))
    if not material:
        raise ValueError('Chọn nguyên liệu hoặc bao bì từ danh mục vật tư.')
    group = text(values, 'group', 'Nhóm vật tư', 20)
    if group and (group not in COMPONENT_GROUPS or COMPONENT_GROUPS[group][1] not in ('', material['kind'])):
        raise ValueError(f'Nhóm vật tư không phù hợp với {material["code"]}.')
    amount = decimal(values, 'quantity', 'Định mức vật tư', 1_000_000_000)
    if not amount:
        raise ValueError(f'Nhập định mức lớn hơn 0 cho {material["code"]}.')
    per = whole(text(values, 'per', 'Số đơn vị tính định mức', 10) or '1', 'Số đơn vị tính định mức', 1_000_000_000)
    basis = text(values, 'basis', 'Cơ sở tính định mức', 10, required=True)
    if basis not in BASES or (basis == 'lot' and per != 1):
        raise ValueError('Chọn cách tính vật tư. Định mức theo lô áp dụng cho một lô.')
    factor = conversion(text(values, 'unit', 'Đơn vị định mức', 40), material['unit'])
    loss = decimal(values, 'loss', 'Hao hụt vật tư', 100, blank=0)
    moq = decimal(values, 'moq', 'Số lượng mua tối thiểu', 1_000_000_000, blank=0)
    available = decimal(values, 'available', 'Tồn Kho xác nhận dùng được cho dòng này', 1_000_000_000, blank=0)
    if normalize_unit(material['unit']) in COUNT_UNITS and available != available.to_integral_value():
        raise ValueError('Tồn phân bổ phải là số nguyên đối với vật tư đếm theo cái, hộp hoặc đơn vị tương tự.')
    override = text(values, 'override_price', 'Đơn giá riêng', 12)
    note = text(values, 'price_note', 'Lý do điều chỉnh đơn giá', 160, required=bool(override))
    customer_supplied = values.get('supplied') is True
    price = 0 if customer_supplied else whole(override, 'Đơn giá riêng', zero=True) if override else material['price']
    if price is None:
        raise ValueError(f'{material["code"]} chưa có đơn giá vốn. Chọn giá đã lưu hoặc nhập đơn giá riêng kèm lý do.')
    return material | dict(group=group, amount=amount * factor, per=per, basis=basis, loss=loss, moq=moq, available=available, price=price,
                           price_note=note, supplied=customer_supplied)


def labor_rate(profile, required, override, reason):
    if profile:
        for cut, cost in reversed(profile['tiers']):
            if required >= cut:
                return cut, cost
    if not override or not reason:
        raise ValueError('Sản lượng dưới mốc thấp nhất hoặc chưa có quy cách. Nhập chi phí gia công riêng kèm lý do.')
    return None, whole(override, 'Chi phí gia công riêng')


def rounded(value, step=1):
    return int((value / step).to_integral_value(rounding=ROUND_CEILING if step > 1 else ROUND_HALF_UP)) * step


def describe_number(value):
    return format(value.normalize(), 'f')


def item_cost(item, counts, markup):
    used = item['amount'] * counts[item['basis']] * (100 + item['loss']) / (100 * item['per'])
    if normalize_unit(item['unit']) in COUNT_UNITS:
        used = used.to_integral_value(rounding=ROUND_CEILING)
    shortage = max(Decimal(0), used - item['available']) if not item['supplied'] else Decimal(0)
    purchase = max(shortage, item['moq']) if shortage else Decimal(0)
    balance = purchase - shortage
    cost = used * item['price']
    balance_cost = balance * item['price']
    sell = cost * (100 + markup) / 100
    line = dict(code=item['code'], name=item['name'], kind=item['kind'], unit=item['unit'], used=describe_number(used),
                loss=describe_number(item['loss']), moq=describe_number(item['moq']), balance=describe_number(balance),
                available=describe_number(item['available']), shortage=describe_number(shortage), purchase=describe_number(purchase),
                rate=item['price'], cost=rounded(cost), balance_cost=rounded(balance_cost),
                reason=item['price_note'], supplied=item['supplied'])
    if item['group']:
        line['group'] = item['group']
    return line, sell, balance_cost * (100 + markup) / 100


def quantity_options(values):
    if 'quantity_options' in values:
        options = values['quantity_options']
        if not isinstance(options, list) or any(not isinstance(option, dict) for option in options):
            raise ValueError('Kiểm tra các mức số lượng và ghi chú riêng.')
    else:
        quantities = text(values, 'quantities', 'Sản lượng báo giá', 85, required=True).split()
        options = [{'quantity': quantity} for quantity in quantities]
    if not 1 <= len(options) <= MAX_QUANTITY_LEVELS:
        raise ValueError(f'Nhập từ 1 đến {MAX_QUANTITY_LEVELS} mức số lượng.')
    notes = {}
    for option in options:
        quantity = whole(text(option, 'quantity', 'Số lượng báo giá', 10), 'Số lượng báo giá', 1_000_000_000)
        if quantity in notes:
            raise ValueError('Các mức số lượng của cùng một sản phẩm phải khác nhau.')
        notes[quantity] = text(option, 'note', 'Ghi chú riêng của mức số lượng', 240)
    return sorted(notes.items())


def product_quote(values, profiles, materials, request=None):
    product = {key: text(values, key, label, limit, required=required) for key, label, limit, required in (
        ('name', 'Tên sản phẩm', 160, True), ('specification', 'Quy cách thành phẩm', 220, True),
        ('unit', 'Đơn vị bán', 24, True), ('customer_note', 'Ghi chú gửi khách', 320, False),
    )}
    pack_size = whole(text(values, 'pack_size', 'Số đơn vị gia công trên một thành phẩm', 10), 'Số đơn vị gia công', 1_000_000)
    options = quantity_options(values)
    vat = decimal(values, 'vat', 'Thuế suất VAT', 100)
    margins = dict(material=decimal(values, 'material_markup', 'Tỷ lệ cộng nguyên liệu', 500, blank=0),
                   packaging=decimal(values, 'packaging_markup', 'Tỷ lệ cộng bao bì', 500, blank=0))
    labor_margin = decimal(values, 'labor_margin', 'Biên lợi nhuận gia công', Decimal('99.99'), blank=0)
    step = whole(text(values, 'rounding', 'Bước làm tròn', 4) or '1', 'Bước làm tròn', 1000)
    if step not in (1, 100, 1000):
        raise ValueError('Chọn bước làm tròn 1, 100 hoặc 1.000 đồng.')
    profile_value = text(values, 'profile', 'Quy cách gia công', 6, required=True)
    profile = None
    if profile_value != 'manual':
        if not re.fullmatch(r'[0-9]{1,2}', profile_value) or int(profile_value) >= len(profiles):
            raise ValueError('Chọn quy cách trong bảng chi phí gia công.')
        profile = profiles[int(profile_value)]
    manual = text(values, 'manual_labor', 'Chi phí gia công riêng', 12)
    reason = text(values, 'labor_note', 'Lý do dùng chi phí riêng', 160)
    units = {'piece': request['piece_unit'] if request else 'đơn vị gia công', 'pack': product['unit'], 'lot': 'lô'}
    if request:
        units['package'] = request['package_unit']
        if request['net_per_sale']:
            units['net'] = request['net_unit']
    basis = text(values, 'labor_basis', 'Đơn vị tính giá gia công', 10) or 'piece'
    if basis not in units:
        raise ValueError('Chọn đơn vị gia công phù hợp với quy cách.')
    if profile and basis != 'piece':
        raise ValueError('Bảng giá đã nạp áp dụng theo đơn vị gia công của sản phẩm. Chọn chi phí riêng để dùng đơn vị khác.')
    mold = request['mold'] if request else ''
    mold_note = text(values, 'mold_note', 'Xác nhận khuôn hoặc thời gian chuẩn bị', 160, required=bool(mold))
    mold_amount = text(values, 'mold_fee', 'Phí khuôn một lần gồm VAT', 12, required=mold == 'fee')
    mold_fee = whole(mold_amount, 'Phí khuôn một lần gồm VAT', zero=True) if mold and mold_amount else 0
    components = [item_spec(item, materials) for item in values['components']]
    if any(item['basis'] not in units for item in components):
        raise ValueError('Chọn cơ sở tính vật tư phù hợp với quy cách.')
    tiers = []
    for quantity, customer_note in options:
        produced = pack_size * quantity
        counts = {'piece': produced, 'pack': quantity, 'lot': 1}
        if request:
            counts['package'] = quantity * request['package_size']
            if 'net' in units:
                counts['net'] = Decimal(request['net_per_sale']) * quantity
        labor_quantity = counts[basis]
        cut, fee = labor_rate(profile, labor_quantity, manual, reason)
        labor_cost = Decimal(fee) * labor_quantity
        labor_sell = labor_cost * 100 / (100 - labor_margin)
        lines = [item_cost(item, counts, margins[item['kind']]) for item in components]
        used_cost = sum(line['cost'] for line, _, _ in lines)
        subtotal = labor_sell + sum(sell for _, sell, _ in lines)
        before_vat = rounded(subtotal / quantity, step)
        after_vat = rounded(Decimal(before_vat) * (100 + vat) / 100)
        balance = sum(moq for _, _, moq in lines)
        balance_fee = rounded(balance * (100 + vat) / 100) if values.get('charge_moq') is True else 0
        total = after_vat * quantity + balance_fee + mold_fee
        if max(total, used_cost + labor_cost, sum(line['balance_cost'] for line, _, _ in lines)) > MAX_MONEY:
            raise ValueError('Thành tiền vượt giới hạn. Kiểm tra đơn vị, đơn giá hoặc sản lượng.')
        tiers.append(dict(quantity=quantity, produced=produced, breakpoint=cut, rate=fee, labor_cost=rounded(labor_cost),
                          labor_quantity=describe_number(Decimal(labor_quantity)), labor_unit=units[basis],
                          cost=rounded(used_cost + labor_cost), before_vat=before_vat, after_vat=after_vat, total=total,
                          balance_fee=balance_fee, mold_fee=mold_fee, customer_note=customer_note, lines=[line for line, _, _ in lines],
                          labor_note=reason if cut is None else ''))
    return product | dict(tiers=tiers, vat=describe_number(vat), labor_form=profile['form'] if profile else '',
                          labor_pack=profile['pack'] if profile else '', pack_size=pack_size,
                          material_markup=describe_number(margins['material']),
                          packaging_markup=describe_number(margins['packaging']), labor_margin=describe_number(labor_margin),
                          rounding=step, mold_note=mold_note if mold else '')


def estimate(db, quote, payload):
    from quote_intake import load
    from quotation_products import cost_rows

    values = parse(payload)
    book_id = text(values, 'book', 'Phiên bản bảng giá', 18)
    books = rate_books(db)
    book = books.get(book_id)
    if book_id and not book:
        raise ValueError('Chọn phiên bản bảng giá gia công đã nạp.')
    materials = material_choices(db)
    requested = (load(db, quote['id'], quote['version']) or {}).get('products')
    if requested:
        values['products'] = cost_rows(requested, values['products'], strict=True)
    profiles = book['profiles'] if book else []
    products = [product_quote(product, profiles, materials, requested[index] if requested else None)
                for index, product in enumerate(values['products'])]
    name, address = db.execute('SELECT name,address FROM customers WHERE id=?', (quote['customer_id'],)).fetchone()
    return dict(inputs=values, products=products, customer=name, address=address,
                terms=text(values, 'terms', 'Điều khoản báo giá', 1200),
                labor_source=f'{book["filename"]} · {book["sheet"]}' if book else '')


def snapshot_text(snapshot):
    return json.dumps(snapshot, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def estimate_digest(snapshot, valid_until, lead_time):
    return hashlib.sha256(snapshot_text([snapshot, valid_until, lead_time]).encode('utf-8')).hexdigest()


def get_estimate(db, identity, version):
    row = db.execute('SELECT snapshot FROM quotation_cost_estimates WHERE quotation_id=? AND version=?',
                     (identity, version)).fetchone()
    return json.loads(row[0]) if row else None


def validity_date(issued_on, explicit=''):
    if not explicit:
        return (issued_on + timedelta(days=DEFAULT_VALIDITY_DAYS)).isoformat()
    if date.fromisoformat(explicit) < issued_on:
        raise ValueError('Ngày hết hiệu lực phải từ ngày lập thư trở đi.')
    return explicit


def money(value):
    return f'{value:,}'.replace(',', '.')


def sale_summary(snapshot):
    return '\n'.join(f'{item["name"]} · {money(tier["quantity"])} {item["unit"]} · {money(tier["after_vat"])} đ/{item["unit"]} gồm VAT'
                     for item in snapshot['products'] for tier in item['tiers'])
