"""Read-only, document-backed cash indicators. Never infer a collection date from delivery."""
from collections import defaultdict
from datetime import date, timedelta

from auth import is_ceo
import deliveries
import manufacturing_orders
import procurement_requests as procurement
import so_tracking
import supplier_payments as payments


def money(value):
    return f'{value:,} đ'.replace(',', '.') if value is not None else 'Chưa có số liệu'


def snapshot(db, user, allowed, current):
    if not is_ceo(user):
        raise PermissionError
    if not payments.can_view(payments.payment_scope(user, allowed)):
        return None
    month = current[:7]
    cutoff = (date.fromisoformat(current) + timedelta(days=6)).isoformat()
    metrics = defaultdict(int)
    rows = []

    def add(label, title, href, detail, stamp, severity, due='', flags=(), owner='', complete=True):
        row = dict(title=title, href=href, detail=detail, updated=stamp or '', label=label,
                   severity=severity, due=due, owner=owner, complete=complete, flags=flags)
        rows.append(row)
        return row

    # One row per SO. A value revision is never treated as a receipt.
    scope = manufacturing_orders.scope_for(user, allowed)
    if scope['director'] and manufacturing_orders.can_track_po(scope, None):
        for identity, number, owner, created in db.execute("""
            SELECT p.id,p.number,c.owner,(SELECT date(happened,'+7 hours') FROM manufacturing_events
            WHERE po_id=p.id AND action='create' ORDER BY id LIMIT 1)
            FROM customer_pos p JOIN customers c ON c.id=p.customer_id ORDER BY p.id"""):
            metrics['orders'] += 1
            info = so_tracking.financials(db, identity)
            schedule = so_tracking.collection_status(db, identity, current, info)
            received, receipts = schedule['received'], schedule['receipts']
            collected = sum(e['amount'] for e in receipts if e['day'][:7] == month)
            metrics['received'] += collected
            metrics['receipts'] += sum(e['day'][:7] == month for e in receipts)
            flags = ['orders']
            if collected:
                flags.append('received')
            total = info['total']
            valid = total is not None and total > 0
            if valid:
                metrics['priced'] += 1
                if total > received:
                    metrics['balance'] += total - received
                    metrics['open_orders'] += 1
                    if not schedule['unscheduled']:
                        metrics['fully_scheduled'] += 1
                    flags.append('balance')
                label, severity = ('Thu vượt giá trị đơn', 2) if received > total else ('Đã có giá trị', 4)
                detail = f'Giá trị {money(total)} · Còn thu {money(max(0,total-received))}'
            else:
                label, severity, detail = 'Thiếu giá trị đơn', 3, 'Chưa có căn cứ tính số còn thu'
            stamp = max([created or '', schedule['updated'], *(e['day'] for e in info['entries']),
                         *(e['void_day'] or '' for e in info['entries'])])
            detail += (f' · Đã thu {money(received)} · Trong tháng {money(collected)}'
                       if receipts else ' · Chưa ghi nhận thu')
            if schedule['valid']:
                metrics['scheduled_orders'] += 1
            if schedule['void_alert'] or schedule['stale']:
                label, severity = 'Cần đối chiếu lịch thu', 2
                if schedule['void_alert']:
                    detail += ' · Có khoản thu bị hủy'
                if schedule['stale']:
                    detail += ' · Căn cứ đơn đã đổi'
            elif schedule['overdue']:
                label, severity = 'Quá hạn thu khách hàng', 1
            elif schedule['due']:
                label, severity = 'Đến hạn thu trong 7 ngày', 2
            elif schedule['unscheduled']:
                label, severity = 'Thiếu lịch dự thu', 3
            for flag, text, value in (
                    ('collection_overdue','Quá hạn',schedule['overdue']),
                    ('collection_due','Dự thu 7 ngày',schedule['due']),
                    ('unscheduled','Chưa có lịch hợp lệ',schedule['unscheduled'])):
                if value:
                    metrics[flag] += value
                    flags.append(flag)
                    detail += f' · {text} {money(value)}'
            complete = valid and not (schedule['unscheduled'] or schedule['stale'] or schedule['void_alert'])
            order = add(label, number, f'{manufacturing_orders.PO_URL}/{identity}#so-finance', detail, stamp,
                        severity, due=schedule['next_due'], flags=flags, owner=owner or '', complete=complete)
            order['collection_days'] = schedule['collection_days']

    def outgoing(title, href, amount, due, paid_on, stamp, *, direct=False, problem=''):
        flags = []
        if paid_on:
            if paid_on[:7] != month or paid_on > current:
                return
            metrics['paid'] += amount
            metrics['paid_count'] += 1
            day = date.fromisoformat(paid_on).strftime('%d/%m/%Y')
            add('Đã chi', title, href, f'{money(amount)} · Ngày chi {day}', stamp or paid_on, 4, flags=['paid'])
            return
        flags.append('approved')
        if direct:
            # The request's need-by day is not a supplier payment due date.
            add('Duyệt chi trực tiếp', title, href, f'Tối đa {money(amount)} · Chưa có hạn chi riêng',
                stamp, 3, flags=flags, complete=False)
            return
        if due and due <= cutoff:
            metrics['due'] += amount
            metrics['due_count'] += 1
            flags.append('due')
        if due and due < current:
            metrics['overdue'] += amount
            flags.append('overdue')
        if problem:
            label, severity = 'Vướng căn cứ chi', 1
        elif not due:
            label, severity = 'Thiếu hạn chi', 3
        elif due < current:
            label, severity = 'Quá hạn chi', 1
        elif due <= cutoff:
            label, severity = 'Đến hạn trong 7 ngày', 2
        else:
            label, severity = 'Đã duyệt chờ chi', 4
        payment = add(label, title, href, f'{money(amount)} · {problem or "Đã duyệt, chưa ghi chi"}',
                      stamp, severity, due, flags, complete=bool(due))
        payment['payment_days'] = {due: amount} if due else {}

    for identity, supplier, amount, due, state, paid_on, link, stamp in db.execute("""
            SELECT p.id,s.name,p.amount,p.due,p.state,p.paid_on,o.procurement,
                   (SELECT date(created,'+7 hours') FROM supplier_payment_events
                    WHERE request=p.id ORDER BY id DESC LIMIT 1)
            FROM supplier_payment_requests p JOIN supplier_obligations o ON o.id=p.obligation
            JOIN suppliers s ON s.id=o.supplier WHERE p.state IN ('paid','approved')"""):
        title, href = f'TT-{identity:06d} · {supplier}', f'{payments.URL}/{identity}'
        if state == 'paid' and not paid_on:
            add('Thiếu ngày chi', title, href, 'Chưa thể xếp vào tháng chi', stamp, 3, complete=False)
            continue
        problem = ''
        if link and state == 'approved':
            problem = payments.proposal_check(db, payments.payment_rows(db, identity))['problem']
        outgoing(title, href, amount, due, paid_on if state == 'paid' else '', stamp, problem=problem)

    if 'executive' in procurement.reviewer_roles(user):
        for identity, title, state, estimate, actual, paid_on, stamp in db.execute("""
            SELECT p.id,p.title,p.state,p.estimate+coalesce(p.vat,0),p.actual+coalesce(p.actual_vat,0),
                   p.paid_on,(SELECT date(created,'+7 hours') FROM procurement_events
                              WHERE request=p.id ORDER BY id DESC LIMIT 1)
            FROM procurement_requests p WHERE p.route='direct' AND p.state IN ('payment','closed')
            AND NOT EXISTS(SELECT 1 FROM supplier_obligations WHERE procurement=p.id)"""):
            name, href = f'DX-{identity:06d} · {title}', f'{procurement.URL}/{identity}'
            if state == 'closed' and (not paid_on or actual is None):
                add('Thiếu căn cứ chi', name, href, 'Cần đối chiếu ngày và số tiền', stamp, 3, complete=False)
            else:
                outgoing(name, href, actual if state=='closed' else estimate, '',
                         paid_on if state=='closed' else '', stamp, direct=True)

    # Delivery finance checks are snapshots and can repeat the same contract.
    if deliveries.scope_for(user, allowed)['director']:
        for identity, due, amount, paid, overdue, terms, stamp in db.execute("""
            SELECT d.id,d.due,d.amount,d.paid,d.overdue,d.terms,
                   (SELECT date(stamp,'+7 hours') FROM delivery_history h WHERE h.delivery=d.id
                    AND h.action IN ('finance','reconcile') ORDER BY h.id DESC LIMIT 1)
            FROM deliveries d WHERE d.state NOT IN ('cancelled','done','recovered','returned')"""):
            metrics['deliveries'] += 1
            valid = None not in (amount, paid, overdue) and bool(terms)
            if valid:
                metrics['reviewed_deliveries'] += 1
            issue = valid and (overdue > 0 or terms == 'exception')
            flags = ['delivery']
            if issue:
                metrics['at_risk'] += 1
                flags.append('risk')
            label = 'Nợ cũ hoặc ngoại lệ giao hàng' if issue else ('Đã đối chiếu' if valid else 'Chờ kế toán')
            detail = (f'Nợ cũ quá hạn {money(overdue)} · Còn lại theo phiếu {money(amount-paid)}'
                      if valid else 'Chưa có đối chiếu công nợ trên phiếu giao')
            add(label, f'GH-{identity:06d}', f'{deliveries.URL}/{identity}', detail + f' · Hạn giao {due}',
                stamp, 1 if issue else (4 if valid else 3), flags=flags, complete=valid)
    return dict(rows=rows, total=len(rows), covered=sum(r['complete'] for r in rows),
                latest=max((r['updated'] for r in rows), default=''), metrics=metrics,
                source='Đơn bán hàng, phiếu chi NCC, đề xuất chi trực tiếp và phiếu giao mở',
                definition='Đủ khi SO có giá trị, số còn thu có lịch hợp lệ, phiếu chi có hạn hoặc ngày chi, phiếu giao có đối chiếu. '
                           'Cọc và thu còn hiệu lực được trừ từ đợt sớm nhất. Dự thu 7 ngày tính từ hôm nay, tách riêng quá hạn. '
                           'Khi đổi căn cứ đơn hoặc hủy thu, lịch tạm ngừng tính đến khi kế toán đối chiếu lại. '
                           'Thực thu tháng gồm cọc và thu còn hiệu lực. Thực chi tháng gồm phiếu NCC đã chi và '
                           'đề xuất chi trực tiếp đã trả, không tính quyết toán mua hàng lần nữa. '
                           'Dự chi NCC gồm cả quá hạn và 7 ngày tính từ hôm nay, kể cả phiếu vướng căn cứ. '
                           'Số trên phiếu giao không cộng vào dòng tiền. Mốc cập nhật theo ngày chứng từ hoặc nhật ký.')
