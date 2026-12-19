import attachment_store
import re
import sqlite3
from datetime import date

from auth import is_ceo, user_departments
from records import field, validated_attachments
from work_actions import DecisionAction
from workplace import task_event


URL = '/records/research-requests'
PATH = re.compile(URL + r'(?:/(new|[1-9][0-9]{0,17})(?:/files/([1-9][0-9]{0,17}))?)?')
MAX_PRODUCTS = 20
FORM_FIELDS = MAX_PRODUCTS * 2 + 12
EXTRA_PRODUCT_FIELDS = {f'{field}_{number}' for field in ('product', 'dosage') for number in range(2, MAX_PRODUCTS + 1)}
STATES = {'contract': 'Chờ ký hợp đồng', 'payment': 'Chờ xác nhận thanh toán',
          'support': 'Chờ TGĐ duyệt hỗ trợ', 'released': 'Đã chuyển R&D'}
FUNDING = {'': 'Chưa xác nhận', 'paid': 'Đã thanh toán', 'support': 'TGĐ đã duyệt hỗ trợ'}
ACTIONS = {'create': 'Lập yêu cầu', 'sign': 'Xác nhận đã ký hợp đồng',
           'edit_products': 'Chỉnh danh sách sản phẩm',
           'request_support': 'Trình TGĐ duyệt hỗ trợ', 'approve_support': 'Duyệt hỗ trợ phí nghiên cứu',
           'return_support': 'Yêu cầu bổ sung', 'confirm_payment': 'Xác nhận phí nghiên cứu'}
BASE = """FROM research_intakes r JOIN customers c ON c.id=r.customer_id
          LEFT JOIN workplace_tasks t ON t.id=r.task_id"""
VISIBLE = """(:admin OR :ceo OR (:sales AND (r.author=:actor OR c.owner=:actor))
             OR (:finance AND r.signed_on<>'') OR (:rnd AND r.state='released'))"""


def initialize_research_intakes(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS research_intakes (
            id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id),
            opportunity_id INTEGER UNIQUE REFERENCES opportunities(id), author TEXT NOT NULL REFERENCES users(username),
            product TEXT NOT NULL, dosage TEXT NOT NULL, description TEXT NOT NULL, due TEXT NOT NULL,
            contract_ref TEXT NOT NULL DEFAULT '', signed_on TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL, funding TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 0,
            task_id INTEGER UNIQUE REFERENCES workplace_tasks(id)
        );
        CREATE INDEX IF NOT EXISTS research_intake_customer ON research_intakes(customer_id,id);
        CREATE TABLE IF NOT EXISTS research_intake_additional_products (
            request_id INTEGER NOT NULL REFERENCES research_intakes(id), position INTEGER NOT NULL,
            product TEXT NOT NULL, dosage TEXT NOT NULL, PRIMARY KEY(request_id,position)
        );
        CREATE TABLE IF NOT EXISTS research_intake_events (
            id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES research_intakes(id),
            actor TEXT NOT NULL REFERENCES users(username), action TEXT NOT NULL, note TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS research_intake_history ON research_intake_events(request_id,id);
        CREATE TABLE IF NOT EXISTS research_intake_files (
            id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES research_intakes(id), name TEXT NOT NULL, data BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS research_intake_reads (
            event_id INTEGER NOT NULL REFERENCES research_intake_events(id), username TEXT NOT NULL REFERENCES users(username),
            PRIMARY KEY(event_id,username)
        );
    """)


def intake_scope(user, allowed):
    teams = user_departments(user)
    return {'actor': user[0], 'admin': user[1] == 'admin', 'ceo': is_ceo(user),
            'sales': 'sales' in teams and 'crm' in allowed,
            'workplace': 'tasks' in allowed,
            'finance': 'finance-hr' in teams and 'finance' in allowed,
            'rnd': 'rnd' in teams and ('rnd' in allowed or 'tasks' in allowed)}


def can_open(scope):
    return any(scope[key] for key in ('admin','ceo','sales','finance','rnd'))


def can_create(scope, owner=''):
    return scope['admin'] or (scope['sales'] and (not owner or owner == scope['actor']))


def intake_rows(db, scope, identity=None, *, customer=None):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    result = cursor.execute(f"""SELECT r.*,c.name AS customer,c.owner,t.status AS task_status,t.progress,t.closed_without_completion,
        (SELECT count(*) FROM research_intake_additional_products WHERE request_id=r.id) AS extra_products
        {BASE} WHERE {VISIBLE} AND (:identity IS NULL OR r.id=:identity)
        AND (:customer IS NULL OR r.customer_id=:customer) ORDER BY r.id DESC""",
                            dict(scope, identity=identity, customer=customer))
    return result.fetchone() if identity is not None else result.fetchall()


def crm_choices(db, scope):
    return db.execute("""SELECT id,name FROM customers WHERE :admin OR (:sales AND (coalesce(owner,'')='' OR owner=:actor))
                         ORDER BY name,id""", scope).fetchall()


def crm_source(db, scope, fields):
    customer = read_id(fields.get('customer_id', ''))
    opportunity = read_id(fields.get('opportunity_id', ''))
    product = ''
    if opportunity:
        linked = db.execute('SELECT customer_id,product FROM opportunities WHERE id=?', (opportunity,)).fetchone()
        if not linked or (customer and customer != linked[0]):
            raise ValueError('Chọn cơ hội thuộc đúng khách hàng trong CRM.')
        customer, product = linked
    if customer:
        row = db.execute('SELECT owner FROM customers WHERE id=?', (customer,)).fetchone()
        if not row:
            raise ValueError('Chọn khách hàng hợp lệ trong CRM.')
        if not can_create(scope, row[0]):
            raise PermissionError
    return customer, opportunity, product


def read_id(value):
    if not value:
        return None
    if not re.fullmatch(r'[1-9][0-9]{0,17}', value):
        raise ValueError('Mã hồ sơ không hợp lệ.')
    return int(value)


def read_date(values, key, label):
    try:
        return date.fromisoformat(values.get(key, '')).isoformat()
    except ValueError as error:
        raise ValueError(f'Nhập {label} hợp lệ.') from error


def signed_contract(fields, current):
    reference = field(fields, 'contract_ref', 120, required=True)
    signed = read_date(fields, 'signed_on', 'ngày ký hợp đồng')
    if signed > current:
        raise ValueError('Ngày ký hợp đồng không thể ở tương lai.')
    return reference, signed


def product_fields(fields):
    rows = [(fields.get('product', ''), fields.get('dosage', ''))]
    for number in range(2, MAX_PRODUCTS + 1):
        product, dosage = fields.get(f'product_{number}', ''), fields.get(f'dosage_{number}', '')
        if product or dosage:
            rows.append((product, dosage))
    return rows


def validate_products(fields):
    for key in fields:
        if key.startswith(('product_', 'dosage_')) and key not in EXTRA_PRODUCT_FIELDS:
            raise ValueError(f'Tối đa {MAX_PRODUCTS} dòng sản phẩm.')
    rows = []
    for index, (product, dosage) in enumerate(product_fields(fields), 1):
        product, dosage = product.strip(), dosage.strip()
        if not product or not dosage or len(product) > 150 or len(dosage) > 120:
            raise ValueError(f'Dòng {index}: Nhập tên sản phẩm (tối đa 150 ký tự) và dạng bào chế (tối đa 120 ký tự).')
        rows.append((product, dosage))
    return rows


def intake_products(db, row):
    return [(row['product'], row['dosage']), *db.execute(
        'SELECT product,dosage FROM research_intake_additional_products WHERE request_id=? ORDER BY position', (row['id'],))]


def save_additional_products(db, identity, products):
    db.execute('DELETE FROM research_intake_additional_products WHERE request_id=?', (identity,))
    db.executemany('INSERT INTO research_intake_additional_products VALUES (?,?,?,?)',
                   ((identity, index, product, dosage) for index, (product, dosage) in enumerate(products[1:], 2)))


def intake_actions(scope, row):
    state = row['state']
    actions = []
    controls = scope['admin'] or (scope['sales'] and (row['author'] == scope['actor'] or row['owner'] == scope['actor']))
    if controls and state in ('contract','payment'):
        actions.append('edit_products')
        actions.append('sign' if state == 'contract' else 'request_support')
    if scope['finance'] and state in ('payment','support'):
        actions.append('confirm_payment')
    if scope['ceo'] and state == 'support' and row['author'] != scope['actor']:
        actions.extend(('approve_support','return_support'))
    return actions


def release_to_research(db, row, actor):
    title = f'NC-{row["id"]:06d} · {row["product"]}'
    task = db.execute("""INSERT INTO workplace_tasks(title,description,origin,department,due)
                         VALUES (?,?,'rnd','rnd',?)""", (title, row['description'], row['due'])).lastrowid
    task_event(db, task, 'create', actor, 'rnd', 'rnd', 'Tiếp nhận yêu cầu nghiên cứu từ CRM.', 0)
    return task


def save_intake(db, scope, identity, fields, attachment, current):
    action = fields.get('action', '')
    files = validated_attachments(attachment)
    if files and action not in ('create','sign'):
        raise ValueError('Chỉ đính kèm tài liệu khi lập yêu cầu hoặc ghi nhận hợp đồng.')
    actor = scope['actor']
    with db:
        db.execute('BEGIN IMMEDIATE')
        note = ''
        if identity is None:
            if not can_create(scope) or action != 'create':
                raise PermissionError
            customer, opportunity, _ = crm_source(db, scope, fields)
            if not customer:
                raise ValueError('Chọn khách hàng từ CRM.')
            if opportunity and db.execute('SELECT 1 FROM research_intakes WHERE opportunity_id=?', (opportunity,)).fetchone():
                raise ValueError('Cơ hội đã có yêu cầu nghiên cứu. Mở yêu cầu hiện có từ CRM.')
            status = fields.get('contract_status', 'unsigned')
            if status not in ('unsigned','signed'):
                raise ValueError('Chọn tình trạng hợp đồng hợp lệ.')
            contract, signed = signed_contract(fields, current) if status == 'signed' else ('', '')
            products = validate_products(fields)
            identity = db.execute("""INSERT INTO research_intakes
                (customer_id,opportunity_id,author,product,dosage,description,due,contract_ref,signed_on,state)
                VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (customer, opportunity, actor, *products[0], field(fields, 'description', 2000, required=True),
                 read_date(fields, 'due', 'hạn phản hồi'), contract, signed, 'payment' if signed else 'contract')).lastrowid
            save_additional_products(db, identity, products)
        else:
            row = intake_rows(db, scope, identity)
            if not row or action not in intake_actions(scope, row):
                raise PermissionError
            if fields.get('revision') != str(row['revision']):
                raise ValueError('Yêu cầu đã thay đổi. Tải lại trang trước khi tiếp tục.')
            state, funding, task = 'payment', '', None
            if action == 'edit_products':
                products = validate_products(fields)
                previous = intake_products(db, row)
                if products == previous:
                    return identity
                state = row['state']
                before = '\n'.join(f'{product} · {dosage}' for product, dosage in previous)
                after = '\n'.join(f'{product} · {dosage}' for product, dosage in products)
                note = f'Trước khi sửa\n{before}\n\nSau khi sửa\n{after}'
                db.execute('UPDATE research_intakes SET product=?,dosage=? WHERE id=?', (*products[0], identity))
                save_additional_products(db, identity, products)
            elif action == 'sign':
                contract, signed = signed_contract(fields, current)
                db.execute('UPDATE research_intakes SET contract_ref=?,signed_on=? WHERE id=?', (contract, signed, identity))
            elif action == 'request_support':
                state, note = 'support', field(fields, 'note', 1500, required=True)
            elif action == 'return_support':
                note = field(fields, 'note', 1500, required=True)
            else:
                funding = 'paid' if action == 'confirm_payment' else 'support'
                note = field(fields, 'receipt', 120, required=True) if funding == 'paid' else field(fields, 'note', 1500)
                state, task = 'released', release_to_research(db, row, actor)
            db.execute('UPDATE research_intakes SET state=?,funding=?,task_id=?,revision=revision+1 WHERE id=?',
                       (state, funding, task, identity))
        db.execute('INSERT INTO research_intake_events(request_id,actor,action,note) VALUES (?,?,?,?)',
                   (identity, actor, action, note))
        db.executemany('INSERT INTO research_intake_files(request_id,name,data) VALUES (?,?,?)',
                       ((identity, name, attachment_store.put(db, data)) for name, data in files))
    return identity


def intake_queue(db, user, allowed):
    scope = intake_scope(user, allowed)
    for row in intake_rows(db, scope):
        for action in intake_actions(scope, row):
            if action in ('sign','approve_support','confirm_payment'):
                yield DecisionAction(f'{URL}/{row["id"]}', row['product'], ACTIONS[action], row['due'])
                break


PENDING_NOTICES = f"""{BASE} JOIN research_intake_events e ON e.id=(
    SELECT max(old.id) FROM research_intake_events old WHERE old.request_id=r.id
) WHERE {VISIBLE} AND e.actor<>:actor AND (
    (:finance AND r.state='payment')
    OR (:ceo AND r.state='support' AND r.author<>:actor)
    OR (:sales AND (r.author=:actor OR c.owner=:actor) AND (r.state='released' OR e.action='return_support'))
) AND NOT EXISTS (
    SELECT 1 FROM research_intake_reads seen WHERE seen.event_id=e.id AND seen.username=:actor
)"""


def intake_notices(db, scope):
    return db.execute("""SELECT e.id,r.id,r.product,r.state """ + PENDING_NOTICES + ' ORDER BY e.id DESC LIMIT 50', scope).fetchall()


def intake_notice_summary(db, scope):
    return db.execute('SELECT count(*),coalesce(max(e.id),0) ' + PENDING_NOTICES, scope).fetchone()


def read_intake_notice(db, scope, event=None):
    if event is None:
        db.execute('INSERT OR IGNORE INTO research_intake_reads SELECT e.id,:actor ' + PENDING_NOTICES, scope)
        return None
    row = db.execute(f"SELECT r.id {BASE} JOIN research_intake_events e ON e.request_id=r.id WHERE e.id=:event AND {VISIBLE}",
                     dict(scope, event=event)).fetchone()
    if row:
        with db:
            db.execute('INSERT OR IGNORE INTO research_intake_reads VALUES (?,?)', (event, scope['actor']))
        return row[0]
    return None
