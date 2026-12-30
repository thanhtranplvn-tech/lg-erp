"""Read-only QA signals for callers with access to the underlying registers."""
from decimal import Decimal

import deliveries
import delivery_control
import quality


def held_deliveries(db):
    """Retain an open QA case through retest, re-release and physical reconciliation."""
    rows = db.execute(f"""
        SELECT d.id, q.id, q.lot_code, m.product, m.unit, x.quantity, x.received,
               x.intercepted, x.recalled, q.status
        FROM quality_lots q
        JOIN manufacturing_orders m ON m.id=q.order_id
        JOIN customers c ON c.id=m.customer_id
        JOIN ({delivery_control.DISPATCHES}) x ON x.lot_id=q.id
        JOIN deliveries d ON d.dispatch_id=x.id AND d.lot=q.id
        WHERE d.state IN ('transport','reconcile','confirm')
          AND (x.qa_alert OR (q.status<>'released' AND (x.quantity>x.received OR d.state='confirm')))
        ORDER BY d.due, d.id
    """)
    for delivery, case, lot, product, unit, sent, received, intercepted, recalled, status in rows:
        pending = sent - (recalled if status == 'rejected' else received) - intercepted
        label = 'Cần thu hồi' if status == 'rejected' else 'Chờ xác nhận'
        remaining = f'{label} {pending} {unit}' if pending else 'Chờ chốt đối chiếu'
        decision = 'Đã duyệt lại' if status == 'released' else quality.STATES[status][0]
        yield dict(key=f'delivery:{delivery}', title=product,
                   meta=f'GH-{delivery:06d} · Lô {lot} · {remaining}',
                   detail=f'{decision}. Xuất {sent} {unit}, khách nhận {received}, '
                          f'chặn trước khi giao {intercepted}, thu hồi từ khách {recalled}.',
                   href=f'{deliveries.URL}/{delivery}', lot_href=f'{quality.URL}/{case}',
                   amount=pending or 1, unit=unit if pending else 'phiếu')


def suspended_sources(db):
    """Include already issued quantities that still block a scheduled production lot."""
    rows = db.execute("""
        SELECT r.id, r.version, r.title, m.unit, q.id, l.lot,
               coalesce(q.material_opening_quantity, l.quantity), coalesce(u.quantity, '0'), p.status
        FROM quality_source_blocks b
        JOIN quality_lots q ON q.id=b.lot_id
        JOIN material_lots l ON l.id=q.material_lot_id
        JOIN purchase_materials m ON m.id=l.material_id
        JOIN factory_reviews r ON r.id=b.review_id
        LEFT JOIN quality_material_use u ON u.material_id=q.id
        LEFT JOIN quality_lots p ON p.id=u.lot_id
        WHERE l.expiry>=?
        ORDER BY r.id DESC, l.expiry, q.id
    """, (quality.today(),))
    # Material quantities are decimal strings. SQLite SUM would round fractional issues.
    sources = {}
    for review, version, title, unit, case, lot, opening, issued, state in rows:
        balances = sources.setdefault((review, version, title, unit), {})
        left, blocked = balances.get((case, lot), (Decimal(opening), Decimal(0)))
        balances[case, lot] = left - Decimal(issued), blocked + (Decimal(issued) if state == 'pending' else 0)
    for (review, version, title, unit), balances in sources.items():
        stock = [(case, lot) for (case, lot), (qty, blocked) in balances.items() if qty > 0 or blocked]
        if not stock:
            continue
        case, lot = stock[0]
        more = f' và {len(stock)-1} lô khác' if len(stock) > 1 else ''
        total = format(sum(max(qty,Decimal(0)) for qty,_ in balances.values()).normalize(), 'f').replace('.', ',')
        waiting = sum(blocked for _,blocked in balances.values())
        issued = f" · Đã cấp cho lệnh chờ chạy {format(waiting.normalize(),'f').replace('.', ',')} {unit}" if waiting else ''
        yield dict(key=f'source:{review}', title=title, meta=f'Lô {lot}{more} · Chưa cấp {total} {unit}{issued}',
                   detail=f'QA đã tạm dừng nguồn cung V{version}. Đã chặn cấp thêm và khởi chạy lô liên quan.',
                   href=f'{quality.URL}/{case}', amount=1, unit='nguồn')
