import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

import manufacturing_orders as manufacturing
import quality
import supplier_payments as payments
from auth import DEPARTMENTS, job_title, user_departments
from crm import search_text
from production_plans import ROADMAP, plan_read_role
from products import stock
from quotations import quote_role, quote_rows, quote_visible, state_label as quote_state_label


URL = '/module/reports'
TITLE = 'Báo cáo điều hành'
SECTIONS = {
    'production': 'Sản xuất và giao hàng',
    'quality': 'Chất lượng và kho',
    'sales': 'Kinh doanh',
    'finance': 'Tài chính',
}
FILTERS = {
    'production': {'all': 'Tất cả', 'risk': 'Có nguy cơ trễ', 'plans': 'Kế hoạch', 'output': 'Sản lượng',
                   'dispatch': 'Đã ghi nhận giao'},
    'quality': {'all': 'Tất cả', 'hold': 'Không đạt hoặc tạm giữ', 'inspection': 'Chờ QC hoặc QA',
                'release': 'Đã duyệt', 'rejected': 'Đã loại lô', 'stock': 'Cảnh báo tồn kho'},
    'sales': {'all': 'Tất cả', 'sales-order': 'Đơn bán hàng', 'own-order': 'Đơn hàng Life Gift',
              'quote': 'Báo giá chờ duyệt cuối'},
    'finance': {'all': 'Tất cả', 'review': 'Chờ duyệt chi', 'due': 'Chi quá hạn hoặc đến hạn trong 7 ngày',
                'approved': 'Đã duyệt, chờ chi', 'paid': 'Đã xác nhận chi'},
}
KINDS = {'oem': 'Gia công', 'own': 'Sản phẩm Life Gift', 'material': 'Nguyên liệu', 'other': 'Chưa phân loại'}


@dataclass(frozen=True)
class Entry:
    href: str
    title: str
    origin: str
    status: str
    groups: tuple
    day: str
    day_label: str
    detail: str = ''
    kind: str = ''
    amount: int = 0
    can_adjust: bool = False


def management(user):
    return user[1] == 'admin' or 'management' in user_departments(user)


def sections_for(user, allowed):
    lead = job_title(user).startswith(('truong phong', 'pho phong', 'giam doc'))
    if not (management(user) or lead or 'reports' in allowed):
        return ()
    sales = manufacturing.scope_for(user, allowed)
    grants = {
        'production': bool(plan_read_role(user, allowed)),
        'quality': quality.can_view(quality.scope_for(user, allowed)),
        'sales': manufacturing.can_read_po(sales, None),
        'finance': payments.can_view(payments.payment_scope(user, allowed)),
    }
    return tuple(section for section in SECTIONS if grants[section])


def link(section, **filters):
    return URL + '?' + urlencode(dict(section=section, **{key: value for key, value in filters.items() if value}))


def next_week(current):
    return (date.fromisoformat(current) + timedelta(days=6)).isoformat()


def local_day(stamp):
    if not stamp:
        return ''
    recorded = datetime.fromisoformat(stamp)
    if recorded.tzinfo is None:
        recorded = recorded.replace(tzinfo=timezone.utc)
    return recorded.astimezone(manufacturing.VIETNAM).date().isoformat()


def plan_entries(db, current):
    milestones = defaultdict(list)
    for plan, key, state, end in db.execute('SELECT plan_id,milestone,state,expected_end FROM production_roadmap'):
        if key in ROADMAP:
            milestones[plan].append((key, state, end))
    coordination = defaultdict(list)
    for plan, department, result, response_due in db.execute("""
        SELECT c.plan_id,c.department,c.result,v.response_due FROM production_coordination c
        JOIN production_plans p ON p.id=c.plan_id AND p.published_version=c.version
        JOIN production_plan_versions v ON v.plan_id=c.plan_id AND v.number=c.version
        WHERE c.result='blocked' OR (c.result='waiting' AND v.response_due<>'' AND v.response_due<?)
    """, (current,)):
        label = 'Vướng phối hợp' if result == 'blocked' else 'Quá hạn phản hồi'
        coordination[plan].append((result != 'blocked', response_due, f'#team-{department}',
                                   f'{label} · {DEPARTMENTS.get(department, department)}'))
    cutoff = next_week(current)
    for identity, number, working, product, delivery, source, customer, owner, details in db.execute("""
        SELECT p.id,v.number,p.version,v.product,v.delivery,v.source,c.name,
               coalesce(nullif(u.full_name,''),c.owner,p.author),v.details
        FROM production_plans p JOIN production_plan_versions v ON v.plan_id=p.id AND v.number=p.published_version
        LEFT JOIN customers c ON c.id=v.customer_id LEFT JOIN users u ON u.username=c.owner
        ORDER BY p.id DESC
    """):
        customer = customer or json.loads(details).get('customer_name', '')
        steps = milestones[identity]
        delivery_state = next((state for key, state, _ in steps if key == 'delivery'), '')
        if delivery and not delivery_state:
            steps.append(('delivery', 'pending', delivery))
        open_steps = [(key, state, end) for key, state, end in steps if state not in ('done', 'skip')]
        delivered = delivery_state == 'done'
        at_risk = [
            (state != 'blocked', end, f'#milestone-{key}', f'{ROADMAP[key][0]} · {DEPARTMENTS[ROADMAP[key][1]]}')
            for key, state, end in open_steps if state == 'blocked' or (end and end < current)
            or (delivery and delivery <= cutoff and delivery_state not in ('done', 'skip'))
        ] + coordination[identity]
        kind = 'own' if source.startswith('sku:') else 'oem' if customer or source.startswith('order:') else 'other'
        href = f'/production-plans/{identity}' + (f'?version={number}' if working != number else '')
        origin = ' · '.join(filter(None, (f'KHSX-{identity:06d}', customer, owner)))
        detail = f'{len(open_steps)} mốc đang mở' if open_steps else 'Xem tiến độ theo mốc'
        groups = ('plans',)
        status = 'Đã ghi mốc giao' if delivered else 'Đang theo dõi'
        if at_risk:
            _, _, anchor, detail = min(at_risk, key=lambda item: (item[0], item[1] or '9999-12-31'))
            if len(at_risk) > 1:
                detail += f' · {len(at_risk) - 1} mốc khác'
            if delivered:
                status = 'Còn vướng sau mốc giao'
            else:
                status = 'Trễ hạn giao' if delivery and delivery < current else 'Có nguy cơ trễ'
            groups = ('risk', 'plans')
            href += anchor
        yield Entry(href, product, origin, status, groups, delivery, 'Hạn giao', detail, kind)


def visible_manufacturing(db, scope):
    return {row['id']: row for row in manufacturing.order_rows(db) if manufacturing.can_read_order(scope, row)}


def production_entries(db, user, allowed, current):
    yield from plan_entries(db, current)
    order_scope = manufacturing.scope_for(user, allowed)
    if not (manufacturing.can_open(order_scope) and quality.can_view(quality.scope_for(user, allowed))):
        return
    orders = visible_manufacturing(db, order_scope)
    for row in quality.record_rows(db):
        if row['order_id'] not in orders or not row['output']:
            continue
        order = orders[row['order_id']]
        href = f'{quality.URL}/{row["id"]}'
        origin = f'{row["code"]} · {order["code"]}'
        if order['po_id']:
            origin += ' · ' + manufacturing.sales_order_code(order['po_id'])
        kind = 'own' if row['own_sku_id'] else 'oem'
        detail = f'{row["output"]:,} / {row["planned_quantity"]:,} {row["unit"]} thực tế / kế hoạch'
        yield Entry(href, row['title'], origin, quality.state_label(row), ('output',), row['made_on'],
                    'Ngày sản xuất', detail, kind)
        for reference, customer, quantity, actor, stamp in quality.shipments(db, row):
            origin_dispatch = f'{origin} · {reference}'
            detail = ' · '.join(filter(None, (f'{quantity:,} {row["unit"]}', customer, actor)))
            yield Entry(href, row['title'], origin_dispatch, 'Đã xuất kho', ('dispatch',),
                        local_day(stamp), 'Ngày xuất', detail, kind)


def quality_entries(db, allowed, current):
    hold = {'held', 'qa_fail', 'retest'}
    inspections = {'testing', 'qa_pass', 'reviewed', 'retest'}
    dates = dict(db.execute("""SELECT lot_id,date(max(happened),'+7 hours')
                               FROM quality_lot_events GROUP BY lot_id"""))
    for row in quality.record_rows(db):
        groups = []
        state = row['status']
        if state in hold:
            groups.append('hold')
        if state in inspections:
            groups.append('inspection')
        if state == 'released' and row['expires_on'] >= current:
            groups.append('release')
        if state == 'rejected':
            groups.append('rejected')
        kind = 'material' if row['material_lot_id'] else 'own' if row['own_sku_id'] else 'oem'
        status = quality.state_label(row)
        if state == 'released' and row['expires_on'] < current:
            status = 'Đã hết hạn'
        origin = ' · '.join(filter(None, (row['code'], row['order_code'], KINDS[kind])))
        detail = quality.STATES[state][1]
        if row['expires_on']:
            detail += f' · Hạn dùng {row["expires_on"]}'
        yield Entry(f'{quality.URL}/{row["id"]}', row['title'], origin, status, tuple(groups),
                    dates.get(row['id']) or '', 'Cập nhật lô', detail, kind)
    if 'products' in allowed:
        for identity, sku, name, _, _, _, _, short, _, expiring in stock(db):
            details = []
            if short:
                details.append(f'Thiếu {short:,} so với tồn mục tiêu')
            if expiring:
                details.append(f'{expiring:,} đơn vị sắp hết hạn')
            if details:
                yield Entry(f'/module/products?sku={identity}', name, sku, 'Cảnh báo tồn', ('stock',),
                            current, 'Tồn hiện tại', ' · '.join(details), 'own')


def sales_entries(db, user, allowed):
    order_scope = manufacturing.scope_for(user, allowed)
    for row in manufacturing.po_rows(db):
        if not manufacturing.can_read_po(order_scope, row['owner']):
            continue
        detail = row['sales_contact']
        if row['customer_po_ref']:
            detail = ' · '.join(filter(None, (detail, 'Số PO ' + row['customer_po_ref'])))
        yield Entry(f'{manufacturing.PO_URL}/{row["id"]}', row['customer'],
                    manufacturing.sales_order_code(row['id']), 'Đơn bán hàng', ('sales-order',),
                    row['delivery'], 'Ngày giao cam kết', detail)
    if 'products' in allowed and {'sales', 'delivery', 'finance', 'reports'} & allowed:
        for identity, customer, sku, name, state, quantity, finalized in db.execute("""
            SELECT o.id,o.customer,s.id,s.name,o.status,o.quantity,o.finalized_at
            FROM own_orders o JOIN own_skus s ON s.id=o.sku_id
            WHERE o.status IN ('reserved','shipped')
        """):
            label = 'Đã giao' if state == 'shipped' else 'Đang giữ hàng'
            origin = f'LG-{identity:05d} · {customer}'
            yield Entry(f'/module/products?sku={sku}', name, origin, label, ('own-order',),
                        local_day(finalized), 'Ngày giao', f'{quantity:,} đơn vị', 'own')
    role = quote_role(user, allowed)
    if role:
        for row in quote_rows(db):
            if row['state'] == 'final_review' and quote_visible(row, user, role):
                origin = f'BG-{row["id"]:06d} · {row["customer"]}'
                yield Entry(f'/quotations/{row["id"]}', row['product'], origin,
                            quote_state_label(row), ('quote',), row['due'], 'Hạn phản hồi')


def finance_entries(db, current, scope=None):
    cutoff = next_week(current)
    for row in payments.payment_rows(db):
        state = row['state']
        if state not in (*payments.REVIEW_STATES, 'approved', 'paid'):
            continue
        groups = ('review',) if state in payments.REVIEW_STATES else (state,)
        if state == 'approved' and row['due'] and row['due'] <= cutoff:
            groups += ('due',)
        paid = state == 'paid'
        origin = f'TT-{row["id"]:06d} · {row["doc_ref"]}'
        yield Entry(f'{payments.URL}/{row["id"]}', row['supplier_name'], origin, payments.STATES[state],
                    groups, row['paid_on'] if paid else row['due'], 'Ngày chi' if paid else 'Hạn chi',
                    row['payment_ref'] or '' if paid else row['reason'], amount=row['amount'],
                    can_adjust=bool(scope and 'edit' in payments.actions_for(scope, row)))


def entries_for(db, user, allowed, section, current):
    if section == 'production':
        entries = production_entries(db, user, allowed, current)
    elif section == 'quality':
        entries = quality_entries(db, allowed, current)
    elif section == 'sales':
        entries = sales_entries(db, user, allowed)
    else:
        entries = finance_entries(db, current, payments.payment_scope(user, allowed))
    return sorted(entries, key=lambda entry: (not any(group in entry.groups for group in ('risk', 'hold', 'due')),
                                               entry.day or '9999-12-31', entry.title.casefold()))


def selection(query, section):
    filters = {key: query.get(key, [''])[0][:120].strip() for key in ('state', 'kind', 'from', 'to', 'q')}
    if filters['state'] not in FILTERS[section]:
        filters['state'] = 'all'
    if section not in ('production', 'quality') or filters['kind'] not in KINDS:
        filters['kind'] = ''
    dates = []
    for key in ('from', 'to'):
        if filters[key]:
            try:
                dates.append(date.fromisoformat(filters[key]))
            except ValueError as error:
                raise ValueError('Chọn ngày hợp lệ cho kỳ báo cáo.') from error
            filters[key] = dates[-1].isoformat()
    if len(dates) == 2 and dates[0] > dates[1]:
        raise ValueError('Ngày kết thúc phải từ ngày bắt đầu trở đi.')
    return filters


def within(entry, filters):
    if filters['kind'] and entry.kind != filters['kind']:
        return False
    if (filters['from'] or filters['to']) and not entry.day:
        return False
    if (filters['from'] and entry.day < filters['from']) or (filters['to'] and entry.day > filters['to']):
        return False
    search = search_text(filters['q'])
    return search in search_text(' '.join((entry.title, entry.origin, entry.detail, entry.status)))
