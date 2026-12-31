"""Read-only delivery risk signals. Join SO, plans and lots only by ERP keys."""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from auth import DEPARTMENTS, is_ceo
from customer_materials import SCALE
import deliveries
import manufacturing_orders as mo
from production_plans import ROADMAP, TEAMS, plan_read_role, rows
import quality
import so_plan_links
from so_tracking import TEAMS as FORECAST_TEAMS


def day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        return ''


def display(value):
    return '/'.join(reversed(value.split('-')))


@dataclass
class Watch:
    title: str
    href: str
    due: str
    owner: str
    updated: str
    closed: bool
    info: str
    issues: list = field(default_factory=list)
    plans: set = field(default_factory=set)
    has_lot: bool = False
    qa_hold: bool = False
    references: dict = field(default_factory=dict)

    def touch(self, stamp):
        self.updated = max(self.updated, day(stamp))

    def flag(self, severity, label, detail, href='', owner='', *, priority=False):
        signal = (severity, label, detail, href or self.href, owner or self.owner)
        if priority:
            self.issues.insert(0, signal)
        else:
            self.issues.append(signal)

    def row(self):
        if not self.due:
            self.flag(3, 'Thiếu hạn giao', 'Chưa có ngày giao')
        if not self.updated:
            self.flag(3, 'Thiếu cập nhật', 'Chưa có mốc cập nhật')
        self.issues.sort(key=lambda item: item[0])
        severity, label, _, href, owner = self.issues[0] if self.issues else (4, 'Đang theo dõi', '', self.href, self.owner)
        details = list(dict.fromkeys(item[2] for item in self.issues))
        summary = details[:3]
        if len(details) > 3:
            summary.append(f'Còn {len(details)-3} điểm cần xem')
        links = {self.href: 'Hồ sơ gốc'}
        for _, tag, _, path, _ in self.issues:
            links.setdefault(path, tag)
        for path, tag in self.references.items():
            links.setdefault(path, tag)
        links.pop(href, None)
        return dict(title=self.title, detail=' · '.join([self.info, *summary]), owner=owner, due=self.due,
                    updated=self.updated, href=href, label=label, severity=severity,
                    complete=not any(i[0] == 3 for i in self.issues), qa_hold=self.qa_hold,
                    links=[(text, path) for path, text in links.items()][:3])


def sales_lines(db, current):
    watches = {}
    missing_eta = set()
    for r in rows(db, """
        WITH receipts AS (
          SELECT m.line_id, sum(r.quantity) AS received, max(date(r.recorded,'+7 hours')) AS last_update
          FROM delivery_receipts r JOIN quality_dispatches x ON x.id=r.dispatch_id
          JOIN quality_lots q ON q.id=x.lot_id JOIN manufacturing_orders m ON m.id=q.order_id
          GROUP BY m.line_id
        )
        SELECT p.id AS po,l.id,l.product,l.unit,l.quantity,p.delivery,coalesce(r.received,0) AS received,
               r.last_update,coalesce(nullif(u.full_name,''),c.owner,'') AS owner,
               f.expected,f.response_due,f.team,f.updated,trim(f.blocker)<>'' AS blocker,
               (SELECT max(date(happened,'+7 hours')) FROM manufacturing_events e
                WHERE e.po_id=p.id AND e.action IN ('create','edit')) AS stamp
          FROM customer_pos p JOIN customer_po_lines l ON l.po_id=p.id JOIN customers c ON c.id=p.customer_id
          LEFT JOIN users u ON u.username=c.owner
          LEFT JOIN so_line_forecasts f ON f.line_id=l.id
          LEFT JOIN receipts r ON r.line_id=l.id ORDER BY p.id,l.id"""):
        due, expected, response = map(day, (r['delivery'],r['expected'],r['response_due']))
        received, ordered = r['received'], r['quantity']
        team = FORECAST_TEAMS.get(r['team'], '')
        owner = team or ('KD · ' + r['owner'] if r['owner'] else '')
        quantities = f'{received:,}/{ordered:,}'.replace(',', '.')
        info = f"Khách nhận {quantities} {r['unit']}"
        if expected:
            info += ' · Dự kiến giao ' + display(expected)
        item = Watch(f"{mo.sales_order_code(r['po'])} · {r['product']}", f"{mo.PO_URL}/{r['po']}#so-line-{r['id']}",
                     due, owner, max(day(r['stamp']), day(r['updated']), day(r['last_update'])), received >= ordered, info)
        watches[r['id']] = item
        if item.closed:
            continue
        if due and due < current:
            item.flag(1, 'Quá hạn giao SO', 'Khách chưa xác nhận đủ số lượng')
        if expected and due and expected > due:
            item.flag(1, 'Dự kiến trễ giao', 'Dự kiến sau hạn SO')
        elif expected and expected < current:
            item.flag(2, 'Đã qua ngày dự kiến', 'Cần cập nhật lịch giao')
        if response and response < current:
            item.flag(2, 'Kiểm tra phản hồi', f'Mốc phản hồi {display(response)} đã qua')
        elif r['blocker']:
            item.flag(2, 'Chờ phối hợp', 'Có việc đang chờ' + (' · Hạn phản hồi ' + display(response) if response else ''))
        if not expected or not day(r['updated']):
            missing_eta.add(r['id'])
            item.flag(3, 'Thiếu dự báo', 'Thiếu ngày dự kiến giao hoặc ngày cập nhật')
    return watches, missing_eta


def published(db):
    return {r['id']:r for r in rows(db, """
        SELECT p.id,p.version,v.number,v.product,v.delivery,v.response_due,
               d.state AS delivery_state,
               (SELECT max(date(created_at,'+7 hours')) FROM production_plan_events e
                WHERE e.plan_id=p.id AND e.version=v.number) AS recorded
          FROM production_plans p JOIN production_plan_versions v
            ON v.plan_id=p.id AND v.number=p.published_version
          LEFT JOIN production_roadmap d ON d.plan_id=p.id AND d.milestone='delivery'""")}


def plan_url(plan):
    url = f"/production-plans/{plan['id']}"
    return url if plan['version'] == plan['number'] else url + f"?version={plan['number']}"


def plan_checks(db, plans, targets, current):
    for key, plan in plans.items():
        when = day(plan['delivery'])
        href = plan_url(plan)
        for item in targets[key]:
            if item.closed or plan['delivery_state'] in ('done','skip'):
                continue
            item.touch(plan['recorded'])
            if when and when < current:
                item.flag(1, 'Quá mốc giao KHSX', f'Chưa chốt mốc giao {display(when)}', href+'#milestone-delivery', 'KHVT – Kho')
            elif when and item.due and when > item.due:
                item.flag(1, 'Lịch sản xuất vượt hạn', f'KHSX dự kiến giao {display(when)}', href+'#milestone-delivery', 'KHVT – Kho')

    for r in rows(db, """
        SELECT c.plan_id,c.department,c.expected,c.result,coalesce(nullif(u.full_name,''),t.owner) AS owner,
               (SELECT max(date(e.created_at,'+7 hours')) FROM workplace_events e WHERE e.task_id=t.id
                 AND e.action IN ('complete','update')) AS stamp
        FROM production_coordination c JOIN production_plans p ON c.plan_id=p.id AND c.version=p.published_version
        JOIN workplace_tasks t ON t.id=c.task_id LEFT JOIN users u ON u.username=t.owner"""):
        key, team = r['plan_id'], r['department']
        plan = plans.get(key)
        if team not in TEAMS or not plan or plan['delivery_state'] in ('done','skip'):
            continue
        when, response = day(r['expected']), day(plan['response_due'])
        owner = ' · '.join(filter(None, (DEPARTMENTS[team], r['owner'])))
        path = plan_url(plan) + '#team-' + team
        for item in targets[key]:
            if item.closed:
                continue
            item.touch(r['stamp'])
            if r['result'] == 'blocked':
                due = min(filter(None, (item.due, day(plan['delivery']))), default='')
                if due and when > due:
                    item.flag(1, 'Xử lý vượt hạn giao', f'{DEPARTMENTS[team]} dự kiến xử lý {display(when)} sau mốc giao {display(due)}', path, owner)
                elif not when:
                    message = f'{DEPARTMENTS[team]} · Thiếu ngày dự kiến xử lý'
                    item.flag(2, 'Vướng phối hợp', message, path, owner)
                    item.flag(3, 'Thiếu dự kiến xử lý', message, path, owner)
                else:
                    info = ('Quá ngày dự kiến xử lý ' if when < current else 'Dự kiến xử lý ') + display(when)
                    item.flag(2, 'Vướng phối hợp', f'{DEPARTMENTS[team]} · {info}', path, owner)
            elif r['result']=='waiting' and response and response < current:
                item.flag(2, 'Quá hạn phản hồi', f'{DEPARTMENTS[team]} chưa phản hồi · Hạn {display(response)}', path, owner)

    for key,step,state,end,stamp in db.execute("""
        SELECT plan_id,milestone,state,expected_end,date(updated_at,'+7 hours') FROM production_roadmap"""):
        plan = plans.get(key)
        if not plan or step not in ROADMAP or plan['delivery_state'] in ('done','skip'):
            continue
        title, team = ROADMAP[step]
        end = day(end)
        path = plan_url(plan) + '#milestone-' + step
        for item in targets[key]:
            if item.closed:
                continue
            item.touch(stamp)
            if state in ('done','skip'):
                continue
            due = min(filter(None, (item.due,day(plan['delivery']))), default='')
            if due and end > due:
                item.flag(1, 'Công đoạn vượt hạn giao', f'{title} dự kiến {display(end)} sau mốc {display(due)}', path, DEPARTMENTS[team])
            elif state=='blocked' or (end and end < current and (step!='delivery' or end!=plan['delivery'])):
                label = 'Vướng công đoạn' if state=='blocked' else 'Quá hạn công đoạn'
                item.flag(2, label, title + (f' · Mốc {display(end)}' if end else ''), path, DEPARTMENTS[team])


def customer_claims(db):
    """Batch customer_materials.check_allocation, in physical units, before deducting issued stock."""
    claims, held = defaultdict(dict), set()
    for source, hold, line, quantity in db.execute("""
        SELECT q.id,c.held,r.line,sum(r.quantity)
        FROM customer_material_lots c JOIN material_lots m ON m.material_id=c.material AND m.lot=c.batch
        JOIN quality_stock_tags t ON t.material_lot_id=m.id AND t.owner_id=c.customer
        JOIN quality_lots q ON q.material_lot_id=m.id
        LEFT JOIN customer_material_reservations r ON r.lot=c.id AND r.state IN ('reserved','issue')
        GROUP BY q.id,c.held,r.line"""):
        if hold:
            held.add(source)
        elif line:
            claims[source][line] = Decimal(quantity) / SCALE
    return claims, held


def material_checks(db, pending, current):
    """Batch the same balance/ownership/artwork rules as quality.eligible_stock, per lot."""
    if not pending:
        return
    used, issued, stock = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)
    claims, held = customer_claims(db)
    reserved = defaultdict(Decimal)
    for target, source, qty, material, code, status, expiry, line, blocked in db.execute("""
        SELECT x.lot_id,x.material_id,x.quantity,l.material_id,l.lot,q.status,l.expiry,m.line_id,
               EXISTS(SELECT 1 FROM quality_source_blocks b WHERE b.lot_id=q.id)
        FROM quality_material_use x JOIN quality_lots q ON x.material_id=q.id
        JOIN quality_lots p ON x.lot_id=p.id JOIN manufacturing_orders m ON p.order_id=m.id
        JOIN material_lots l ON l.id=q.material_lot_id"""):
        used[source] += Decimal(qty)
        if line in claims.get(source, {}):
            claims[source][line] = max(0, claims[source][line] - Decimal(qty))
        if target not in pending:
            continue
        issued[target,material] += Decimal(qty)
        if blocked or status!='released' or day(expiry) < current:
            item = pending[target][0]
            item.flag(1, 'Vật tư bị chặn', f'Lô vật tư {code} chưa đủ điều kiện chạy', f'{quality.URL}/{source}', 'QA · Kho')
    for source, material, owner, artwork, qty in db.execute("""
        SELECT q.id,l.material_id,t.owner_id,t.artwork,coalesce(q.material_opening_quantity,l.quantity)
        FROM quality_lots q JOIN material_lots l ON l.id=q.material_lot_id
        JOIN quality_stock_tags t ON t.material_lot_id=l.id
        WHERE q.status='released' AND l.expiry>=?
          AND NOT EXISTS (SELECT 1 FROM quality_source_blocks b WHERE b.lot_id=q.id)""", (current,)):
        if source in held:
            continue
        promised = claims.get(source, {})
        free = Decimal(qty) - used[source] - sum(promised.values())
        stock[material,owner,artwork] += max(0, free)
        for line, claim in promised.items():
            reserved[material,owner,artwork,line] += max(0, free + claim) - max(0, free)

    checked = set()
    for target, material, required, artwork, name, unit in db.execute("""
        SELECT i.lot_id,i.material,i.required,i.artwork,m.name,m.unit
        FROM quality_specs s JOIN quality_spec_items i ON s.lot_id=i.lot_id AND s.version=i.version
        JOIN purchase_materials m ON i.material=m.id JOIN quality_lots q ON q.id=s.lot_id
        WHERE q.status='pending' AND s.state='approved'
          AND s.version=(SELECT max(version) FROM quality_specs WHERE lot_id=s.lot_id)"""):
        if target not in pending:
            continue
        checked.add(target)
        item, client, lot, line = pending[target]
        required_to_issue = Decimal(required) - issued[target,material]
        available = stock[material,None,artwork]
        if client:
            available += stock[material,client,artwork] + reserved[material,client,artwork,line]
        shortage = required_to_issue - available
        if shortage > 0:
            amount = f'{shortage:f}'.replace('.', ',')
            item.flag(1, 'Thiếu vật tư khả dụng', f'Lô {lot} thiếu {amount} {unit} {name}', f'{quality.URL}/{target}', 'KHVT – Kho')
    for target in sorted(pending.keys() - checked):
        item, _, lot, _ = pending[target]
        item.flag(3, 'Chưa đối chiếu vật tư', f'Lô {lot} chưa có định mức được duyệt', f'{quality.URL}/{target}', 'KHVT – Kho')


def production_checks(db, lines, separate, current, delivery_scope):
    pending, lots = {}, {}
    for r in rows(db, """
        SELECT m.id,m.code,m.customer_id,m.line_id,m.plan_id,q.id AS lot,q.lot_code,q.status,
               (SELECT max(date(happened,'+7 hours')) FROM quality_lot_events e WHERE e.lot_id=q.id) AS stamp
          FROM manufacturing_orders m LEFT JOIN quality_lots q ON q.order_id=m.id ORDER BY m.id,q.id"""):
        item = lines.get(r['line_id']) if r['line_id'] else separate.get(r['plan_id'])
        if not item:
            continue
        item.references[f"{mo.ORDER_URL}/{r['id']}"] = r['code']
        if not r['lot']:
            continue
        item.has_lot = True
        lots[r['lot']] = item
        item.touch(r['stamp'])
        if item.closed:
            continue
        if r['status'] in ('held','qa_fail','retest','rejected'):
            state = quality.STATES[r['status']][0]
            item.qa_hold |= r['status'] == 'held'
            item.flag(1, 'Lô cần rà soát', f"Lô {r['lot_code']} · {state}", f"{quality.URL}/{r['lot']}",
                      'QA · QC', priority=r['status']=='held')
        if r['status']=='pending':
            pending[r['lot']] = item, r['customer_id'], r['lot_code'], r['line_id']
    material_checks(db, pending, current)

    updates = dict(db.execute("SELECT delivery,max(date(stamp,'+7 hours')) FROM delivery_history GROUP BY delivery"))
    for delivery in deliveries.rows(db, delivery_scope, active=True):
        item = lots.get(delivery['lot'])
        if not item:
            continue
        path = f"{deliveries.URL}/{delivery['id']}"
        code = f"GH-{delivery['id']:06d}"
        when = day(delivery['due'])
        if delivery['qa_pending']:
            item.closed = False
            item.qa_hold |= delivery['status'] == 'held'
            item.flag(1, 'QA sau xuất kho', f'{code} · Chờ đối chiếu và QA chốt', path, 'QA · Kho', priority=True)
        elif not item.closed:
            if when and when < current:
                item.flag(1, 'Quá ngày giao trên phiếu', f'{code} · Ngày giao {display(when)}', path, 'Kho · Giao nhận')
            elif item.due and when > item.due:
                item.flag(1, 'Phiếu giao vượt hạn', f'{code} · Hẹn giao {display(when)}', path, 'Kho · Giao nhận')
            elif delivery['state'] in ('held','returned'):
                item.flag(2, 'Vướng giao hàng', f"{code} · {deliveries.STATES[delivery['state']]}", path, 'Kho · Giao nhận')
        item.touch(updates.get(delivery['id']))


def snapshot(db, user, allowed, current):
    scope = mo.scope_for(user, allowed)
    delivery_scope = deliveries.scope_for(user, allowed)
    if not (is_ceo(user) and mo.can_open(scope) and mo.can_read_po(scope, None)
            and plan_read_role(user, allowed) and quality.can_view(quality.scope_for(user, allowed))
            and deliveries.permitted(delivery_scope)):
        raise PermissionError
    lines, missing = sales_lines(db, current)
    plans = published(db)
    targets = defaultdict(list)
    independent = set()
    for line, plan in db.execute("SELECT DISTINCT line_id,plan_id FROM manufacturing_orders WHERE plan_id IS NOT NULL"):
        if line is None:
            independent.add(plan)
        if line in lines and plan in plans:
            targets[plan].append(lines[line])
            lines[line].plans.add(plan)
            lines[line].references[plan_url(plans[plan])] = f'KHSX-{plan:06d}'
    projected = set()
    for line, entries in so_plan_links.statuses(db).items():
        item = lines.get(line)
        if not item or item.closed:
            continue
        for link in entries:
            key = link['plan_id']
            item.touch(link['updated'])
            if link['issue']:
                item.flag(2, 'Đối chiếu liên kết', f'KHSX-{key:06d} · {link["issue"]}', owner='KHVT – Kho')
                item.flag(3, 'Thiếu đối chiếu', 'Cần xác nhận lại liên kết')
            elif not link['ordered'] and key in plans:
                # Pull deadlines across the explicit relationship, never receipts or QA quantities.
                projected.add(line)
                targets[key].append(item)
                href = plan_url(plans[key])
                item.references[href] = f'KHSX-{key:06d} · Dự kiến'
                item.flag(3, 'Chờ lập lệnh', f'KHSX-{key:06d} đã nối dự kiến, chưa lập lệnh')
    separate = {}
    for key, plan in plans.items():
        if targets[key] and key not in independent:
            continue
        reason = 'Có lệnh chưa nối dòng SO' if key in independent else 'Mốc KHSX, chưa nối dòng SO'
        separate[key] = Watch(f"KHSX-{key:06d} · {plan['product']}", plan_url(plan), day(plan['delivery']),
                              'KHVT – Kho', '', plan['delivery_state'] in ('done','skip'),
                              f"V{plan['number']} · {reason}")
        targets[key].append(separate[key])
    production_checks(db, lines, separate, current, delivery_scope)
    plan_checks(db, plans, targets, current)
    active = [item for item in lines.values() if not item.closed]
    unresolved = [item for item in separate.values() if not item.closed]
    gaps = 0
    for line,item in lines.items():
        if not item.closed and not item.plans and line not in projected:
            gaps += 1
            item.flag(3, 'Chưa nối KHSX', 'Chưa có lệnh nối KHSX với dòng SO')
    for item in active + unresolved:
        if not item.has_lot:
            item.flag(3, 'Thiếu liên kết lô', 'Chưa có lô QA để đối chiếu')
    listing = [item.row() for item in active + unresolved]
    listing.sort(key=lambda r: (r['severity'],r['due'] or '9999',r['title']))
    return dict(total=len(listing), covered=sum(row['complete'] for row in listing),
                latest=max((r['updated'] for r in listing),default=''), rows=listing,
                source='Đơn bán hàng (SO), KHSX phát hành, lệnh, lô QA và phiếu giao',
                definition=(f'{len(active)} dòng SO chưa nhận đủ hoặc còn đối chiếu QA. {gaps} chưa nối KHSX, '
                            f'{len(projected)} có kế hoạch chờ lập lệnh, '
                            f'{len(missing)} thiếu dự báo. Cộng {len(unresolved)} KHSX mở theo dõi riêng. '
                            'Đủ khi có mốc giao, cập nhật, lệnh nối tới lô QA, dự báo cho SO chưa giao đủ, '
                            'ngày dự kiến xử lý vướng mắc và định mức cho lô chờ chạy. Tồn tính riêng từng lô tại lúc xem. '
                            'Cập nhật lấy mốc gần nhất từ SO, liên kết kế hoạch, dự báo, thực nhận, KHSX, QA hoặc phiếu giao.'))
