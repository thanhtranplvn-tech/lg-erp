"""Operational registers. These records never replace the release decision on a quality lot."""
import json
import re
import sqlite3
from datetime import date

from auth import is_ceo, user_departments
import design_requests
import delivery_control
import legal_documents
import quality
import quality_incidents
from products import today
from records import field

URL = '/factory-controls'
TABS = {'overview': 'Cần quyết định', 'versions': 'Định mức và nhãn', 'suppliers': 'Nguồn cung',
        'equipment': 'Lịch máy', 'samples': 'Mẫu lưu', 'trace': 'Truy xuất'}


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS factory_reviews(
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL, subject TEXT NOT NULL,
            version INTEGER NOT NULL, title TEXT NOT NULL, document TEXT NOT NULL,
            details TEXT NOT NULL, author TEXT NOT NULL REFERENCES users(username),
            created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            status TEXT NOT NULL DEFAULT 'pending', reviewer TEXT REFERENCES users(username),
            decision TEXT, decided TEXT, expires TEXT NOT NULL DEFAULT '',
            UNIQUE(kind,subject,version), CHECK(reviewer IS NULL OR reviewer<>author));
        CREATE UNIQUE INDEX IF NOT EXISTS factory_pending ON factory_reviews(kind,subject) WHERE status='pending';
        CREATE INDEX IF NOT EXISTS factory_lookup ON factory_reviews(kind,status,subject,id);
        CREATE TABLE IF NOT EXISTS quality_source_clearances(
            review_id INTEGER NOT NULL REFERENCES factory_reviews(id),
            lot_id INTEGER NOT NULL REFERENCES quality_lots(id),
            revision INTEGER NOT NULL,
            event_id INTEGER NOT NULL UNIQUE REFERENCES quality_lot_events(id),
            PRIMARY KEY(review_id,lot_id,revision));
        -- A pending replacement does not cancel a suspension. A new suspension
        -- or a new lot disposition invalidates the earlier individual clearance.
        CREATE VIEW IF NOT EXISTS quality_source_blocks AS
            SELECT q.id AS lot_id, r.id AS review_id, r.version
            FROM factory_reviews r
            JOIN quality_lots q ON q.status='released' AND q.supplier_id IS NOT NULL
            JOIN material_lots l ON l.id=q.material_lot_id
                AND r.subject=q.supplier_id || '.' || l.material_id
            WHERE r.kind='suppliers' AND r.status='suspended'
              AND NOT EXISTS (SELECT 1 FROM factory_reviews newer
                  WHERE newer.kind=r.kind AND newer.subject=r.subject AND newer.version>r.version
                    AND newer.status IN ('approved','suspended'))
              AND NOT EXISTS (SELECT 1 FROM quality_source_clearances c
                  WHERE c.review_id=r.id AND c.lot_id=q.id AND c.revision=q.revision);
        CREATE TABLE IF NOT EXISTS factory_samples(
            id INTEGER PRIMARY KEY, lot INTEGER NOT NULL REFERENCES quality_lots(id),
            code TEXT NOT NULL UNIQUE COLLATE NOCASE, location TEXT NOT NULL, amount TEXT NOT NULL,
            due TEXT NOT NULL, author TEXT NOT NULL REFERENCES users(username), created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            closed TEXT, closed_by TEXT REFERENCES users(username), evidence TEXT);
        CREATE TABLE IF NOT EXISTS incident_lots(
            incident INTEGER NOT NULL REFERENCES quality_incidents(id), lot INTEGER NOT NULL REFERENCES quality_lots(id),
            actor TEXT NOT NULL REFERENCES users(username), reference TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(incident,lot));
        CREATE INDEX IF NOT EXISTS incident_lot_index ON incident_lots(lot,incident);
    """)


def scope(user, allowed):
    q = quality.scope_for(user, allowed)
    lead = user[1] == 'admin' or is_ceo(user)
    planner = 'planning' in user_departments(user) and bool({'warehouse','purchasing'} & allowed)
    equipment = 'maintenance' in user_departments(user) and 'maintenance' in allowed
    qa = q['qa']
    read = {'overview': lead, 'versions': qa or planner or q['production'],
            'suppliers': qa or planner, 'equipment': equipment or planner or q['production'] or qa,
            'samples': qa or q['qc'], 'trace': qa or q['qc']}
    write = {'versions': planner or qa, 'equipment': equipment,
             'suppliers': planner or qa, 'samples': qa or q['qc'],
             'trace': qa and quality_incidents.qa_member(user)}
    return dict(actor=user[0], tabs=[k for k in TABS if read[k] or lead], write=write,
                approve=q['qa_disposition'], user=user, allowed=allowed)


def records(db, sql, args=()):
    cur = db.cursor()
    cur.row_factory = sqlite3.Row
    return cur.execute(sql, args)


def pick(fields, key):
    value = fields.get(key,'')
    if not re.fullmatch('[1-9][0-9]{0,17}', value):
        raise ValueError('Chọn đúng hồ sơ trong danh sách.')
    return int(value)


def day(fields, key):
    try:
        return date.fromisoformat(fields.get(key,'')).isoformat()
    except ValueError:
        raise ValueError('Chọn ngày hợp lệ.') from None


def lots(db, specs=False):
    return records(db, """SELECT q.id,coalesce(l.lot,q.lot_code) code,coalesce(m.name,o.product) product,
        o.customer_id,o.code AS order_code,s.version,s.document,q.status
        FROM quality_lots q LEFT JOIN material_lots l ON q.material_lot_id=l.id
        LEFT JOIN purchase_materials m ON l.material_id=m.id LEFT JOIN manufacturing_orders o ON q.order_id=o.id
        LEFT JOIN quality_specs s ON s.lot_id=q.id AND s.version=(SELECT max(version) FROM quality_specs WHERE lot_id=q.id)
        WHERE ?=0 OR (s.state='approved' AND q.order_id IS NOT NULL) ORDER BY q.id DESC""",(int(specs),))


def versions(db, access):
    user, allowed = access['user'], access['allowed']
    designs = design_requests.visible_designs(db, design_requests.design_scope(user, allowed))
    labels = {f'{d["id"]}.{d["version"]}': (f'{d["title"]} · V{d["version"]}',d['customer_id'])
              for d in designs if d['category']=='packaging' and d['state'] in ('approved','handed')}
    legal = legal_documents.visible(db,legal_documents.legal_access(user,allowed))
    filings = {str(d['id']):(f'{d["title"]} · V{d["version"]}',d['customer_id']) for d in legal
               if d['id']==d['published'] and d['section']=='product' and not d['revoked_by']
               and (not d['expires'] or d['expires']>=today())}
    return labels, filings


def version_details(db, access, fields):
    lot = pick(fields,'lot')
    source = next((r for r in lots(db,True) if r['id']==lot),None)
    if not source:
        raise ValueError('Cần định mức lô đã được QA duyệt.')
    labels, filings = versions(db,access)
    links = {}
    for key, choices in (('primary',labels),('secondary',labels),('filing',filings)):
        selected = fields.get(key,'')
        if selected:
            if selected not in choices or choices[selected][1] not in (None,source['customer_id']):
                raise ValueError('Tài liệu không còn hiệu lực, khác khách hàng hoặc ngoài phạm vi được xem.')
            links[key] = selected
    if links.get('primary') and links.get('primary') == links.get('secondary'):
        raise ValueError('Kiểm tra hai phiên bản bao bì đang trùng nhau.')
    lines = list(db.execute("""SELECT material,required,artwork FROM quality_spec_items
                             WHERE lot_id=? AND version=? ORDER BY material""",(lot,source['version'])))
    if not lines:
        raise ValueError('Chưa có dòng định mức.')
    title = source['product']
    code = field(fields,'code',60,required=True)
    subject = json.dumps([source['customer_id'],code.casefold()])
    return subject, title, dict(code=code,lot=lot,spec=source['version'],lines=lines,links=links,
                                customer=source['customer_id'],basis=source['document'])


def validate_source(db, info):
    current = db.execute("SELECT version,state FROM quality_specs WHERE lot_id=? ORDER BY version DESC LIMIT 1",
                         (info['lot'],)).fetchone()
    if not current or tuple(current)!=(info['spec'],'approved'):
        raise ValueError('Định mức nguồn đã thay đổi.')
    for key, value in info['links'].items():
        if key == 'filing':
            valid = db.execute("""SELECT 1 FROM legal_document_versions v LEFT JOIN legal_revision_details r ON r.revision=v.id
                WHERE v.id=? AND v.approved_by IS NOT NULL AND r.revoked_by IS NULL AND (v.expires='' OR v.expires>=?)
                AND NOT EXISTS(SELECT 1 FROM legal_document_versions n WHERE n.document=v.document
                    AND n.version>v.version AND n.approved_by IS NOT NULL)""",(value,today())).fetchone()
        else:
            valid = db.execute("""SELECT 1 FROM design_requests WHERE id=? AND version=?
                               AND state IN ('approved','handed')""",value.split('.')).fetchone()
        if not valid:
            raise ValueError('Hồ sơ RA hoặc mẫu in đã thay đổi. Cần lập bản mới.')


def request_review(db, access, tab, fields):
    expires = ''
    if tab == 'versions':
        key, title, info = version_details(db,access,fields)
    elif tab == 'equipment':
        line = field(fields,'line',100,required=True)
        title = field(fields,'code',80,required=True)
        key = title.casefold()
        start, end = fields.get('start',''), fields.get('end','')
        if start or end:
            start, end = day(fields,'start'), day(fields,'end')
            if end < start:
                raise ValueError('Ngày kết thúc bảo trì phải từ ngày bắt đầu.')
        info = dict(line=line,start=start,end=end)
        expires = day(fields,'expires')
    else:
        supplier, material = pick(fields,'supplier'), pick(fields,'material')
        pair = db.execute("""SELECT s.name,m.name FROM suppliers s CROSS JOIN purchase_materials m
                           WHERE s.id=? AND m.id=?""",(supplier,material)).fetchone()
        if not pair:
            raise ValueError('Kiểm tra nhà cung cấp và vật tư.')
        key = f'{supplier}.{material}'
        title = ' · '.join(pair)
        info = dict(supplier=supplier,material=material,site=field(fields,'site',160,required=True))
        expires = day(fields,'expires')
        if expires < today():
            raise ValueError('Nguồn cung đã quá hạn đánh giá.')
    document = field(fields,'document',180,required=True)
    info['reason'] = field(fields,'reason',600,required=True)
    latest = db.execute("SELECT version,status,details FROM factory_reviews WHERE kind=? AND subject=? ORDER BY version DESC LIMIT 1",
                        (tab,key)).fetchone()
    if latest and latest[1]=='pending':
        raise ValueError('Đã có một bản chờ QA xem xét.')
    if latest and json.loads(latest[2]) == json.loads(json.dumps(info)) and latest[1]=='approved':
        last = db.execute("SELECT document,expires FROM factory_reviews WHERE kind=? AND subject=? AND version=?",
                          (tab,key,latest[0])).fetchone()
        if tuple(last)==(document,expires):
            raise ValueError('Đây là bản đã duyệt. Kiểm tra lại thay đổi.')
    db.execute("""INSERT INTO factory_reviews(kind,subject,version,title,document,details,author,expires)
               VALUES(?,?,?,?,?,?,?,?)""",(tab,key,(latest[0] if latest else 0)+1,title,document,
                                          json.dumps(info,ensure_ascii=False),access['actor'],expires))


def save(db, access, fields):
    actor, tab, action = access['actor'], fields.get('tab'), fields.get('action')
    if tab not in access['tabs'] or not access['write'].get(tab) and action not in ('approve','return','suspend'):
        raise PermissionError
    with db:
        db.execute('BEGIN IMMEDIATE')
        if tab in ('versions','equipment','suppliers'):
            if action=='submit':
                request_review(db,access,tab,fields)
            elif action in ('approve','return','suspend') and access['approve']:
                rid = pick(fields,'id')
                item = records(db,'SELECT * FROM factory_reviews WHERE id=? AND kind=?',(rid,tab)).fetchone()
                if not item or item['author']==actor and action!='suspend':
                    raise PermissionError
                if item['status'] != ('approved' if action=='suspend' else 'pending'):
                    raise ValueError('Bản này đã được xử lý.')
                decision = field(fields,'decision',600,required=True)
                if action=='approve':
                    if tab=='versions':
                        validate_source(db,json.loads(item['details']))
                    if item['expires'] and item['expires'] < today():
                        raise ValueError('Đã quá hạn. Trả hồ sơ để cập nhật.')
                    db.execute("""UPDATE factory_reviews SET status='superseded'
                        WHERE kind=? AND subject=? AND status='approved'""",(tab,item['subject']))
                if action=='suspend':
                    db.execute("""UPDATE factory_reviews SET status='suspended', decision=decision||char(10)||? WHERE id=?""",
                               (f'{today()} · {actor} · Tạm dừng · {decision}',rid))
                else:
                    db.execute("""UPDATE factory_reviews SET status=?,reviewer=?,decision=?,decided=CURRENT_TIMESTAMP
                               WHERE id=?""",('approved' if action=='approve' else 'returned',actor,decision,rid))
            else:
                raise PermissionError
        elif tab=='samples' and action=='close' and access['approve']:
            evidence=field(fields,'evidence',300,required=True)
            if not db.execute("""UPDATE factory_samples SET closed=CURRENT_TIMESTAMP,closed_by=?,evidence=?
                               WHERE id=? AND closed IS NULL""",(actor,evidence,pick(fields,'id'))).rowcount:
                raise ValueError('Mẫu không còn chờ xử lý.')
        elif tab in ('trace','samples') and action=='submit' and access['write'][tab]:
            lot=pick(fields,'lot')
            if not db.execute('SELECT 1 FROM quality_lots WHERE id=?',(lot,)).fetchone():
                raise ValueError('Không tìm thấy lô.')
            if tab=='samples':
                due = day(fields,'due')
                values = [field(fields,k,100,required=True) for k in ('code','location','amount')]
                if not db.execute("""INSERT INTO factory_samples(lot,code,location,amount,due,author)
                                  VALUES(?,?,?,?,?,?) ON CONFLICT(code) DO NOTHING""",(lot,*values,due,actor)).rowcount:
                    raise ValueError('Mã mẫu đã tồn tại.')
            else:
                incident = pick(fields,'incident')
                if not any(r['state'] not in ('draft','complete') for r in quality_incidents.rows(db,access['user'],incident)):
                    raise PermissionError
                if not db.execute("""INSERT INTO incident_lots(incident,lot,actor,reference)
                           VALUES(?,?,?,?) ON CONFLICT(incident,lot) DO NOTHING""",
                           (incident,lot,actor,field(fields,'reference',240,required=True))).rowcount:
                    raise ValueError('Lô đã gắn với hồ sơ này.')
        else:
            raise PermissionError
    return tab

def schedule_index(db, since):
    plans, machines = {}, {}
    for p in records(db,"""SELECT p.id,v.line,v.start,v.finish,v.product
            FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.published_version
            WHERE v.finish>=? AND NOT EXISTS (SELECT 1 FROM production_roadmap r
                WHERE r.plan_id=p.id AND r.milestone='manufacture' AND r.state IN ('done','skip'))
            ORDER BY v.start,p.id""",(since,)):
        plans.setdefault(p['line'].strip().casefold(),[]).append(p)
    for title, details, expires, status in db.execute("""SELECT title,details,expires,status FROM factory_reviews
            WHERE kind='equipment' AND status IN ('approved','suspended') AND id IN
            (SELECT max(id) FROM factory_reviews WHERE kind='equipment' AND status IN ('approved','suspended') GROUP BY subject)"""):
        info=json.loads(details)
        machines.setdefault(info['line'].strip().casefold(),[]).append((title,info,expires,status))
    stock = {}
    for plan, expires, physical in db.execute("""
            SELECT DISTINCT o.plan_id,l.expires,m.expiry FROM customer_material_reservations r
            JOIN customer_material_lots l ON l.id=r.lot
            JOIN manufacturing_orders o ON o.line_id=r.line AND o.customer_id=l.customer
            LEFT JOIN material_lots m ON m.material_id=l.material AND m.lot=l.batch
            WHERE r.state='reserved' AND o.plan_id IS NOT NULL"""):
        expiry = min((d for d in (expires, physical) if d), default='')
        stock.setdefault(plan, set()).add(expiry)
    return plans, machines, stock


def plan_risks(db, plan, index=None):
    if not plan['start'] or not plan['finish'] or not plan['line']:
        return []
    line = plan['line'].strip().casefold()
    plans, machines, stock = index or schedule_index(db,plan['start'])
    flags=[]
    dates = stock.get(plan['id'], set())
    if '' in dates:
        flags.append('Vật tư khách đã giữ chưa có hạn dùng. Đề nghị Kho kiểm tra.')
    expiry = min(filter(None, dates), default='')
    if expiry and expiry < plan['finish']:
        when = 'trước ngày bắt đầu' if expiry < plan['start'] else 'trong kỳ sản xuất'
        flags.append(f'Vật tư khách đã giữ hết hạn {when} ({expiry}). Kiểm tra lịch cấp và cấn trừ với Kho.')
    for other in plans.get(line,()):
        if other['start']>plan['finish']:
            break
        if other['id']!=plan['id'] and other['finish']>=plan['start']:
            flags.append(f'Trùng ngày với KHSX-{other["id"]:06d} ({other["start"]} – {other["finish"]}). Kiểm tra ca máy.')
    for title,info,expires,status in machines.get(line,()):
        if status=='suspended':
            flags.append(f'{title} đang tạm dừng.')
        elif expires < plan['finish']:
            flags.append(f'{title} cần kiểm tra hiệu chuẩn. Hạn {expires}.')
        if info['start'] and info['start']<=plan['finish'] and info['end']>=plan['start']:
            flags.append(f'{title} có lịch bảo trì {info["start"]} – {info["end"]}.')
    return flags


def impact(db, data):
    """Only compare exact item + artwork keys. A match is a review candidate."""
    matches=set()
    for material, amount, label in data['lines']:
        if not label:
            continue
        for lot, owner in db.execute("""SELECT l.lot,t.owner_id FROM material_lots l
                JOIN quality_stock_tags t ON t.material_lot_id=l.id WHERE l.material_id=? AND t.artwork=?""",
                (material,label)):
            if owner in (None,data['customer']):
                matches.add(f'Lô bao bì {lot} · {label}')
        for order, lot in db.execute("""SELECT m.code,q.lot_code FROM quality_spec_items i
                JOIN quality_lots q ON q.id=i.lot_id JOIN manufacturing_orders m ON m.id=q.order_id
                WHERE i.material=? AND i.artwork=? AND m.customer_id IS ? AND i.version=(
                SELECT max(version) FROM quality_specs WHERE lot_id=q.id)""",(material,label,data['customer'])):
            matches.add(f'{order} · Lô {lot}')
    return sorted(matches)


def dispatch_detail(db, lot):
    return records(db, f"""SELECT x.id,x.reference,x.quantity,d.id AS delivery,d.state,
            x.received,x.received_on,x.intercepted,x.recalled
            FROM ({delivery_control.DISPATCHES}) x LEFT JOIN deliveries d ON d.dispatch_id=x.id AND d.lot=x.lot_id
            WHERE x.lot_id=? ORDER BY x.id""",(lot,))


def plan_costs(db, po):
    from quotation_costing import get_estimate, tier_profit
    planned=net=0
    cache={}
    lines=db.execute("SELECT source,quantity,accepted_pricing FROM customer_po_lines WHERE po_id=?",(po,)).fetchall()
    if not lines:
        return None
    for source,qty,price in lines:
        match=re.fullmatch(r'quote:(\d+):(\d+):(\d+)',source)
        if not match or not price:
            return None
        quote,version,ordinal=map(int,match.groups())
        if (quote,version) not in cache:
            cache[quote,version]=get_estimate(db,quote,version) or {}
        products=cache[quote,version].get('products',[])
        if not 1<=ordinal<=len(products):
            return None
        product=products[ordinal-1]
        tier=next((t for t in product.get('tiers',[]) if t['quantity']==qty and not t.get('omit')),None)
        accepted=json.loads(price)
        if (not tier or 'cost' not in tier or accepted.get('vat')!=product.get('vat')
                or any(accepted.get(key)!=tier.get(key) for key in ('total','before_vat','after_vat'))):
            return None
        amounts=tier_profit(product,tier)
        net+=amounts['revenue']
        planned+=amounts['cost']
    return (net,planned) if net else None
