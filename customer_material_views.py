"""Warehouse confirmations and customer-owned material history."""
from html import escape
from decimal import Decimal

from customer_materials import URL, balances, eligible, qty, rows
from material_catalog import material_code
from products import today
from quotation_costing import money, rounded

LABELS = {'receive':'Nhập đã trả', 'hold':'Tạm khóa', 'resume':'Mở lại', 'reserve':'Giữ cho SO',
          'issue':'Xuất cho SO', 'release':'Hủy giữ', 'withdraw':'Trả khách / điều chỉnh giảm'}


def amount(number):
    return qty(number).replace('.',',')


def option(key, label, current):
    return f'<option value="{key}"{" selected" if str(key)==current else ""}>{escape(label)}</option>'


def action_form(csrf, customer, action, key, *, values=None):
    fields = f'<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="customer" value="{customer}">'
    fields += f'<input type="hidden" name="action" value="{action}">'
    if action=='receive':
        if key:
            label = 'Xác nhận nhập phần dư'
            fields += ''.join(f'<input type="hidden" name="{name}" value="{escape(str(value))}">'
                              for name,value in values.items())
        else:
            label = 'Ghi nhận tồn đầu kỳ'
        fields += """<label>Lô thực tế<input name="batch" maxlength="100" required></label>
        <label>Sản phẩm · quy cách / phiên bản<input name="spec" maxlength="160" required></label>
        <label>Hạn sử dụng (nếu có)<input type="date" name="expires"></label>"""
    else:
        label = LABELS[action]
        name = 'reservation' if action in ('issue','release') else 'lot'
        fields += f'<input type="hidden" name="{name}" value="{key}">'
        if action=='withdraw':
            fields += '<label>Lượng trả / giảm<input name="quantity" inputmode="decimal" required></label>'
    evidence = 'Chứng từ thanh toán' if action=='receive' else 'Chứng từ / lý do'
    fields += f'<label>{evidence}<input name="reference" maxlength="160" required></label>'
    if action in ('receive','withdraw','issue'):
        prompt = ('Đã nhận đủ vật tư, đối chiếu tiền khách trả và xác nhận lô đủ điều kiện.'
                  if action=='receive' else 'Đã đối chiếu đúng lô, số lượng và chứng từ thực tế.')
        fields += f'<label class="quote-check"><input type="checkbox" name="confirmed" value="1" required> {prompt}</label>'
    return f'<div class="profile-fields">{fields}</div><button>{label}</button>'


def controls(csrf,customer,action,key,values=None):
    return (f'<details><summary>{LABELS[action]}</summary><form action="{URL}" method="post">'
            f'{action_form(csrf,customer,action,key,values=values)}</form></details>')


def page(db, csrf, customer, edit, error, fields):
    customers = dict(db.execute('SELECT id,name FROM customers ORDER BY name,id'))
    customer = next((key for key in customers if str(key)==customer),None)
    choices = ''.join(option(k,f'KH-{k:06d} · {name}',str(customer)) for k,name in customers.items())
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    pending = rows(db,"""SELECT i.*,p.customer_id,c.name customer_name,p.number,l.product,m.name FROM customer_material_incoming i
        JOIN customer_po_lines l ON l.id=i.line JOIN customer_pos p ON p.id=l.po_id
        JOIN purchase_materials m ON m.id=i.material JOIN customers c ON c.id=p.customer_id
        WHERE NOT EXISTS (SELECT 1 FROM customer_material_lots WHERE incoming=i.id)
        AND (? IS NULL OR p.customer_id=?) ORDER BY i.id DESC""",(customer,customer))
    lots = balances(db,customer)
    blocks = [f"""<a href="/purchase-materials">← Danh mục vật tư</a>
    <header class="page-intro"><h1>Vật tư khách lưu kho</h1>
    <p>Chỉ ghi nhận phần khách đã thanh toán. Báo giá không xuất kho. Đơn bán hàng giữ vật tư đến khi Kho xác nhận.</p></header>{notice}
    <form class="panel filters" action="{URL}"><label>Khách hàng<select name="customer">
    <option value="">Tất cả khách hàng</option>{choices}</select></label><button>Tra cứu</button></form>"""]
    if edit and customer:
        materials = ''.join(option(k,f'{material_code(k,kind)} · {name} · {pack} ({unit})',fields.get('material'))
                            for k,kind,name,pack,unit in db.execute('SELECT id,kind,name,pack,unit FROM purchase_materials ORDER BY name'))
        blocks.append(f"""<details class="panel" {'open' if error and fields.get('action')=='receive' and not fields.get('incoming') else ''}>
        <summary>+ Nhập tồn đầu kỳ của {escape(customers[customer])}</summary>
        <p>Chỉ dùng cho vật tư chưa có dòng chờ nhập từ đơn bán hàng.</p>
        <form action="{URL}" method="post"><div class="profile-fields">
        <label>Mã vật tư<select name="material" required><option value="">Chọn vật tư</option>{materials}</select></label>
        <label>Số lượng theo đơn vị mua<input name="quantity" inputmode="decimal" required></label>
        <label>Đơn giá đã trả trước VAT (đ)<input name="price" inputmode="numeric" required></label></div>
        {action_form(csrf,customer,'receive',None)}</form></details>""")
    elif edit:
        blocks.append('<p>Chọn khách hàng và bấm Tra cứu để nhập tồn đầu kỳ.</p>')
    if pending:
        blocks.append(f'<h2>Chờ đối chiếu thanh toán và nhập kho ({len(pending)})</h2>')
        for row in pending:
            details = ' · '.join(escape(row[k]) for k in ('number','customer_name','product','name'))
            data = dict(incoming=row['id'],material=row['material'],quantity=row['quantity'],price=row['price'])
            confirm = controls(csrf,row['customer_id'],'receive',row['id'],data) if edit else ''
            blocks.append(f"""<section class="panel"><strong>{details}</strong>
                <p>{row['quantity'].replace('.',',')} {escape(row['unit'])} × {money(row['price'])} đ trước VAT</p>{confirm}</section>""")
    blocks.append(f'<h2>Sổ lưu kho · {len(lots)} lô</h2>')
    if not lots:
        blocks.append('<p class="panel">Chưa có lô đã xác nhận.</p>')
    for row in lots:
        key, owner = row['id'],row['customer']
        unit = escape(row['unit'])
        free = row['free'] if eligible(row) else 0
        label = 'Tạm khóa' if row['held'] else 'Sai đơn vị' if row['unit']!=row['current_unit'] else 'Hết hạn' if row['expires'] and row['expires']<today() else 'Đã hết' if not row['remaining'] else 'Đang lưu'
        label = row.get('blocked',label)
        if 'artwork' not in row:
            label += ' · Chưa khớp lô thực tế'
        elif row['artwork']:
            label += ' · ' + escape(row['artwork'])
        info = ' · '.join(escape(row[k]) for k in ('customer_name','spec','batch','reference'))
        value = rounded(Decimal(qty(row['remaining']))*row['price'])
        expiry = ' · Hạn ' + '/'.join(row['expires'].split('-')[::-1]) if row['expires'] else ''
        blocks.append(f"""<section class="panel" id="lot-{key}"><h3>{material_code(row['material'],row['kind'])} · {escape(row['name'])} · {label}</h3>
            <p>{info}{expiry}</p><div class="paid-stock"><strong>Khả dụng {amount(free)} {unit} để dự toán</strong>
            · Số dư khách đã trả {amount(row['remaining'])} · Đang giữ {amount(row['reserved'])}
            · Đơn giá gốc {money(row['price'])} đ/{unit} · Giá trị còn lại {money(value)} đ trước VAT</div>""")
        if row['remaining'] and not row['matched']:
            blocks.append('<p class="alert">Chưa đủ điều kiện ghi xuất. Đối chiếu mã lô, chủ hàng và trạng thái QA. Giữ nguyên số dư của khách.</p>')
        elif row.get('shortfall'):
            blocks.append('<p class="alert">Phần đã giữ vượt lượng còn tại Kho. Đối chiếu phiếu cấp từng đơn trước khi ghi xuất.</p>')
        for rid,number,product,quantity in db.execute("""SELECT r.id,p.number,l.product,r.quantity FROM customer_material_reservations r
                    JOIN customer_po_lines l ON l.id=r.line JOIN customer_pos p ON p.id=l.po_id
                    WHERE r.lot=? AND r.state='reserved'""",(key,)):
            blocks.append(f'<p>{escape(number)} · {escape(product)} · Giữ {amount(quantity)} {unit}</p>')
            if edit:
                if row['matched'] and eligible(row):
                    blocks.append(controls(csrf,owner,'issue',rid))
                blocks.append(controls(csrf,owner,'release',rid))
        if edit and row['remaining']:
            blocks.append(controls(csrf,owner,'resume' if row['held'] else 'hold',key)+controls(csrf,owner,'withdraw',key))
        history = ''.join(f'<li>{stamp} · {escape(actor)} · {LABELS[action]} {amount(n) if n else ""} · {escape(ref)}</li>'
                          for action,n,actor,ref,stamp in db.execute("""SELECT action,quantity,actor,reference,
                          strftime('%d/%m/%Y %H:%M',stamp,'+7 hours') FROM customer_material_events WHERE lot=? ORDER BY id DESC""",(key,)))
        blocks.append(f'<details><summary>Lịch sử nhập, giữ và xuất</summary><ul>{history}</ul></details></section>')
    return '<div class="customer-stock">' + ''.join(blocks) + '</div>'
