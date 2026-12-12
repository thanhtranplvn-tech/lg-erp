import re

from crm import search_text
from quotation_labor import positive_integer


# Stable keys are saved with inventory items and in versioned quotations.
# Each entry is (key, Vietnamese label, English label, additional search terms).
MATERIAL_SECTIONS = (
    ('Thành phần và vỏ nang', 'material', (
        ('ingredient', 'Nguyên liệu', 'raw materials', ''),
        ('excipient', 'Tá dược', 'excipients', ''),
        ('flavour', 'Hương liệu và chất tạo màu', 'flavourings and colourants', 'hương vị'),
        ('coating', 'Vật liệu bao phim', 'film coating materials', 'bột bao phim'),
        ('capsule', 'Vỏ nang', 'capsule shells', 'vỏ viên nang cứng nang rỗng'),
    )),
    ('Lọ, chai và phụ kiện', 'packaging', (
        ('container', 'Lọ, chai, hũ', 'bottles and jars', ''),
        ('closure', 'Nắp và nút', 'caps and stoppers', 'nắp lọ nắp chai nút chai'),
        ('liner', 'Màng seal và lót nắp', 'sealing foils and cap liners', 'màng nhôm niêm phong màng siu'),
        ('desiccant', 'Túi hút ẩm', 'desiccants', 'gói hút ẩm hạt hút ẩm ống hút ẩm silica gel'),
        ('oxygen_absorber', 'Gói hút oxy', 'oxygen absorbers', 'túi hút oxy gói hút oxi'),
        ('wadding', 'Bông và vật liệu chèn lọ', 'bottle fillers', 'bông chèn'),
        ('accessory', 'Muỗng, cốc và dụng cụ đong', 'measuring accessories', 'thìa đong muỗng đong cốc đong'),
    )),
    ('Ép vỉ, đóng gói và trà túi lọc', 'packaging', (
        ('blister_form', 'Màng định hình vỉ', 'blister forming film', 'màng pvc pvdc alu ép vỉ'),
        ('blister_lid', 'Màng nhôm phủ vỉ', 'blister lidding foil', 'nhôm alu ép vỉ'),
        ('sachet_film', 'Màng cuộn đóng gói', 'sachet film', 'màng gói màng ghép'),
        ('pouch', 'Túi và gói rời', 'bags and pouches', 'túi zip túi nhôm túi trung gian'),
        ('tea_filter', 'Giấy lọc và túi lọc trà', 'filter paper and tea bags', 'trà túi lọc'),
        ('tea_tag', 'Chỉ và thẻ trà', 'tea bag strings and tags', 'dây trà tem trà'),
        ('primary', 'Bao bì cấp 1', 'primary packaging', 'bao bì trực tiếp'),
    )),
    ('Nhãn và bao bì thành phẩm', 'packaging', (
        ('label', 'Nhãn và tem sản phẩm', 'product labels', 'decal nhãn phụ tem nhãn'),
        ('seal', 'Tem niêm phong và chống giả', 'security seals and anti-counterfeit labels', 'tem vỡ tem chống giả'),
        ('leaflet', 'Tờ hướng dẫn sử dụng', 'instruction leaflets', 'tờ rơi hdsd'),
        ('box', 'Hộp thành phẩm', 'product boxes', 'hộp giấy hộp in'),
        ('insert', 'Khay và vách ngăn', 'trays and dividers', 'lót hộp khay định hình'),
        ('shrink', 'Màng co', 'shrink film', 'màng co lốc màng co cổ chai'),
        ('secondary', 'Bao bì cấp 2', 'secondary packaging', 'bao bì ngoài'),
    )),
    ('Đóng thùng và vận chuyển', 'packaging', (
        ('carton', 'Thùng', 'carton', 'thùng carton thùng giấy'),
        ('adhesive', 'Keo và băng keo', 'adhesives and tape', 'băng dính'),
        ('shipping', 'Màng quấn và dây đai', 'stretch wrap and strapping', 'màng pe màng chít'),
        ('pallet', 'Pallet', 'pallets', 'pa lét'),
    )),
)
MATERIAL_GROUPS = {key: (label, family) for _, family, rows in MATERIAL_SECTIONS for key, label, _, _ in rows}
MATERIAL_ENGLISH = {label.casefold(): en for _, _, rows in MATERIAL_SECTIONS for _, label, en, _ in rows}
MATERIAL_ALIASES = {key: aliases for _, _, rows in MATERIAL_SECTIONS for key, _, _, aliases in rows if aliases}


# Only these names are interchangeable. Search keywords such as "PVC" are
# deliberately broader and never used to identify duplicate stock items.
EQUIVALENT_NAMES = {
    'capsule': ('vỏ viên nang', 'vỏ nang', 'viên nang'),
    'desiccant': ('túi hút ẩm', 'gói hút ẩm'),
}
EQUIVALENT_UNITS = {
    'capsule': ('viên', 'viên nang', 'vỏ nang', 'vỏ viên nang', 'cái'),
    'desiccant': ('túi', 'gói', 'cái'),
}


NAME_PREFIXES = [(key, search_text(alias)) for key, names in EQUIVALENT_NAMES.items() for alias in names]


def material_name_key(name):
    normalized = ' '.join(search_text(name).split())
    for key, prefix in NAME_PREFIXES:
        if normalized == prefix or normalized.startswith(prefix + ' '):
            return key, normalized[len(prefix):].strip()
    return '', normalized


def material_keywords(name, group):
    key, _ = material_name_key(name)
    aliases = MATERIAL_ALIASES.get(group, '')
    if key or group in EQUIVALENT_NAMES:
        aliases += ' ' + ' '.join(EQUIVALENT_NAMES[key or group])
    return aliases


def material_code(identity, kind):
    return f'{"NL" if kind == "material" else "BB"}-{identity:06d}'


def check_material_alias(db, identity, name, unit, pack):
    key, detail = material_name_key(name)
    if not key:
        return

    def unit_key(value):
        value = ' '.join(value.casefold().split())
        return EQUIVALENT_UNITS[key][0] if value in EQUIVALENT_UNITS[key] else value

    def spec(value):
        return ' '.join(value.casefold().split())

    for code, kind, other_name, other_unit, other_pack in db.execute(
            'SELECT id,kind,name,unit,pack FROM purchase_materials WHERE id<>?', (identity or 0,)):
        if (spec(pack) == spec(other_pack) and unit_key(unit) == unit_key(other_unit)
                and material_name_key(other_name) == (key, detail)):
            raise ValueError(f'Đã có {material_code(code, kind)} · {other_name} cùng quy cách và đơn vị tính. '
                             'Dùng lại mã hiện có hoặc ghi rõ quy cách khác.')


def material_options(kind=None, selected=''):
    sections = []
    for title, family, rows in MATERIAL_SECTIONS:
        if kind and family != kind:
            continue
        choices = ''.join(f'<option value="{key}"{" selected" if selected == key else ""}>{label}</option>'
                          for key, label, _, _ in rows)
        sections.append(f'<optgroup label="{title}" data-family="{family}">{choices}</optgroup>')
    return ''.join(sections)


def dong_amount(value, label, *, zero=False):
    if re.fullmatch(r'[1-9][0-9]{0,2}(?:\.[0-9]{3})+', value):
        value = value.replace('.', '')
    if zero and value == '0':
        return 0
    return positive_integer(value, label, 9_999_999_999)


def store_price(db, material_id, price, actor, reference='', expiry=''):
    db.execute("""INSERT INTO quotation_component_prices(material_id,price,actor) VALUES (?,?,?)
        ON CONFLICT(material_id) DO UPDATE SET price=excluded.price,actor=excluded.actor,updated_at=CURRENT_TIMESTAMP""",
        (material_id, price, actor))
    db.execute("""INSERT INTO quotation_price_sources(material_id,reference,valid_until) VALUES (?,?,?)
        ON CONFLICT(material_id) DO UPDATE SET reference=excluded.reference,valid_until=excluded.valid_until""",
        (material_id, reference, expiry))
