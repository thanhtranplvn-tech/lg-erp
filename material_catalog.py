import re

from quotation_labor import positive_integer


MATERIAL_GROUPS = {
    'ingredient': ('Nguyên liệu', 'material'),
    'excipient': ('Tá dược', 'material'),
    'capsule': ('Vỏ nang', 'material'),
    'desiccant': ('Túi hút ẩm', 'packaging'),
    'primary': ('Bao bì cấp 1', 'packaging'),
    'secondary': ('Bao bì cấp 2', 'packaging'),
}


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
