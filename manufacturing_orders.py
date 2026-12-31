import attachment_store
import json
import re
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import PurePath

import quality
import customer_materials
import so_plan_links
import quote_intake
from auth import DEPARTMENTS, is_ceo, job_title, user_departments
from production_plans import PLAN_EDITORS, get_plan, plan_read_role, rows
from products import integer
from quotation_costing import get_estimate
from quotation_products import FORMS
from quotations import get_quote, quote_date, quote_expired, quote_role
from records import MAX_FILE, field, validated_attachment
from research_intakes import read_id
from work_actions import DecisionAction


PO_URL = '/records/customer-pos'
SALES_ORDER_TITLE = 'Đơn bán hàng'
ORDER_URL = '/records/manufacturing-orders'
ROUTE = re.compile(r'(/records/(?:customer-pos|manufacturing-orders))(?:/(new|calendar|[1-9][0-9]{0,17})(?:/files/([1-9][0-9]{0,17}))?)?')
VIETNAM = timezone(timedelta(hours=7))
LIMIT = 15
FORM_FIELDS = LIMIT * 7 + 16
DISTRIBUTION = ('management', 'qa', 'planning', 'production', 'qc', 'finance-hr', 'sales')
PERMISSIONS = {
    'manufacturing_planning_review': 'Duyệt soạn thảo lệnh sản xuất (KHVT – Kho)',
    'manufacturing_qa_assign': 'Phân công kiểm tra lệnh sản xuất (QA)',
    'manufacturing_qa_review': 'Duyệt kiểm tra lệnh sản xuất (QA)',
    'manufacturing_final_review': 'Duyệt cuối lệnh sản xuất (Ban Giám đốc)',
}
CHECKLIST = {'product_code': 'Mã sản phẩm', 'lot_size': 'Cỡ lô', 'expiry': 'Hạn dùng', 'materials': 'Nguyên liệu',
             'packaging': 'Bao bì', 'coa': 'CoA', 'lot_code': 'Số lô', 'quantity': 'Số lượng'}
STATES = {'draft': 'Bản nháp', 'planning_review': 'Chờ KHVT – Kho duyệt', 'planning_fix': 'KHVT – Kho cần bổ sung',
          'qa_assign': 'Chờ QA phân công', 'qa_check': 'QA đang kiểm tra', 'qa_review': 'Chờ Trưởng phòng QA duyệt',
          'director': 'Chờ Ban Giám đốc duyệt', 'published': 'Đã phát hành'}
ACTIONS = {'so_forecast': 'Cập nhật dự kiến giao', 'create': 'Lập hồ sơ', 'edit': 'Lưu chỉnh sửa', 'submit': 'Gửi trưởng phòng duyệt',
           'submit_to_qa': 'Xác nhận và chuyển QA', 'plan_approve': 'Duyệt soạn thảo', 'return_author': 'Trả người lập',
           'assign': 'Phân công kiểm tra', 'check': 'Gửi Trưởng phòng QA duyệt', 'request_fix': 'Yêu cầu KHVT – Kho bổ sung',
           'qa_approve': 'Trình Ban Giám đốc', 'return_inspector': 'Trả người kiểm tra',
           'publish': 'Duyệt cuối và phát hành', 'return_qa': 'Trả Trưởng phòng QA',
           'ack': 'Xác nhận đã nhận lệnh', 'lot_status': 'Cập nhật tiến độ lô'}
RETURNS = ('return_author', 'request_fix', 'return_inspector', 'return_qa')
TRANSITIONS = {'submit': ('planning_review', 'next-day'), 'plan_approve': ('qa_assign', 'cutoff'),
               'return_author': ('draft', 'cutoff'), 'assign': ('qa_check', 'next-day'),
               'check': ('qa_review', 'next-day'), 'request_fix': ('planning_fix', 'next-day'),
               'qa_approve': ('director', 'cutoff'), 'return_inspector': ('qa_check', 'cutoff'),
               'publish': ('published', 'cutoff'), 'return_qa': ('qa_review', 'cutoff')}
LOT_STATES = {'scheduled': 'Chờ sản xuất', 'running': 'Đang sản xuất', 'finished': 'Hoàn tất sản xuất'}


def initialize_manufacturing(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS customer_pos (
            id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), number TEXT NOT NULL COLLATE NOCASE,
            delivery TEXT NOT NULL, creator TEXT NOT NULL REFERENCES users(username), revision INTEGER NOT NULL DEFAULT 0,
            previous_id INTEGER REFERENCES customer_pos(id), customer_po_ref TEXT NOT NULL DEFAULT '',
            UNIQUE(customer_id,number)
        );
        CREATE TABLE IF NOT EXISTS customer_po_lines (
            id INTEGER PRIMARY KEY, po_id INTEGER NOT NULL REFERENCES customer_pos(id), source TEXT NOT NULL,
            product TEXT NOT NULL, dosage TEXT NOT NULL, packaging TEXT NOT NULL, unit TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity>0), accepted_pricing TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS customer_po_lines_po ON customer_po_lines(po_id,id);
        CREATE TABLE IF NOT EXISTS manufacturing_orders (
            id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE COLLATE NOCASE, line_id INTEGER REFERENCES customer_po_lines(id),
            plan_id INTEGER REFERENCES production_plans(id), parent_id INTEGER REFERENCES manufacturing_orders(id),
            customer_id INTEGER REFERENCES customers(id),
            own_sku_id INTEGER REFERENCES own_skus(id),
            product TEXT NOT NULL, dosage TEXT NOT NULL, packaging TEXT NOT NULL, unit TEXT NOT NULL, note TEXT NOT NULL,
            creator TEXT NOT NULL REFERENCES users(username), state TEXT NOT NULL DEFAULT 'draft', due TEXT NOT NULL DEFAULT '',
            assignee TEXT REFERENCES users(username), revision INTEGER NOT NULL DEFAULT 0, submitted INTEGER NOT NULL DEFAULT 0,
            CHECK(line_id IS NOT NULL OR plan_id IS NOT NULL)
        );
        CREATE INDEX IF NOT EXISTS manufacturing_po_line ON manufacturing_orders(line_id,id);
        CREATE INDEX IF NOT EXISTS manufacturing_plan ON manufacturing_orders(plan_id,id);
        CREATE TABLE IF NOT EXISTS manufacturing_lots (
            order_id INTEGER NOT NULL REFERENCES manufacturing_orders(id), code TEXT NOT NULL COLLATE NOCASE,
            quantity INTEGER NOT NULL CHECK(quantity>0), state TEXT NOT NULL DEFAULT 'scheduled',
            PRIMARY KEY(order_id,code)
        );
        CREATE TABLE IF NOT EXISTS manufacturing_events (
            id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES manufacturing_orders(id), po_id INTEGER REFERENCES customer_pos(id),
            actor TEXT NOT NULL REFERENCES users(username), action TEXT NOT NULL, happened TEXT NOT NULL,
            note TEXT NOT NULL, changes TEXT NOT NULL, CHECK((order_id IS NULL) != (po_id IS NULL))
        );
        CREATE INDEX IF NOT EXISTS manufacturing_history ON manufacturing_events(order_id,id);
        CREATE INDEX IF NOT EXISTS customer_po_history ON manufacturing_events(po_id,id);
        CREATE TABLE IF NOT EXISTS manufacturing_documents (
            event_id INTEGER PRIMARY KEY REFERENCES manufacturing_events(id), name TEXT NOT NULL, data BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS manufacturing_receipts (
            order_id INTEGER NOT NULL REFERENCES manufacturing_orders(id), department TEXT NOT NULL,
            event_id INTEGER NOT NULL REFERENCES manufacturing_events(id), PRIMARY KEY(order_id,department)
        );
        CREATE TABLE IF NOT EXISTS manufacturing_notice_reads (
            event_id INTEGER NOT NULL REFERENCES manufacturing_events(id), username TEXT NOT NULL REFERENCES users(username),
            PRIMARY KEY(event_id,username)
        );
        CREATE TABLE IF NOT EXISTS manufacturing_holidays (day TEXT PRIMARY KEY, label TEXT NOT NULL);
    """)
    so_plan_links.initialize(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if 'requested_delivery' not in {row[1] for row in db.execute('PRAGMA table_info(customer_pos)')}:
            db.execute("ALTER TABLE customer_pos ADD COLUMN requested_delivery TEXT NOT NULL DEFAULT ''")
        if 'customer_po_ref' not in {row[1] for row in db.execute('PRAGMA table_info(customer_pos)')}:
            db.execute("ALTER TABLE customer_pos ADD COLUMN customer_po_ref TEXT NOT NULL DEFAULT ''")
            db.execute('UPDATE customer_pos SET customer_po_ref=number')
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS customer_purchase_order_ref
                      ON customer_pos(customer_id,customer_po_ref COLLATE NOCASE) WHERE customer_po_ref<>''""")
        if 'accepted_pricing' not in {row[1] for row in db.execute('PRAGMA table_info(customer_po_lines)')}:
            db.execute("ALTER TABLE customer_po_lines ADD COLUMN accepted_pricing TEXT NOT NULL DEFAULT ''")
        if 'own_sku_id' not in {row[1] for row in db.execute('PRAGMA table_info(manufacturing_orders)')}:
            db.execute('ALTER TABLE manufacturing_orders ADD COLUMN own_sku_id INTEGER REFERENCES own_skus(id)')


def scope_for(user, allowed):
    teams = user_departments(user)
    tokens = set((user[2] or '').split(','))
    title = job_title(user)
    head = title.startswith('truong phong')
    planning = 'planning' in teams and bool({'purchasing', 'warehouse'} & allowed)
    qa = 'qa' in teams and 'qa' in allowed
    director = is_ceo(user) or ('management' in teams and 'manufacturing_final_review' in tokens)
    quality_scope = quality.scope_for(user, allowed)
    return {'actor': user[0], 'admin': user[1] == 'admin', 'teams': teams,
            'finance': 'finance-hr' in teams and 'finance' in allowed,
            'ops_tracker': ('production' in teams and 'production' in allowed or qa or 'qc' in teams and 'qc' in allowed),
            'sales': 'sales' in teams and 'crm' in allowed, 'planning': planning,
            'quote_role': quote_role(user, allowed),
            'planning_review': planning and ((head and user[4] == 'planning') or 'manufacturing_planning_review' in tokens),
            'qa': qa, 'qa_assign': qa and ((user[4] == 'qa' and (head or title.startswith('pho phong'))) or bool(
                {'manufacturing_qa_assign', 'manufacturing_qa_review'} & tokens)),
            'qa_review': qa and ((head and user[4] == 'qa') or 'manufacturing_qa_review' in tokens),
            'director': director, 'ceo': is_ceo(user), 'plan_editor': plan_read_role(user, allowed) in PLAN_EDITORS,
            'head_team': user[4] if head or title.startswith('giam doc') else '',
            'production': 'production' in teams and 'production' in allowed,
            'quality_view': quality.can_view(quality_scope),
            'quality_enable': quality_scope['production'] or quality_scope['qa_disposition']}


def can_open(scope):
    return scope['admin'] or bool(set(scope['teams']) & set(DISTRIBUTION))


def po_rights(scope, owner):
    return scope['admin'] or (scope['sales'] and (not owner or scope['actor'] == owner))


def can_read_po(scope, owner):
    return po_rights(scope, owner) or scope['planning'] or scope['director'] or 'management' in scope['teams']


def can_track_po(scope, owner):
    return can_read_po(scope, owner) or scope['finance'] or scope['ops_tracker']


def po_rows(db, identity=None, customer=None):
    return rows(db, """SELECT p.*,c.name AS customer,c.owner,coalesce(nullif(u.full_name,''),c.owner,'') AS sales_contact
                   FROM customer_pos p JOIN customers c ON c.id=p.customer_id LEFT JOIN users u ON u.username=c.owner
                   WHERE (? IS NULL OR p.id=?) AND (? IS NULL OR p.customer_id=?) ORDER BY p.id DESC""",
                (identity, identity, customer, customer))


def sales_order_code(identity):
    return f'SO-{identity:06d}'


def purchase_order_reference(db, customer, fields, identity=None):
    value = field(fields, 'customer_po_ref' if 'customer_po_ref' in fields else 'number', 100)
    if value and db.execute("""SELECT 1 FROM customer_pos WHERE customer_id=? AND id IS NOT ?
                              AND customer_po_ref=? COLLATE NOCASE""", (customer, identity, value)).fetchone():
        raise ValueError('Khách hàng đã có đơn bán hàng liên kết số PO này.')
    return value


LOT_LOAD = """SELECT coalesce(sum(CASE
    WHEN q.status='rejected' THEN coalesce((SELECT sum(d.quantity) FROM quality_dispatches d WHERE d.lot_id=q.id),0)
    WHEN q.output>0 THEN q.output ELSE b.quantity END),0)
    FROM manufacturing_orders m JOIN manufacturing_lots b ON b.order_id=m.id
    LEFT JOIN quality_lots q ON q.order_id=b.order_id AND q.lot_code=b.code"""


def po_lines(db, identity):
    return rows(db, f"""SELECT l.*,({LOT_LOAD} WHERE m.line_id=l.id) AS allocated
                FROM customer_po_lines l WHERE l.po_id=? ORDER BY l.id""", (identity,)).fetchall()


def customer_owner(db, scope, identity):
    customer = db.execute('SELECT name,owner FROM customers WHERE id=?', (identity,)).fetchone()
    if not customer:
        raise ValueError('Chọn khách hàng hợp lệ từ CRM.')
    if not po_rights(scope, customer[1]):
        raise PermissionError
    return customer


def quote_order_products(db, scope, quote, version):
    if not quote:
        raise ValueError('Chọn báo giá hợp lệ để lập đơn bán hàng.')
    _, owner = customer_owner(db, scope, quote['customer_id'])
    if not scope['admin'] and (scope['quote_role'] != 'sales' or owner != scope['actor']):
        raise PermissionError
    if quote['state'] != 'sent' or quote['version'] != version or not db.execute('''
        SELECT 1 FROM quotation_signatures WHERE quotation_id=? AND version=?
    ''', (quote['id'], version)).fetchone():
        raise ValueError('Chỉ lập đơn từ phiên bản báo giá đã duyệt và đã gửi khách hiện tại.')
    estimate = get_estimate(db, quote['id'], version) or {}
    intake = quote_intake.load(db, quote['id'], version) or {}
    requested = intake.get('products', ())
    approved = estimate.get('products', ()) or requested
    if not approved or len(approved) > LIMIT:
        raise ValueError('Phiên bản báo giá này chưa có danh sách sản phẩm, quy cách và đơn vị bán đầy đủ.')
    products = []
    for ordinal, item in enumerate(approved, 1):
        name, pack, unit = (item.get(key, '') for key in ('name', 'specification', 'unit'))
        if not all(isinstance(value, str) and value.strip() for value in (name, pack, unit)):
            raise ValueError('Phiên bản báo giá này chưa có danh sách sản phẩm, quy cách và đơn vị bán đầy đủ.')
        kind = requested[ordinal - 1]['values'].get('kind') if ordinal <= len(requested) else None
        prices = {tier['quantity']: dict(before_vat=tier['before_vat'], after_vat=tier['after_vat'],
                                         vat=item['vat'], total=tier['total'])
                  for tier in item.get('tiers', ()) if not tier.get('omit')}
        products.append((f'quote:{quote["id"]}:{version}:{ordinal}', name, FORMS.get(kind, ('',))[0],
                         pack, unit, prices))
    return products


def product_sources(db, customer):
    result = {f'op:{identity}': (product, '', '', unit or '') for identity, product, unit in db.execute("""
        SELECT o.id,o.product,x.unit FROM opportunities o LEFT JOIN contract_orders x ON x.opportunity_id=o.id
        WHERE o.customer_id=? AND o.stage='contracted' ORDER BY o.id DESC
    """, (customer,))}
    for identity, product, dosage, opportunity in db.execute("""SELECT r.id,r.product,r.dosage,r.opportunity_id FROM research_intakes r
            JOIN workplace_tasks t ON t.id=r.task_id WHERE r.customer_id=? AND t.status='complete'
            AND t.closed_without_completion=0 ORDER BY r.id DESC""", (customer,)):
        entries = [(1, product, dosage), *db.execute(
            'SELECT position,product,dosage FROM research_intake_additional_products WHERE request_id=? ORDER BY position', (identity,))]
        for position, name, kind in entries:
            result[f'rnd:{identity}:{position}'] = (name, kind, '', '')
        source = f'op:{opportunity}'
        if source in result:
            name, _, pack, unit = result[source]
            matches = [kind for _, product, kind in entries if name.casefold() == product.casefold()]
            if len(matches) == 1:
                result[source] = (name, matches[0], pack, unit)
    result.update({f'po:{identity}': (product, dosage, pack, unit) for identity, product, dosage, pack, unit in db.execute("""
        SELECT l.id,l.product,l.dosage,l.packaging,l.unit FROM customer_po_lines l JOIN customer_pos p ON p.id=l.po_id
        WHERE p.customer_id=? ORDER BY l.id DESC
    """, (customer,))})
    return result


def form_rows(values, keys):
    indexes = re.compile(r'(?:' + '|'.join(keys) + r')_([0-9]+)')
    if any(int(match[1]) > LIMIT for key in values if (match := indexes.fullmatch(key))):
        raise ValueError(f'Tối đa {LIMIT} dòng trên mỗi hồ sơ.')
    for index in range(1, LIMIT + 1):
        suffix = f'_{index}' if index > 1 else ''
        line = {key: values.get(key + suffix, '').strip() for key in keys}
        if index == 1 or any(line.values()):
            yield line


def iso_day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise ValueError('Nhập ngày hợp lệ.') from error


def save_event(db, anchor, identity, scope, action, now, *, note='', changes=None, document=None):
    order, po = (identity, None) if anchor == 'order' else (None, identity)
    event = db.execute("""INSERT INTO manufacturing_events(order_id,po_id,actor,action,happened,note,changes)
                       VALUES (?,?,?,?,?,?,?)""", (order, po, scope['actor'], action, now.isoformat(timespec='seconds'),
                                                    note, json.dumps(changes or {}, ensure_ascii=False))).lastrowid
    if document:
        db.execute('INSERT INTO manufacturing_documents VALUES (?,?,?)', (event, document[0], attachment_store.put(db, document[1])))
    return event


def quote_sent_day(db, quote):
    # Only the current sent version can become an order. Older imports may have
    # the release timestamp but no send event. Both timestamps are stored in UTC.
    return db.execute("""SELECT date(coalesce(
                         (SELECT created_at FROM workplace_events WHERE task_id=? AND action='sent'
                          ORDER BY id DESC LIMIT 1),signed_at),'+7 hours')
                         FROM quotation_signatures WHERE quotation_id=? AND version=?""",
                      (quote['id'], quote['id'], quote['version'])).fetchone()[0]


def acceptance_note(db, quote, fields, current):
    if fields.get('customer_accepted') != '1':
        raise ValueError('Xác nhận khách hàng đã chấp nhận phiên bản báo giá này.')
    note = f'Khách đã chấp nhận BG-{quote["id"]:06d} · Phiên bản {quote["version"]}'
    expiry = quote['valid_until']
    if not quote_expired(expiry, current):
        return note
    start = quote_sent_day(db, quote)
    if not start or start > expiry:
        raise ValueError('Không xác định được ngày gửi trong thời hạn báo giá. Tạo phiên bản mới để trình duyệt lại.')
    accepted = quote_date(fields, 'accepted_on', 'Ngày khách chấp nhận báo giá')
    if not start <= accepted <= expiry:
        raise ValueError('Ngày khách chấp nhận phải từ ngày gửi đến hết ngày báo giá còn hiệu lực.')
    reference = fields.get('acceptance_reference', '').strip()
    if not reference or len(reference) > 400:
        raise ValueError('Ghi căn cứ khách đã chấp nhận đúng hạn, tối đa 400 ký tự.')
    return (f'{note} · Nhập đơn sau hạn · Khách chấp nhận ngày {date.fromisoformat(accepted):%d/%m/%Y}'
            f' · Hiệu lực đến {date.fromisoformat(expiry):%d/%m/%Y} · Căn cứ đã chốt đơn · {reference}')


def quoted_order_lines(db, scope, customer, fields, current):
    quote_id = read_id(fields.get('quote_id', ''))
    source = get_quote(db, quote_id) if quote_id else None
    version = read_id(fields.get('quote_version', ''))
    if not source or source['customer_id'] != customer:
        raise ValueError('Báo giá nguồn phải thuộc khách hàng của đơn bán hàng.')
    products = quote_order_products(db, scope, source, version)
    note = acceptance_note(db, source, fields, current)
    lines = []
    for ordinal, (source_key, name, dosage, pack, unit, prices) in enumerate(products, 1):
        field_name = 'quantity' if ordinal == 1 else f'quantity_{ordinal}'
        if fields.get(field_name, '').strip():
            quantity = integer(fields, field_name, 'Số lượng trên đơn bán hàng', 1_000_000_000)
            pricing = prices.get(quantity)
            if prices and pricing is None:
                raise ValueError(f'{name}: chọn mức số lượng đã duyệt. Nếu khách chốt mức khác, trình duyệt lại báo giá.')
            lines.append((source_key, name, dosage, pack, unit, quantity,
                          json.dumps(pricing, ensure_ascii=False) if pricing else ''))
    if not lines:
        raise ValueError('Nhập số lượng đã chốt cho ít nhất một sản phẩm.')
    return lines, note


def manual_order_lines(db, customer, fields):
    sources = product_sources(db, customer)
    for line in form_rows(fields, ('source', 'product', 'dosage', 'packaging', 'unit', 'quantity')):
        source = line['source']
        if source and source not in sources:
            raise ValueError('Chọn sản phẩm thuộc khách hàng trên đơn bán hàng.')
        for key, suggested in zip(('product', 'dosage', 'packaging', 'unit'), sources.get(source, ())):
            line[key] = line[key] or suggested
        product = field(line, 'product', 160, required=True)
        dosage, packaging = field(line, 'dosage', 120), field(line, 'packaging', 400)
        unit = field(line, 'unit', 40, required=True)
        quantity = integer(line, 'quantity', 'Số lượng trên đơn bán hàng', 1_000_000_000)
        yield source, product, dosage, packaging, unit, quantity


def po_save(db, scope, identity, fields, attachment, now):
    action = fields.get('action')
    note = ''
    with db:
        db.execute('BEGIN IMMEDIATE')
        if identity is None:
            if action != 'create' or not (scope['sales'] or scope['admin']):
                raise PermissionError
            customer = read_id(fields.get('customer_id', ''))
            customer_owner(db, scope, customer)
            previous = read_id(fields.get('previous_id', ''))
            if previous and not db.execute('SELECT 1 FROM customer_pos WHERE id=? AND customer_id=?', (previous, customer)).fetchone():
                raise ValueError('Đơn bán hàng gốc phải thuộc khách hàng đang chọn.')
            requested = iso_day(fields['requested_delivery']) if fields.get('requested_delivery') else ''
            reference = purchase_order_reference(db, customer, fields)
            delivery = iso_day(fields.get('delivery', ''))
            identity = db.execute('SELECT coalesce(max(id),0)+1 FROM customer_pos').fetchone()[0]
            while db.execute('SELECT 1 FROM customer_pos WHERE customer_id=? AND number=?',
                             (customer, sales_order_code(identity))).fetchone():
                identity += 1
            db.execute("""INSERT INTO customer_pos(id,customer_id,number,delivery,creator,previous_id,customer_po_ref,requested_delivery)
                          VALUES (?,?,?,?,?,?,?,?)""",
                       (identity, customer, sales_order_code(identity), delivery, scope['actor'], previous, reference, requested))
            if fields.get('quote_id'):
                current = now.astimezone(VIETNAM).date().isoformat()
                lines, note = quoted_order_lines(db, scope, customer, fields, current)
                quote_id, version = int(fields['quote_id']), int(fields['quote_version'])
            else:
                lines = ((*line, '') for line in manual_order_lines(db, customer, fields))
            db.executemany("""INSERT INTO customer_po_lines
                              (po_id,source,product,dosage,packaging,unit,quantity,accepted_pricing)
                              VALUES (?,?,?,?,?,?,?,?)""", ((identity, *line) for line in lines))
            if fields.get('quote_id'):
                priced = (get_estimate(db, quote_id, version) or {}).get('products', [])
                for line_id, source, quantity in db.execute(
                        "SELECT id,source,quantity FROM customer_po_lines WHERE po_id=? AND accepted_pricing<>''",
                        (identity,)):
                    item = priced[int(source.split(':')[-1])-1]
                    tier = next(t for t in item['tiers'] if t['quantity']==quantity)
                    customer_materials.reserve(db,customer,line_id,tier,scope['actor'])
            changes = {}
        else:
            current = po_rows(db, identity).fetchone()
            if action in ('so_plan_link', 'so_plan_unlink'):
                if not current or not scope['planning']:
                    raise PermissionError
                check_revision(current, fields)
                so_plan_links.save(db, scope, current, fields)
                return identity
            if not current or action != 'edit' or not po_rights(scope, current['owner']):
                raise PermissionError
            check_revision(current, fields)
            delivery = iso_day(fields.get('delivery', ''))
            reference = current['customer_po_ref']
            if fields.get('edit_customer_po_ref') == '1' or 'customer_po_ref' in fields:
                reference = purchase_order_reference(db, current['customer_id'], fields, identity)
            changes = difference({'Ngày giao': current['delivery'], 'Số PO khách gửi': current['customer_po_ref']},
                                 {'Ngày giao': delivery, 'Số PO khách gửi': reference})
            requested = current['requested_delivery']
            if 'requested_delivery' in fields:
                requested = iso_day(fields['requested_delivery']) if fields['requested_delivery'] else ''
            if requested != current['requested_delivery']:
                changes['Ngày khách cần'] = [current['requested_delivery'], requested]
            for line in po_lines(db, identity):
                key = f'quantity_{line["id"]}'
                if line['accepted_pricing'] and key not in fields:
                    continue
                quantity = integer(fields, key, 'Số lượng trên đơn bán hàng', 1_000_000_000)
                if line['accepted_pricing'] and quantity != line['quantity']:
                    raise ValueError('Số lượng đi cùng giá đã chốt. Lập đơn từ báo giá đã duyệt nếu khách đổi sang mức khác.')
                if quantity < line['allocated']:
                    raise ValueError('Số lượng trên đơn không thể thấp hơn số đã lập lệnh.')
                if quantity != line['quantity']:
                    changes[f'Dòng {line["id"]} · {line["product"]}'] = [line['quantity'], quantity]
                    db.execute('UPDATE customer_po_lines SET quantity=? WHERE id=?', (quantity, line['id']))
        document = validated_attachment(attachment) if attachment else None
        if action == 'edit':
            if document:
                previous = latest_document(db, 'po_id', identity)
                if tuple(previous or ()) == document:
                    document = None
                else:
                    changes['Tài liệu đơn bán hàng'] = [previous[0] if previous else '', document[0]]
            if not changes:
                return identity
            db.execute('UPDATE customer_pos SET delivery=?,customer_po_ref=?,requested_delivery=?,revision=revision+1 WHERE id=?',
                       (delivery, reference, requested, identity))
        save_event(db, 'po', identity, scope, action, now, note=note, changes=changes, document=document)
    return identity


ORDER_SELECT = """SELECT m.*,l.po_id,l.quantity AS po_quantity,p.customer_po_ref,c.name AS customer,c.owner,
    coalesce(nullif(u.full_name,''),c.owner,'') AS sales_contact
    FROM manufacturing_orders m LEFT JOIN customer_po_lines l ON l.id=m.line_id
    LEFT JOIN customer_pos p ON p.id=l.po_id LEFT JOIN customers c ON c.id=m.customer_id LEFT JOIN users u ON u.username=c.owner"""


def order_rows(db, identity=None, plan=None, line=None):
    return rows(db, ORDER_SELECT + """ WHERE (? IS NULL OR m.id=?) AND (? IS NULL OR m.plan_id=?)
                       AND (? IS NULL OR m.line_id=?) ORDER BY m.id DESC""", (identity, identity, plan, plan, line, line))


def can_read_order(scope, order):
    if not order:
        return False
    if scope['admin'] or scope['planning'] or 'management' in scope['teams']:
        return True
    if scope['sales'] and order['customer_id'] and po_rights(scope, order['owner']):
        return True
    distributed = scope['head_team'] == 'sales' or bool(set(scope['teams']) & (set(DISTRIBUTION) - {'sales'}))
    return order['submitted'] and distributed


def planning_edit(scope, order):
    return scope['planning_review'] or (scope['planning'] and scope['actor'] == order['creator'])


def order_actions(scope, order):
    state = order['state']
    if state == 'draft' and planning_edit(scope, order):
        return ('edit', 'submit_to_qa') if scope['planning_review'] else ('edit', 'submit')
    if state == 'planning_review' and scope['planning_review']:
        return ('plan_approve', 'return_author')
    if state == 'planning_fix' and scope['planning_review']:
        return ('edit', 'plan_approve', 'return_author')
    if state == 'qa_assign' and scope['qa_assign']:
        return ('assign',)
    if state == 'qa_check':
        if scope['qa'] and scope['actor'] == order['assignee']:
            return ('check', 'request_fix')
        if scope['qa_assign']:
            return ('assign',)
    if state == 'qa_review' and scope['qa_review']:
        return ('qa_approve', 'return_inspector')
    if state == 'director' and scope['director']:
        return ('publish', 'return_qa')
    return ()


def acknowledgment_teams(scope):
    teams = {scope['head_team']}
    if scope['director']:
        teams.add('management')
    return [department for department in DISTRIBUTION if department in teams]


def ack_choices(db, scope, order):
    done = {department for department, in db.execute('SELECT department FROM manufacturing_receipts WHERE order_id=?', (order['id'],))}
    return [department for department in acknowledgment_teams(scope) if department not in done]


def eligible_qa(db):
    return {user[0]: user[3] or user[0] for user in db.execute("""SELECT username,role,modules,full_name,department,position
        FROM users WHERE active=1 ORDER BY full_name,username""")
        if 'qa' in user_departments(user) and (user[2] is None or 'qa' in user[2].split(',') or 'quality' in user[2].split(','))}


def working_deadline(now, rule, holidays):
    now = now.astimezone(VIETNAM).replace(microsecond=0)
    if rule == 'next-day':
        due = now + timedelta(days=1)
    elif now.hour < 12:
        due = datetime.combine(now.date(), time(17), VIETNAM)
    else:
        due = datetime.combine(now.date() + timedelta(days=1), time(12), VIETNAM)
    while due.weekday() >= 5 or due.date().isoformat() in holidays:
        due += timedelta(days=1)
    return due.isoformat(timespec='seconds')


def change_calendar(db, scope, fields):
    if not (scope['admin'] or scope['director']):
        raise PermissionError
    day = iso_day(fields.get('day', ''))
    with db:
        if fields.get('action') == 'remove':
            db.execute('DELETE FROM manufacturing_holidays WHERE day=?', (day,))
        else:
            db.execute('INSERT INTO manufacturing_holidays VALUES (?,?) ON CONFLICT(day) DO UPDATE SET label=excluded.label',
                       (day, field(fields, 'label', 120, required=True)))


def order_lots(db, identity):
    return db.execute('SELECT code,quantity,state FROM manufacturing_lots WHERE order_id=? ORDER BY rowid', (identity,)).fetchall()


def input_lots(fields):
    result = []
    for item in form_rows(fields, ('lot','quantity')):
        code = field(item, 'lot', 100, required=True)
        if any(existing.casefold() == code.casefold() for existing, _ in result):
            raise ValueError('Số lô bị trùng trong lệnh này.')
        result.append((code, integer(item, 'quantity', 'Sản lượng từng lô', 1_000_000_000)))
    return result


def validate_line_allocation(db, identity, line, lots):
    if line:
        available = db.execute('SELECT quantity FROM customer_po_lines WHERE id=?', (line,)).fetchone()[0]
        used = db.execute(f"""{LOT_LOAD} WHERE m.line_id=? AND m.id IS NOT ?""",
                          (line, identity)).fetchone()[0]
        if sum(quantity for _, quantity in lots) > available - used:
            raise ValueError(f'Sản lượng lập lệnh vượt số lượng còn lại của đơn bán hàng ({available - used}).')


def order_source(db, line_id, plan_id, *, editor=True):
    linked = plan_id and db.execute(f'SELECT 1 FROM ({so_plan_links.ACTIVE}) WHERE plan_id=?', (plan_id,)).fetchone()
    plan = get_plan(db, plan_id, published=bool(linked) or not editor) if plan_id else None
    if plan_id and not plan:
        raise ValueError('Kế hoạch sản xuất không còn tồn tại.')
    if line_id:
        line = db.execute("""SELECT product,dosage,packaging,unit,p.customer_id FROM customer_po_lines l
                           JOIN customer_pos p ON p.id=l.po_id WHERE l.id=?""", (line_id,)).fetchone()
        if not line:
            raise ValueError('Chọn dòng sản phẩm hợp lệ từ đơn bán hàng.')
        if plan and (so_plan_links.normalized(plan['product']) != so_plan_links.normalized(line[0])
                     or (plan['customer_id'] and plan['customer_id'] != line[4])):
            raise ValueError('Sản phẩm và khách hàng trên đơn bán hàng phải khớp kế hoạch đã chọn.')
        return (*line, None)
    if plan:
        details = json.loads(plan['details'])
        own_sku = read_id(plan['source'][4:]) if plan['source'].startswith('sku:') else None
        return plan['product'], details.get('dosage',''), details.get('packaging',''), plan['unit'], plan['customer_id'], own_sku
    raise ValueError('Chọn dòng sản phẩm từ đơn bán hàng hoặc kế hoạch sản xuất.')


def difference(before, after):
    return {key: [before[key], value] for key, value in after.items() if before[key] != value}


def check_revision(row, fields):
    if str(row['revision']) != fields.get('revision'):
        raise ValueError('Hồ sơ vừa thay đổi. Tải lại trang trước khi tiếp tục.')


def order_document(attachment):
    name, data = attachment
    name = PurePath(name.replace('\\', '/')).name
    if not 0 < len(data) <= MAX_FILE or len(name) > 160 or PurePath(name).suffix.lower() not in ('.doc', '.docx', '.pdf'):
        raise ValueError('Đính kèm lệnh dạng PDF, DOC hoặc DOCX, tối đa 10 MB.')
    return name, data


def latest_document(db, column, identity, *, include_data=True):
    assert column in ('order_id', 'po_id')
    data = ',d.data' if include_data else ''
    row = db.execute(f"""SELECT d.name{data} FROM manufacturing_events e JOIN manufacturing_documents d ON d.event_id=e.id
                         WHERE e.{column}=? ORDER BY e.id DESC LIMIT 1""", (identity,)).fetchone()
    return attachment_store.resolve(db, row) if include_data else row


def save_order_details(db, scope, order, fields, attachment, now):
    identity = order['id'] if order else None
    code = field(fields, 'code', 53, required=True)
    if not re.fullmatch(r'MO-[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}-[0-9]{2}\.[0-9]{2}', code):
        raise ValueError('Nhập mã lệnh theo dạng MO-SP-001-01.01 hoặc MO-001-SP-01.01.')
    if db.execute('SELECT 1 FROM manufacturing_orders WHERE code=? AND id IS NOT ?', (code, identity)).fetchone():
        raise ValueError('Mã lệnh sản xuất đã được sử dụng.')
    lots = input_lots(fields)
    note = field(fields, 'note', 1500)
    document = order_document(attachment) if attachment else None
    if order:
        line_id, product, customer = order['line_id'], order['product'], order['customer_id']
        before = order['code'], order['note'], [list(item[:2]) for item in order_lots(db, identity)]
        changes = difference(dict(zip(('Mã lệnh','Ghi chú','Danh sách lô'), before)),
                             {'Mã lệnh': code, 'Ghi chú': note, 'Danh sách lô': [list(item) for item in lots]})
        if document:
            previous = latest_document(db, 'order_id', identity)
            if tuple(previous or ()) == document:
                document = None
            else:
                changes['Tệp lệnh'] = [previous[0] if previous else '', document[0]]
        if not changes:
            return identity
    else:
        line_id = read_id(fields.get('line_id', ''))
        plan_id = read_id(fields.get('plan_id', ''))
        parent_id = read_id(fields.get('parent_id', ''))
        if parent_id:
            parent = order_rows(db, parent_id).fetchone()
            if not parent or parent['state'] != 'published' or not can_read_order(scope, parent):
                raise ValueError('Lệnh gốc phải là lệnh đã phát hành.')
            if (line_id and line_id != parent['line_id']) or (plan_id and plan_id != parent['plan_id']):
                raise ValueError('Lệnh bổ sung phải nối đúng dòng đơn bán hàng hoặc kế hoạch của lệnh gốc.')
            line_id, plan_id = parent['line_id'], parent['plan_id']
        product, dosage, packaging, unit, customer, own_sku = order_source(db, line_id, plan_id, editor=scope.get('plan_editor'))
        so_plan_links.validate_order(db, line_id, plan_id, sum(qty for _,qty in lots),event=fields.get('so_plan_event'))
        if parent_id and parent['own_sku_id']:
            own_sku = parent['own_sku_id']
        identity = db.execute("""INSERT INTO manufacturing_orders
            (code,line_id,plan_id,parent_id,product,dosage,packaging,unit,customer_id,own_sku_id,note,creator)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (code, line_id, plan_id, parent_id, product, dosage, packaging, unit, customer, own_sku, note, scope['actor'])).lastrowid
        changes = {}
    validate_line_allocation(db, identity, line_id, lots)
    if order:
        so_plan_links.validate_order(db, line_id, order['plan_id'],sum(qty for _,qty in lots),identity)
    for lot, _ in lots:
        if db.execute("""SELECT 1 FROM manufacturing_lots b JOIN manufacturing_orders m ON m.id=b.order_id
            WHERE m.id<>? AND m.product=? COLLATE NOCASE AND m.customer_id IS ? AND b.code=?""",
                      (identity, product, customer, lot)).fetchone():
            raise ValueError(f'Số lô {lot} đã được dùng cho sản phẩm này.')
    if order:
        db.execute('UPDATE manufacturing_orders SET code=?,note=?,revision=revision+1 WHERE id=?', (code, note, identity))
        db.execute('DELETE FROM manufacturing_lots WHERE order_id=?', (identity,))
    db.executemany('INSERT INTO manufacturing_lots(order_id,code,quantity) VALUES (?,?,?)',
                   ((identity, lot, quantity) for lot, quantity in lots))
    save_event(db, 'order', identity, scope, 'edit' if order else 'create', now, changes=changes, document=document)
    return identity


def order_save(db, scope, identity, fields, attachment, now):
    action = fields.get('action')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if identity is None:
            if action != 'create' or not scope['planning']:
                raise PermissionError
            return save_order_details(db, scope, None, fields, attachment, now)
        order = order_rows(db, identity).fetchone()
        if not can_read_order(scope, order):
            raise PermissionError
        if action == 'ack' and order['state'] == 'published':
            department = fields.get('department')
            if department not in ack_choices(db, scope, order):
                raise PermissionError
            event = save_event(db, 'order', identity, scope, action, now, note=DEPARTMENTS[department])
            db.execute('INSERT INTO manufacturing_receipts VALUES (?,?,?)', (identity, department, event))
            return identity
        if action == 'quality_enable' and order['state'] == 'published' and scope['quality_enable']:
            check_revision(order, fields)
            quality.enable_manufacturing(db, order, fields.get('lot', ''), fields.get('own_sku_id', ''), scope['actor'])
            return identity
        if action == 'lot_status' and order['state'] == 'published' and scope['production']:
            lot, status = fields.get('lot'), fields.get('status')
            previous = db.execute('SELECT code,state FROM manufacturing_lots WHERE order_id=? AND code=?', (identity, lot)).fetchone()
            if not previous or status not in LOT_STATES:
                raise ValueError('Chọn số lô và trạng thái hợp lệ.')
            if previous[0] in quality.controlled_lots(db, identity):
                raise ValueError('Cập nhật tiến độ trong hồ sơ chất lượng của lô này.')
            if status != previous[1]:
                db.execute('UPDATE manufacturing_lots SET state=? WHERE order_id=? AND code=?', (status, identity, lot))
                save_event(db, 'order', identity, scope, action, now, note=lot,
                           changes={'Tiến độ lô': [LOT_STATES[previous[1]], LOT_STATES[status]]})
            return identity
        if action not in order_actions(scope, order):
            raise PermissionError
        check_revision(order, fields)
        if action == 'edit':
            return save_order_details(db, scope, order, fields, attachment, now)
        if action in ('submit', 'submit_to_qa', 'plan_approve') and not latest_document(db, 'order_id', identity, include_data=False):
            raise ValueError('Đính kèm bản lệnh trước khi gửi duyệt.')
        note = field(fields, 'note', 1500, required=action in RETURNS)
        assignee = order['assignee']
        if action == 'assign':
            assignee = fields.get('assignee')
            recipients = eligible_qa(db)
            if assignee not in recipients:
                raise ValueError('Chọn nhân viên QA đang hoạt động.')
            note = f'{recipients[assignee]} · {assignee}'
        if action == 'check':
            if any(fields.get(key) != '1' for key in CHECKLIST):
                raise ValueError('Xác nhận đủ các mục trong checklist QA trước khi gửi duyệt.')
            note = ', '.join(CHECKLIST.values())
        if action == 'submit_to_qa':
            save_event(db, 'order', identity, scope, 'submit', now)
            action = 'plan_approve'
        if action == 'publish':
            lots = order_lots(db, identity)
            if not lots:
                raise ValueError('Lệnh sản xuất cần có ít nhất một lô trước khi phát hành.')
            sku = fields.get('own_sku_id', '')
            if not order['customer_id'] and not sku:
                sku = str(quality.expected_sku(db, order) or '')
            for code, _, _ in lots:
                quality.enable_manufacturing(db, order, code, sku, scope['actor'], require_spec=True)
            if sku:
                db.execute('UPDATE manufacturing_orders SET own_sku_id=? WHERE id=?', (sku, identity))
        state, rule = TRANSITIONS[action]
        holidays = {day for day, in db.execute('SELECT day FROM manufacturing_holidays')}
        due = working_deadline(now, rule, holidays)
        db.execute('UPDATE manufacturing_orders SET state=?,due=?,assignee=?,submitted=1,revision=revision+1 WHERE id=?',
                   (state, due, assignee, identity))
        save_event(db, 'order', identity, scope, action, now, note=note)
    return identity


def pending_orders(db, scope):
    if not can_open(scope):
        return
    teams = acknowledgment_teams(scope)
    first, second = (teams + ['', ''])[:2]
    candidates = rows(db, ORDER_SELECT + """ WHERE (m.state<>'published' AND (m.state<>'draft' OR m.due<>''))
        OR (m.state='published' AND EXISTS (SELECT 1 FROM (SELECT ? AS dept UNION SELECT ?) responsible
        WHERE responsible.dept<>'' AND NOT EXISTS (SELECT 1 FROM manufacturing_receipts r
        WHERE r.order_id=m.id AND r.department=responsible.dept)))""", (first, second))
    for order in candidates:
        if not can_read_order(scope, order):
            continue
        actions = [action for action in order_actions(scope, order) if action != 'edit']
        if order['state'] == 'published' and ack_choices(db, scope, order):
            actions = ['ack']
        if actions and (order['due'] or order['state'] != 'draft'):
            yield order, actions[0]


def manufacturing_queue(db, scope):
    for order, action in pending_orders(db, scope):
        item = (f'{ORDER_URL}/{order["id"]}', f'{order["code"]} · {order["product"]}', ACTIONS[action], order['due'])
        yield DecisionAction(*item) if action in ('plan_approve', 'check', 'qa_approve', 'publish') else item


def order_notices(db, scope):
    pending = {order['id']: (order, action) for order, action in pending_orders(db, scope)}
    if not pending:
        return
    for event, identity, actor in db.execute("""SELECT e.id,e.order_id,e.actor FROM manufacturing_events e
        WHERE e.id=(SELECT max(new.id) FROM manufacturing_events new WHERE new.order_id=e.order_id
                    AND new.action NOT IN ('ack','edit','lot_status'))
        AND NOT EXISTS (SELECT 1 FROM manufacturing_notice_reads r WHERE r.event_id=e.id AND r.username=?)
        ORDER BY e.id DESC""", (scope['actor'],)):
        if identity in pending and (actor != scope['actor'] or pending[identity][1] == 'ack'):
            order, action = pending[identity]
            yield event, identity, order['code'], order['product'], ACTIONS[action]


def mark_order_notices(db, scope, event=None):
    notices = [(notice, identity) for notice, identity, *_ in order_notices(db, scope)
               if event is None or notice == event]
    db.executemany('INSERT OR IGNORE INTO manufacturing_notice_reads VALUES (?,?)',
                   ((notice, scope['actor']) for notice, _ in notices))
    if event is not None and notices:
        db.commit()
        return notices[0][1]
    return None
