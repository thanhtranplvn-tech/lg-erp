import json
import sqlite3
from datetime import date
from html import escape

from auth import is_ceo
from file_views import attachment_links
from products import today
from quotation_costing import money, product_quote
from quotation_cost_views import cost_summary
from quotation_pdf import render
from quote_intake import read
from quote_intake_views import summary
from records import field


URL = '/quotations/demo'
PDF_URL = URL + '/pdf'
STEPS = {'sales': 'Ví dụ đã điền', 'inputs': 'Đối chiếu đầu vào', 'finance': 'Kế toán kiểm tra', 'approval': 'Tổng giám đốc duyệt'}
STATES = {'ready': 'Chờ duyệt trong ví dụ', 'approved': 'Đã duyệt thử · Kinh doanh nhận PDF mẫu',
          'returned': 'Đã trả KHVT – Kho trong ví dụ'}


def allowed(user):
    return user[1] == 'admin' or is_ceo(user)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS quotation_demo_cases (
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL UNIQUE REFERENCES users(username) ON DELETE CASCADE,
        created_on TEXT NOT NULL, data TEXT NOT NULL, pdf BLOB, state TEXT NOT NULL DEFAULT 'ready', note TEXT NOT NULL DEFAULT ''
    )""")
    with db:
        for identity, created_on, saved in db.execute("""SELECT id,created_on,data FROM quotation_demo_cases
                                                        WHERE state='ready'""").fetchall():
            data = json.loads(saved)
            if data.get('lead_time') != '20 ngày làm việc':
                continue
            data['lead_time'] = ''
            pdf = render(identity, 1, data['estimate'], '', '', issued_on=date.fromisoformat(created_on), demo=True)
            db.execute("""UPDATE quotation_demo_cases SET data=?,pdf=? WHERE id=? AND state='ready' AND data=?""",
                       (json.dumps(data, ensure_ascii=False), pdf, identity, saved))


def example():
    intake = read(dict(intake_sale_unit='Hộp', intake_lot_quantity='1000', intake_pack_size='20', intake_inner_unit='Gói',
                       intake_grams='18', intake_alternative_quantities='3000', intake_required_delivery='2027-01-29',
                       intake_material_source='life-gift', intake_packaging_source='mixed', intake_request_type='transfer',
                       intake_contact='Đầu mối mẫu qua email', intake_dosage_form='Bột', intake_market='Việt Nam',
                       intake_formula='Khách cung cấp công thức · CT-DEMO v01',
                       intake_material_note='Khách dự kiến cấp hộp giấy. Kho xác nhận số lượng khi nhận.',
                       intake_delivery_note='TP. Hồ Chí Minh, giao một đợt', intake_services='Đối chiếu mẫu vị vani, kiểm nghiệm và rà hồ sơ.'))
    materials = {
        '1': dict(code='NL-MAU', kind='material', name='Bột nền minh họa', unit='kg', price=60000),
        '2': dict(code='BB-MAU', kind='packaging', name='Gói stick minh họa', unit='gói', price=380),
        '3': dict(code='HOP-MAU', kind='packaging', name='Hộp giấy minh họa', unit='hộp', price=None),
    }
    product = product_quote(dict(name='Bột dinh dưỡng mẫu', specification='Gói stick 18 g · Hộp 20 gói', unit='Hộp',
                                 pack_size=str(intake['pack_size']), quantities='1000 3000', vat='8',
                                 material_markup='40', packaging_markup='20', labor_margin='28', profile='manual',
                                 manual_labor='400', labor_note='Đơn giá gia công giả định của ví dụ',
                                 customer_note='Giả định khách cung cấp đủ hộp giấy cho phương án chọn.',
                                 components=[dict(material='1', quantity='18', unit='g', basis='piece', loss='5',
                                                  available='80', moq='300'),
                                             dict(material='2', quantity='1', unit='gói', basis='piece', moq='25000'),
                                             dict(material='3', quantity='1', unit='hộp', basis='pack', supplied=True)]),
                            [], materials)
    estimate = dict(customer='Công ty Mẫu', address='', products=[product], auto_validity=True,
                    labor_source='', terms='Thư minh họa quy trình. Số liệu phục vụ xem thử.')
    return dict(intake=intake, estimate=estimate, due='2026-12-14', lead_time='')


def case(db, owner):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute('SELECT id,created_on,data,state,note FROM quotation_demo_cases WHERE owner=?', (owner,)).fetchone()


def attachment(db, owner):
    row = db.execute('SELECT id,pdf FROM quotation_demo_cases WHERE owner=?', (owner,)).fetchone()
    return (f'DEMO-BG-{row[0]:06d}.pdf', row[1]) if row else None


def change(db, user, fields):
    if not allowed(user):
        raise PermissionError
    action = fields.get('action')
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = case(db, user[0])
        if action == 'create':
            if row:
                return
            data = example()
            issued = date.fromisoformat(today())
            identity = db.execute('INSERT INTO quotation_demo_cases(owner,created_on,data) VALUES (?,?,?)',
                                  (user[0], issued.isoformat(), json.dumps(data, ensure_ascii=False))).lastrowid
            pdf = render(identity, 1, data['estimate'], '', data['lead_time'], issued_on=issued, demo=True)
            db.execute('UPDATE quotation_demo_cases SET pdf=? WHERE id=? AND owner=?', (pdf, identity, user[0]))
            return
        if not row or fields.get('demo_id') != str(row['id']):
            raise LookupError
        if action == 'delete':
            db.execute('DELETE FROM quotation_demo_cases WHERE id=? AND owner=?', (row['id'], user[0]))
        elif action in ('approve', 'return') and row['state'] == 'ready':
            note = field(fields, 'note', 300, required=action == 'return')
            state = 'approved' if action == 'approve' else 'returned'
            db.execute('UPDATE quotation_demo_cases SET state=?,note=? WHERE id=? AND owner=?',
                       (state, note, row['id'], user[0]))
        else:
            raise ValueError('Ví dụ đã được xử lý. Mở lại hồ sơ để xem kết quả.')


def page(row, csrf, step):
    step = step if step in STEPS else 'sales'
    header = '<a class="back-link" href="/quotations">← Yêu cầu báo giá</a><h1>Ví dụ đã điền</h1>'
    auth = f'<input type="hidden" name="csrf" value="{csrf}">'
    if not row:
        return f"""{header}<section class="panel"><p>Tạo hồ sơ minh họa từ phiếu yêu cầu gia công Life Gift.</p>
<form method="post" action="{URL}">{auth}<button name="action" value="create">Tạo ví dụ đã điền</button></form></section>"""
    data = json.loads(row['data'])
    identity = row['id']
    form_start = f'<form method="post" action="{URL}">{auth}<input type="hidden" name="demo_id" value="{identity}">'
    tabs = ''.join(f'<a class="tag" href="{URL}?step={key}"{" aria-current=page" if key == step else ""}>'
                   f'{title}</a>' for key, title in STEPS.items())
    header += (f'<p><strong>DEMO-BG-{identity:06d}</strong> · Công ty Mẫu · Bột dinh dưỡng mẫu</p>'
               f'<nav class="filters" aria-label="Các bước minh họa">{tabs}</nav>')
    if step == 'sales':
        body = (f'<section class="panel"><h2>Yêu cầu báo giá gia công</h2><p>Hộp 20 gói × 18 g · '
                f'Hạn khách cần báo giá {data["due"]}</p></section>{summary(data["intake"])}')
    elif step == 'inputs':
        line = data['estimate']['products'][0]['tiers'][0]['lines'][0]
        body = f"""<section class="panel"><h2>Đối chiếu đầu vào lô 1.000 hộp</h2>
<dl class="profile-fields"><div><dt>R&amp;D xác nhận trong ví dụ</dt><dd>18 g/gói, hao hụt 5%. Nhu cầu {line['used']} kg.</dd></div>
<div><dt>Kho phân bổ trong ví dụ</dt><dd>{line['available']} kg dùng được. Còn thiếu {line['shortage']} kg.</dd></div>
<div><dt>KHVT – Kho tính mua</dt><dd>MOQ {line['moq']} kg. Mua {line['purchase']} kg, dư {line['balance']} kg.</dd></div>
<div><dt>Khảo giá mẫu</dt><dd>{money(line['rate'])} đ/kg, giá giả định cho dòng bột nền.</dd></div></dl></section>"""
    elif step == 'finance':
        body = ('<section class="panel"><h2>Kế toán kiểm tra</h2><p>Rà giá vốn, các mức số lượng, VAT và điều kiện gửi khách. '
                'ERP xuất PDF khi xác nhận.</p></section>' + cost_summary(data['estimate'], lead_time=data['lead_time']))
    else:
        buttons = ''
        if row['state'] == 'ready':
            buttons = (f'{form_start}<button name="action" value="approve">Duyệt thử</button></form>'
                       f'<details class="action-panel"><summary>Trả KHVT – Kho trong ví dụ</summary>{form_start}'
                       '<label>Ghi chú<textarea name="note" maxlength="300" required></textarea></label>'
                       '<button name="action" value="return">Trả ví dụ</button></form></details>')
        note = f'<p class="record-text">{escape(row["note"])}</p>' if row['note'] else ''
        body = (f'<section class="panel"><h2>Duyệt thư báo giá mẫu</h2><p>{STATES[row["state"]]}</p>{note}'
                f'<p>{attachment_links(PDF_URL, f"DEMO-BG-{identity:06d}.pdf")}</p>{buttons}</section>')
    delete = (f'<details class="panel action-panel"><summary>Xóa hồ sơ mẫu</summary>{form_start}'
              f'<p>Xóa ví dụ DEMO-BG-{identity:06d} và bản PDF của ví dụ.</p>'
              '<button class="quote-decline" name="action" value="delete">Xóa ví dụ</button></form></details>')
    return header + body + delete
