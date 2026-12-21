import hashlib
import json
import re
import unicodedata
import customer_materials
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from material_catalog import MATERIAL_GROUPS, dong_amount, material_keywords, store_price
from purchase_budgets import can_edit_purchase, material_code
from quotation_labor import positive_integer, read_rates
from quotation_tariff import BOOK_ID, MODES, PUBLISHED_BOOK, published_profile
from quotation_tariff import TARIFF_FORMS, VOLUME, limits, pack_label, profile_units
from records import validated_attachment


LIBRARY_URL = '/quotations/cost-library'
LABOR_LIBRARY_URL = LIBRARY_URL + '?view=labor'
COSTING_ROUTE = re.compile(r'/quotations/([1-9][0-9]{0,17})/costing')
PDF_ROUTE = re.compile(r'/quotations/([1-9][0-9]{0,17})/approval-pdf/([1-9][0-9]{0,8})')
MAX_INPUT = 160000
MAX_PRODUCTS = 10
MAX_COMPONENTS = 50
MAX_QUANTITY_LEVELS = 6
DONG_INPUT_LENGTH = 13
DEFAULT_VALIDITY_DAYS = 15
TARIFF_MARGIN = Decimal(28)
BASES = {'piece': 'Đơn vị gia công', 'package': 'Bao bì trực tiếp', 'pack': 'Thành phẩm',
         'net': 'Kg hoặc lít tịnh', 'lot': 'Lô sản xuất', 'layer1': 'Lớp trung gian 1',
         'layer2': 'Lớp trung gian 2', 'layer3': 'Lớp trung gian 3', 'outer': 'Bao bì ngoài'}
COMPONENT_GROUPS = {
    **MATERIAL_GROUPS,
    'packaging': ('Bao bì chưa phân cấp', 'packaging'),
    'other': ('Vật tư khác', ''),
}
LETTER_LANGUAGES = {'vi': 'Tiếng Việt', 'en': 'Tiếng Anh', 'vi-en': 'Song ngữ · Việt và Anh'}
UNIT_GROUPS = {
    'mg': ('weight', Decimal('0.000001')), 'g': ('weight', Decimal('0.001')), 'kg': ('weight', Decimal(1)),
    'ml': ('volume', Decimal('0.001')), 'l': ('volume', Decimal(1)),
}
COUNT_UNITS = {'cái', 'chiếc', 'tem', 'nhãn', 'chai', 'hũ', 'lọ', 'bộ', 'thùng', 'hộp', 'cuộn', 'gói', 'viên', 'túi', 'túilọc', 'vỉ',
               'nắp', 'nút', 'tờ', 'khay', 'muỗng', 'thìa', 'cốc', 'thẻ', 'miếng', 'ống', 'pallet', 'vỏnang', 'viênnang', 'vỏviênnang'}
MAX_MONEY = 999_999_999_999_999
SUPPLY_OPTIONS = {'life-gift': 'Life Gift cấp', 'customer': 'Khách cấp', 'mixed': 'Hai bên cùng cấp'}
MOQ_OPTIONS = {'stored': 'Khách trả theo giá vốn · lưu kho tái đơn', 'included': 'Tính trong đơn giá',
               'separate': 'Báo riêng · bán đứt', 'pending': 'Chờ xác nhận'}
FEE_KINDS = {'sample': 'Làm mẫu', 'testing': 'Kiểm nghiệm', 'filing': 'Hồ sơ / công bố',
             'cylinder': 'Trục in', 'plate': 'Bản phim', 'research': 'Nghiên cứu',
             'design': 'Thiết kế', 'printing': 'In ấn', 'delivery': 'Vận chuyển'}
FEE_STATES = {'allocate': 'Phân bổ phí vào đơn giá', 'customer': 'Khách tự chi trả', 'included': 'Đã gồm giá', 'separate': 'Báo riêng', 'pending': 'Chờ xác nhận'}
LABOR_FORM_ALIASES = {'capsule': ('vien nang', 'nang cung'), 'tablet': ('vien nen',),
                      'drink': ('nuoc dong chai',), 'syrup': ('siro',),
                      'jelly': ('thach',), 'water': ('goi nuoc',), 'tea': ('tra tui loc',),
                      'granules': ('com',), 'powder': ('bot',)}
LABOR_PACKAGE_ALIASES = {'bottle': ('dong lo',), 'blister': ('ep vi',), 'jar': ('dong hu',),
                         'filter': ('tui loc',)}


def initialize(db):
    customer_materials.initialize(db)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS quotation_labor_ranges (
            revision INTEGER PRIMARY KEY, position INTEGER NOT NULL,
            profile TEXT NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS quotation_labor_catalog (
            id INTEGER PRIMARY KEY, filename TEXT NOT NULL, sheet TEXT NOT NULL, rates TEXT NOT NULL,
            actor TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS quotation_component_prices (
            material_id INTEGER PRIMARY KEY REFERENCES purchase_materials(id),
            price INTEGER NOT NULL CHECK(price>=0), actor TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS quotation_price_sources (
            material_id INTEGER PRIMARY KEY REFERENCES quotation_component_prices(material_id) ON DELETE CASCADE,
            reference TEXT NOT NULL, valid_until TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS quotation_cost_estimates (
            quotation_id INTEGER NOT NULL, version INTEGER NOT NULL,
            snapshot TEXT NOT NULL, filename TEXT, pdf BLOB,
            PRIMARY KEY (quotation_id,version),
            FOREIGN KEY (quotation_id,version) REFERENCES quotation_versions(quotation_id,version) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS quotation_cost_previews (
            quotation_id INTEGER NOT NULL, version INTEGER NOT NULL, actor TEXT NOT NULL,
            revision INTEGER NOT NULL, snapshot TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(quotation_id, version, actor),
            FOREIGN KEY(quotation_id,version) REFERENCES quotation_versions(quotation_id,version) ON DELETE CASCADE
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


def blister_film(group, name):
    if group in ('blister_form', 'blister_lid'):
        return True
    if group not in ('', 'primary', 'packaging', 'other', None):
        return False
    words = unicodedata.normalize('NFD', name.casefold())
    words = ''.join(c for c in words if not unicodedata.combining(c))
    return bool(re.search(r'\b(?:pvc|pvdc|mang nhom|alu)\b', words))


def material_choices(db, customer=None):
    catalog = {str(key): dict(code=material_code(key, kind), kind=kind, group=group, name=name, unit=unit, pack=pack, price=price,
                           keywords=material_keywords(name, group), blister_film=kind == 'packaging' and blister_film(group, name),
                           price_updated_at=(updated or '')[:10], price_reference=reference or '', price_valid_until=expiry or '')
            for key, kind, group, name, unit, pack, price, updated, reference, expiry in db.execute("""SELECT
                m.id,m.kind,m.catalog_group,m.name,m.unit,m.pack,p.price,p.updated_at,s.reference,s.valid_until
                FROM purchase_materials m LEFT JOIN quotation_component_prices p ON p.material_id=m.id
                LEFT JOIN quotation_price_sources s ON s.material_id=p.material_id
                ORDER BY m.kind,m.name,m.id""")}
    if customer:
        for key, lots in customer_materials.choices(db,customer).items():
            if key in catalog:
                catalog[key]['paid_lots'] = lots
    return catalog


def current_tariff(db):
    profiles = PUBLISHED_BOOK['profiles'].copy()
    revision = 0
    for position, version, raw, actor, stamp in db.execute("""
        SELECT position,revision,profile,actor,created_at FROM quotation_labor_ranges
        WHERE revision IN (SELECT MAX(revision) FROM quotation_labor_ranges GROUP BY position)
        ORDER BY position"""):
        profiles[position:position + 1] = [json.loads(raw) | dict(actor=actor, updated_at=stamp)]
        revision = max(revision, version)
    return PUBLISHED_BOOK | dict(profiles=profiles, revision=revision)


def save_tariff_range(db, actor, fields):
    with db:
        db.execute('BEGIN IMMEDIATE')
        book = current_tariff(db)
        if fields.get('range_revision') != str(book['revision']):
            raise ValueError('Bảng phí vừa thay đổi. Tải lại bảng và kiểm tra trước khi lưu.')
        profiles = book['profiles']
        position = fields.get('position', '')
        if position == 'new':
            if len(profiles) >= 100:
                raise ValueError('Bảng phí đã đủ 100 khung định lượng.')
            index = len(profiles)
        elif re.fullmatch(r'[0-9]{1,2}', position) and int(position) < len(profiles):
            index = int(position)
        else:
            raise ValueError('Chọn lại khung cần sửa.')
        kind, _, unit = fields.get('range_type', '').partition('/')
        if kind not in TARIFF_FORMS or unit not in profile_units(kind) or (
                index < len(profiles) and kind != profiles[index]['kind']):
            raise ValueError('Chọn đúng dạng sản phẩm và đơn vị định lượng.')
        low = decimal(fields, 'low', 'Định lượng từ', 1_000_000)
        high = decimal(fields, 'high', 'Định lượng đến', 1_000_000)
        if not 0 < low <= high:
            raise ValueError('Định lượng phải lớn hơn 0 và mức cuối phải bằng hoặc lớn hơn mức đầu.')
        low, high = describe_number(low), describe_number(high)
        profile = dict(kind=kind, form=TARIFF_FORMS[kind], unit=unit, low=low, high=high,
                       published=True, pack=pack_label(kind, low, high, unit), tiers=[])
        start, end = limits(profile)
        for i, other in enumerate(profiles):
            if i == index or other['kind'] != kind or (other['unit'] in VOLUME) != (unit in VOLUME):
                continue
            left, right = limits(other)
            if start <= right and end >= left:
                raise ValueError(f'Khoảng định lượng trùng với {other["pack"]}. Kiểm tra cả hai đầu mốc.')
        for i in range(8):
            cut = text(fields, f'cut_{i}', 'Mốc sản lượng', 16)
            price = text(fields, f'price_{i}', 'Đơn giá', DONG_INPUT_LENGTH)
            if not cut and not price:
                continue
            count = dong_amount(cut, f'Sản lượng dòng {i + 1}')
            rate = dong_amount(price, f'Đơn giá dòng {i + 1}')
            if profile['tiers'] and count <= profile['tiers'][-1][0]:
                raise ValueError('Nhập các mốc sản lượng tăng dần và không trùng nhau.')
            profile['tiers'].append((count, rate))
        if not profile['tiers']:
            raise ValueError('Nhập ít nhất một mốc sản lượng và đơn giá trước VAT.')
        db.execute('INSERT INTO quotation_labor_ranges(position,profile,actor) VALUES (?,?,?)',
                   (index, json.dumps(profile, ensure_ascii=False), actor))
        return index


def rate_books(db):
    return {str(key): dict(filename=name, sheet=sheet, profiles=json.loads(rates), actor=actor, created_at=stamp)
            for key, name, sheet, rates, actor, stamp in db.execute("""SELECT id,filename,sheet,rates,actor,created_at
                FROM quotation_labor_catalog ORDER BY id DESC""")} | {BOOK_ID: current_tariff(db)}


def price_expiry(values, key='price_valid_until'):
    valid_until = text(values, key, 'Hạn của đơn giá vốn', 10)
    if valid_until:
        try:
            valid_until = date.fromisoformat(valid_until).isoformat()
        except ValueError as error:
            raise ValueError('Kiểm tra hạn của đơn giá vốn.') from error
    return valid_until


def save_library(db, user, fields, attachment):
    if not can_edit_purchase(user):
        raise PermissionError
    action = fields.get('action')
    if action == 'range':
        return save_tariff_range(db, user[0], fields)
    if action == 'import':
        filename, data = validated_attachment(attachment)
        if not filename or not filename.lower().endswith('.xlsx'):
            raise ValueError('Chọn tệp bảng chi phí gia công định dạng XLSX.')
        sheet = text(fields, 'sheet', 'Tên tab', 31, required=True)
        rates = read_rates(data, sheet)
        kind = fields.get('labor_kind', 'selling')
        if kind not in ('selling', 'cost'):
            raise ValueError('Chọn bảng phí bán hoặc bảng giá vốn nội bộ.')
        for profile in rates:
            profile['labor_kind'] = kind
        with db:
            return str(db.execute('INSERT INTO quotation_labor_catalog(filename,sheet,rates,actor) VALUES (?,?,?,?)',
                       (filename, sheet, json.dumps(rates, ensure_ascii=False), user[0])).lastrowid)
    elif action == 'rate':
        key = whole(fields.get('material', ''), 'Vật tư', 999_999_999_999_999_999)
        price = dong_amount(fields.get('price', ''), 'Đơn giá vốn', zero=True)
        reference = text(fields, 'price_reference', 'Nguồn giá hoặc mã báo giá NCC', 160)
        expiry = price_expiry(fields)
        with db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM purchase_materials WHERE id=?', (key,)).fetchone():
                raise ValueError('Chọn vật tư trong danh mục.')
            store_price(db, key, price, user[0], reference, expiry)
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


def stock_quantity(values, key, label, material):
    quantity = decimal(values, key, label, 1_000_000_000, blank=0)
    if normalize_unit(material['unit']) in COUNT_UNITS and quantity != quantity.to_integral_value():
        raise ValueError(f'{label} phải là số nguyên đối với vật tư mua theo {material["unit"]}.')
    return quantity


def item_spec(values, materials, *, blister=False, quantities=()):
    material = materials.get(text(values, 'material', 'Vật tư', 18))
    if not material:
        raise ValueError('Chọn nguyên liệu hoặc bao bì từ danh mục vật tư.')
    group = text(values, 'group', 'Nhóm vật tư', 20) or material.get('group', '')
    if group and (group not in COMPONENT_GROUPS or COMPONENT_GROUPS[group][1] not in ('', material['kind'])):
        raise ValueError(f'Nhóm vật tư không phù hợp với {material["code"]}.')
    film = blister and material['kind'] == 'packaging' and blister_film(group, material['name'])
    lots = {}
    if values.get('basis') == 'film_lot':
        raw = values.get('film_lots')
        if not film or not quantities or not isinstance(raw, dict) or set(raw) != {str(q) for q in quantities}:
            raise ValueError(f'{material["code"]} · Nhập lượng màng cho từng mức sản lượng.')
        for q in quantities:
            lots[q] = decimal(raw, str(q), f'{material["code"]} · Lượng màng lô {money(q)}', 1_000_000_000)
            if not lots[q]:
                raise ValueError(f'{material["code"]} · Lượng màng mỗi lô phải lớn hơn 0.')
        values = values | dict(quantity='1', basis='lot', per='1', unit=material['unit'], loss='0')
    amount = decimal(values, 'quantity', 'Định mức vật tư', 1_000_000_000)
    if not amount:
        raise ValueError(f'Nhập định mức lớn hơn 0 cho {material["code"]}.')
    per_text = text(values, 'per', 'Số đơn vị tính định mức', 13) or '1'
    if film and re.fullmatch(r'[1-9][0-9]{0,2}(?:\.[0-9]{3})+', per_text):
        per_text = per_text.replace('.', '')
    per = whole(per_text, 'Số đơn vị tính định mức', 1_000_000_000)
    basis = text(values, 'basis', 'Cơ sở tính định mức', 10, required=True)
    if basis not in BASES or (basis == 'lot' and per != 1):
        raise ValueError('Chọn cách tính vật tư. Định mức theo lô áp dụng cho một lô.')
    usage_unit = text(values, 'unit', 'Đơn vị định mức', 40)
    if film and not usage_unit:
        raise ValueError(f'{material["code"]} · Chọn đơn vị định mức màng. Ví dụ 45 mg/viên thì nhập mg.')
    usage_unit = usage_unit or material['unit']
    factor = conversion(usage_unit, material['unit'])
    loss = decimal(values, 'loss', 'Hao hụt vật tư', 100, blank=0)
    moq = stock_quantity(values, 'moq', 'Số lượng mua tối thiểu', material)
    available = stock_quantity(values, 'available', 'Tồn Kho đã xác nhận phân bổ', material)
    order_multiple = stock_quantity(values, 'order_multiple', 'Bội số đặt mua', material)
    customer_quantity = stock_quantity(values, 'customer_quantity', 'Số lượng khách xác nhận cấp', material)
    supply = text(values, 'supply', 'Bên cấp vật tư', 12)
    if supply and supply not in SUPPLY_OPTIONS:
        raise ValueError('Chọn bên cấp vật tư hợp lệ.')
    if supply in ('customer', 'mixed') and not customer_quantity:
        raise ValueError(f'Nhập số lượng khách xác nhận cấp cho {material["code"]}.')
    if supply not in ('customer', 'mixed') and customer_quantity:
        raise ValueError(f'Chọn đúng bên cấp cho {material["code"]} nếu sử dụng vật tư khách giao.')
    markup_label = f'Tỷ lệ cộng giá riêng của {material["code"]}'
    markup_override = (decimal(values, 'markup_override', markup_label, 500)
                       if text(values, 'markup_override', markup_label, 20) else None)
    legacy_supplied = values.get('supplied') is True and not supply
    customer_supplied = supply == 'customer' or legacy_supplied
    selected = values.get('paid_lots', [])
    if (not isinstance(selected,list) or any(not isinstance(k,str) for k in selected)
            or len(selected) != len(set(selected))):
        raise ValueError('Chọn từng lô đã thanh toán một lần.')
    paid_lots = [lot for lot in material.get('paid_lots',[]) if lot['id'] in selected]
    if len(paid_lots) != len(selected) or (paid_lots and customer_supplied):
        raise ValueError(f'{material["code"]} · Kiểm tra lại lô khách đã thanh toán và bên cấp vật tư.')
    skip = ''
    if material.get('paid_lots') and not selected and not customer_supplied:
        skip = text(values,'paid_skip','lý do không dùng tồn khách',160)
        if not skip:
            raise ValueError(f'{material["code"]} · Khách có vật tư đã trả tiền. Chọn lô để sử dụng hoặc ghi lý do bỏ qua.')
    if values.get('supplier_estimate') is True and not customer_supplied:
        source, note = 'supplier_estimate', ''
        raw = text(values, 'estimate_price', 'Đơn giá tạm', DONG_INPUT_LENGTH)
        if not raw:
            raise ValueError(f'Nhập đơn giá tạm từ NCC cho {material["code"]}.')
        price = dong_amount(raw, f'Đơn giá tạm của {material["code"]}')
        reference = text(values, 'estimate_supplier', 'Nhà cung cấp hoặc mã báo giá', 160)
        if not reference:
            raise ValueError(f'Ghi nhà cung cấp hoặc mã báo giá cho giá tạm của {material["code"]}.')
        valid_until = price_expiry(values, 'estimate_until')
    else:
        source, price = 'catalog', material['price']
        override = text(values, 'override_price', 'Đơn giá riêng', DONG_INPUT_LENGTH)
        note = text(values, 'price_note', 'Lý do điều chỉnh đơn giá', 160, required=bool(override))
        reference = text(values, 'price_reference', 'Nguồn giá hoặc mã báo giá NCC', 160)
        valid_until = price_expiry(values)
        if customer_supplied:
            source, price = 'customer', 0
        elif override:
            source, price = 'override', dong_amount(override, 'Đơn giá riêng', zero=True)
    if source == 'catalog' and (not reference or reference == material.get('price_reference', '')):
        reference = reference or material.get('price_reference', '')
        valid_until = valid_until or material.get('price_valid_until', '')
    if price is None and not paid_lots:
        raise ValueError(f'{material["code"]} chưa có đơn giá vốn. Chọn “Dùng giá tạm từ NCC” hoặc nhập đơn giá riêng kèm lý do.')
    purchases = values.get('tier_purchases', {})
    if not isinstance(purchases,dict) or not set(purchases).issubset({str(q) for q in quantities}):
        raise ValueError('Lượng mua dự kiến phải khớp cỡ lô đang báo.')
    targets = {int(k):stock_quantity(purchases,k,'Lượng mua dự kiến',material) for k in purchases}
    if targets and (customer_supplied or not all(targets.values())):
        raise ValueError('Chỉ nhập lượng mua dương cho vật tư Life Gift mua.')
    tier_prices = values.get('tier_prices', {})
    if not isinstance(tier_prices, dict) or not set(tier_prices).issubset({str(q) for q in quantities}):
        raise ValueError(f'{material["code"]} · Đơn giá riêng phải khớp cỡ lô đang báo.')
    rates = {}
    if not customer_supplied:
        for q in tier_prices:
            label = f'{material["code"]} · Đơn giá cho lô {money(int(q))}'
            raw = text(tier_prices, q, label, DONG_INPUT_LENGTH)
            if raw:
                rates[int(q)] = dong_amount(raw, label)
    return material | dict(material_id=values['material'], paid_lots=paid_lots, paid_skip=skip,
                           tier_purchases=targets, tier_prices=rates, group=group, amount=amount * factor, per=per,
                           basis=basis, loss=loss, moq=moq, available=available, price=price,
                           film=film, film_lots=lots, usage_unit=usage_unit, usage_amount=amount,
                           price_note=note, supplied=legacy_supplied, supply=supply, customer_quantity=customer_quantity,
                           order_multiple=order_multiple, price_reference=reference, price_valid_until=valid_until,
                           price_source=source, markup_override=markup_override)


def labor_rate(profile, required, override, reason):
    if profile:
        for cut, cost in reversed(profile['tiers']):
            if required >= cut:
                return cut, cost
    if not override or not reason:
        raise ValueError('Sản lượng dưới mốc thấp nhất hoặc chưa có quy cách. Nhập chi phí gia công riêng kèm lý do.')
    return None, dong_amount(override, 'Chi phí gia công riêng')


def check_labor_profile(profile, request):
    if not request:
        return
    requested = request.get('values', {})
    label = unicodedata.normalize('NFD', (profile['form'] + ' ' + profile['pack']).casefold().replace('đ', 'd'))
    words = ' ' + ' '.join(re.findall(r'[a-z0-9]+', ''.join(c for c in label if not unicodedata.combining(c)))) + ' '
    for field, aliases in (('kind', LABOR_FORM_ALIASES), ('package', LABOR_PACKAGE_ALIASES)):
        selected = requested.get(field)
        detected = {code for code, names in aliases.items() if any(f' {name} ' in words for name in names)}
        if selected and len(detected) == 1 and selected not in detected:
            raise ValueError('Chọn quy cách gia công khớp phiếu Kinh doanh hoặc nhập chi phí riêng kèm lý do.')


def rounded(value, step=1):
    return int((value / step).to_integral_value(rounding=ROUND_CEILING if step > 1 else ROUND_HALF_UP)) * step


def describe_number(value):
    return format(value.normalize(), 'f')


def item_cost(item, counts, group_markup):
    markup_override = item['markup_override']
    markup = group_markup if markup_override is None else markup_override
    used = item['amount'] * counts[item['basis']] * (100 + item['loss']) / (100 * item['per'])
    if normalize_unit(item['unit']) in COUNT_UNITS:
        used = used.to_integral_value(rounding=ROUND_CEILING)
    elif item.get('paid_lots') or item.get('stored'):
        used = used.quantize(Decimal('0.000001'),rounding=ROUND_CEILING)
    customer_used = used if item['supplied'] else min(used, item['customer_quantity'])
    company_used = used - customer_used
    if item['supply'] == 'customer' and company_used:
        raise ValueError(f'{item["code"]}: lượng khách xác nhận cấp chưa đủ. Bổ sung hoặc chọn Hai bên cùng cấp.')
    draws = {}
    paid_value = paid_used = Decimal(0)
    for lot in item.get('paid_lots', ()):
        amount = min(company_used, Decimal(lot['available']))
        if not amount:
            break
        draws[lot['id']] = describe_number(amount)
        paid_value += amount * lot['price']
        paid_used += amount
        company_used -= amount
    shortage = max(Decimal(0), company_used - item['available'])
    purchase = max(shortage, item['moq']) if shortage else Decimal(0)
    multiple = item['order_multiple']
    if purchase and multiple:
        purchase = (purchase / multiple).to_integral_value(rounding=ROUND_CEILING) * multiple
    if target := item.get('purchase_target'):
        if not shortage or target < purchase or (multiple and target % multiple):
            raise ValueError(f'{item["code"]} · Lượng mua cần đủ phần thiếu, đạt MOQ và đúng bội số. Để trống nếu không phải mua.')
        purchase = target
    balance = purchase - shortage
    if item['price'] is None:
        if company_used:
            raise ValueError(f'{item["code"]} · Cần nhập giá cho phần dùng thêm sau khi trừ tồn khách.')
        item = item | {'price':0}
    if item.get('stored') and balance and (not item['price'] or balance > 1_000_000_000):
        raise ValueError(f'{item["code"]} · Kiểm tra đơn giá và số lượng vật tư lưu kho.')
    closing = item['available'] + purchase - company_used
    cost = company_used * item['price']
    balance_cost = balance * item['price']
    sell = cost * (100 + markup) / 100
    line = dict(code=item['code'], name=item['name'], kind=item['kind'], unit=item['unit'], used=describe_number(used),
                loss=describe_number(item['loss']), moq=describe_number(item['moq']), balance=describe_number(balance),
                available=describe_number(item['available']), shortage=describe_number(shortage), purchase=describe_number(purchase),
                closing_stock=describe_number(closing), rate=item['price'], cost=rounded(cost), balance_cost=rounded(balance_cost),
                reason=item['price_note'], supplied=company_used == 0,
                customer_used=describe_number(customer_used), company_used=describe_number(company_used),
                order_multiple=describe_number(multiple), supply=item['supply'] or ('customer' if item['supplied'] else 'life-gift'),
                price_source=item['price_source'], price_reference=item['price_reference'],
                price_valid_until=item['price_valid_until'], price_updated_at=item.get('price_updated_at', ''))
    if item['group']:
        line['group'] = item['group']
    if 'material_id' in item:
        line['material_id'] = item['material_id']
    if draws:
        line.update(paid_draws=draws, paid_used=describe_number(paid_used), paid_value=rounded(paid_value))
        if any(lot['id'] in draws and not lot.get('matched') for lot in item['paid_lots']):
            line['pending_stock_check'] = True
    if item.get('paid_skip'):
        line['paid_skip'] = item['paid_skip']
    if markup_override is not None:
        line['markup_override'] = describe_number(markup_override)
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


def moq_decisions(values):
    per_tier = {}
    for option in values.get('quantity_options', ()):
        states = {}
        for key in ('material_moq', 'packaging_moq'):
            state = text(option, key, 'Cách xử lý phần dư mua tối thiểu', 12)
            if state and state not in MOQ_OPTIONS:
                raise ValueError('Chọn cách xử lý phần dư mua tối thiểu hợp lệ.')
            states[key] = state
        if any(states.values()):
            per_tier[int(option['quantity'])] = {key: value for key, value in states.items() if value}
    return per_tier


def service_rows(rows):
    if not isinstance(rows, list) or len(rows) > len(FEE_KINDS):
        raise ValueError('Kiểm tra danh sách dịch vụ báo kèm.')
    selected = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Kiểm tra danh sách dịch vụ báo kèm.')
        kind = text(row, 'kind', 'Loại dịch vụ', 12, required=True)
        state = text(row, 'state', 'Cách báo phí', 12, required=True)
        if kind not in FEE_KINDS or kind in selected or state not in FEE_STATES:
            raise ValueError('Chọn mỗi dịch vụ một lần và xác định cách báo phí.')
        selected[kind] = state, row
    return selected


def requested_services(rows):
    selected = service_rows(rows)
    return [dict(kind=kind, state=selected[kind][0]) for kind in FEE_KINDS if kind in selected]


def additional_fees(values, requested=()):
    selected = service_rows(values.get('additional_fees', []))
    missing = [FEE_KINDS[row['kind']] for row in requested if row['kind'] not in selected]
    if missing:
        raise ValueError(f'Chọn cách báo phí cho dịch vụ Kinh doanh yêu cầu: {", ".join(missing)}.')
    fees = []
    for kind in FEE_KINDS:
        if kind not in selected:
            continue
        state, row = selected[kind]
        label = FEE_KINDS[kind]
        amount = text(row, 'amount', f'Phí {label.lower()} đã gồm VAT', DONG_INPUT_LENGTH, required=state in ('separate', 'allocate'))
        if amount and state not in ('separate', 'allocate'):
            raise ValueError(f'Chỉ nhập số tiền {label.lower()} khi báo riêng hoặc phân bổ vào đơn giá.')
        fees.append(dict(label=label, state=state, amount=dong_amount(amount, label, zero=True) if amount else None))
    return fees


def formula_check(request, components, pack_size):
    if not request or request.get('net_unit') != 'kg' or not request.get('net_per_sale'):
        return ''
    ingredients = [item for item in components if item['kind'] == 'material'
                   and item['group'] in ('ingredient', 'excipient', 'flavour', 'coating')]
    if not ingredients or request['values'].get('scope') == 'pack':
        return ''
    grams = Decimal(0)
    for item in ingredients:
        group, factor = UNIT_GROUPS.get(normalize_unit(item['unit']), ('', 0))
        if group != 'weight' or item['basis'] != 'piece':
            return 'Định mức dùng nhiều cơ sở tính. R&D cần đối chiếu khối lượng tịnh theo từng đơn vị.'
        grams += item['amount'] * factor * 1000 / item['per']
    difference = (grams - Decimal(request['net_per_sale']) * 1000 / pack_size) * 1000
    if abs(difference) < Decimal('0.000001'):
        return ''
    delta = ('+' if difference > 0 else '') + describe_number(difference.quantize(Decimal('0.000001'))).replace('.', ',')
    return (f'Tổng nguyên liệu và tá dược lệch {delta} mg/{request["piece_unit"]} so với khối lượng tịnh. '
            'Đối chiếu công thức và ghi tham chiếu R&D trước khi chốt.')


def price_amounts(quantity, vat, step, labor_sell, lines, fees, mold_fee, handling, review_moq, charge_moq):
    # Shared by KHVT costing and director repricing of frozen inputs.
    separate_fees = sum(fee['amount'] for fee in fees if fee['state'] == 'separate')
    allocated = sum(fee['amount'] for fee in fees if fee['state'] == 'allocate')
    subtotal = labor_sell + sum(sell for _, sell, _ in lines) + Decimal(allocated) * 100 / (100 + vat)
    balances = dict(material_moq=Decimal(0), packaging_moq=Decimal(0))
    for line, _, balance in lines:
        key = f'{line["kind"]}_moq'
        if handling.get(key) == 'stored':
            balance = Decimal(line['balance']) * line['rate']
        balances[key] += balance
    decision_summary = {}
    if handling or review_moq:
        fallback = 'separate' if charge_moq else 'pending'
        handling = {key: handling.get(key, fallback) for key in balances
                    if (key in handling and handling[key] != 'stored') or balances[key]}
        subtotal += sum(balances[key] for key, state in handling.items() if state == 'included')
        decision_summary = {key: dict(state=state, amount=rounded(balances[key] * (100 + vat) / 100)
                                       if state != 'pending' else 0) for key, state in handling.items()}
        balance_fee = sum(item['amount'] for item in decision_summary.values() if item['state'] in ('separate','stored'))
    else:
        balance_fee = rounded(sum(balances.values()) * (100 + vat) / 100) if charge_moq else 0
    before_vat = rounded(subtotal / quantity, step)
    after_vat = rounded(Decimal(before_vat) * (100 + vat) / 100)
    total = after_vat * quantity + balance_fee + mold_fee + separate_fees
    return dict(before_vat=before_vat, after_vat=after_vat, total=total, balance_fee=balance_fee) | decision_summary


def product_quote(values, profiles, materials, request=None):
    product = {key: text(values, key, label, limit, required=required) for key, label, limit, required in (
        ('name', 'Tên sản phẩm', 160, True), ('specification', 'Quy cách thành phẩm', 600 if request else 220, True),
        ('unit', 'Đơn vị bán', 24, True), ('customer_note', 'Ghi chú gửi khách', 320, False),
    )}
    mode = values.get('quote_mode', '')
    if mode not in ('', *MODES):
        raise ValueError('Chọn phạm vi báo giá.')
    use_on = text(values, 'use_on', 'Ngày dự kiến dùng vật tư', 10)
    if use_on:
        try:
            use_on = date.fromisoformat(use_on).isoformat()
        except ValueError:
            raise ValueError('Ngày dự kiến dùng vật tư không hợp lệ.') from None
    fee_only = mode == 'fee'
    pack_size = whole(text(values, 'pack_size', 'Số đơn vị gia công trên một thành phẩm', 10), 'Số đơn vị gia công', 1_000_000)
    options = quantity_options(values)
    decisions = {} if fee_only else moq_decisions(values)
    fees = additional_fees(values, request['values'].get('services', ()) if request else ())
    vat = decimal(values, 'vat', 'Thuế suất VAT', 100)
    margins = dict(material=decimal(values, 'material_markup', 'Tỷ lệ cộng nguyên liệu', 500, blank=0),
                   packaging=decimal(values, 'packaging_markup', 'Tỷ lệ cộng bao bì', 500, blank=0))
    default_step = '100' if mode == 'full' else '1'
    step = whole(text(values, 'rounding', 'Bước làm tròn', 4) or default_step, 'Bước làm tròn', 1000)
    if step not in (1, 100, 1000):
        raise ValueError('Chọn bước làm tròn 1, 100 hoặc 1.000 đồng.')
    profile_value = text(values, 'profile', 'Quy cách gia công', 6, required=True)
    profile = None
    if profile_value != 'manual':
        if not re.fullmatch(r'[0-9]{1,2}', profile_value) or int(profile_value) >= len(profiles):
            raise ValueError('Chọn quy cách trong bảng chi phí gia công.')
        profile = profiles[int(profile_value)]
        if profile.get('published') and request:
            water = request['values'].get('kind') == 'water'
            source_unit = request['values'].get('measure_unit') or ('ml' if water else 'g')
            converted = (source_unit in VOLUME) != (profile['unit'] in VOLUME)
            grams = text(values, 'water_grams', 'Khối lượng mỗi gói nước (g)', 20) if water else ''
            density = decimal(values, 'density', 'Tỷ trọng (g/ml)', 100000, blank=0)
            if (grams or density) and not converted:
                raise ValueError('Khung giá đã khớp đơn vị trên phiếu. Bỏ thông tin quy đổi và tính thử lại.')
            if grams and density:
                raise ValueError('Chỉ nhập một trong hai thông tin, số gam thực tế hoặc tỷ trọng.')
            if published_profile(request, grams, density=density, profiles=profiles) != int(profile_value):
                if water or request['values'].get('kind') == 'jelly':
                    raise ValueError('Kiểm tra định lượng và đơn vị. Khi đổi ml và g, cần tỷ trọng đã xác nhận hoặc nhập giá riêng kèm lý do.')
                raise ValueError('Định lượng hoặc dạng sản phẩm chưa khớp biểu phí. Kiểm tra quy cách hoặc nhập đơn giá riêng kèm lý do.')
            if density:
                product['density'] = describe_number(density)
            if grams:
                product['water_grams'] = re.sub(r'\s*(?:gram|gam|gr|g)$', '', grams, flags=re.IGNORECASE).replace('.', ',')
        else:
            check_labor_profile(profile, request)
    published = bool(profile and profile.get('published'))
    tariff_selling_price = bool(profiles and profiles[0].get('labor_kind', 'selling') == 'selling')
    labor_margin = (Decimal(0) if fee_only or tariff_selling_price else
                    decimal(values, 'labor_margin', 'Biên lợi nhuận gia công', Decimal('99.99'), blank=0))
    if fee_only:
        step = 1
    manual = text(values, 'manual_labor', 'Chi phí gia công riêng', DONG_INPUT_LENGTH)
    reason = text(values, 'labor_note', 'Lý do dùng chi phí riêng', 160)
    units = {'piece': request['piece_unit'] if request else 'đơn vị gia công', 'pack': product['unit'], 'lot': 'lô'}
    layers = {}
    outer_capacity = 0
    if request:
        units['package'] = request['package_unit']
        if request['net_per_sale']:
            units['net'] = request['net_unit']
        layers = {f'layer{index}': layer for index, layer in enumerate(request.get('packaging_layers', ()), 1)}
        units.update({key: layer['name'] for key, layer in layers.items()})
        outer = request['values'].get('outer_quantity', '')
        if outer:
            outer_capacity = int(outer.replace('.', ''))
            units['outer'] = request['values']['outer_packaging']
    basis = text(values, 'labor_basis', 'Đơn vị tính giá gia công', 10) or 'piece'
    if basis not in units:
        raise ValueError('Chọn đơn vị gia công phù hợp với quy cách.')
    if profile and basis != 'piece':
        raise ValueError('Bảng giá đã nạp áp dụng theo đơn vị gia công của sản phẩm. Chọn chi phí riêng để dùng đơn vị khác.')
    mold = request['mold'] if request and not fee_only else ''
    mold_note = text(values, 'mold_note', 'Xác nhận khuôn hoặc thời gian chuẩn bị', 160, required=bool(mold))
    mold_amount = text(values, 'mold_fee', 'Phí khuôn một lần gồm VAT', DONG_INPUT_LENGTH, required=mold == 'fee')
    mold_fee = dong_amount(mold_amount, 'Phí khuôn một lần gồm VAT', zero=True) if mold and mold_amount else 0
    blister = bool(request and request.get('package_unit') == 'vỉ')
    components = [] if fee_only else [
        item_spec(item, materials, blister=blister, quantities=[q for q, _ in options]) for item in values['components']]
    labor_costs = {}
    lot_options = {int(o['quantity']): o for o in values.get('quantity_options', ())}
    if tariff_selling_price or fee_only:
        for option in values.get('quantity_options', ()):
            raw = text(option, 'labor_cost_total', 'Giá vốn gia công cả lô', 20)
            if raw:
                if re.fullmatch(r'[1-9][0-9]{0,2}(?:\.[0-9]{3})+', raw):
                    raw = raw.replace('.', '')
                if not re.fullmatch(r'[1-9][0-9]{0,14}', raw):
                    raise ValueError('Giá vốn gia công cả lô phải là số đồng nguyên dương hoặc để trống.')
                labor_costs[int(option['quantity'])] = int(raw)
    if issue := formula_check(request, components, pack_size):
        product['formula_warning'] = issue
    if request and request['values'].get('kind') == 'powder' and components:
        product['powder_review'] = True
    if any(item['basis'] not in units for item in components):
        raise ValueError('Chọn cơ sở tính vật tư phù hợp với quy cách.')
    tiers = []
    for quantity, customer_note in options:
        produced = pack_size * quantity
        counts = {'piece': produced, 'pack': quantity, 'lot': 1}
        if request:
            counts['package'] = quantity * request['package_size']
            counts.update({key: quantity * layer['per_sale'] for key, layer in layers.items()})
            if outer_capacity:
                counts['outer'] = (quantity + outer_capacity - 1) // outer_capacity
            if 'net' in units:
                counts['net'] = Decimal(request['net_per_sale']) * quantity
        labor_quantity = counts[basis]
        option = lot_options.get(quantity, {})
        override = text(option, 'labor_rate', 'Đơn giá gia công riêng của lô', DONG_INPUT_LENGTH)
        lot_reason = text(option, 'labor_reason', 'Lý do điều chỉnh giá gia công', 160)
        if override and not lot_reason:
            raise ValueError(f'Lô {money(quantity)} · Ghi lý do áp dụng đơn giá gia công riêng.')
        applicable = profile
        if not override and published and labor_quantity < profile['tiers'][0][0] and (not manual or not reason):
            minimum = profile['tiers'][0][0]
            raise ValueError(f'Sản lượng {money(labor_quantity)} {units[basis]} dưới mốc thấp nhất '
                             f'{money(minimum)} {units[basis]}. Nhập đơn giá riêng và lý do cho lô này.')
        if not override and published and labor_quantity not in dict(profile['tiers']) and values.get('tier_rule') != 'floor':
            if not manual or not reason:
                raise ValueError(f'Sản lượng {labor_quantity} {units[basis]} nằm ngoài mốc niêm yết. Xác nhận dùng mốc thấp hơn hoặc nhập đơn giá riêng kèm lý do.')
            applicable = None
        if override:
            cut, fee = labor_rate(None, labor_quantity, override, lot_reason)
        else:
            cut, fee = labor_rate(applicable, labor_quantity, manual, reason)
        base_amount = Decimal(fee) * labor_quantity
        labor_sell = base_amount * 100 / (100 - labor_margin)
        labor_cost = base_amount
        labor_details = {}
        if request and quantity not in request.get('quantities', [quantity]):
            labor_details['khvt'] = True
        if override:
            labor_details['lot_rate'] = True
        if tariff_selling_price or fee_only:
            # KHVT's lot fee establishes a new selling basis. Only a later director
            # adjustment freezes costs. Older snapshots used tariff_rate as the basis.
            if override:
                standard = next((rate for lower, rate in reversed((profile or {}).get('tiers', ()))
                                 if labor_quantity == lower or (labor_quantity > lower and
                                    (not published or values.get('tier_rule') == 'floor'))), None)
                if standard is None and manual:
                    standard = dong_amount(manual, 'Đơn giá gia công chung')
                if standard:
                    labor_details['reference_rate'] = standard
            labor_details['labor_sale'] = rounded(labor_sell)
            if quantity in labor_costs:
                labor_cost = Decimal(labor_costs[quantity])
                labor_details['labor_cost_total'] = labor_costs[quantity]
            else:
                labor_cost = Decimal(rounded(base_amount * (100 - TARIFF_MARGIN) / 100))
                labor_details['estimated_labor_cost'] = int(labor_cost)
        lines = []
        for item in components:
            if item['film_lots']:
                amount = item['film_lots'][quantity]
                item = item | dict(amount=amount, usage_amount=amount)
            tier_price = item['tier_prices'].get(quantity)
            priced = item | {'price': item['price'] if tier_price is None else tier_price,
                             'purchase_target': item['tier_purchases'].get(quantity),
                             'stored': decisions.get(quantity,{}).get(item['kind'] + '_moq') == 'stored'}
            line, sell, excess = item_cost(priced, counts, margins[item['kind']])
            if tier_price is not None and item['price'] is not None:
                line['base_rate'] = item['price']
            if item['film']:
                line['film'] = dict(amount=describe_number(item['usage_amount']), unit=item['usage_unit'],
                                    per=item['per'], count=describe_number(Decimal(counts[item['basis']])),
                                    basis=units[item['basis']], blisters=counts['package'],
                                    per_sale=request['package_size'], by_lot=bool(item['film_lots']))
            lines.append((line, sell, excess))
        used_cost = sum(line['cost'] for line, _, _ in lines)
        amounts = price_amounts(quantity, vat, step, labor_sell, lines, fees, mold_fee, decisions.get(quantity, {}),
                                values.get('review_moq') is True, values.get('charge_moq') is True)
        if max(amounts['total'], used_cost + labor_cost, sum(line['balance_cost'] for line, _, _ in lines)) > MAX_MONEY:
            raise ValueError('Thành tiền vượt giới hạn. Kiểm tra đơn vị, đơn giá hoặc sản lượng.')
        tiers.append(dict(quantity=quantity, produced=produced, breakpoint=cut, rate=fee, labor_cost=rounded(labor_cost),
                          labor_quantity=describe_number(Decimal(labor_quantity)), labor_unit=units[basis],
                          cost=rounded(used_cost + labor_cost), mold_fee=mold_fee, customer_note=customer_note, lines=[line for line, _, _ in lines],
                          labor_note=lot_reason if override else reason if cut is None else '') | amounts
                     | ({'additional_fees': fees} if fees else {})
                     | labor_details)
        if use_on:
            tiers[-1]['use_on'] = use_on
    product['fixed_labor'] = tariff_selling_price or fee_only
    return product | dict(quote_mode=mode, tiers=tiers, vat=describe_number(vat), labor_form=profile['form'] if profile else '',
                          labor_pack=profile['pack'] if profile else '', pack_size=pack_size,
                          material_markup=describe_number(margins['material']),
                          packaging_markup=describe_number(margins['packaging']), labor_margin=describe_number(labor_margin),
                          rounding=step, mold_note=mold_note if mold else '',
                          rd_confirmation=text(values, 'rd_confirmation', 'Tham chiếu xác nhận R&D', 160),
                          warehouse_confirmation=text(values, 'warehouse_confirmation', 'Tham chiếu xác nhận tồn Kho', 160),
                          labor_only_reason=text(values, 'labor_only_reason', 'Lý do chỉ báo phí gia công', 160))


def validate_request_materials(product, request, materials=None):
    requested = request['values'].get('material_requests', ())
    if not requested:
        return
    linked = {}
    for item in product['components']:
        line = text(item, 'request_line', 'Dòng vật tư từ Kinh doanh', 3)
        if line:
            if line in linked or not re.fullmatch(r'[1-9][0-9]?', line) or int(line) > len(requested):
                raise ValueError('Mỗi dòng vật tư từ Kinh doanh chỉ được liên kết một lần.')
            linked[line] = item
    decisions = product.get('request_materials', [])
    if not isinstance(decisions, list) or len(decisions) > len(requested):
        raise ValueError('Kiểm tra phần đối chiếu vật tư từ Kinh doanh.')
    omitted = set()
    for record in decisions:
        if not isinstance(record, dict):
            raise ValueError('Kiểm tra phần đối chiếu vật tư từ Kinh doanh.')
        line = text(record, 'line', 'Dòng vật tư từ Kinh doanh', 3)
        if text(record, 'decision', 'Quyết định', 8) == 'omit':
            text(record, 'reason', 'Lý do bỏ vật tư', 160, required=True)
            if line in omitted or line in linked or not re.fullmatch(r'[1-9][0-9]?', line) or int(line) > len(requested):
                raise ValueError('Kiểm tra dòng vật tư đã bỏ hoặc đang liên kết.')
            omitted.add(line)
    for index, row in enumerate(requested, 1):
        line = str(index)
        if line in omitted:
            continue
        label = row['label']
        item = linked.get(line)
        if not item:
            raise ValueError(f'Đối chiếu vật tư từ Kinh doanh: {label}. Liên kết vật tư hoặc ghi lý do bỏ.')
        material_id = item.get('material', '')
        expected = row.get('material_id')
        if expected and (materials is None or expected in materials) and material_id != expected:
            raise ValueError(f'{label}: mã vật tư đã liên kết khác phiếu Kinh doanh. Yêu cầu điều chỉnh phiếu hoặc ghi rõ lý do bỏ.')
        if materials and row.get('kind') and materials.get(material_id, {}).get('kind') != row['kind']:
            raise ValueError(f'{label}: nhóm vật tư chưa khớp phiếu Kinh doanh.')
        supply = text(item, 'supply', 'Bên cấp vật tư đã xác nhận', 12, required=True)
        original = row.get('supplier', '')
        if original in SUPPLY_OPTIONS and supply != original:
            text(item, 'supply_reason', 'Lý do thay đổi bên cấp vật tư', 160, required=True)


def costing_rows(requested, products, *, strict=False):
    from quotation_products import cost_rows

    original = {product.get('intake_line'): product for product in products if isinstance(product.get('intake_line'), str)}
    prepared = cost_rows(requested, products, strict=strict)
    for product in prepared:
        try:
            raw = original.get(product['intake_line'], {})
            if 'quantity_options' not in raw:
                continue
            quantity_options(raw)
            decisions = moq_decisions(raw)
            for item in raw['quantity_options']:
                for key, limit in (('labor_rate', DONG_INPUT_LENGTH), ('labor_reason', 160)):
                    if item.get(key):
                        decisions.setdefault(int(item['quantity']), {})[key] = text(item, key, 'Gia công riêng', limit)
                if item.get('labor_cost_total'):
                    decisions.setdefault(int(item['quantity']), {})['labor_cost_total'] = text(item, 'labor_cost_total', 'Giá vốn gia công cả lô', 20)
                if item.get('note_en'):
                    decisions.setdefault(int(item['quantity']), {})['note_en'] = text(item, 'note_en', 'Ghi chú mức bằng tiếng Anh', 240)
        except ValueError:
            if strict:
                raise
            # An unfinished extra tier must not discard the other rates and notes on reload.
            options = raw.get('quantity_options', [])
            if isinstance(options, list) and all(isinstance(o, dict) and isinstance(o.get('quantity'), str) for o in options):
                by_size = {o['quantity']: o for o in options if not o.get('khvt')}
                required = [by_size.get(o['quantity'], o) for o in product['quantity_options'] if not o.get('khvt')]
                product['quantity_options'] = (required + [o for o in options if o.get('khvt')])[:MAX_QUANTITY_LEVELS]
            continue
        for option in product['quantity_options']:
            option.update(decisions.get(int(option['quantity']), {}))
    return prepared


def estimate(db, quote, payload, *, final=False):
    from quote_intake import load

    values = parse(payload)
    book_id = text(values, 'book', 'Phiên bản bảng giá', 18)
    books = rate_books(db)
    book = books.get(book_id)
    if book_id and not book:
        raise ValueError('Chọn phiên bản bảng giá gia công đã nạp.')
    materials = material_choices(db, quote['customer_id'])
    intake = load(db, quote['id'], quote['version']) or {}
    customer = db.execute('SELECT name,address FROM customers WHERE id=?', (quote['customer_id'],)).fetchone()
    result = calculate_estimate(values, book, materials, intake, customer, final=final)
    customer_materials.check_snapshot(db, quote['customer_id'], result['products'])
    return result


def calculate_estimate(values, book, materials, intake, customer, *, final):
    """Price a request from the supplied catalog and customer, without database writes."""
    requested = intake.get('products')
    mode = values.get('quote_mode', intake.get('inputs', {}).get('intake_quote_mode', ''))
    if mode not in ('', *MODES):
        raise ValueError('Chọn phạm vi báo giá.')
    if mode:
        values['quote_mode'] = mode
    if requested:
        values['products'] = costing_rows(requested, values['products'], strict=True)
    if final and mode == 'full' and any(not product['components'] for product in values['products']):
        raise ValueError('Báo giá thành phẩm cần có dòng vật tư. Nếu chỉ báo công, chọn Chỉ báo phí gia công.')
    if requested and final and mode != 'fee':
        for product, request in zip(values['products'], requested):
            validate_request_materials(product, request, materials)
            if (product.get('review_moq') is True and not product['components']
                    and not request['values'].get('material_requests')):
                text(product, 'labor_only_reason', 'Lý do chỉ báo phí gia công', 160, required=True)
    profiles = book['profiles'] if book else []
    products = [product_quote(product | {'quote_mode': mode}, profiles, materials, requested[index] if requested else None)
                for index, product in enumerate(values['products'])]
    if final:
        for position, product in enumerate(products, 1):
            if product.get('formula_warning') and not product['rd_confirmation']:
                raise ValueError(f'Sản phẩm {position} · {product["formula_warning"]}')
    name, address = customer
    snapshot = dict(inputs=values, quote_mode=mode, products=products, customer=name, address=address,
                terms=text(values, 'terms', 'Điều khoản báo giá', 1200),
                labor_source=f'{book["filename"]} · {book["sheet"]}' if book else '')
    language = values.get('letter_language', intake.get('inputs', {}).get('intake_letter_language') or 'vi')
    if not isinstance(language, str) or language not in LETTER_LANGUAGES:
        raise ValueError('Chọn ngôn ngữ thư báo giá hợp lệ.')
    if language != 'vi':
        snapshot['letter_language'] = language
        snapshot['terms_en'] = text(values, 'terms_en', 'Điều khoản tiếng Anh', 1200)
        snapshot['lead_time_en'] = text(values, 'lead_time_en', 'Thời gian giao bằng tiếng Anh', 160)
        for product, raw in zip(products, values['products']):
            for key, limit in (('name_en', 160), ('specification_en', 600), ('unit_en', 24), ('customer_note_en', 320)):
                product[key] = text(raw, key, 'Nội dung tiếng Anh của sản phẩm', limit)
            notes = {int(item['quantity']): text(item, 'note_en', 'Ghi chú mức bằng tiếng Anh', 240)
                     for item in raw.get('quantity_options', ())}
            for tier in product['tiers']:
                tier['customer_note_en'] = notes.get(tier['quantity'], '')
    verify_estimate_amounts(snapshot)
    return snapshot


def snapshot_text(snapshot):
    return json.dumps(snapshot, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def estimate_digest(snapshot, valid_until, lead_time):
    return hashlib.sha256(snapshot_text([snapshot, valid_until, lead_time]).encode('utf-8')).hexdigest()


def get_estimate(db, identity, version):
    row = db.execute('SELECT snapshot FROM quotation_cost_estimates WHERE quotation_id=? AND version=?',
                     (identity, version)).fetchone()
    return json.loads(row[0]) if row else None


def draft_token(db, quote, actor):
    row = db.execute("""SELECT snapshot FROM quotation_cost_previews
        WHERE quotation_id=? AND version=? AND actor=?""", (quote['id'], quote['version'], actor)).fetchone()
    return json.loads(row[0]).get('draft_token', '') if row else ''


def save_partial(db, quote, actor, fields):
    """Allow incomplete prices and quantities, but only store a structurally usable editor payload."""
    inputs = parse(fields.get('calculation', ''))
    for product in inputs['products']:
        if not isinstance(product.get('intake_line', ''), str):
            raise ValueError('Kiểm tra dòng sản phẩm.')
        for key in ('quantity_options', 'request_materials', 'additional_fees'):
            rows = product.get(key, [])
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise ValueError('Kiểm tra dữ liệu của sản phẩm.')
        if (len(product.get('quantity_options', [])) > MAX_QUANTITY_LEVELS
                or any(not isinstance(o.get('quantity'), str) for o in product.get('quantity_options', []))):
            raise ValueError('Kiểm tra các mức sản lượng.')
        for line in product['components']:
            if (not isinstance(line.get('material'), str)
                    or any(not isinstance(line.get(k, {}), dict) for k in ('tier_prices', 'tier_purchases', 'film_lots'))):
                raise ValueError('Kiểm tra mã và giá vật tư.')
    return save_preview(db, quote, actor, dict(inputs=inputs, partial=True), fields)


def save_preview(db, quote, actor, snapshot, fields):
    """Keep the latest private worksheet separate from submitted prices and approval PDFs."""
    controls = ('finance_reviewer', 'result_recipient', 'lead_time', 'valid_until', 'cost_view', 'clarify_note')
    values = {key: fields.get(key, '').strip() for key in controls}
    token = hashlib.sha256(snapshot_text([fields.get('calculation', ''), values]).encode()).hexdigest()
    draft = snapshot | {'draft_fields': values, 'draft_token': token}
    with db:
        db.execute('BEGIN IMMEDIATE')
        if 'draft_token' in fields and draft_token(db, quote, actor) not in (fields['draft_token'], token):
            raise ValueError('Bản nháp đã được sửa ở cửa sổ khác. Mở lại báo giá trước khi tiếp tục.')
        saved = db.execute("""INSERT INTO quotation_cost_previews(quotation_id,version,actor,revision,snapshot)
            SELECT q.id,q.version,?,t.revision,? FROM quotations q JOIN workplace_tasks t ON t.id=q.id
            WHERE q.id=? AND q.version=? AND t.revision=?
            ON CONFLICT(quotation_id,version,actor) DO UPDATE SET
                snapshot=excluded.snapshot, revision=excluded.revision, updated_at=CURRENT_TIMESTAMP""",
            (actor, snapshot_text(draft), quote['id'], quote['version'], quote['revision']))
        if not saved.rowcount:
            raise ValueError('Yêu cầu vừa thay đổi. Mở lại bảng giá để tính thử.')
    return token


def previous_calculation(db, quote, actor):
    """Only use the same quotation. Submitted versions take priority over tentative calculations."""
    identity, version = quote['id'], quote['version']
    row = db.execute("""SELECT snapshot, strftime('%d/%m/%Y · %H:%M', updated_at, '+7 hours')
        FROM quotation_cost_previews WHERE quotation_id=? AND version=? AND actor=?""",
        (identity, version, actor)).fetchone()
    if row:
        return version, json.loads(row[0]) | {'saved_local': row[1]}, True
    row = db.execute("""SELECT version, snapshot, 0 AS draft FROM quotation_cost_estimates
        WHERE quotation_id=? AND version<=?
        UNION ALL SELECT version,snapshot,1 FROM quotation_cost_previews
        WHERE quotation_id=? AND version<? AND actor=?
        ORDER BY version DESC, draft LIMIT 1""", (identity, version, identity, version, actor)).fetchone()
    return (row[0], json.loads(row[1]), bool(row[2])) if row else (None, None, False)


def product_key(item):
    # A revision can reorder lines. Never identify a recipe by position alone.
    values = item['values']
    attributes = {k: v for k, v in values.items() if v and k not in
                  ('lot', 'alternatives', 'measure_unit', 'services', 'target_price', 'pending_evidence')}
    return item['specification'], item['unit'], item['pack_size'], snapshot_text(attributes)


def document_changes(old, new):
    from quotation_briefs import DOCUMENT_FIELDS

    changes = []
    for key, label in DOCUMENT_FIELDS.items():
        before, after = (p['values'].get(key) for p in (old, new))
        if not before and not after:
            continue
        first, second = (p.get('document_digests', {}).get(key) for p in (old, new))
        if before and after and (not first or not second):
            changes.append(label + ' chưa đối chiếu được nội dung')
        elif first != second or before != after:
            changes.append(label + (' đã đổi' if before and after else ' đã bỏ' if before else ' mới'))
    return changes


def prior_recipes(db, quote, actor, intake):
    """Expose only this preparer's earlier draft or a submitted version of this quotation."""
    if quote['version'] <= 1 or not (intake or {}).get('products'):
        return []
    from quote_intake import load
    version, saved, _ = previous_calculation(db, dict(quote) | {'version': quote['version'] - 1}, actor)
    if not saved:
        return []
    prior = (load(db, quote['id'], version) or {}).get('products', [])
    recipes = []
    for row in saved['inputs']['products']:
        line = row.get('intake_line', '')
        if not isinstance(line, str) or not re.fullmatch('[1-9][0-9]?', line) or int(line) > len(prior):
            continue
        old = prior[int(line) - 1]
        # A changed specification requires explicit selection. Never copy an allocation,
        # an approval, quantity-tier overrides or links to the old Sales request.
        components = [{k: v for k, v in c.items() if k not in (
            'request_line', 'paid_lots', 'paid_skip', 'available', 'customer_quantity',
            'tier_prices', 'tier_purchases', 'film_lots')} for c in row['components']]
        if components:
            recipes.append(dict(label=f'V{version} · {line}. {old["name"]} · {old["specification"]}',
                                components=components))
    return recipes


def reuse_inputs(previous, old_intake, intake):
    old = (old_intake or {}).get('products', [])
    current = (intake or {}).get('products', [])
    if not old or not current:
        return None, []
    inputs = previous['inputs']
    original = {p.get('intake_line'): p for p in inputs['products']}
    old_keys = [product_key(p) for p in old]
    new_keys = [product_key(p) for p in current]
    reused = []
    for number, key in enumerate(new_keys, 1):
        if old_keys.count(key) != 1 or new_keys.count(key) != 1:
            continue
        prior_index = old_keys.index(key)
        row = original.get(str(prior_index + 1))
        if not row:
            continue
        product = current[number - 1]
        if document_changes(old[prior_index], product):
            continue
        quantities = {str(n) for n in product['quantities']}
        for option in row.get('quantity_options', ()):
            if option.get('khvt') and option.get('quantity') and len(quantities) < MAX_QUANTITY_LEVELS:
                quantities.add(option['quantity'])
        components = []
        for component in row['components']:
            copy = component.copy()
            for field in ('tier_prices', 'tier_purchases', 'film_lots'):
                if isinstance(copy.get(field), dict):
                    copy[field] = {n: v for n, v in copy[field].items() if n in quantities}
            # An allocation or a paid lot may have been consumed since the prior quote.
            for field in ('paid_lots', 'paid_skip', 'available', 'customer_quantity'):
                copy.pop(field, None)
            components.append(copy)
        copied = row | dict(intake_line=str(number), components=components, warehouse_confirmation='')
        copied.pop('use_on', None)
        if old[prior_index]['values'].get('services') != product['values'].get('services'):
            copied.pop('additional_fees', None)
        reused.append(copied)
    if not reused:
        return None, []
    common = intake['inputs']
    language = common.get('intake_letter_language') or inputs.get('letter_language', 'vi')
    mode = common.get('intake_quote_mode') or previous.get('quote_mode') or 'full'
    initial = dict(book=inputs.get('book', ''), products=reused, quote_mode=mode, letter_language=language)
    if len(reused) == len(current) == len(old):
        initial.update(terms=inputs.get('terms', ''), terms_en=inputs.get('terms_en', ''))
    return initial, [p['intake_line'] for p in reused]


def validity_date(issued_on, explicit=''):
    if not explicit:
        return (issued_on + timedelta(days=DEFAULT_VALIDITY_DAYS)).isoformat()
    if date.fromisoformat(explicit) < issued_on:
        raise ValueError('Ngày hết hiệu lực phải từ ngày lập thư trở đi.')
    return explicit


def money(value):
    return f'{value:,}'.replace(',', '.')


def separate_charges(tier):
    return (tier['balance_fee'] + tier.get('mold_fee', 0) +
            sum(fee['amount'] for fee in tier.get('additional_fees', ()) if fee['state'] == 'separate'))


def labor_basis(tier):
    if 'labor_cost_total' in tier:
        return tier['labor_cost_total']
    if 'estimated_labor_cost' in tier:
        return tier['estimated_labor_cost']
    # Older fixed-fee snapshots stored the selling charge in labor_cost.
    rate = tier.get('standard_rate', tier['rate'])
    qty = Decimal(tier.get('labor_quantity', str(tier['produced'])))
    return rounded(Decimal(rate) * qty * (100 - TARIFF_MARGIN) / 100)


def tier_profit(product, tier):
    """Internal comparison only. Exclude pass-through services, mold and VAT."""
    tax_factor = Decimal(100) / (100 + Decimal(product['vat']))
    allocated = sum(fee['amount'] for fee in tier.get('additional_fees', ()) if fee['state'] == 'allocate')
    prepaid = sum(tier[key]['amount'] for key in ('material_moq','packaging_moq') if tier.get(key,{}).get('state') == 'stored')
    revenue = tier['quantity'] * tier['before_vat'] + rounded(Decimal(tier['balance_fee'] - prepaid - allocated) * tax_factor)
    # Only billable surplus belongs to this scenario. Unbilled stock remains in inventory.
    legacy_moq = bool(tier['balance_fee']) and not any(key in tier for key in ('material_moq', 'packaging_moq'))
    surplus_cost = sum(line['balance_cost'] for line in tier['lines']
                       if legacy_moq or tier.get(line['kind'] + '_moq', {}).get('state') in ('included', 'separate'))
    labor = labor_basis(tier) if product.get('fixed_labor') else tier['labor_cost']
    cost = tier['cost'] - tier['labor_cost'] + labor + surplus_cost
    profit = revenue - cost
    margin = (Decimal(profit) * 100 / revenue).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) if revenue > 0 else None
    return dict(revenue=revenue, cost=cost, profit=profit, margin=margin, surplus_cost=surplus_cost)


def amount_discrepancies(tier, vat):
    with_tax = rounded(Decimal(tier['before_vat']) * (100 + Decimal(vat)) / 100)
    total = tier['after_vat'] * tier['quantity'] + separate_charges(tier)
    for label, actual, expected in (('Đơn giá gồm VAT', tier['after_vat'], with_tax),
                                    ('Thành tiền', tier['total'], total)):
        if actual != expected:
            yield f'{label} đang là {money(actual)} đ. Số đối chiếu là {money(expected)} đ.'


def verify_estimate_amounts(snapshot):
    if not snapshot or not snapshot.get('products'):
        raise ValueError('Thiếu bảng tính của phiên bản này. Trả KHVT – Kho kiểm tra lại.')
    for product in snapshot['products']:
        for tier in product['tiers']:
            for problem in amount_discrepancies(tier, product['vat']):
                raise ValueError(f'{product["name"]} · {money(tier["quantity"])} {product["unit"]}. '
                                 f'{problem} KHVT – Kho cần tính lại phương án này.')


def review_points(product, expiry):
    """Group identical findings across quantities within this product."""
    points = {}
    earlier = None
    for tier in sorted(product['tiers'], key=lambda item: item['quantity']):
        quantity = tier['quantity']
        notes = list(amount_discrepancies(tier, product['vat']))
        if tier_profit(product, tier)['profit'] < 0:
            notes.append('Phương án đang lỗ theo giá vốn đã nhập. Kiểm tra giá bán và chi phí trước khi trình.')
        if product.get('formula_warning'):
            notes.append(product['formula_warning'])
        if product.get('powder_review'):
            notes.append('Đối chiếu tỷ lệ hao hụt theo cỡ lô bột và lượng thử R&D. Chỉ tính phần đã nhập.')
        for line in tier['lines']:
            material = f'{line["code"]} · {line["name"]}'
            film = line.get('film')
            if film and not film['by_lot'] and film['basis'] != 'viên':
                notes.append(f'{material} đang tính theo {film["basis"]}. Nếu định mức tính trên mỗi viên, hãy chọn Viên.')
            if line.get('pending_stock_check'):
                notes.append(f'{material} có số dư khách đã trả chưa khớp lô thực tế. Kho cần đối chiếu trước khi cấp.')
            if line['supplied']:
                continue
            if line.get('price_source') == 'supplier_estimate':
                notes.append(f'{material} dùng giá tạm từ NCC. Xác nhận lại đơn giá trước khi đặt mua.')
            if line['rate'] == 0:
                notes.append(f'{material} có giá vốn 0 đ. Kiểm tra đơn giá phần Life Gift cấp.')
            end = line.get('price_valid_until', '')
            if end and end < expiry:
                notes.append(f'{material} có giá vốn đến {date.fromisoformat(end):%d/%m/%Y}, '
                             f'sớm hơn hạn thư {date.fromisoformat(expiry):%d/%m/%Y}. Kiểm tra lại giá với nhà cung cấp.')
        for key, label in (('material_moq', 'nguyên liệu'), ('packaging_moq', 'bao bì')):
            decision = tier.get(key, {})
            if decision.get('state') == 'pending':
                notes.append(f'Chưa chốt cách tính phần mua dư {label}. Kiểm tra điều kiện MOQ.')
        for fee in tier.get('additional_fees', ()):
            if fee['state'] == 'pending':
                notes.append(f'Chi phí {fee["label"].lower()} đang chờ xác nhận. Kiểm tra điều kiện ghi trên thư.')
        if earlier and tier['total'] < earlier['total']:
            notes.append(f'Tổng tiền lô {money(quantity)} {product["unit"]} thấp hơn lô '
                         f'{money(earlier["quantity"])} {product["unit"]}. Đối chiếu giá theo lô, phí mua dư và biên lãi.')
        if earlier and tier['before_vat'] > earlier['before_vat']:
            notes.append(f'Đơn giá trước VAT tăng từ {money(earlier["before_vat"])} đ ở mức '
                         f'{money(earlier["quantity"])} {product["unit"]} lên {money(tier["before_vat"])} đ. '
                         'Đối chiếu mốc gia công và các khoản đã phân bổ.')
        for note in dict.fromkeys(notes):
            points.setdefault(note, []).append(quantity)
        earlier = tier
    return points


def sale_summary(snapshot):
    return '\n'.join(f'{item["name"]} · {money(tier["quantity"])} {item["unit"]} · {money(tier["after_vat"])} đ/{item["unit"]} gồm VAT'
                     for item in snapshot['products'] for tier in item['tiers'] if not tier.get('omit'))
