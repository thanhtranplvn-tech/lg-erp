"""Read-only QA signals for callers with access to the underlying registers."""
from decimal import Decimal

import deliveries
import quality


def held_deliveries(db):
    """Count only dispatched units still awaiting a receipt on an open delivery."""
    rows = db.execute("""
        SELECT d.id, q.id, q.lot_code, m.product, m.unit, x.quantity, coalesce(sum(r.quantity), 0)
        FROM quality_lots q
        JOIN manufacturing_orders m ON m.id=q.order_id
        JOIN customers c ON c.id=m.customer_id
        JOIN quality_dispatches x ON x.lot_id=q.id
        JOIN deliveries d ON d.dispatch_id=x.id AND d.lot=q.id
        LEFT JOIN delivery_receipts r ON r.dispatch_id=x.id
        WHERE q.status='held' AND d.state IN ('transport','reconcile','confirm')
        GROUP BY d.id
        HAVING x.quantity > coalesce(sum(r.quantity), 0)
        ORDER BY d.due, d.id
    """)
    for delivery, case, lot, product, unit, sent, received in rows:
        pending = sent - received
        receipt = f'khách đã nhận {received} {unit}' if received else 'chưa có số liệu thực nhận'
        yield dict(key=f'delivery:{delivery}', title=product,
                   meta=f'GH-{delivery:06d} · Lô {lot} · Chờ xác nhận {pending} {unit}',
                   detail=f'QA đang tạm giữ lô. Kho đã xuất {sent} {unit}, {receipt}.',
                   href=f'{deliveries.URL}/{delivery}', lot_href=f'{quality.URL}/{case}',
                   amount=pending, unit=unit)


def suspended_sources(db):
    """One effective QA suspension per supplier/material pair with released stock."""
    rows = db.execute("""
        SELECT r.id, r.version, r.title, m.unit, q.id, l.lot,
               coalesce(q.material_opening_quantity, l.quantity), coalesce(u.quantity, '0')
        FROM quality_lots q
        JOIN material_lots l ON l.id=q.material_lot_id
        JOIN purchase_materials m ON m.id=l.material_id
        JOIN factory_reviews r ON r.kind='suppliers' AND r.status='suspended'
            AND r.subject=q.supplier_id || '.' || l.material_id
        LEFT JOIN quality_material_use u ON u.material_id=q.id
        WHERE q.status='released' AND l.expiry>=?
          AND NOT EXISTS (
              SELECT 1 FROM factory_reviews newer
              WHERE newer.kind=r.kind AND newer.subject=r.subject AND newer.version>r.version
                AND newer.status IN ('approved','suspended'))
        ORDER BY r.id DESC, l.expiry, q.id
    """, (quality.today(),))
    # Material quantities are decimal strings. SQLite SUM would round fractional issues.
    sources = {}
    for review, version, title, unit, case, lot, opening, issued in rows:
        balances = sources.setdefault((review, version, title, unit), {})
        balances[case, lot] = balances.get((case, lot), Decimal(opening)) - Decimal(issued)
    for (review, version, title, unit), balances in sources.items():
        stock = [(case, lot, qty) for (case, lot), qty in balances.items() if qty > 0]
        if not stock:
            continue
        case, lot, _ = stock[0]
        more = f' và {len(stock)-1} lô khác' if len(stock) > 1 else ''
        total = format(sum(qty for _, _, qty in stock).normalize(), 'f').replace('.', ',')
        yield dict(key=f'source:{review}', title=title, meta=f'Lô {lot}{more} · Chưa cấp {total} {unit}',
                   detail=f'QA đã tạm dừng nguồn cung V{version}. Kho vẫn còn vật tư đã duyệt xuất dùng.',
                   href=f'{quality.URL}/{case}', amount=1, unit='nguồn')
