"""Prepaid customer lots. Quote previews never move inventory. Quantities use millionths."""
from datetime import date
from decimal import Decimal
import re

from material_catalog import dong_amount
from products import today

URL = '/purchase-materials/customer-stock'
SCALE = 1_000_000


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS customer_material_incoming(
            id INTEGER PRIMARY KEY, line INTEGER NOT NULL REFERENCES customer_po_lines(id),
            material INTEGER NOT NULL REFERENCES purchase_materials(id), quantity TEXT NOT NULL,
            price INTEGER NOT NULL, unit TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS customer_material_lots(
            id INTEGER PRIMARY KEY, customer INTEGER NOT NULL REFERENCES customers(id),
            material INTEGER NOT NULL REFERENCES purchase_materials(id), unit TEXT NOT NULL,
            batch TEXT NOT NULL, spec TEXT NOT NULL, expires TEXT NOT NULL,
            received INTEGER NOT NULL CHECK(received>0), price INTEGER NOT NULL CHECK(price>0),
            reference TEXT NOT NULL, incoming INTEGER UNIQUE REFERENCES customer_material_incoming(id),
            held INTEGER NOT NULL DEFAULT 0,
            UNIQUE(customer, material, batch, reference));
        CREATE INDEX IF NOT EXISTS customer_lots_lookup ON customer_material_lots(customer,material);
        CREATE TABLE IF NOT EXISTS customer_material_reservations(
            id INTEGER PRIMARY KEY, lot INTEGER NOT NULL REFERENCES customer_material_lots(id),
            line INTEGER NOT NULL REFERENCES customer_po_lines(id), quantity INTEGER NOT NULL CHECK(quantity>0),
            state TEXT NOT NULL DEFAULT 'reserved', UNIQUE(lot,line));
        CREATE TABLE IF NOT EXISTS customer_material_events(
            id INTEGER PRIMARY KEY, lot INTEGER NOT NULL REFERENCES customer_material_lots(id),
            action TEXT NOT NULL, quantity INTEGER NOT NULL, actor TEXT NOT NULL, reference TEXT NOT NULL,
            reservation INTEGER REFERENCES customer_material_reservations(id),
            stamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS customer_events_lookup ON customer_material_events(lot);
        CREATE VIEW IF NOT EXISTS customer_material_balances AS
            SELECT l.*, m.name, m.kind, m.unit current_unit, c.name customer_name,
                l.received - coalesce((SELECT sum(e.quantity) FROM customer_material_events e
                    WHERE e.lot=l.id AND e.action IN ('issue','withdraw')),0) remaining,
                coalesce((SELECT sum(r.quantity) FROM customer_material_reservations r
                    WHERE r.lot=l.id AND state='reserved'),0) reserved
            FROM customer_material_lots l JOIN purchase_materials m ON m.id=l.material
            JOIN customers c ON c.id=l.customer;
    """)


def rows(db, sql, args=()):
    cursor = db.execute(sql, args)
    keys = [column[0] for column in cursor.description]
    return [dict(zip(keys, row)) for row in cursor]


def qty(micros):
    return format((Decimal(micros) / SCALE).normalize(), 'f')


def eligible(row):
    return (not row['held'] and row['unit'] == row['current_unit'] and not row.get('blocked')
            and (not row['expires'] or row['expires'] >= today()))


def commitments(db, case):
    """Outstanding claims by SO line. Physical use and commercial issue may arrive in either order."""
    result = dict(db.execute("""SELECT r.line,sum(r.quantity) FROM quality_lots q
        JOIN material_lots m ON m.id=q.material_lot_id JOIN quality_stock_tags t ON t.material_lot_id=m.id
        JOIN customer_material_lots c ON c.customer=t.owner_id AND c.material=m.material_id AND c.batch=m.lot
        JOIN customer_material_reservations r ON r.lot=c.id
        WHERE q.id=? AND r.state IN ('reserved','issue') GROUP BY r.line""",(case,)))
    if result:
        for line,amount in db.execute("""SELECT m.line_id,x.quantity FROM quality_material_use x
                JOIN quality_lots q ON q.id=x.lot_id JOIN manufacturing_orders m ON m.id=q.order_id
                WHERE x.material_id=?""",(case,)):
            if line in result:
                result[line] = max(0, result[line] - int(Decimal(amount)*SCALE))
    return result


def check_allocation(db, raw, order_id, remaining):
    if not raw['owner_id']:
        return
    if db.execute("""SELECT 1 FROM customer_material_lots WHERE customer=? AND material=? AND batch=?
                    AND held=1""", (raw['owner_id'],raw['material_id'],raw['code'])).fetchone():
        raise ValueError('Kho đang tạm khóa lô vật tư của khách.')
    claims = commitments(db, raw['id'])
    if claims:
        line, = db.execute('SELECT line_id FROM manufacturing_orders WHERE id=?',(order_id,)).fetchone()
        claims.pop(line, None)
        if sum(claims.values()) > remaining*SCALE:
            raise ValueError('Số lượng còn lại đã giữ cho dòng đơn hàng khác của khách.')


def balances(db, customer=None):
    data = rows(db, """SELECT * FROM customer_material_balances WHERE ? IS NULL OR customer=?
                      ORDER BY expires='',expires,id""", (customer,customer))
    # Match actual warehouse lots when present. A commercial credit is never a QA release.
    physical = {}
    for row in data:
        match = db.execute("""SELECT r.expiry,q.id,q.status,t.owner_id,t.artwork,
                coalesce(q.material_opening_quantity,r.quantity)
            FROM material_lots r LEFT JOIN quality_lots q ON q.material_lot_id=r.id
            LEFT JOIN quality_stock_tags t ON t.material_lot_id=r.id
            WHERE r.material_id=? AND r.lot=?""",(row['material'],row['batch'])).fetchone()
        row['free'] = row['remaining'] - row['reserved']
        row['matched'] = False
        if not match:
            continue
        expiry, case, state, owner, artwork, opening = match
        row['expires'] = min(row['expires'] or expiry,expiry)
        row['artwork'] = artwork or ''
        if owner != row['customer'] or state != 'released':
            row['blocked'] = 'Kiểm tra chủ hàng / QA'
            continue
        if case not in physical:
            used = db.execute('SELECT quantity FROM quality_material_use WHERE material_id=?',(case,))
            physical[case] = (int((Decimal(opening)-sum(Decimal(n) for n, in used))*SCALE)
                              - sum(commitments(db,case).values()))
        row['case'] = case
        row['matched'] = True
    for row in data:
        if 'case' not in row:
            continue
        case = row['case']
        row['shortfall'] = max(0, -physical[case])
        row['free'] = max(0,min(row['free'],physical[case]))
        physical[case] -= row['free']
    return data


def choices(db, customer):
    result = {}
    for row in sorted(balances(db,customer),key=lambda r:r['expires'] or '9999-12-31'):
        free = row['free']
        if free > 0 and eligible(row):
            result.setdefault(str(row['material']), []).append(dict(
                id=str(row['id']), batch=row['batch'], spec=' · '.join(filter(None,[row['spec'],row.get('artwork')])), expires=row['expires'],
                available=qty(free), price=row['price'], matched=row['matched']))
    return result


def check_snapshot(db, customer, products):
    # Alternatives within a product are mutually exclusive. Products can be ordered together.
    if not any(line.get('paid_draws') for p in products for t in p['tiers'] for line in t.get('lines',())):
        return
    stock = choices(db, customer)
    lots = {lot['id']: (key, Decimal(lot['available'])) for key, group in stock.items() for lot in group}
    by_id = {lot['id']: lot for group in stock.values() for lot in group}
    for product in products:
        peak = {}
        for tier in product['tiers']:
            used = {}
            for line in tier.get('lines', ()):
                for key, amount in line.get('paid_draws', {}).items():
                    used[key] = used.get(key, Decimal(0)) + Decimal(amount)
                    if key not in lots or lots[key][0] != line['material_id'] or used[key] > lots[key][1]:
                        raise ValueError('Tồn khách đã thay đổi hoặc được dùng trùng. Nhờ KHVT kiểm tra lại số lượng và lô đã chọn.')
                    lot = by_id[key]
                    if lot['expires'] and lot['expires'] < tier.get('use_on', ''):
                        raise ValueError(f"Lô {lot['batch']} hết hạn trước ngày dự kiến sử dụng. Chọn lô khác hoặc bỏ cấn trừ.")
                    peak[key] = max(peak.get(key, 0), used[key])
        for key, amount in peak.items():
            material, available = lots[key]
            lots[key] = (material, available - amount)


def reserve(db, customer, order_line, tier, actor):
    """Called inside po_save's BEGIN IMMEDIATE for only the accepted quantity."""
    draws = {}
    check_snapshot(db, customer, [{'tiers':[tier]}])
    for line in tier.get('lines', ()):
        for key, amount in line.get('paid_draws', {}).items():
            draws[key] = draws.get(key, 0) + int(Decimal(amount) * SCALE)
        if tier.get(line['kind']+'_moq', {}).get('state') == 'stored' and Decimal(line['balance']) > 0:
            db.execute("""INSERT INTO customer_material_incoming(line,material,quantity,price,unit)
                          VALUES(?,?,?,?,?)""",(order_line,line['material_id'],line['balance'],line['rate'],line['unit']))
    for key, amount in draws.items():
        reservation = db.execute("""INSERT INTO customer_material_reservations(lot,line,quantity)
                                    VALUES(?,?,?)""",(key,order_line,amount)).lastrowid
        event(db,key,'reserve',amount,actor,f'Dòng đơn hàng {order_line}',reservation)


def event(db, lot, action, amount, actor, reference, reservation=None):
    db.execute("""INSERT INTO customer_material_events(lot,action,quantity,actor,reference,reservation)
                  VALUES(?,?,?,?,?,?)""",(lot,action,amount,actor,reference,reservation))


def identifier(value):
    if not re.fullmatch(r'[1-9][0-9]{0,17}',value):
        raise ValueError('Chọn đúng khách hàng, mã vật tư và dòng chứng từ.')
    return int(value)


def record(db, actor, fields):
    from quotation_costing import stock_quantity, text
    action = fields.get('action')
    reference = text(fields,'reference','chứng từ hoặc lý do',160,required=True)
    if action in ('receive','issue','withdraw') and fields.get('confirmed') != '1':
        raise ValueError('Cần xác nhận đối chiếu chứng từ và lô thực tế trước khi ghi sổ.')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if action == 'receive':
            customer = identifier(fields.get('customer',''))
            material = identifier(fields.get('material',''))
            info = db.execute('SELECT unit FROM purchase_materials WHERE id=?',(material,)).fetchone()
            if not info or not db.execute('SELECT 1 FROM customers WHERE id=?',(customer,)).fetchone():
                raise ValueError('Kiểm tra khách hàng và mã vật tư.')
            unit = info[0]
            quantity = stock_quantity(fields,'quantity','Lượng nhập',{'unit':unit})
            if not quantity:
                raise ValueError('Lượng nhập phải lớn hơn 0.')
            price = dong_amount(fields.get('price','').strip(),'Đơn giá đã thanh toán')
            batch = text(fields,'batch','số lô',100,required=True)
            spec = text(fields,'spec','sản phẩm và quy cách',160,required=True)
            expires = fields.get('expires','')
            if expires:
                try:
                    expires = date.fromisoformat(expires).isoformat()
                except ValueError:
                    raise ValueError('Ngày hết hạn không hợp lệ.') from None
                if expires < today():
                    raise ValueError('Không nhập lô đã hết hạn vào tồn khả dụng.')
            incoming = identifier(fields['incoming']) if fields.get('incoming') else None
            if incoming:
                pending = db.execute("""SELECT i.quantity,i.price FROM customer_material_incoming i
                    JOIN customer_po_lines l ON l.id=i.line JOIN customer_pos p ON p.id=l.po_id
                    WHERE i.id=? AND p.customer_id=? AND i.material=? AND i.unit=?
                    AND NOT EXISTS (SELECT 1 FROM customer_material_lots WHERE incoming=i.id)""",
                    (incoming,customer,material,unit)).fetchone()
                if not pending or quantity != Decimal(pending[0]) or price != pending[1]:
                    raise ValueError('Dòng SO đã ghi sổ hoặc khác số liệu đã chốt. Đối chiếu lại trước khi nhập.')
            if db.execute("""SELECT 1 FROM customer_material_lots WHERE customer=? AND material=?
                             AND batch=? AND reference=?""",(customer,material,batch,reference)).fetchone():
                raise ValueError('Lô và chứng từ này đã được ghi sổ.')
            amount = int(quantity*SCALE)
            lot = db.execute("""INSERT INTO customer_material_lots
                (customer,material,unit,batch,spec,expires,received,price,reference,incoming)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",(customer,material,unit,batch,spec,expires,amount,price,reference,incoming)).lastrowid
            event(db,lot,action,amount,actor,reference)
            return lot

        reservation = None
        amount = 0
        if action in ('issue','release'):
            reservation = identifier(fields.get('reservation',''))
            pending = db.execute("""SELECT lot,quantity FROM customer_material_reservations
                                    WHERE id=? AND state='reserved'""",(reservation,)).fetchone()
            if not pending:
                raise ValueError('Phiếu giữ hàng đã xử lý. Hãy tải lại sổ.')
            lot, amount = pending
        else:
            lot = identifier(fields.get('lot',''))
        owner = db.execute('SELECT customer FROM customer_material_lots WHERE id=?',(lot,)).fetchone()
        if not owner:
            raise ValueError('Không tìm thấy lô lưu kho.')
        row = next(r for r in balances(db,owner[0]) if r['id']==lot)
        if fields.get('customer') and fields['customer'] != str(owner[0]):
            raise ValueError('Sai khách hàng của lô lưu kho.')
        if reservation:
            if action=='issue' and (not eligible(row) or amount > row['remaining']):
                raise ValueError('Lô tạm khóa, hết hạn hoặc không đủ tồn. Liên hệ Kho để kiểm tra.')
            if action == 'issue' and not row['matched']:
                raise ValueError('Chưa khớp lô vật tư thực tế. Kho kiểm tra mã lô, chủ hàng và trạng thái xuất dùng.')
            if action == 'issue' and row['shortfall']:
                # A physical allocation may have been recorded before the commercial entry.
                issued = db.execute("""SELECT x.quantity FROM quality_material_use x JOIN quality_lots q ON q.id=x.lot_id
                   JOIN manufacturing_orders m ON m.id=q.order_id JOIN customer_material_reservations r ON r.line=m.line_id
                   WHERE x.material_id=? AND r.id=?""", (row['case'],reservation))
                covered = sum(Decimal(qty) for qty, in issued) * SCALE
                booked = db.execute("""SELECT coalesce(sum(r.quantity),0) FROM customer_material_reservations r
                    JOIN customer_material_lots l ON l.id=r.lot
                    WHERE r.line=(SELECT line FROM customer_material_reservations WHERE id=?) AND r.state='issue'
                    AND l.material=? AND l.batch=? AND l.customer=?""",
                    (reservation,row['material'],row['batch'],owner[0])).fetchone()[0]
                if covered < booked + amount:
                    raise ValueError('Tồn thực tế không đủ phần đã giữ. Kiểm tra lượng cấp đúng dòng đơn hàng.')
            db.execute('UPDATE customer_material_reservations SET state=? WHERE id=?',(action,reservation))
        elif action in ('hold','resume') and bool(row['held']) == (action=='resume'):
            db.execute('UPDATE customer_material_lots SET held=? WHERE id=?',(action=='hold',lot))
        elif action=='withdraw':
            amount = int(stock_quantity(fields,'quantity','Số lượng xuất',row)*SCALE)
            if amount <= 0 or amount > row['remaining']-row['reserved']:
                raise ValueError('Chỉ được xuất trong phần tồn chưa giữ cho đơn khác.')
            if db.execute("SELECT 1 FROM customer_material_events WHERE lot=? AND action='withdraw' AND reference=?",
                          (lot,reference)).fetchone():
                raise ValueError('Đã ghi chứng từ xuất này.')
        else:
            raise ValueError('Thao tác không hợp lệ hoặc lô vừa thay đổi trạng thái.')
        event(db,lot,action,amount,actor,reference,reservation)
        return lot
