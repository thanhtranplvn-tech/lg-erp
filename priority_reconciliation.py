"""Read-only comparisons for callers allowed to see both source registers."""
import sqlite3
from collections import defaultdict
from decimal import Decimal
from itertools import groupby
from operator import itemgetter

import customer_materials as stock
import procurement_requests as procurement
import supplier_payments as payments
from material_catalog import material_code
from purchase_budgets import supplier_code


def _qty(amount):
    return format(amount.normalize(), 'f').replace('.', ',')


def stock_differences(db):
    """Compare one customer-owned warehouse lot with all receipts for that batch."""
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    rows = cursor.execute("""
        WITH matched AS (
            SELECT b.id, b.customer, b.customer_name, b.material, b.name, b.kind, b.batch,
                   b.unit, b.current_unit, b.remaining, b.held,
                   q.id AS source, coalesce(q.material_opening_quantity,r.quantity) AS opening
            FROM customer_material_balances b
            JOIN material_lots r ON r.material_id=b.material AND r.lot=b.batch
            JOIN quality_stock_tags t ON t.material_lot_id=r.id AND t.owner_id=b.customer
            JOIN quality_lots q ON q.material_lot_id=r.id AND q.status='released'
        ), ledger AS (
            SELECT m.source, m.opening, m.customer, m.customer_name, m.material, m.name, m.kind, m.unit, m.batch,
                   min(m.id) AS first_lot, min(w.lot) AS withdrawal, sum(m.remaining) AS remaining, max(m.held) AS held
            FROM matched m
            LEFT JOIN (SELECT DISTINCT lot FROM customer_material_events WHERE action='withdraw') w ON w.lot=m.id
            GROUP BY m.source HAVING min(m.unit=m.current_unit)
        ), movements AS (
            SELECT m.source, r.line, r.state, r.quantity
            FROM matched m JOIN customer_material_reservations r ON r.lot=m.id
            WHERE r.state IN ('reserved','issue')
            UNION ALL
            SELECT x.material_id, o.line_id, 'allocated', x.quantity
            FROM ledger l JOIN quality_material_use x ON x.material_id=l.source
            LEFT JOIN quality_lots q ON q.id=x.lot_id
            LEFT JOIN manufacturing_orders o ON o.id=q.order_id
        )
        SELECT l.*, x.line, x.state, x.quantity
        FROM ledger l LEFT JOIN movements x ON x.source=l.source ORDER BY l.source
    """)
    for source, entries in groupby(rows, itemgetter('source')):
        # Warehouse quantities are decimal text. Commercial amounts are millionths.
        allocated, issued, reserved = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)
        for row in entries:
            if row['state'] == 'allocated':
                allocated[row['line']] += Decimal(row['quantity'])
            elif row['state']:
                claims = issued if row['state'] == 'issue' else reserved
                claims[row['line']] += Decimal(row['quantity']) / stock.SCALE
        physical = Decimal(row['opening']) - sum(allocated.values())
        ledger = Decimal(row['remaining']) / stock.SCALE
        if physical > ledger and not row['withdrawal']:
            continue  # Customer-supplied material need not be prepaid.
        # Either register can record an issue first. Match by sales order line
        # before deducting the net timing difference from the observed gap.
        issue_first = sum(max(0, qty - allocated[line]) for line, qty in issued.items())
        use_first = sum(min(qty, max(0, allocated[line] - issued[line])) for line, qty in reserved.items())
        pending = max(0, issue_first - use_first if physical > ledger else use_first - issue_first)
        amount = abs(physical - ledger) - pending
        if amount <= 0:
            continue
        unit = row['unit']
        lot = row['withdrawal'] or row['first_lot']
        code = material_code(row['material'], row['kind'])
        movement = ' sau khi ghi giảm' if row['withdrawal'] else ''
        detail = f'Sổ khách còn {_qty(ledger)} {unit}{movement}, kho còn {_qty(physical)} {unit}.'
        if pending:
            detail += f' Đã loại {_qty(pending)} {unit} đang chờ khớp theo đơn bán.'
        if row['held']:
            detail += ' Sổ khách có phiếu tạm khóa.'
        yield dict(key=f'stock:{source}', title=f"{row['name']} · {row['customer_name']}",
                   meta=f"{code} · Lô {row['batch']} · Lệch {_qty(amount)} {unit}", detail=detail,
                   href=f"{stock.URL}?customer={row['customer']}#lot-{lot}", amount=amount, unit=unit)


def payment_risks(db):
    """Group approved and paid installments across all invoices of a proposal."""
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    rows = cursor.execute("""
        SELECT r.id AS proposal, r.title, r.state, r.route, r.supplier,
               r.estimate + coalesce(r.vat,0) AS ceiling,
               p.id AS installment, p.state AS payment_state, p.amount, o.supplier AS payee
        FROM supplier_payment_requests p
        JOIN supplier_obligations o ON o.id=p.obligation
        JOIN procurement_requests r ON r.id=o.procurement
        WHERE p.state IN ('approved','paid') AND r.state<>'draft'
        ORDER BY r.id, (o.supplier IS NOT r.supplier) DESC, (p.state='approved') DESC, p.id DESC
    """)
    for proposal, entries in groupby(rows, itemgetter('proposal')):
        installments = list(entries)
        row = installments[0]
        total = sum(p['amount'] for p in installments)
        paid = sum(p['amount'] for p in installments if p['payment_state'] == 'paid')
        wrong = sum(p['amount'] for p in installments if p['payee'] != row['supplier'])
        ceiling, amount = row['ceiling'], total
        reasons = []
        if row['route'] != 'standard':
            reasons.append('Đề xuất đã chuyển sang luồng chi trực tiếp.')
        elif row['state'] not in ('approved', 'execution', 'acceptance', 'settlement', 'closed'):
            state = procurement.STATES.get(row['state'], 'Chưa rõ trạng thái')
            reasons.append(f'Đề xuất không còn ở trạng thái đã duyệt. Trạng thái hiện tại là “{state}”.')
        elif not row['supplier'] or ceiling is None:
            reasons.append('Đề xuất thiếu nhà cung cấp hoặc dự toán đã duyệt.')
        else:
            # A wrong-payee installment can itself be the overrun. Count it once.
            amount = max(wrong, total - ceiling)
            if wrong:
                payee, supplier = supplier_code(row['payee']), supplier_code(row['supplier'])
                reasons.append(f'Phiếu ghi {payee}, đề xuất đã duyệt ghi {supplier}.')
                if len(installments) > 1:
                    reasons.append(f'Tổng tiền khác nhà cung cấp là {procurement.money(wrong)}.')
            if total > ceiling:
                reasons.append(f'Mức duyệt gồm VAT là {procurement.money(ceiling)}. '
                               f'Tổng thanh toán vượt {procurement.money(total - ceiling)}.')
        if not reasons:
            continue
        totals = []
        if paid:
            totals.append(f'đã chi {procurement.money(paid)}')
        if total > paid:
            totals.append(f'đã duyệt chờ chi {procurement.money(total - paid)}')
        detail = ' '.join(reasons) + ' ' + ', '.join(totals).capitalize() + '.'
        identity = row['installment']
        yield dict(key=f'pay:{proposal}', title=row['title'],
                   meta=f'DX-{proposal:06d} · TT-{identity:06d} · Cần đối chiếu {procurement.money(amount)}',
                   detail=detail, href=f'{payments.URL}/{identity}', amount=amount, unit='đ')
