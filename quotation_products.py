import json
import re
from datetime import date
from decimal import Decimal

import quotation_briefs
from quotation_briefs import QuoteFieldError, checked_field
import quotation_costing as costing
from quotation_tariff import MEASURES, UNIT_SCALES


MAX_INPUT = 160000
LOT_INPUT_LENGTH = 13
ALTERNATIVES_INPUT_LENGTH = 240
MAX_PACKAGING_LAYERS = 3
PACKAGING_LAYER_NAME_LIMIT = 60
QUANTITY_LIST_HINT = 'Để trống nếu chỉ báo lô đầu. Ví dụ nhập 5.000; 7.000.'
# A compact comma is a separator only between dot-grouped quantities. Keep 3,5 invalid.
QUANTITY_SEPARATOR = re.compile(r'\s*;\s*|\s*,\s+|\s+,\s*|(?<=\.[0-9]{3}),(?=[0-9]{1,3}\.[0-9]{3})|\s+')
MEASURE_SUFFIXES = {'g': r'(?:gram|gam|gr|g)', 'ml': 'ml', 'mg': 'mg', 'lít': r'(?:lít|lit|l)'}
PACKAGES = {'sachet': 'gói', 'pouch': 'túi', 'jar': 'hũ', 'bottle': 'lọ', 'blister': 'vỉ', 'filter': 'túi lọc',
            'piece': 'viên', 'flask': 'chai'}
FORMS = {
    'jelly': ('Thạch đóng gói', ('sachet',), 'g'),
    'water': ('Gói nước', ('sachet',), 'ml'),
    'drink': ('Nước đóng chai', ('flask',), 'ml'),
    'syrup': ('Siro', ('flask',), 'ml'),
    'tea': ('Trà túi lọc', ('filter',), 'g'),
    'granules': ('Cốm', ('sachet', 'pouch', 'jar'), 'g'),
    'powder': ('Bột', ('sachet', 'pouch', 'jar'), 'g'),
    'capsule': ('Viên nang cứng', ('bottle', 'blister', 'piece'), ''),
    'tablet': ('Viên nén', ('bottle', 'blister', 'piece'), ''),
}
SUPPLY = {'life-gift': 'Life Gift cấp', 'customer': 'Khách cấp', 'mixed': 'Hai bên phối hợp', 'pending': 'Chờ xác nhận'}
SCOPES = {'full': 'Sản xuất và đóng gói', 'pack': 'Chỉ đóng gói'}
COATINGS = {'plain': 'Không bao phim', 'film': 'Bao phim', 'pending': 'Chờ xác nhận'}
TEA_EXTRAS = {'thread': 'Dây', 'tag': 'Tem', 'wrapper': 'Bao ngoài từng túi'}
CAPSULES = ('0', '00', '1')
SHAPES = ('Tròn', 'Oval', 'Khác', 'Chờ xác nhận')
STRIPS = ('5', '10')
CAPSULE_BLISTER_OPTIONS = {count: f'Khuôn sẵn PVC/Alu · {count} viên/vỉ' for count in STRIPS} | {
    'custom': 'Quy cách khác · cần báo phí khuôn',
}
PRESETS = {
    'jelly': dict(label='Thạch · dạng gói', kind='jelly', package='sachet'),
    'water': dict(label='Nước · đóng gói', kind='water', package='sachet'),
    'drink': dict(label='Nước · đóng chai', kind='drink', package='flask'),
    'syrup': dict(label='Siro · đóng chai', kind='syrup', package='flask'),
    'tea': dict(label='Trà · túi lọc', kind='tea', package='filter'),
    'granules': dict(label='Cốm · đóng gói', kind='granules', package='sachet'),
    'powder': dict(label='Bột · đóng gói', kind='powder', package='sachet'),
    'powder-pouch': dict(label='Bột · đóng túi', kind='powder', package='pouch'),
    'capsule': dict(label='Viên nang cứng · đóng lọ', kind='capsule', package='bottle'),
    'capsule-blister': dict(label='Viên nang cứng · ép vỉ', kind='capsule', package='blister'),
    'tablet': dict(label='Viên nén · đóng lọ', kind='tablet', package='bottle'),
    'tablet-blister': dict(label='Viên nén · ép vỉ', kind='tablet', package='blister'),
}
PRESET_FIELDS = ('kind', 'package', 'sale', 'net', 'measure_unit', 'per_pack', 'per_box', 'blisters_box', 'tablets_box',
                 'capsule', 'shape', 'coating', 'strip', 'extras', 'pill_mg', 'outer_packaging', 'outer_quantity',
                 'packaging_layers', 'direct_per_layer')


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS quotation_packaging_presets (
        id INTEGER PRIMARY KEY, label TEXT NOT NULL UNIQUE, data TEXT NOT NULL,
        actor TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")


def presets(db):
    stored = {}
    for identity, label, raw in db.execute('SELECT id,label,data FROM quotation_packaging_presets ORDER BY label,id'):
        data = json.loads(raw)
        stored[f'saved-{identity}'] = {'packaging_layers': [], 'direct_per_layer': ''} | {
            key: data[key] for key in PRESET_FIELDS if key in data
        } | {'label': label}
    return PRESETS | stored


def preset_sources(db):
    return db.execute('''SELECT i.quotation_id,i.version,i.data FROM quotation_intakes i
        JOIN quotations q ON q.id=i.quotation_id AND q.version=i.version
        JOIN quotation_signatures s ON s.quotation_id=i.quotation_id AND s.version=i.version
        WHERE q.state IN ('final_approved','sent') ORDER BY q.id DESC LIMIT 30''')


def save_preset(db, actor, fields):
    source = costing.text(fields, 'source', 'Dòng quy cách đã duyệt', 42, required=True).split('/')
    if len(source) != 3:
        raise ValueError('Chọn một dòng quy cách đã duyệt.')
    identity, version, ordinal = (costing.whole(value, 'Dòng quy cách đã duyệt', 999_999_999_999_999_999) for value in source)
    label = costing.text(fields, 'label', 'Tên mẫu quy cách', 100, required=True)
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('''SELECT i.data FROM quotation_intakes i
            JOIN quotations q ON q.id=i.quotation_id AND q.version=i.version
            JOIN quotation_signatures s ON s.quotation_id=i.quotation_id AND s.version=i.version
            WHERE i.quotation_id=? AND i.version=? AND q.state IN ('final_approved','sent')''', (identity, version)).fetchone()
        products = json.loads(row[0]).get('products', []) if row else []
        if ordinal > len(products):
            raise ValueError('Chọn một dòng quy cách đã duyệt.')
        values = products[ordinal - 1]['values']
        data = {key: values[key] for key in PRESET_FIELDS if key in values}
        db.execute('''INSERT INTO quotation_packaging_presets(label,data,actor) VALUES (?,?,?)
            ON CONFLICT(label) DO UPDATE SET data=excluded.data,actor=excluded.actor,updated_at=CURRENT_TIMESTAMP''',
                   (label, json.dumps(data, ensure_ascii=False), actor))


def choice(values, key, label, options, default=''):
    value = checked_field(key, costing.text, values, key, label, 24) or default
    if value not in options:
        raise QuoteFieldError(key, f'Chọn {label.lower()} hợp lệ.')
    return value


def quantity(value, label, max_value=1_000_000):
    if re.fullmatch(r'[1-9][0-9]{0,2}(?:\.[0-9]{3})+', value):
        value = value.replace('.', '')
    return costing.whole(value, label, max_value)


def requested_quantities(lot, alternatives, unit, *, lot_field='lot', alternatives_field='alternatives'):
    maximum = 1_000_000_000
    quantities = [checked_field(lot_field, quantity, lot, 'Số lượng lô đầu', maximum)]
    if unit and unit[0].isalpha():
        suffix = r'\s+'.join(re.escape(word) for word in unit.split())
        alternatives = re.sub(rf'(?<=[0-9])\s*{suffix}(?=$|[\s,;])', ' ', alternatives, flags=re.IGNORECASE)
    for value in filter(None, QUANTITY_SEPARATOR.split(alternatives)):
        try:
            quantities.append(quantity(value, 'Mức số lượng báo thêm', maximum))
        except ValueError as error:
            raise QuoteFieldError(alternatives_field,
                                  f'Ô Mức số lượng báo thêm không nhận “{value}”. Nhập các số nguyên dương, '
                                  f'cách nhau bằng khoảng trắng hoặc dấu chấm phẩy. {QUANTITY_LIST_HINT}') from error
    quantities = list(dict.fromkeys(quantities))
    limit = costing.MAX_QUANTITY_LEVELS
    if len(quantities) > limit:
        raise QuoteFieldError(alternatives_field,
                              f'Có {len(quantities)} mức số lượng khác nhau. Hỗ trợ tối đa {limit} mức gồm cả lô đầu. '
                              f'Giữ tối đa {limit - 1} mức ở ô Mức số lượng báo thêm.')
    return quantities


def measurement(value, unit, label):
    number = re.sub(r'\s*' + MEASURE_SUFFIXES[unit] + r'$', '', value, flags=re.IGNORECASE)
    return costing.decimal({'value': number}, 'value', label, 1_000_000)


def packaging_layer_rows(product):
    layers = product.get('packaging_layers', [])
    if not isinstance(layers, list) or any(not isinstance(layer, dict) for layer in layers):
        raise QuoteFieldError('packaging_layers', 'Kiểm tra các lớp bao bì trung gian.')
    if len(layers) > MAX_PACKAGING_LAYERS:
        raise QuoteFieldError('packaging_layers', f'Nhập tối đa {MAX_PACKAGING_LAYERS} lớp bao bì trung gian.')
    return layers


def packaging_layers(product, sale):
    rows = packaging_layer_rows(product)
    if rows and sale != 'box':
        raise QuoteFieldError('sale', 'Chọn đơn vị bán Hộp để sử dụng bao bì trung gian.')
    layers = []
    per_sale = 1
    parent = 'hộp'
    for ordinal, row in enumerate(rows, 1):
        field = f'packaging_layers.{ordinal}'
        name = checked_field(f'{field}.name', costing.text, row, 'name', f'Tên bao bì lớp {ordinal}',
                             PACKAGING_LAYER_NAME_LIMIT, required=True)
        label = f'Số {name}/{parent}'
        value = checked_field(f'{field}.per_parent', costing.text, row, 'per_parent', label, 7)
        per_parent = checked_field(f'{field}.per_parent', quantity, value, label, 1_000_000 // per_sale)
        per_sale *= per_parent
        layers.append(dict(name=name, per_parent=per_parent, per_sale=per_sale))
        parent = name
    return layers


def bulk_supply(values):
    amount = checked_field('bulk_amount', costing.decimal, values, 'bulk_amount',
                           'Lượng bán thành phẩm khách giao', 1_000_000_000, blank=0)
    if values['bulk_amount'] and not amount:
        raise QuoteFieldError('bulk_amount', 'Lượng bán thành phẩm khách giao phải lớn hơn 0.')
    if bool(amount) != bool(values['bulk_unit']):
        raise QuoteFieldError('bulk_unit' if amount else 'bulk_amount',
                              'Nhập cả lượng và đơn vị bán thành phẩm khách giao.')
    if values['bulk_date']:
        try:
            values['bulk_date'] = date.fromisoformat(values['bulk_date']).isoformat()
        except ValueError as error:
            raise QuoteFieldError('bulk_date', 'Ngày khách giao bán thành phẩm không hợp lệ.') from error


def convert(product):
    values = {key: checked_field(key, costing.text, product, key, label, limit) for key, label, limit in (
        ('name', 'Tên sản phẩm', 140), ('variant', 'Tên quy cách / phương án', 100),
        ('net', 'Định lượng tịnh', 20), ('pill_mg', 'Khối lượng tịnh mỗi viên', 20),
        ('per_pack', 'Số viên mỗi bao bì', 7),
        ('per_box', 'Số bao bì mỗi hộp', 7), ('blisters_box', 'Số vỉ/hộp', 7),
        ('tablets_box', 'Số viên/hộp', 7), ('lot', 'Số lượng lô đầu', LOT_INPUT_LENGTH),
        ('outer_packaging', 'Bao bì ngoài', 120), ('outer_quantity', 'Số đơn vị bán mỗi bao bì ngoài', 7),
        ('alternatives', 'Mức số lượng báo riêng', ALTERNATIVES_INPUT_LENGTH), ('supply_note', 'Vật tư khách cấp', 280),
        ('note', 'Yêu cầu riêng hoặc mã công thức', 350), ('bulk_amount', 'Lượng bán thành phẩm', 20),
        ('bulk_unit', 'Đơn vị giao bán thành phẩm', 16), ('bulk_date', 'Ngày giao bán thành phẩm', 10),
    )}
    if not values['name']:
        raise QuoteFieldError('name', 'Nhập tên sản phẩm.')
    values.update(quotation_briefs.read(product, SUPPLY))
    values['kind'] = choice(product, 'kind', 'Dạng sản phẩm', FORMS)
    label, allowed_packages, measure = FORMS[values['kind']]
    units = MEASURES[values['kind']]
    selected = choice(product, 'measure_unit', 'Đơn vị định lượng', units, units[0])
    values['measure_unit'] = selected
    values['package'] = choice(product, 'package', 'Kiểu đóng gói', allowed_packages)
    physical = PACKAGES[values['package']]
    values['sale'] = choice(product, 'sale', 'Đơn vị bán', ('box', 'pack'))
    layers = packaging_layers(product, values['sale'])
    unit = 'hộp' if values['sale'] == 'box' else physical
    values['scope'] = choice(product, 'scope', 'Phạm vi gia công', SCOPES, '' if 'scope' in product else 'full')
    values['materials'] = choice(product, 'materials', 'Bên cấp nguyên liệu', SUPPLY, 'pending')
    values['packaging'] = choice(product, 'packaging', 'Bên cấp bao bì', SUPPLY, 'pending')
    if values['scope'] == 'pack':
        bulk_supply(values)

    requested = requested_quantities(values['lot'], values['alternatives'], unit)
    values['lot'] = str(requested[0])
    values['alternatives'] = ' '.join(map(str, requested[1:]))

    parts = [label]
    if values['kind'] == 'capsule':
        values['capsule'] = choice(product, 'capsule', 'Cỡ nang', CAPSULES)
        parts[-1] += f' số {values["capsule"]}'
    elif values['kind'] == 'tablet':
        values['shape'] = choice(product, 'shape', 'Hình viên', SHAPES)
        values['coating'] = choice(product, 'coating', 'Lớp bao phim', COATINGS)
        parts.extend((values['shape'], COATINGS[values['coating']]))

    mold, count, net = '', 1, Decimal(0)
    blister = values['package'] == 'blister'
    if measure:
        net = checked_field('net', measurement, values['net'], selected, f'Định lượng tịnh ({selected})')
        if not net:
            raise QuoteFieldError('net', f'Nhập định lượng lớn hơn 0 {selected}/{physical}.')
        values['net'] = costing.describe_number(net)
        parts.append(f'{values["net"]} {selected}/{physical}')
        net *= UNIT_SCALES[selected]
    else:
        if values['package'] == 'piece':
            count = 1
        elif blister and values['kind'] == 'capsule':
            values['strip'] = choice(product, 'strip', 'Quy cách vỉ', CAPSULE_BLISTER_OPTIONS)
            if values['strip'] == 'custom':
                count = checked_field('per_pack', quantity, values['per_pack'], 'Số viên/vỉ')
                mold = 'fee'
            else:
                count, mold = int(values['strip']), 'verify'
                parts.append('PVC/Alu')
        else:
            count = checked_field('per_pack', quantity, values['per_pack'], f'Số viên/{physical}')
            mold = 'fee' if blister else ''
        if values['package'] != 'piece':
            parts.append(f'{count} viên/{physical}')
        if values['pill_mg']:
            pill_weight = checked_field('pill_mg', measurement, values['pill_mg'], selected, f'Khối lượng tịnh mỗi viên ({selected})')
            if not pill_weight:
                raise QuoteFieldError('pill_mg', f'Khối lượng tịnh mỗi viên phải lớn hơn 0 {selected}.')
            values['pill_mg'] = costing.describe_number(pill_weight)
            parts.append(f'{values["pill_mg"]} {selected}/viên')
            net = pill_weight * count * UNIT_SCALES[selected]
    if measure:
        values['pill_mg'] = ''

    pack_size = 1
    if layers:
        label = f'Số {physical}/{layers[-1]["name"]}'
        direct = checked_field('direct_per_layer', costing.text, product, 'direct_per_layer', label, 7)
        per_layer = checked_field('direct_per_layer', quantity, direct, label, 1_000_000 // layers[-1]['per_sale'])
        pack_size = layers[-1]['per_sale'] * per_layer
        values['packaging_layers'] = [dict(name=layer['name'], per_parent=str(layer['per_parent'])) for layer in layers]
        values['direct_per_layer'] = str(per_layer)
        if blister:
            values['blisters_box'], values['tablets_box'] = str(pack_size), str(pack_size * count)
        else:
            values['per_box'] = str(pack_size)
        parts.append(' × '.join(['Hộp', *(f'{layer["per_parent"]} {layer["name"]}' for layer in layers),
                                 f'{per_layer} {physical}']))
    elif values['sale'] == 'box':
        if blister:
            if values['blisters_box']:
                pack_size = checked_field('blisters_box', quantity, values['blisters_box'], 'Số vỉ/hộp')
                if values['tablets_box'] and checked_field(
                    'blisters_box', quantity, values['tablets_box'], 'Số viên/hộp'
                ) != pack_size * count:
                    raise QuoteFieldError('blisters_box', f'Số viên/hộp phải bằng {pack_size} vỉ × {count} viên/vỉ.')
            else:
                pills = checked_field('blisters_box', quantity, values['tablets_box'], 'Số viên/hộp')
                pack_size, remainder = divmod(pills, count)
                if remainder:
                    raise QuoteFieldError('blisters_box', f'Số viên/hộp phải chia hết cho {count} viên/vỉ.')
            values['blisters_box'] = str(pack_size)
            values['tablets_box'] = str(pack_size * count)
        else:
            pack_size = checked_field('per_box', quantity, values['per_box'], f'Số {physical}/hộp')
        parts.append(f'{pack_size} {physical}/hộp')
    if values['sale'] != 'box' or not blister:
        values['blisters_box'] = values['tablets_box'] = ''
    if pack_size * count > 1_000_000:
        field = ('blisters_box' if blister else 'per_box') if values['sale'] == 'box' else 'per_pack'
        raise QuoteFieldError('direct_per_layer' if layers else field, 'Quy cách vượt số đơn vị cho một thành phẩm.')
    if values['outer_quantity'] and not values['outer_packaging']:
        raise QuoteFieldError('outer_packaging', 'Nhập loại bao bì ngoài khi đã điền số đơn vị chứa.')
    if values['outer_packaging']:
        outer_size = ''
        if values['outer_quantity']:
            capacity = checked_field('outer_quantity', quantity, values['outer_quantity'],
                                     'Số đơn vị bán mỗi bao bì ngoài')
            outer_size = f' {capacity} {unit}'
        parts.append(values['outer_packaging'] + outer_size)

    if values['kind'] == 'tea':
        extras = product.get('extras', [])
        if not isinstance(extras, list) or any(not isinstance(item, str) or item not in TEA_EXTRAS for item in extras):
            raise QuoteFieldError('extras', 'Kiểm tra phụ kiện túi lọc.')
        values['extras'] = [key for key in TEA_EXTRAS if key in extras]
        if values['extras']:
            parts.append(', '.join(TEA_EXTRAS[key] for key in values['extras']))

    if values['variant']:
        parts.insert(0, values['variant'])
    if values['scope'] == 'pack':
        parts.append(SCOPES['pack'])
    return dict(values=values, name=values['name'], specification=' · '.join(parts),
                unit=unit, piece_unit=physical if measure else 'viên',
                pack_size=pack_size * count, package_size=pack_size, package_unit=physical, quantities=requested,
                net_per_sale=costing.describe_number(net * pack_size / 1000) if net else '',
                net_unit='lít' if selected in ('ml', 'lít') else 'kg' if measure or net else '', mold=mold) | (
                    {'packaging_layers': layers} if layers else {})


def input_rows(payload, *, draft=False):
    try:
        if len(payload.encode('utf-8')) > MAX_INPUT:
            raise ValueError('Danh sách báo giá quá dài.')
        data = json.loads(payload)
    except (ValueError, RecursionError) as error:
        raise ValueError('Danh sách sản phẩm báo giá không hợp lệ hoặc quá dài.') from error
    if not isinstance(data, list) or not (0 if draft else 1) <= len(data) <= costing.MAX_PRODUCTS:
        raise ValueError(f'Phiếu cần từ 1 đến {costing.MAX_PRODUCTS} dòng sản phẩm.')
    if any(not isinstance(item, dict) for item in data):
        raise ValueError('Kiểm tra từng dòng sản phẩm.')
    if draft:
        for item in data:
            packaging_layer_rows(item)
        materials = [item.get('material_requests', []) for item in data]
        if any(not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows) for rows in materials):
            raise ValueError('Kiểm tra danh sách vật tư.')
        if sum(map(len, materials)) > costing.MAX_COMPONENTS:
            raise ValueError(f'Phiếu hỗ trợ tối đa {costing.MAX_COMPONENTS} dòng vật tư.')
    return data


class ProductInputError(QuoteFieldError):
    def __init__(self, ordinal, message, field=''):
        self.ordinal = ordinal
        super().__init__(field, f'Sản phẩm {ordinal} · {message}')


def read(payload):
    result = []
    for ordinal, item in enumerate(input_rows(payload), 1):
        try:
            result.append(convert(item))
        except ValueError as error:
            raise ProductInputError(ordinal, str(error), getattr(error, 'field', '')) from error
    if sum(len(item['values']['material_requests']) for item in result) > costing.MAX_COMPONENTS:
        raise ValueError(f'Phiếu hỗ trợ tối đa {costing.MAX_COMPONENTS} dòng vật tư.')
    return result


def cost_defaults(product, ordinal):
    return dict(intake_line=str(ordinal), name=product['name'], specification=product['specification'],
                unit=product['unit'], pack_size=str(product['pack_size']),
                quantity_options=[{'quantity': str(amount)} for amount in product['quantities']],
                components=[])


def cost_rows(products, inputs, *, strict=False):
    editable = {row.get('intake_line'): row for row in inputs if isinstance(row.get('intake_line'), str)}
    identifiers = [str(index) for index in range(1, len(products) + 1)]
    if strict and (len(inputs) != len(products) or set(editable) != set(identifiers)):
        raise ValueError('Bảng tính cần đủ các dòng sản phẩm trong phiếu Kinh doanh.')
    result = []
    for ordinal, request in enumerate(products, 1):
        defaults = cost_defaults(request, ordinal)
        row = editable.get(str(ordinal), {})
        try:
            notes = costing.quantity_options(row) if 'quantity_options' in row or 'quantities' in row else []
        except ValueError:
            if strict:
                raise
            notes = []
        required = set(request['quantities'])
        extras = []
        if notes:
            extras = [option for option in row.get('quantity_options', ())
                      if option.get('khvt') is True and int(option['quantity']) not in required]
        if strict and notes and {amount for amount, _ in notes} != required | {int(o['quantity']) for o in extras}:
            raise ValueError(f'Sản phẩm {ordinal} · Mức số lượng cần khớp với phiếu Kinh doanh.')
        options = [option | {'note': dict(notes).get(int(option['quantity']), '')}
                   for option in defaults['quantity_options']]
        options.extend(dict(quantity=o['quantity'], note=o.get('note', ''), khvt=True)
                       for o in extras[:costing.MAX_QUANTITY_LEVELS - len(options)])
        result.append(row | {key: value for key, value in defaults.items() if key != 'components'}
                      | {'quantity_options': options, 'components': row.get('components', [])})
    return result
