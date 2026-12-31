"""Explicit planning decisions. A link carries no production, dispatch or payment quantity."""
from collections import defaultdict
import json
import re
import unicodedata

from production_plans import get_plan, rows


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS so_plan_events (
            id INTEGER PRIMARY KEY,
            line_id INTEGER NOT NULL REFERENCES customer_po_lines(id),
            plan_id INTEGER NOT NULL,
            version INTEGER NOT NULL,
            action TEXT NOT NULL CHECK (action IN ('draft','link','unlink')),
            actor TEXT NOT NULL REFERENCES users(username),
            reason TEXT NOT NULL,
            so_quantity INTEGER NOT NULL,
            stamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(plan_id,version) REFERENCES production_plan_versions(plan_id,number)
        );
        CREATE INDEX IF NOT EXISTS so_plan_history ON so_plan_events(plan_id,id);
        CREATE INDEX IF NOT EXISTS so_line_plan_history ON so_plan_events(line_id,id);
    """)


# Keep the original draft lineage separate from the current explicit decision.
ACTIVE = """SELECT e.* FROM so_plan_events e
            WHERE e.action='link' AND e.id=(SELECT max(id) FROM so_plan_events WHERE plan_id=e.plan_id)"""


def normalized(value):
    return ' '.join(unicodedata.normalize('NFC', value or '').casefold().split())


def mismatch(plan, line):
    if not plan['customer_id'] or plan['customer_id'] != line['customer_id']:
        return 'Kiểm tra lại mã khách hàng trên kế hoạch.'
    if normalized(plan['product']) != normalized(line['product']):
        return 'Tên sản phẩm không khớp dòng đơn hàng.'
    if normalized(plan['unit']) != normalized(line['unit']):
        return 'Đơn vị tính không khớp dòng đơn hàng.'
    details = json.loads(plan['details'])
    for key, label in [('dosage','Dạng bào chế'), ('packaging','Quy cách đóng gói')]:
        if details.get(key) and line[key] and normalized(details[key]) != normalized(line[key]):
            return f'{label} không khớp dòng đơn hàng.'
    return ''


def statuses(db):
    """Only explicit links. A real manufacturing order has precedence over the reservation."""
    from manufacturing_orders import LOT_LOAD
    links = defaultdict(list)
    query = f"""
        SELECT e.*,date(e.stamp,'+7 hours') AS updated,p.published_version,
               v.quantity,v.delivery,v.unit, l.quantity AS current_qty,
               ({LOT_LOAD} WHERE m.line_id=e.line_id) AS allocated,
               ({LOT_LOAD} WHERE m.line_id=e.line_id AND m.plan_id=e.plan_id) AS used,
               EXISTS(SELECT 1 FROM manufacturing_orders WHERE plan_id=e.plan_id AND line_id=e.line_id) AS ordered,
               EXISTS(SELECT 1 FROM manufacturing_orders WHERE plan_id=e.plan_id AND line_id IS NOT e.line_id) AS conflict,
               d.state AS delivery_state
          FROM ({ACTIVE}) e JOIN production_plans p ON p.id=e.plan_id
          JOIN production_plan_versions v ON v.plan_id=e.plan_id AND v.number=e.version
          JOIN customer_po_lines l ON l.id=e.line_id
          LEFT JOIN production_roadmap d ON d.plan_id=e.plan_id AND d.milestone='delivery'"""
    for record in rows(db, query):
        entry = dict(record)
        issue = ''
        if entry['conflict']:
            issue = 'Lệnh đã dùng kế hoạch này cho nguồn khác.'
        elif entry['published_version'] != entry['version']:
            issue = 'Kế hoạch đã đổi phiên bản. Đối chiếu lại bản phát hành.'
        elif entry['used'] > entry['quantity']:
            issue = 'Tổng lượng đã lập lệnh vượt số lượng của kế hoạch.'
        elif entry['used'] < entry['quantity']:
            if entry['delivery_state'] in ('done','skip'):
                issue = 'Mốc giao đã kết thúc khi chưa có lệnh nối dòng đơn.'
            elif entry['so_quantity'] != entry['current_qty']:
                issue = 'Số lượng đặt đã thay đổi. Đối chiếu lại kế hoạch.'
        entry['issue'] = issue
        links[entry['line_id']].append(entry)
    for entries in links.values():
        if pending(entries) + entries[0]['allocated'] > entries[0]['current_qty']:
            for entry in entries:
                if entry['used'] < entry['quantity'] and not entry['issue']:
                    entry['issue'] = 'Tổng kế hoạch chờ lập lệnh vượt số lượng còn lại trên đơn.'
    return dict(links)


def pending(entries):
    return sum(x['quantity'] - x['used'] for x in entries if not x['issue'])


def get_line(db, raw):
    from manufacturing_orders import LOT_LOAD
    if not re.fullmatch('[1-9][0-9]{0,17}', raw):
        raise ValueError('Chọn dòng sản phẩm trên đơn bán hàng.')
    item = rows(db, f"""SELECT l.*,p.delivery,p.revision,p.customer_id,c.owner, c.name AS customer,
                               ({LOT_LOAD} WHERE m.line_id=l.id) AS allocated
                          FROM customer_po_lines l JOIN customer_pos p ON p.id=l.po_id
                          JOIN customers c ON c.id=p.customer_id WHERE l.id=?""", (raw,)).fetchone()
    if item is None:
        raise ValueError('Không tìm thấy sản phẩm của đơn.')
    return item


def seed(db, scope, raw):
    from manufacturing_orders import can_track_po
    if not scope or not scope['plan_editor']:
        raise PermissionError
    line = get_line(db, raw)
    if not can_track_po(scope, line['owner']):
        raise PermissionError
    if db.execute("""SELECT 1 FROM so_plan_events e JOIN production_plans p ON p.id=e.plan_id
                     WHERE e.line_id=? AND e.action='draft' AND p.published_version IS NULL""",
                  (line['id'],)).fetchone():
        raise ValueError('Đã lập kế hoạch chờ phát hành. Mở lại từ lịch sử liên kết trên đơn.')
    remaining = line['quantity'] - line['allocated'] - pending(statuses(db).get(line['id'], []))
    if remaining <= 0:
        raise ValueError('Dòng đơn đã đủ số lượng trên kế hoạch hoặc lệnh.')
    return line, remaining


def record_event(db, scope, line, plan, action, reason):
    db.execute("""INSERT INTO so_plan_events(line_id,plan_id,version,action,actor,reason,so_quantity)
                  VALUES(?,?,?,?,?,?,?)""", (line['id'],plan['id'],plan['version'],action,
                                            scope['actor'],reason,line['quantity']))
    db.execute("UPDATE customer_pos SET revision=revision+1 WHERE id=?", (line['po_id'],))


def record_draft(db, scope, fields, identity):
    line, available = seed(db, scope, fields['so_line'])
    if str(line['revision']) != fields.get('so_revision'):
        raise ValueError('Đơn đã thay đổi. Mở lại từ dòng đơn trước khi tạo kế hoạch.')
    plan = get_plan(db, identity)
    if plan['author'] != scope['actor']:
        raise PermissionError
    problem = mismatch(plan, line)
    if problem:
        raise ValueError(problem)
    if plan['quantity'] > available:
        raise ValueError('Số lượng dự kiến vượt phần còn lại của dòng đơn.')
    record_event(db, scope, line, plan, 'draft', 'Khởi tạo từ dòng đơn bán hàng')


def available_plans(db, customer):
    """Offer open, published versions only. A draft is never used in matching."""
    return rows(db, f"""
        SELECT p.id,v.number AS version,v.customer_id,v.product,v.unit,v.details,v.quantity,v.delivery,v.lot,
               coalesce((SELECT max(id) FROM so_plan_events WHERE plan_id=p.id),0) AS event
          FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.published_version
          LEFT JOIN production_roadmap d ON d.plan_id=p.id AND d.milestone='delivery'
         WHERE v.customer_id=? AND v.quantity>0 AND coalesce(d.state,'') NOT IN ('done','skip')
           AND NOT EXISTS(SELECT 1 FROM manufacturing_orders WHERE plan_id=p.id)
           AND NOT EXISTS(SELECT 1 FROM ({ACTIVE}) WHERE plan_id=p.id)
         ORDER BY v.delivery,p.id""", (customer,)).fetchall()


def save(db, scope, sale, fields):
    """Called under the same immediate transaction and revision check as SO editing."""
    line = get_line(db, fields.get('line',''))
    if line['po_id'] != sale['id']:
        raise ValueError('Sản phẩm không thuộc đơn này.')
    reason = fields.get('reason','').strip()
    if not reason or len(reason)>240:
        raise ValueError('Nhập căn cứ liên kết hoặc lý do gỡ, tối đa 240 ký tự.')
    target = fields.get('target','')
    if not re.fullmatch(r'[1-9][0-9]{0,17}:[1-9][0-9]{0,17}:[0-9]{1,18}', target):
        raise ValueError('Chọn kế hoạch và đúng phiên bản cần đối chiếu.')
    plan_id, version, event = map(int, target.split(':'))
    entries = statuses(db).get(line['id'],[])
    if fields['action'] == 'so_plan_unlink':
        current = next((e for e in entries if (e['plan_id'],e['version'],e['id'])==(plan_id,version,event)), None)
        if not current:
            raise ValueError('Liên kết đã thay đổi. Mở lại đơn để kiểm tra.')
        if current['ordered'] and not current['issue']:
            raise ValueError('Kế hoạch đã được dùng trên lệnh sản xuất.')
        plan = get_plan(db, plan_id, version=version)
        record_event(db, scope, line, plan, 'unlink', reason)
        return
    plan = next((p for p in available_plans(db, sale['customer_id'])
                 if (p['id'],p['version'],p['event']) == (plan_id,version,event)), None)
    if not plan:
        raise ValueError('Kiểm tra lại khách hàng, phiên bản phát hành và kế hoạch còn trống.')
    problem = mismatch(plan, line)
    if problem:
        raise ValueError(problem)
    if plan['quantity'] > line['quantity'] - line['allocated'] - pending(entries):
        raise ValueError('Số lượng kế hoạch vượt phần còn lại của dòng đơn.')
    record_event(db, scope, line, plan, 'link', reason)


def validate_order(db, line, plan, quantity, order_id=None, *, event=''):
    """Prevent consuming a plan on another line, including concurrent creation from a stale form."""
    if event and not db.execute(f"""SELECT 1 FROM ({ACTIVE}) WHERE id=? AND line_id=? AND plan_id=?""",
                                (event,line,plan)).fetchone():
        raise ValueError('Liên kết đã thay đổi. Mở lại dòng đơn để lập lệnh.')
    if not db.execute("SELECT 1 FROM so_plan_events WHERE line_id=? OR plan_id=? LIMIT 1",
                      (line, plan)).fetchone():
        return
    from manufacturing_orders import LOT_LOAD
    linked = statuses(db)
    if plan:
        for key, entries in linked.items():
            for e in entries:
                if e['plan_id'] != plan:
                    continue
                if line != key or e['issue']:
                    raise ValueError('Kế hoạch có liên kết khác hoặc cần đối chiếu lại. Mở dòng đơn để kiểm tra.')
                previous = db.execute(f"{LOT_LOAD} WHERE m.plan_id=? AND m.id IS NOT ?", (plan,order_id)).fetchone()[0]
                if quantity+previous>e['quantity']:
                    raise ValueError('Sản lượng vượt số lượng trên kế hoạch đã liên kết.')
    if line:
        reserved = pending([e for e in linked.get(line,[]) if e['plan_id']!=plan])
        if reserved:
            used = db.execute(f"{LOT_LOAD} WHERE m.line_id=? AND m.id IS NOT ?", (line,order_id)).fetchone()[0]
            total = db.execute("SELECT quantity FROM customer_po_lines WHERE id=?", (line,)).fetchone()[0]
            if reserved+used+quantity>total:
                raise ValueError('Số lượng đang dành cho kế hoạch đã nối. Lập lệnh từ kế hoạch đó hoặc gỡ liên kết trước.')
