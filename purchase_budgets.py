import re
import sqlite3
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from records import field


ITEM_TYPES = {'material': 'Nguyên liệu', 'packaging': 'Bao bì'}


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
        CREATE TABLE IF NOT EXISTS purchase_budget_items (
            id INTEGER PRIMARY KEY, supplier_id INTEGER NOT NULL REFERENCES purchase_budget_suppliers(id),
            kind TEXT NOT NULL, name TEXT NOT NULL, unit TEXT NOT NULL,
            quantity TEXT NOT NULL, unit_price TEXT NOT NULL, vat TEXT NOT NULL,
            subtotal INTEGER NOT NULL, tax INTEGER NOT NULL, total INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS purchase_budget_items_supplier ON purchase_budget_items(supplier_id,id);
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if 'supplier_ref' not in {row[1] for row in db.execute('PRAGMA table_info(purchase_budget_suppliers)')}:
            db.execute('ALTER TABLE purchase_budget_suppliers ADD COLUMN supplier_ref INTEGER REFERENCES suppliers(id)')
        db.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS purchase_supplier_ref ON purchase_budget_suppliers(budget_id,supplier_ref)
            WHERE supplier_ref IS NOT NULL
        """)
        db.execute('CREATE INDEX IF NOT EXISTS purchase_supplier_history ON purchase_budget_suppliers(supplier_ref,budget_id)')


def purchase_access(allowed):
    if 'purchasing' in allowed:
        return 'edit'
    return 'view' if 'finance' in allowed else ''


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
        return db.execute('INSERT INTO purchase_budgets(product,note,author) VALUES (?,?,?)',
                          (product, note, actor)).lastrowid


def budget_id(value):
    return int(value) if re.fullmatch(r'[0-9]{1,18}', value) else None


def supplier_code(identity):
    return f'NCC-{identity:06d}'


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
    kind = fields.get('kind', '')
    if kind not in ITEM_TYPES:
        raise ValueError('Chọn loại Nguyên liệu hoặc Bao bì.')
    data = (kind, field(fields, 'item_name', 180, required=True), field(fields, 'unit', 40, required=True),
            *amount_values(fields))
    if item is None:
        db.execute("""
            INSERT INTO purchase_budget_items(supplier_id,kind,name,unit,quantity,unit_price,vat,subtotal,tax,total)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, (supplier, *data))
    else:
        updated = db.execute("""
            UPDATE purchase_budget_items SET kind=?,name=?,unit=?,quantity=?,unit_price=?,vat=?,subtotal=?,tax=?,total=?
            WHERE id=? AND supplier_id=?
        """, (*data, item, supplier))
        if not updated.rowcount:
            raise PermissionError


def update_budget(db, identity, fields):
    action = fields.get('action')
    with db:
        if not db.execute('SELECT 1 FROM purchase_budgets WHERE id=?', (identity,)).fetchone():
            raise PermissionError
        if action == 'supplier':
            save_supplier(db, identity, fields)
        elif action == 'item':
            save_item(db, identity, fields)
        elif action == 'details':
            db.execute('UPDATE purchase_budgets SET product=?,note=? WHERE id=?',
                       (field(fields, 'product', 200, required=True), field(fields, 'note', 2000), identity))
        else:
            raise ValueError('Thao tác dự chi không hợp lệ.')
