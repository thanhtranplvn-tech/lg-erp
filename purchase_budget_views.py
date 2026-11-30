from collections import defaultdict
from html import escape

from purchase_budgets import ITEM_TYPES
from quotation_views import text_area, text_input


BUDGET_URL = '/purchase-budgets'


def money(amount):
    return f'{amount:,}'.replace(',', '.') + ' ₫'


def form(path, csrf, action, contents, button, *, supplier=None, item=None):
    ids = ''.join(f'<input type="hidden" name="{key}" value="{value}">'
                  for key, value in (('supplier', supplier), ('item', item)) if value is not None)
    return f"""<form method="post" action="{path}"><input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="action" value="{action}">{ids}{contents}<button>{button}</button></form>"""


def header_fields(values):
    return (text_input('product', 'Sản phẩm', values.get('product', ''), limit=200)
            + text_area('note', 'Ghi chú dự chi', values.get('note', ''), required=False))


def budget_form(csrf, values):
    controls = form(f'{BUDGET_URL}/new', csrf, 'details', header_fields(values), 'Tạo hồ sơ dự chi')
    return f'<a class="back-link" href="{BUDGET_URL}">← Dự chi mua hàng</a><h1>Tạo hồ sơ dự chi</h1><section>{controls}</section>'


def budget_index(db, editable):
    new = f'<a class="planning-primary" href="{BUDGET_URL}/new">Tạo hồ sơ dự chi</a>' if editable else ''
    records = []
    for identity, title, supplier_count, next_arrival, total in db.execute("""
        SELECT b.id,b.product,
               (SELECT count(*) FROM purchase_budget_suppliers WHERE budget_id=b.id),
               (SELECT min(arrival) FROM purchase_budget_suppliers WHERE budget_id=b.id),
               coalesce((SELECT sum(i.total) FROM purchase_budget_items i
                         JOIN purchase_budget_suppliers s ON s.id=i.supplier_id WHERE s.budget_id=b.id),0)
        FROM purchase_budgets b ORDER BY b.id DESC
    """):
        date_label = f' · Ngày về sớm nhất {next_arrival}' if next_arrival else ''
        records.append(f'<a class="work-row" href="{BUDGET_URL}/{identity}"><span>DC-{identity:06d}</span>'
                       f'<strong>{escape(title)}<small>{supplier_count} nhà cung cấp{date_label}</small></strong>'
                       f'<span class="tag">{money(total)}</span></a>')
    return f"""<header class="operations-heading planning-heading"><div><h1>Dự chi mua hàng</h1>
<p>Theo dõi chi phí dự kiến theo sản phẩm và nhà cung cấp.</p></div>{new}</header>
<section class="panel">{"".join(records) or "<p>Chưa có hồ sơ dự chi.</p>"}</section>"""


def supplier_fields(values):
    return ('<div class="profile-fields">'
            + text_input('supplier_name', 'Nhà cung cấp', values.get('supplier_name', ''), limit=180)
            + text_input('arrival', 'Ngày dự kiến hàng về', values.get('arrival', ''), kind='date') + '</div>')


def item_fields(values):
    choices = ''.join(f'<option value="{key}"{" selected" if key == values.get("kind") else ""}>{label}</option>'
                      for key, label in ITEM_TYPES.items())
    item = text_input('item_name', 'Tên nguyên liệu hoặc bao bì', values.get('item_name', ''), limit=180)
    inputs = (('unit', 'Đơn vị tính'), ('quantity', 'Số lượng'), ('unit_price', 'Đơn giá trước VAT (₫)'), ('vat', 'VAT (%)'))
    return (f'{item}<div class="profile-fields"><label>Loại hàng<select name="kind">{choices}</select></label>'
            + ''.join(text_input(key, label, values.get(key, ''), limit=40) for key, label in inputs) + '</div>')


def budget_detail(db, budget, csrf, editable, draft):
    identity, product, note, author, created = budget
    path = f'{BUDGET_URL}/{identity}'
    suppliers = defaultdict(list)
    for row in db.execute("""
        SELECT i.supplier_id,i.id,i.kind,i.name,i.unit,i.quantity,i.unit_price,i.vat,i.subtotal,i.tax,i.total
        FROM purchase_budget_items i JOIN purchase_budget_suppliers s ON s.id=i.supplier_id
        WHERE s.budget_id=? ORDER BY i.id
    """, (identity,)):
        suppliers[row[0]].append(row[1:])
    totals = [0, 0, 0]
    panels = []
    for supplier, name, arrival in db.execute("""
        SELECT id,name,arrival FROM purchase_budget_suppliers WHERE budget_id=? ORDER BY arrival,id
    """, (identity,)):
        items = suppliers[supplier]
        subtotal, tax, total = (sum(row[index] for row in items) for index in (7, 8, 9))
        totals = [left + right for left, right in zip(totals, (subtotal, tax, total))]
        lines = []
        for item, kind, label, unit, quantity, price, vat, before, item_tax, after in items:
            edit = ''
            if editable:
                values = dict(item_name=label, unit=unit, quantity=quantity, unit_price=price, vat=vat, kind=kind)
                invalid = draft.get('item') == str(item)
                controls = form(path, csrf, 'item', item_fields(draft if invalid else values),
                                'Lưu dòng hàng', supplier=supplier, item=item)
                edit = f'<details{" open" if invalid else ""}><summary>Sửa</summary>{controls}</details>'
            lines.append(f"""<tr><th scope="row">{escape(label)}<small>{ITEM_TYPES[kind]}</small>{edit}</th>
<td>{quantity.replace('.', ',')} {escape(unit)}</td><td>{price.replace('.', ',')} ₫</td>
<td>{vat.replace('.', ',')}%</td><td>{money(before)}</td><td>{money(item_tax)}</td><td><strong>{money(after)}</strong></td></tr>""")
        table = f"""<div class="directory-scroll" tabindex="0" role="region" aria-label="Dòng hàng của {escape(name)}">
<table class="directory-table purchase-lines"><thead><tr><th scope="col">Nguyên liệu / Bao bì</th>
<th scope="col">Số lượng</th><th scope="col">Đơn giá trước VAT</th><th scope="col">VAT</th>
<th scope="col">Tiền trước VAT</th><th scope="col">Tiền VAT</th><th scope="col">Thành tiền sau VAT</th>
</tr></thead><tbody>{''.join(lines)}</tbody></table></div>""" if lines else '<p>Chưa có dòng nguyên liệu hoặc bao bì.</p>'
        actions = ''
        if editable:
            scope = draft.get('supplier') == str(supplier)
            invalid_supplier = scope and draft.get('action') == 'supplier'
            invalid_item = scope and draft.get('action') == 'item' and not draft.get('item')
            edit_supplier = form(path, csrf, 'supplier', supplier_fields(draft if invalid_supplier else
                                 {'supplier_name': name, 'arrival': arrival}), 'Lưu nhà cung cấp', supplier=supplier)
            add_item = form(path, csrf, 'item', item_fields(draft if invalid_item else {}), 'Thêm dòng hàng', supplier=supplier)
            actions = (f'<details{" open" if invalid_supplier else ""}><summary>Sửa nhà cung cấp hoặc ngày về</summary>{edit_supplier}</details>'
                       f'<details{" open" if invalid_item else ""}><summary>Thêm nguyên liệu hoặc bao bì</summary>{add_item}</details>')
        panels.append(f"""<section class="panel"><div class="panel-heading"><div><h2>{escape(name)}</h2>
<p>Ngày dự kiến hàng về {arrival}</p></div><span class="tag">{money(total)} sau VAT</span></div>
{table}<p>Trước VAT {money(subtotal)} · VAT {money(tax)}</p>{actions}</section>""")
    actions = ''
    if editable:
        invalid_supplier = draft.get('action') == 'supplier' and not draft.get('supplier')
        edit = form(path, csrf, 'details', header_fields(draft if draft.get('action') == 'details' else
                    {'product': product, 'note': note}), 'Lưu thông tin')
        add = form(path, csrf, 'supplier', supplier_fields(draft if invalid_supplier else {}), 'Thêm nhà cung cấp')
        actions = (f'<details{" open" if invalid_supplier else ""}><summary>Thêm nhà cung cấp</summary>{add}</details>'
                   f'<details{" open" if draft.get("action") == "details" else ""}><summary>Sửa thông tin hồ sơ</summary>{edit}</details>')
    return f"""<a class="back-link" href="{BUDGET_URL}">← Dự chi mua hàng</a>
<header class="operations-heading planning-heading"><div><h1>{escape(product)}</h1>
<p>DC-{identity:06d} · Người lập {escape(author)} · {created[:10]}</p></div></header>
<section class="panel"><h2>Tổng dự chi sau VAT {money(totals[2])}</h2>
<p>Trước VAT {money(totals[0])} · VAT {money(totals[1])}</p>
<p class="record-text">{escape(note)}</p>{actions}</section>
{''.join(panels) or '<section class="panel"><p>Chưa có nhà cung cấp.</p></section>'}"""
