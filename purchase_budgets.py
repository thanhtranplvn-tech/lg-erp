import re
import sqlite3
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

from material_catalog import MATERIAL_GROUPS, check_material_alias, dong_amount, material_code, store_price
from records import field
from auth import job_title
from products import lot_dates, today
from quality import register_material
from lot_requirements import tag_receipt


ITEM_TYPES = {'material': 'Nguyên liệu', 'packaging': 'Bao bì'}
PLANNING_RECORD_MODULES = {'purchasing', 'warehouse'}
RECEIVABLE_BUDGET_LINE = "i.kind IN ('material','packaging') AND i.material_ref IS NOT NULL AND s.supplier_ref IS NOT NULL"


def initialize_purchase_budgets(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, tax_code TEXT UNIQUE, phone TEXT NOT NULL,
            email TEXT NOT NULL, address TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS purchase_budgets (
            id INTEGER PRIMARY KEY, product TEXT NOT NULL, note TEXT NOT NULL,
            author TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS purchase_budget_suppliers (
            id INTEGER PRIMARY KEY, budget_id INTEGER NOT NULL REFERENCES purchase_budgets(id),
            name TEXT NOT NULL, arrival TEXT NOT NULL, supplier_ref INTEGER REFERENCES suppliers(id),
            UNIQUE(budget_id, name COLLATE NOCASE)
        );
        CREATE TABLE IF NOT EXISTS purchase_materials (
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, unit TEXT NOT NULL, pack TEXT NOT NULL,
            UNIQUE(kind,name COLLATE NOCASE,unit COLLATE NOCASE,pack COLLATE NOCASE)
        );
        CREATE TABLE IF NOT EXISTS material_lots (
            id INTEGER PRIMARY KEY,
            material_id INTEGER NOT NULL REFERENCES purchase_materials(id),
            lot TEXT NOT NULL,
            manufactured TEXT NOT NULL,
            expiry TEXT NOT NULL,
            quantity TEXT NOT NULL,
            received_by TEXT NOT NULL,
            logged_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(material_id,lot)
        );
        CREATE TABLE IF NOT EXISTS purchase_budget_items (
            id INTEGER PRIMARY KEY, supplier_id INTEGER NOT NULL REFERENCES purchase_budget_suppliers(id),
            kind TEXT NOT NULL, name TEXT NOT NULL, unit TEXT NOT NULL,
            quantity TEXT NOT NULL, unit_price TEXT NOT NULL, vat TEXT NOT NULL,
            subtotal INTEGER NOT NULL, tax INTEGER NOT NULL, total INTEGER NOT NULL,
            material_ref INTEGER REFERENCES purchase_materials(id)
        );
        CREATE INDEX IF NOT EXISTS purchase_budget_items_supplier ON purchase_budget_items(supplier_id,id);
        CREATE TABLE IF NOT EXISTS purchase_budget_receipts (
            material_lot_id INTEGER PRIMARY KEY REFERENCES material_lots(id),
            item_id INTEGER NOT NULL REFERENCES purchase_budget_items(id),
            expected_arrival TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS purchase_budget_receipts_item ON purchase_budget_receipts(item_id);
        CREATE TABLE IF NOT EXISTS purchase_budget_history (
            id INTEGER PRIMARY KEY, budget_id INTEGER NOT NULL, actor TEXT NOT NULL,
            event TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS purchase_budget_history_budget ON purchase_budget_history(budget_id,id);
        CREATE TABLE IF NOT EXISTS removed_purchase_examples (code TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS removed_planning_examples (
            module TEXT NOT NULL, code TEXT NOT NULL, PRIMARY KEY(module, code)
        );
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if 'catalog_group' not in {row[1] for row in db.execute('PRAGMA table_info(purchase_materials)')}:
            db.execute("ALTER TABLE purchase_materials ADD COLUMN catalog_group TEXT NOT NULL DEFAULT ''")
        if 'supplier_ref' not in {row[1] for row in db.execute('PRAGMA table_info(purchase_budget_suppliers)')}:
            db.execute('ALTER TABLE purchase_budget_suppliers ADD COLUMN supplier_ref INTEGER REFERENCES suppliers(id)')
        db.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS purchase_supplier_ref ON purchase_budget_suppliers(budget_id,supplier_ref)
            WHERE supplier_ref IS NOT NULL
        """)
        db.execute('CREATE INDEX IF NOT EXISTS purchase_supplier_history ON purchase_budget_suppliers(supplier_ref,budget_id)')
        if 'material_ref' not in {row[1] for row in db.execute('PRAGMA table_info(purchase_budget_items)')}:
            db.execute('ALTER TABLE purchase_budget_items ADD COLUMN material_ref INTEGER REFERENCES purchase_materials(id)')
        db.execute('CREATE INDEX IF NOT EXISTS purchase_material_history ON purchase_budget_items(material_ref,supplier_id)')
        db.execute("""INSERT OR IGNORE INTO removed_planning_examples(module,code)
                      SELECT 'purchasing',code FROM removed_purchase_examples""")
        db.execute("""DELETE FROM work_records WHERE kind='demo' AND (module,code)
                      IN (SELECT module,code FROM removed_planning_examples)""")


def purchase_access(allowed):
    if 'purchasing' in allowed:
        return 'edit'
    return 'view' if 'finance' in allowed else ''


def can_edit_purchase(user):
    return user[1] == 'admin' or (user[4] == 'planning' and bool(re.match(r'^truong phong(?:$| )', job_title(user))))


def budget_has_receivable_items(db, identity):
    return db.execute(f"""
        SELECT 1 FROM purchase_budget_items i JOIN purchase_budget_suppliers s ON s.id=i.supplier_id
        WHERE s.budget_id=? AND {RECEIVABLE_BUDGET_LINE} LIMIT 1
    """, (identity,)).fetchone() is not None


def material_receipt_values(fields):
    lot = field(fields, 'lot', 80, required=True).upper()
    manufactured, expiry = lot_dates(fields.get('manufactured', ''), fields.get('expiry', ''))
    quantity = decimal_field(fields, 'quantity', 'Số lượng nhập', 1_000_000_000, positive=True)
    return lot, manufactured, expiry, quantity, field(fields, 'receipt_ref', 120)


def save_material_receipt(db, identity, values, actor, supplier, fields):
    lot, manufactured, expiry, quantity, receipt = values
    saved = db.execute("""
        INSERT INTO material_lots(material_id,lot,manufactured,expiry,quantity,received_by)
        SELECT id,?,?,?,?,? FROM purchase_materials WHERE id=? AND kind IN ('material','packaging')
        ON CONFLICT(material_id,lot) DO NOTHING
    """, (lot, manufactured, expiry, format(quantity, 'f'), actor, identity))
    if not saved.rowcount:
        kind = db.execute('SELECT kind FROM purchase_materials WHERE id=?', (identity,)).fetchone()
        if not kind:
            raise PermissionError
        if kind[0] not in ITEM_TYPES:
            raise ValueError('Chỉ nhận lô cho mã nguyên liệu.')
        raise ValueError('Nguyên liệu này đã có mã lô vừa nhập.')
    tag_receipt(db, saved.lastrowid, fields)
    register_material(db, saved.lastrowid, actor, supplier or None, receipt)
    return saved.lastrowid


def receive_material_lot(db, identity, fields, actor):
    values = material_receipt_values(fields)
    supplier = fields.get('supplier_id', '')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if supplier and (not re.fullmatch(r'[1-9][0-9]{0,17}', supplier) or
                         not db.execute('SELECT 1 FROM suppliers WHERE id=?', (supplier,)).fetchone()):
            raise ValueError('Chọn nhà cung cấp trong danh mục.')
        save_material_receipt(db, identity, values, actor, supplier, fields)


def received_quantity(db, item):
    values = db.execute("""
        SELECT l.quantity FROM purchase_budget_receipts r JOIN material_lots l ON l.id=r.material_lot_id
        WHERE r.item_id=?
    """, (item,))
    return sum((Decimal(value) for value, in values), Decimal(0))


def receive_budget_item(db, identity, fields, actor):
    item = budget_id(fields.get('item', ''))
    if item is None:
        raise ValueError('Chọn dòng nguyên liệu cần nhận.')
    values = material_receipt_values(fields)
    lot, _, _, quantity, _ = values
    with db:
        db.execute('BEGIN IMMEDIATE')
        line = db.execute("""
            SELECT i.material_ref,i.kind,i.quantity,i.unit,s.supplier_ref,s.arrival,m.unit,i.name
            FROM purchase_budget_items i JOIN purchase_budget_suppliers s ON s.id=i.supplier_id
            LEFT JOIN purchase_materials m ON m.id=i.material_ref
            WHERE i.id=? AND s.budget_id=?
        """, (item, identity)).fetchone()
        if not line:
            raise PermissionError
        material, kind, planned, unit, supplier, arrival, catalog_unit, name = line
        if not material or not supplier or kind not in ITEM_TYPES:
            raise ValueError('Chỉ nhận lô theo dòng vật tư đã liên kết mã vật tư và nhà cung cấp.')
        if (str(material) != fields.get('material_ref') or str(supplier) != fields.get('supplier_ref')
                or unit != catalog_unit):
            raise ValueError('Mã vật tư hoặc nhà cung cấp vừa thay đổi. Mở lại dòng mua trước khi nhập lô.')
        remaining = Decimal(planned) - received_quantity(db, item)
        if quantity > remaining:
            raise ValueError(f'Số lượng nhập vượt phần còn lại của dòng mua ({remaining.normalize():f} {unit}).')
        lot_id = save_material_receipt(db, material, values, actor, supplier, fields)
        db.execute('INSERT INTO purchase_budget_receipts(material_lot_id,item_id,expected_arrival) VALUES (?,?,?)',
                   (lot_id, item, arrival))
        db.execute('INSERT INTO purchase_budget_history(budget_id,actor,event,note) VALUES (?,?,?,?)',
                   (identity, actor, 'Nhận hàng', f'{name} · Lô {lot} · {quantity.normalize():f} {unit}'))


def enroll_material_lot(db, identity, fields, actor):
    lot = fields.get('material_lot_id', '')
    if not re.fullmatch(r'[1-9][0-9]{0,17}', lot):
        raise ValueError('Chọn đúng lô nguyên liệu cần chuyển QC.')
    quantity = decimal_field(fields, 'available_quantity', 'Số lượng thực tế còn', 1_000_000_000, positive=True)
    receipt = field(fields, 'receipt_ref', 120)
    with db:
        db.execute('BEGIN IMMEDIATE')
        original = db.execute("""
            SELECT r.quantity,r.expiry,q.id FROM material_lots r
            JOIN purchase_materials m ON m.id=r.material_id
            LEFT JOIN quality_lots q ON q.material_lot_id=r.id
            WHERE r.material_id=? AND r.id=? AND m.kind IN ('material','packaging')
        """, (identity, lot)).fetchone()
        if not original:
            raise PermissionError
        received, expiry, case = original
        if case:
            raise ValueError('Lô đã có hồ sơ chất lượng.')
        if expiry < today():
            raise ValueError('Lô nguyên liệu đã hết hạn.')
        original_quantity = decimal_field({'received': received}, 'received', 'Số lượng nhập ban đầu',
                                          1_000_000_000, positive=True)
        if quantity > original_quantity:
            raise ValueError('Số lượng thực tế còn vượt số lượng đã nhập.')
        tag_receipt(db, lot, fields)
        register_material(db, lot, actor, None, receipt, opening_quantity=format(quantity, 'f'))


def decimal_field(fields, key, label, ceiling, *, positive=False):
    raw = fields.get(key, '').strip().replace(',', '.')
    if not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,4})?', raw):
        raise ValueError(f'{label} phải là số, tối đa 4 chữ số thập phân. Nhập liền phần nghìn.')
    amount = Decimal(raw)
    if amount > ceiling or (positive and amount == 0):
        raise ValueError(f'{label} vượt phạm vi cho phép.')
    return amount


def amount_values(fields):
    quantity = decimal_field(fields, 'quantity', 'Số lượng', 999_999_999, positive=True)
    price = decimal_field(fields, 'unit_price', 'Đơn giá', 999_999_999_999)
    vat = decimal_field(fields, 'vat', 'Thuế suất VAT', 100)
    exact_subtotal = quantity * price
    if exact_subtotal > 999_999_999_999_999:
        raise ValueError('Thành tiền dòng hàng vượt phạm vi cho phép.')
    subtotal = int(exact_subtotal.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    tax = int((Decimal(subtotal) * vat / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return format(quantity, 'f'), format(price, 'f'), format(vat, 'f'), subtotal, tax, subtotal + tax


def create_budget(db, actor, fields):
    product = field(fields, 'product', 200, required=True)
    note = field(fields, 'note', 2000)
    with db:
        return db.execute('''INSERT INTO purchase_budgets(id,product,note,author)
                          SELECT max(coalesce((SELECT max(id) FROM purchase_budgets),0),
                                     coalesce((SELECT max(budget_id) FROM purchase_budget_history),0))+1,?,?,?''',
                          (product, note, actor)).lastrowid


def budget_id(value):
    return int(value) if re.fullmatch(r'[0-9]{1,18}', value) else None


def supplier_code(identity):
    return f'NCC-{identity:06d}'


def save_material(db, identity, fields, actor):
    name = field(fields, 'name', 180, required=True)
    pack = field(fields, 'pack', 200)
    group = fields.get('catalog_group', '')
    if group and group not in MATERIAL_GROUPS:
        raise ValueError('Chọn nhóm vật tư trong danh sách.')
    raw_price = fields.get('price', '').strip()
    price = dong_amount(raw_price, 'Đơn giá vốn', zero=True) if raw_price else None
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            if identity is None:
                kind = MATERIAL_GROUPS[group][1] if group else fields.get('kind')
                if kind not in ITEM_TYPES:
                    raise ValueError('Chọn nhóm vật tư.')
                unit = field(fields, 'unit', 40, required=True)
                check_material_alias(db, None, name, unit, pack)
                identity = db.execute(
                    'INSERT INTO purchase_materials(kind,catalog_group,name,unit,pack) VALUES (?,?,?,?,?)',
                    (kind, group, name, unit, pack)).lastrowid
            else:
                current = db.execute('SELECT kind,name,unit,pack,catalog_group FROM purchase_materials WHERE id=?', (identity,)).fetchone()
                if not current:
                    raise PermissionError
                if group and MATERIAL_GROUPS[group][1] != current[0]:
                    raise ValueError('Chọn nhóm phù hợp với mã nguyên liệu hoặc bao bì đang sử dụng.')
                if (name, pack) != (current[1], current[3]):
                    check_material_alias(db, identity, name, current[2], pack)
                db.execute('UPDATE purchase_materials SET name=?,pack=?,catalog_group=? WHERE id=?',
                           (name, pack, group or current[4], identity))
            if price is not None:
                if db.execute('SELECT 1 FROM quotation_component_prices WHERE material_id=?', (identity,)).fetchone():
                    raise ValueError('Vật tư đã có đơn giá. Mở Danh mục giá vật tư để cập nhật.')
                store_price(db, identity, price, actor)
    except sqlite3.IntegrityError as error:
        raise ValueError('Vật tư cùng tên, loại, đơn vị và quy cách đã có trong danh mục.') from error
    return identity


def save_directory_supplier(db, identity, fields):
    name = field(fields, 'name', 180, required=True)
    tax = re.sub(r'[\s-]', '', field(fields, 'tax_code', 40)).upper() or None
    phone = field(fields, 'phone', 40)
    email = field(fields, 'email', 200).casefold()
    address = field(fields, 'address', 240)
    if email and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise ValueError('Email không hợp lệ.')
    try:
        with db:
            values = (name, tax, phone, email, address)
            if identity is None:
                return db.execute('INSERT INTO suppliers(name,tax_code,phone,email,address) VALUES (?,?,?,?,?)',
                                  values).lastrowid
            updated = db.execute('UPDATE suppliers SET name=?,tax_code=?,phone=?,email=?,address=? WHERE id=?',
                                 (*values, identity))
            if not updated.rowcount:
                raise PermissionError
    except sqlite3.IntegrityError as error:
        raise ValueError('Mã số thuế này đã có trong danh mục nhà cung cấp.') from error
    return identity


def save_supplier(db, identity, fields):
    supplier = budget_id(fields.get('supplier', ''))
    if fields.get('supplier') and supplier is None:
        raise ValueError('Mã nhà cung cấp không hợp lệ.')
    reference = budget_id(fields.get('supplier_ref', ''))
    existing = None
    if supplier is not None:
        existing = db.execute('SELECT name,supplier_ref FROM purchase_budget_suppliers WHERE id=? AND budget_id=?',
                              (supplier, identity)).fetchone()
        if not existing:
            raise PermissionError
    if reference is None and not fields.get('supplier_ref') and existing and existing[1] is None:
        label = existing[0]
    else:
        row = db.execute('SELECT name FROM suppliers WHERE id=?', (reference,)).fetchone()
        if not row:
            raise ValueError('Chọn nhà cung cấp đã có trong danh mục.')
        label = f'{supplier_code(reference)} · {row[0]}'
    if existing and reference != existing[1] and db.execute("""
        SELECT 1 FROM purchase_budget_receipts r JOIN purchase_budget_items i ON i.id=r.item_id
        WHERE i.supplier_id=? LIMIT 1
    """, (supplier,)).fetchone():
        raise ValueError('Đã nhận lô của nhà cung cấp này. Thêm nhà cung cấp mới cho phần mua tiếp.')
    try:
        arrival = date.fromisoformat(fields.get('arrival', '')).isoformat()
    except ValueError as error:
        raise ValueError('Chọn ngày dự kiến hàng về của nhà cung cấp.') from error
    try:
        if supplier is None:
            db.execute('INSERT INTO purchase_budget_suppliers(budget_id,name,arrival,supplier_ref) VALUES (?,?,?,?)',
                       (identity, label, arrival, reference))
        else:
            updated = db.execute('UPDATE purchase_budget_suppliers SET name=?,arrival=?,supplier_ref=? WHERE id=? AND budget_id=?',
                                 (label, arrival, reference, supplier, identity))
            if not updated.rowcount:
                raise PermissionError
    except sqlite3.IntegrityError as error:
        raise ValueError('Nhà cung cấp này đã có trong hồ sơ.') from error


def save_item(db, identity, fields):
    supplier = budget_id(fields.get('supplier', ''))
    item = budget_id(fields.get('item', ''))
    if fields.get('item') and item is None:
        raise ValueError('Mã dòng hàng không hợp lệ.')
    if not db.execute('SELECT 1 FROM purchase_budget_suppliers WHERE id=? AND budget_id=?', (supplier, identity)).fetchone():
        raise PermissionError
    previous = None
    if item is not None:
        previous = db.execute('SELECT kind,name,unit,material_ref FROM purchase_budget_items WHERE id=? AND supplier_id=?',
                              (item, supplier)).fetchone()
        if not previous:
            raise PermissionError
    reference = budget_id(fields.get('material_ref', ''))
    if previous and previous[3] is None and not fields.get('material_ref'):
        kind, name, unit, reference = previous
    else:
        material = db.execute('SELECT kind,name,unit FROM purchase_materials WHERE id=?', (reference,)).fetchone()
        if not material:
            raise ValueError('Chọn mã nguyên liệu hoặc bao bì từ Danh mục vật tư.')
        kind, name, unit = material
        if previous and previous[2].casefold() != unit.casefold() and fields.get('confirm_unit') != '1':
            raise ValueError(f'Mã vật tư dùng đơn vị {unit}. Nhập lại số lượng theo đơn vị này và xác nhận quy đổi.')
    amounts = amount_values(fields)
    received = received_quantity(db, item) if previous else Decimal(0)
    if received and (reference != previous[3] or unit != previous[2]):
        raise ValueError('Dòng mua đã có lô nhận. Giữ nguyên mã vật tư và đơn vị của dòng này.')
    if received > Decimal(amounts[0]):
        raise ValueError('Số lượng dự chi không được thấp hơn số lượng đã nhận.')
    data = (kind, name, unit, *amounts, reference)
    if item is None:
        db.execute("""
            INSERT INTO purchase_budget_items(supplier_id,kind,name,unit,quantity,unit_price,vat,subtotal,tax,total,material_ref)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """, (supplier, *data))
    else:
        updated = db.execute("""
            UPDATE purchase_budget_items SET kind=?,name=?,unit=?,quantity=?,unit_price=?,vat=?,subtotal=?,tax=?,total=?,material_ref=?
            WHERE id=? AND supplier_id=?
        """, (*data, item, supplier))
        if not updated.rowcount:
            raise PermissionError


def update_budget(db, identity, fields, actor):
    action = fields.get('action')
    item = budget_id(fields.get('item', ''))
    supplier = budget_id(fields.get('supplier', ''))
    queries = {
        'details': ('SELECT product,note FROM purchase_budgets WHERE id=?', (identity,),
                    ('Sản phẩm', 'Ghi chú')),
        'supplier': ('SELECT name,arrival FROM purchase_budget_suppliers WHERE id=? AND budget_id=?',
                     (supplier, identity), ('Nhà cung cấp', 'Ngày về')),
        'item': ('''SELECT name,unit,quantity,unit_price,vat FROM purchase_budget_items
                    WHERE id=? AND supplier_id=?''', (item, supplier),
                 ('Vật tư', 'Đơn vị', 'Số lượng', 'Đơn giá', 'VAT')),
    }
    if action not in queries:
        raise ValueError('Thao tác dự chi không hợp lệ.')
    query, params, labels = queries[action]
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM purchase_budgets WHERE id=?', (identity,)).fetchone():
            raise PermissionError
        before = db.execute(query, params).fetchone()
        if action == 'supplier':
            save_supplier(db, identity, fields)
        elif action == 'item':
            save_item(db, identity, fields)
        elif action == 'details':
            db.execute('UPDATE purchase_budgets SET product=?,note=? WHERE id=?',
                       (field(fields, 'product', 200, required=True), field(fields, 'note', 2000), identity))
        if before:
            after = db.execute(query, params).fetchone()
            note = '\n'.join(f'{label}: {old or "—"} → {new or "—"}'
                             for label, old, new in zip(labels, before, after) if old != new)
        else:
            note = 'Đã thêm nhà cung cấp' if action == 'supplier' else 'Đã thêm dòng vật tư'
        if note:
            db.execute('INSERT INTO purchase_budget_history(budget_id,actor,event,note) VALUES (?,?,?,?)',
                       (identity, actor, 'Chỉnh sửa' if before else 'Bổ sung', note))


def delete_budget(db, identity, actor):
    with db:
        db.execute('BEGIN IMMEDIATE')
        budget = db.execute('SELECT product FROM purchase_budgets WHERE id=?', (identity,)).fetchone()
        if not budget:
            raise PermissionError
        if db.execute("""
            SELECT 1 FROM purchase_budget_receipts r
            JOIN purchase_budget_items i ON i.id=r.item_id JOIN purchase_budget_suppliers s ON s.id=i.supplier_id
            WHERE s.budget_id=? LIMIT 1
        """, (identity,)).fetchone():
            raise ValueError('Hồ sơ đã phát sinh nhận hàng. Giữ hồ sơ để truy xuất lô nguyên liệu.')
        db.execute('''DELETE FROM purchase_budget_items WHERE supplier_id IN
                      (SELECT id FROM purchase_budget_suppliers WHERE budget_id=?)''', (identity,))
        db.execute('DELETE FROM purchase_budget_suppliers WHERE budget_id=?', (identity,))
        db.execute('DELETE FROM purchase_budgets WHERE id=?', (identity,))
        db.execute('INSERT INTO purchase_budget_history(budget_id,actor,event,note) VALUES (?,?,?,?)',
                   (identity, actor, 'Xóa', budget[0]))


def change_planning_record(db, module, identity, actor, fields):
    if module not in PLANNING_RECORD_MODULES:
        raise PermissionError
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('''SELECT title,description,project,stage,status,progress,owner,due_date,code,kind
                            FROM work_records WHERE id=? AND module=?''', (identity, module)).fetchone()
        if not row:
            raise PermissionError
        if fields['action'] == 'delete_purchase':
            if row[8] and row[9] == 'demo':
                db.execute('INSERT OR IGNORE INTO removed_planning_examples VALUES (?,?)', (module, row[8]))
            db.execute('DELETE FROM work_updates WHERE record_id=?', (identity,))
            db.execute('DELETE FROM work_records WHERE id=?', (identity,))
            return
        keys = ('title', 'description', 'project')
        values = tuple(field(fields, key, limit, required=key == 'title')
                       for key, limit in zip(keys, (180, 2000, 120)))
        note = '\n'.join(f'{label}: {old or "—"} → {new or "—"}'
                         for label, old, new in zip(('Tiêu đề', 'Mô tả', 'Dự án / khách hàng'), row, values)
                         if (old or '') != new)
        if not note:
            return
        db.execute('UPDATE work_records SET title=?,description=?,project=? WHERE id=?', (*values, identity))
        stage, status, progress, owner, due = row[3:8]
        db.execute('''INSERT INTO work_updates(record_id,author,created_at,note,stage,status,progress,owner,due_date)
                      VALUES (?,?,?,?,?,?,?,?,?)''',
                   (identity, actor, datetime.now(timezone.utc).isoformat(timespec='seconds'),
                    'Chỉnh sửa hồ sơ\n' + note, stage or '', status, progress or 0, owner, due))
