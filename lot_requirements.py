"""Lot-level material requirements. Call mutators inside the quality transaction."""
import re
from collections import defaultdict
from decimal import Decimal

from records import field


ACTIONS = {
    'spec_line': 'Lưu dòng định mức', 'spec_remove': 'Bỏ dòng định mức',
    'spec_submit': 'Trình QA kiểm tra', 'spec_sign': 'Duyệt định mức lô',
    'spec_return': 'Trả điều chỉnh',
}
LABELS = {'draft': 'Kho lập định mức', 'review': 'Chờ QA duyệt', 'approved': 'QA đã duyệt'}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS quality_stock_tags (
            material_lot_id INTEGER PRIMARY KEY REFERENCES material_lots(id),
            owner_id INTEGER REFERENCES customers(id),
            artwork TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS quality_specs (
            lot_id INTEGER NOT NULL REFERENCES quality_lots(id),
            version INTEGER NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('draft','review','approved','returned')),
            document TEXT NOT NULL DEFAULT '',
            author TEXT REFERENCES users(username),
            reviewer TEXT REFERENCES users(username),
            PRIMARY KEY(lot_id,version)
        );
        CREATE TABLE IF NOT EXISTS quality_spec_items (
            lot_id INTEGER NOT NULL,
            version INTEGER NOT NULL,
            material INTEGER NOT NULL REFERENCES purchase_materials(id),
            required TEXT NOT NULL,
            artwork TEXT NOT NULL,
            PRIMARY KEY(lot_id,version,material),
            FOREIGN KEY(lot_id,version) REFERENCES quality_specs(lot_id,version)
        );
    """)


def identifier(value):
    return int(value) if re.fullmatch(r'[1-9][0-9]{0,17}', value) else None


def artwork(fields, kind):
    value = field(fields, 'artwork', 80)
    if kind == 'packaging':
        if not value:
            raise ValueError('Nhập phiên bản bao bì, hoặc ghi “Không in” nếu không có mẫu in.')
        return value
    return ''


def tag_receipt(db, lot, fields):
    key = fields.get('owner_id', '')
    owner = identifier(key)
    if key and not db.execute('SELECT 1 FROM customers WHERE id=?', (owner,)).fetchone():
        raise ValueError('Chọn chủ hàng từ danh sách khách hàng.')
    kind, = db.execute("""SELECT m.kind FROM material_lots r JOIN purchase_materials m
                          ON m.id=r.material_id WHERE r.id=?""", (lot,)).fetchone()
    db.execute('INSERT INTO quality_stock_tags VALUES (?,?,?)', (lot, owner, artwork(fields, kind)))


def begin(db, lot, version=1):
    db.execute("INSERT INTO quality_specs(lot_id,version,state) VALUES (?,?,'draft')", (lot, version))


def actions(row, scope):
    state = row['spec_state']
    if state == 'review':
        if scope['qa_disposition'] and scope['actor'] != row['spec_author']:
            return ('spec_sign', 'spec_return')
        return ()
    if state == 'approved':
        return (('spec_return',) if scope['qa_disposition'] and not row['allocated'] else ())
    if scope['warehouse'] and not row['allocated']:
        return ('spec_line', 'spec_remove', 'spec_submit') if state else ('spec_line',)
    return ()


def change(db, row, action, fields, actor):
    lot, version = row['id'], row['spec_version'] or 1
    if not row['spec_state']:
        begin(db, lot)
    key = (lot, version)
    prefix = f'Bản {version} · '
    if action in ('spec_line', 'spec_remove'):
        material = identifier(fields.get('material', ''))
        item = db.execute('SELECT name,unit,kind FROM purchase_materials WHERE id=?', (material,)).fetchone()
        if not item:
            raise ValueError('Chọn vật tư trong danh mục.')
        name, unit, kind = item
        if action == 'spec_remove':
            if not db.execute('DELETE FROM quality_spec_items WHERE lot_id=? AND version=? AND material=?',
                              (*key, material)).rowcount:
                raise ValueError('Không có dòng vật tư này.')
            return prefix + name
        qty = field(fields, 'required_quantity', 16).replace(',', '.')
        if not re.fullmatch(r'[0-9]{1,10}(?:\.[0-9]{1,4})?', qty) or Decimal(qty) <= 0:
            raise ValueError('Số lượng cho cả lô phải dương, tối đa 4 chữ số thập phân.')
        label = artwork(fields, kind)
        db.execute("""INSERT INTO quality_spec_items VALUES (?,?,?,?,?)
                      ON CONFLICT(lot_id,version,material) DO UPDATE SET
                      required=excluded.required,artwork=excluded.artwork""", (*key, material, qty, label))
        return prefix + f'{name} · {qty} {unit} {label}'.rstrip()
    if action == 'spec_submit':
        ref = field(fields, 'document', 120)
        if not ref or not db.execute('SELECT 1 FROM quality_spec_items WHERE lot_id=? AND version=?', key).fetchone():
            raise ValueError('Cần có dòng vật tư và mã tài liệu định mức đã xác nhận.')
        db.execute("UPDATE quality_specs SET state='review',document=?,author=? WHERE lot_id=? AND version=?",
                   (ref, actor, *key))
        return prefix + ref
    if action == 'spec_sign':
        db.execute("UPDATE quality_specs SET state='approved',reviewer=? WHERE lot_id=? AND version=?",
                   (actor, *key))
        return prefix + row['spec_document']
    reason = field(fields, 'note', 2000)
    if not reason:
        raise ValueError('Nhập lý do trả định mức.')
    db.execute("UPDATE quality_specs SET state='returned' WHERE lot_id=? AND version=?", key)
    begin(db, lot, version + 1)
    db.execute("""INSERT INTO quality_spec_items SELECT lot_id,version+1,material,required,artwork
                  FROM quality_spec_items WHERE lot_id=? AND version=?""", key)
    return prefix + reason


def progress(db, lot):
    used = defaultdict(Decimal)
    for material, qty in db.execute("""SELECT r.material_id,x.quantity FROM quality_material_use x
           JOIN quality_lots q ON q.id=x.material_id JOIN material_lots r ON r.id=q.material_lot_id
           WHERE x.lot_id=?""", (lot,)):
        used[material] += Decimal(qty)
    return {material: (name, unit, Decimal(qty), label, used[material])
            for material, name, unit, qty, label in db.execute("""
                SELECT i.material,m.name,m.unit,i.required,i.artwork FROM quality_spec_items i
                JOIN purchase_materials m ON m.id=i.material WHERE i.lot_id=?
                AND i.version=(SELECT max(version) FROM quality_specs WHERE lot_id=?) ORDER BY m.kind,m.name
            """, (lot, lot))}


def remaining(row, items, material, owner, label):
    if owner and owner != row['customer_id']:
        raise ValueError('Lô vật tư thuộc khách hàng khác. Chọn lại chủ hàng.')
    if not row['spec_state']:
        if label:
            raise ValueError('Cần định mức được QA duyệt để đối chiếu phiên bản bao bì.')
        return None
    if row['spec_state'] != 'approved':
        raise ValueError('Chờ QA duyệt định mức lô.')
    if material not in items:
        raise ValueError('Vật tư ngoài định mức đã duyệt.')
    name, unit, required, expected, issued = items[material]
    if expected != label:
        raise ValueError(f'{name} cần bao bì phiên bản {expected}.')
    return required - issued


def check(db, lot):
    state = db.execute('SELECT state FROM quality_specs WHERE lot_id=? ORDER BY version DESC LIMIT 1', (lot,)).fetchone()
    if not state:
        return
    if state[0] != 'approved':
        raise ValueError('Chờ QA duyệt định mức trước khi sản xuất.')
    items = progress(db, lot)
    if not items:
        raise ValueError('Chưa có định mức.')
    for name, unit, required, label, issued in items.values():
        if required != issued:
            raise ValueError(f'{name} {label} · Cần {required:f} {unit}, đã cấp {issued:f} {unit}.')
