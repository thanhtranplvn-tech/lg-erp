import attachment_store
import json
import re
import sqlite3
from datetime import date, timedelta
from html import escape

from auth import is_ceo
from file_views import attachment_links
from products import today
from material_catalog import MATERIAL_GROUPS
from quotation_costing import calculate_estimate, costing_rows, money, product_quote
from quotation_tariff import BOOK_ID, PUBLISHED_BOOK, published_profile
from quotation_cost_views import cost_summary, material_summary
from quotation_pdf import render
from quote_intake import read
from quote_intake_views import display_date, display_decimal, summary
from records import field


URL = '/quotations/demo'
PDF_URL = URL + '/pdf'
FILES_URL = URL + '/files'
FILE_ROUTE = re.compile(r'/quotations/demo/files(?:/([2-5]))?')
STEPS = {
    'sales': 'Kinh doanh', 'inputs': 'KHVT–Kho', 'finance': 'KT–NS',
    'approval': 'Tổng giám đốc', 'order': 'Đơn bán hàng',
}
STATES = {
    'costed': 'Chờ KT–NS xác nhận trong demo', 'ready': 'Chờ duyệt trong ví dụ',
    'approved': 'Đã duyệt thử · Kinh doanh nhận PDF mẫu', 'returned': 'Đã trả KHVT–Kho trong ví dụ',
    'sent': 'Đã ghi nhận gửi báo giá mẫu', 'ordered': 'Đã lập đơn bán hàng mẫu',
}
TRANSITIONS = {
    'finance_demo': ('costed', 'ready'),
    'approve': ('ready', 'approved'),
    'return': ('ready', 'returned'),
    'send_demo': ('approved', 'sent'),
    'accept_demo': ('sent', 'ordered'),
}
RESULT_STEPS = {'finance_demo': 'approval', 'approve': 'approval', 'return': 'approval',
                'send_demo': 'order', 'accept_demo': 'order'}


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
                       (json.dumps(data, ensure_ascii=False), attachment_store.put(db, pdf), identity, saved))


def example():
    issued = date.fromisoformat(today())
    due = (issued + timedelta(days=4)).isoformat()
    delivery = (issued + timedelta(days=38)).isoformat()
    files = [
        dict(name='Dinh-muc-com-demo.txt', text='Định mức minh họa CT-DEMO-01 V1\nCốm vani mẫu: 3 g tịnh/gói.'),
        dict(name='Quy-cach-lo-demo.txt', text='Quy cách minh họa CT-DEMO-02 V1\nViên nang cứng số 0: 30 viên/lọ, 2 lọ/hộp.'),
    ]
    materials = {
        '1': dict(code='NL-DEMO-COM', kind='material', name='Bột nền cốm mẫu', unit='kg', price=80000),
        '2': dict(code='BB-DEMO-GOI', kind='packaging', name='Gói cốm mẫu', unit='gói', price=220),
        '3': dict(code='BB-DEMO-TUI', kind='packaging', name='Túi trung gian mẫu', unit='túi', price=500),
        '4': dict(code='BB-DEMO-HOP', kind='packaging', name='Hộp giấy cốm mẫu', unit='hộp', price=2500),
        '5': dict(code='NL-DEMO-NANG', kind='material', name='Bột nền viên nang mẫu', unit='kg', price=350000),
        '6': dict(code='NL-DEMO-VO', kind='material', name='Vỏ nang cứng số 0 mẫu', unit='viên', price=110),
        '7': dict(code='BB-DEMO-LO', kind='packaging', name='Lọ nhựa mẫu', unit='lọ', price=5000),
    }
    granules = dict(name='Cốm vani mẫu', kind='granules', package='sachet', sale='box', scope='full', net='3',
                    lot='3000', alternatives='5000', direct_per_layer='10',
                    packaging_layers=[dict(name='túi trung gian', per_parent='2')],
                    materials='life-gift', packaging='life-gift', formula_source='customer',
                    formula_ref='CT-DEMO-01 V1', formula_file=files[0]['name'],
                    bb1='Gói 3 g', bb2='Hộp 2 túi, mỗi túi 10 gói')
    capsules = dict(name='Viên nang cứng số 0 mẫu', kind='capsule', package='bottle', sale='box', scope='full',
                    capsule='0', per_pack='30', per_box='2', pill_mg='500', lot='1000', alternatives='2000',
                    materials='life-gift', packaging='mixed', formula_source='life-gift', formula_ref='CT-DEMO-02 V1',
                    bb1='Lọ nhựa 30 viên', bb1_file=files[1]['name'], bb2='Hộp 2 lọ',
                    material_requests=[dict(label=materials['7']['name'], kind='packaging', supplier='mixed',
                                            amount='1200', unit='lọ', expected_date=due)])
    intake = read(dict(quotation_products=json.dumps([granules, capsules], ensure_ascii=False),
                       intake_request_type='new', intake_market='Việt Nam', intake_required_delivery=delivery,
                       intake_contact='Đầu mối minh họa'))
    requests = intake['products']
    requests[0]['document_ordinals'] = {'formula_file': 1}
    requests[1]['document_ordinals'] = {'bb1_file': 2}
    profiles = [
        dict(form='Cốm', pack='Gói 3 g', labor_kind='cost', tiers=[[60000, 200], [100000, 160]]),
        dict(form='Viên nang cứng', pack='Lọ 30 viên', labor_kind='cost', tiers=[[60000, 145], [120000, 75]]),
    ]
    labor = dict(material_markup='40',
                 packaging_markup='20', labor_margin='20', rd_confirmation='Định mức giả lập V1',
                 warehouse_confirmation='Tồn phân bổ giả lập')
    costing = [
        dict(labor, intake_line='1', vat='8', profile='0',
             customer_note='Hộp giấy gồm 2 túi, mỗi túi 10 gói.',
             components=[dict(material='1', basis='net', quantity='1', group='ingredient', available='200', moq='120'),
                         dict(material='2', basis='package', quantity='1', group='primary'),
                         dict(material='3', basis='layer1', quantity='1', group='pouch'),
                         dict(material='4', basis='pack', quantity='1', group='box')],
             quantity_options=[dict(quantity='3000'), dict(quantity='5000', material_moq='separate',
                                                           note='Phần nguyên liệu mua dư được báo riêng.')]),
        dict(labor, intake_line='2', vat='10', profile='1',
             customer_note='Khách cấp 1.200 lọ. Life Gift bù số lọ còn thiếu.',
             components=[dict(material='5', basis='net', quantity='1', group='ingredient'),
                         dict(material='6', basis='piece', quantity='1', group='capsule', markup_override='20'),
                         dict(material='7', basis='package', quantity='1', group='container', request_line='1',
                              supply='mixed', customer_quantity='1200', available='1100', moq='2000')],
             quantity_options=[dict(quantity='1000'), dict(quantity='2000', packaging_moq='separate')]),
    ]
    estimate = dict(customer='KHÁCH HÀNG MINH HỌA (DEMO)', address='', auto_validity=True,
                    labor_source='Biểu phí minh họa theo sản lượng',
                    products=[product_quote(row, profiles, materials, request=request)
                              for row, request in zip(costing_rows(requests, costing, strict=True), requests)],
                    terms='Dữ liệu minh họa quy trình nội bộ.')
    return dict(intake=intake, estimate=estimate, due=due, lead_time='', accepted_quantities=[3000, 1000], files=files)


def bilingual_example():
    issued = date.fromisoformat(today())
    quantities = ('5000', '10000', '20000')
    product = dict(name='Meridian Balance', kind='capsule', scope='full', package='bottle', sale='box',
                   capsule='0', per_pack='30', per_box='1', pill_mg='500', lot=quantities[0],
                   alternatives=' '.join(quantities[1:]), outer_packaging='Thùng', outer_quantity='100',
                   materials='life-gift', packaging='life-gift', formula_source='life-gift',
                   formula_ref='CT-DEMO-01 / V1', bb1='Lọ, nắp, màng seal, 1 gói hút ẩm/lọ',
                   bb2='Nhãn, tờ hướng dẫn, hộp giấy. Thùng 100 hộp.')
    intake = read(dict(quotation_products=json.dumps([product]), intake_request_type='new',
                       intake_market='Việt Nam', intake_required_delivery=(issued + timedelta(days=92)).isoformat(),
                       intake_contact='Bộ phận mua hàng (DEMO)', intake_delivery_note='Nhận hàng tại nhà máy',
                       intake_quote_mode='full', intake_letter_language='vi-en'))
    materials, components = {}, []

    def add(group, name, unit, price, basis, amount='1', *, usage_unit='', loss='0', markup=''):
        key = str(len(materials) + 1)
        materials[key] = dict(code=f'VT-DEMO-{int(key):02d}', kind=MATERIAL_GROUPS[group][1], group=group,
                              name=name, unit=unit, price=price)
        components.append(dict(material=key, basis=basis, quantity=amount, unit=usage_unit or unit,
                               loss=loss, markup_override=markup, supply='life-gift'))

    add('ingredient', 'Nguyên liệu A', 'kg', 350000, 'piece', '400', usage_unit='mg', loss='2')
    add('excipient', 'Tá dược B', 'kg', 100000, 'piece', '100', usage_unit='mg', loss='2')
    add('capsule', 'Vỏ nang số 0', 'viên', 100, 'piece', markup='0')
    add('primary', 'Lọ nhựa', 'lọ', 2000, 'package')
    add('primary', 'Nắp lọ', 'nắp', 450, 'package')
    add('primary', 'Màng seal', 'miếng', 150, 'package')
    add('desiccant', 'Túi hút ẩm', 'gói', 200, 'package')
    add('secondary', 'Nhãn lọ', 'nhãn', 300, 'package')
    add('secondary', 'Tờ hướng dẫn', 'tờ', 200, 'pack')
    add('secondary', 'Hộp giấy', 'hộp', 1200, 'pack')
    add('carton', 'Thùng carton', 'thùng', 19000, 'outer')
    add('adhesive', 'Băng keo', 'm', 500, 'outer', '2')
    costing = dict(intake_line='1', profile=str(published_profile(intake['products'][0])), labor_basis='piece',
                   material_markup='40', packaging_markup='20', rounding='100', vat='8', review_moq=True,
                   rd_confirmation=product['formula_ref'], warehouse_confirmation='Tồn phân bổ giả lập bằng 0',
                   name_en=product['name'], unit_en='box',
                   specification_en='Size 0 hard capsules · 30 capsules/bottle · 500 mg/capsule · 1 bottle/box · 100 boxes/carton',
                   customer_note='Lọ có nắp, màng seal, 1 gói hút ẩm, nhãn, tờ hướng dẫn và hộp giấy.',
                   customer_note_en='Bottle with cap, foil seal, one desiccant sachet, label, leaflet and paper box.',
                   components=components, quantity_options=[dict(quantity=n) for n in quantities])
    values = dict(book=BOOK_ID, products=[costing], letter_language='vi-en', quote_mode='full',
                  terms='Giá vật tư và VAT giả định. Nhận tại nhà máy. Chưa gồm vận chuyển, kiểm nghiệm ngoài và '
                        'công bố sản phẩm. Hai bên xác nhận lịch giao và thanh toán bằng văn bản.',
                  terms_en='Illustrative material prices and VAT. Factory pickup. Freight, external testing and '
                           'product registration excluded. Delivery schedule and payment terms to be agreed in writing.')
    snapshot = calculate_estimate(values, PUBLISHED_BOOK, materials, intake, ('Meridian Wellness (DEMO)', ''), final=True)
    return dict(intake=intake, estimate=snapshot, due=(issued + timedelta(days=3)).isoformat(),
                lead_time='', accepted_quantities=[int(quantities[1])], scenario='bilingual')


def case(db, owner):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    return cursor.execute('SELECT id,created_on,data,state,note FROM quotation_demo_cases WHERE owner=?', (owner,)).fetchone()


def attachment(db, owner):
    row = db.execute('SELECT id,pdf FROM quotation_demo_cases WHERE owner=?', (owner,)).fetchone()
    return (f'DEMO-BG-{row[0]:06d}.pdf', attachment_store.load(db, row[1])) if row and row[1] is not None else None


def request_file(db, owner, ordinal):
    row = case(db, owner)
    files = json.loads(row['data']).get('files', ()) if row else ()
    if 1 <= ordinal <= len(files):
        sample = files[ordinal - 1]
        return sample['name'], sample['text'].encode('utf-8')
    return None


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
            data = bilingual_example() if fields.get('scenario') == 'bilingual' else example()
            db.execute("INSERT INTO quotation_demo_cases(owner,created_on,data,state) VALUES (?,?,?,'costed')",
                       (user[0], today(), json.dumps(data, ensure_ascii=False)))
            return
        if not row or fields.get('demo_id') != str(row['id']):
            raise LookupError
        if action == 'delete':
            db.execute('DELETE FROM quotation_demo_cases WHERE id=? AND owner=?', (row['id'], user[0]))
            return
        previous, state = TRANSITIONS.get(action, ('', ''))
        if row['state'] != previous:
            raise ValueError('Thao tác này chưa phù hợp với trạng thái hiện tại của ví dụ.')
        data = json.loads(row['data'])
        if action in ('send_demo', 'accept_demo') and not data.get('accepted_quantities'):
            raise ValueError('Bước này có trong ví dụ hai sản phẩm.')
        note = field(fields, 'note', 300, required=action == 'return') if action in ('approve', 'return') else row['note']
        if action == 'finance_demo':
            pdf = render(row['id'], 1, data['estimate'], '', data['lead_time'], demo=True)
            db.execute('UPDATE quotation_demo_cases SET pdf=? WHERE id=? AND owner=?',
                       (attachment_store.put(db, pdf), row['id'], user[0]))
        db.execute('UPDATE quotation_demo_cases SET state=?,note=? WHERE id=? AND owner=?',
                   (state, note, row['id'], user[0]))


def volume_panel(estimate):
    product = estimate['products'][0]
    tiers = product['tiers']
    headings = ''.join(f'<th scope="col">{money(t["quantity"])} hộp</th>' for t in tiers)
    rows = []

    def amounts_by_lot(values):
        return ''.join(f'<td data-lot="{money(tier["quantity"])} hộp">{amount}</td>'
                       for tier, amount in zip(tiers, values, strict=True))

    for lines in zip(*(tier['lines'] for tier in tiers), strict=True):
        item = lines[0]
        usage = amounts_by_lot(display_decimal(line['used']) for line in lines)
        rows.append(f'<tr><th scope="row">{escape(item["name"])} ({escape(item["unit"])})</th>'
                    f'<td data-lot="Giá vốn (đ/đơn vị)">{money(item["rate"])}</td>{usage}</tr>')
    for key, label in (('rate', 'Gia công / viên'), ('before_vat', 'Giá trước VAT / hộp'),
                       ('after_vat', 'Giá gồm VAT / hộp'), ('total', 'Tổng gồm VAT')):
        amounts = amounts_by_lot(money(tier[key]) for tier in tiers)
        rows.append(f'<tr class="demo-total"><th scope="row" colspan="2">{label}</th>{amounts}</tr>')
    return (f'<section class="panel"><h2>Vật tư theo cỡ lô</h2><p>{escape(estimate["labor_source"])}</p>'
            '<p>Tồn phân bổ bằng 0 nên lượng cần mua bằng lượng dùng. Nguyên liệu và tá dược tính thêm 2% hao hụt.</p>'
            '<div class="demo-comparison" tabindex="0" role="region" aria-label="So sánh ba cỡ lô">'
            '<table><thead><tr><th scope="col">Vật tư (đơn vị)</th><th scope="col">Giá vốn (đ/đơn vị)</th>'
            + headings + '</tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
            '<p>Cộng giá trên giá vốn vật tư theo nhóm. Nguyên liệu và tá dược 40%, vỏ nang 0%, bao bì 20%. '
            'Làm tròn lên 100 đ/hộp trước VAT minh họa 8%.</p></section>')


def inputs_panel(estimate):
    cards = []
    for product in estimate['products']:
        for tier in product['tiers']:
            focus = [line for line in tier['lines']
                     if line.get('available', '0') != '0' or line['moq'] != '0'
                     or line.get('customer_used', '0') != '0']
            if focus:
                title = f'{escape(product["name"])} · {money(tier["quantity"])} {escape(product["unit"])}'
                details = ''.join(map(material_summary, focus))
                fee = f'Gia công {money(tier["rate"])} đ/{escape(tier["labor_unit"])}' if tier.get('labor_unit') else ''
                cards.append(f'<article class="quote-product-readout"><h3>{title}</h3><p>{fee}</p><ul>{details}</ul></article>')
    return ('<section class="panel"><h2>Đối chiếu vật tư và tồn dự kiến</h2>'
            '<p>KHVT–Kho dùng quy cách của Kinh doanh và tồn đã phân bổ để tính lượng cần mua cho từng mức.</p>'
            + ''.join(cards) + '</section>')


def order_panel(row, data, form_start):
    state, identity = row['state'], row['id']
    if state == 'approved':
        body = ('<p>Kinh doanh tải PDF đã duyệt để gửi khách qua kênh phù hợp.</p>' + form_start
                + '<button name="action" value="send_demo">Ghi nhận đã gửi mẫu</button></form>')
    elif state in ('sent', 'ordered'):
        products = data['estimate']['products']
        lines = ''.join(f'<li><strong>{escape(item["name"])}</strong>'
                        f'<span>{money(quantity)} {escape(item["unit"])} · Dòng {ordinal}</span></li>'
                        for ordinal, (item, quantity) in enumerate(zip(products, data['accepted_quantities']), 1))
        selection = f'<ul class="quote-quantity-readout">{lines}</ul>'
        if state == 'sent':
            body = ('<p>Số lượng khách giả lập đã chốt</p>' + selection + form_start
                    + '<button name="action" value="accept_demo">Khách đồng ý · Lập đơn mẫu</button></form>')
        else:
            body = f'<h3>DEMO-SO-{identity:06d}</h3><p>Nguồn DEMO-BG-{identity:06d} · Phiên bản 1</p>{selection}'
    else:
        body = (f'<p>{STATES[state]}. Duyệt thử PDF ở bước trước để tiếp tục.</p>'
                f'<a class="back-link" href="{URL}?step=approval">Xem bước duyệt</a>')
    return f'<section class="panel"><h2>Đơn bán hàng mẫu</h2>{body}</section>'


def page(row, csrf, step):
    header = '<a class="back-link" href="/quotations">← Yêu cầu báo giá</a><h1>Ví dụ đã điền</h1>'
    auth = f'<input type="hidden" name="csrf" value="{csrf}">'
    if not row:
        return (header + '<p>Thử quy trình theo từng vai trò. Dữ liệu mẫu tách riêng, không gửi thông báo hay tạo đơn thật.</p>'
                '<div class="demo-scenarios"><section class="panel"><h2>Viên nang song ngữ</h2>'
                '<p>Meridian Balance · 30 viên/lọ · 1 lọ/hộp</p>'
                '<p>So sánh 5.000, 10.000 và 20.000 hộp với 12 dòng vật tư, biểu phí Life Gift và PDF Việt – Anh.</p>'
                f'<form method="post" action="{URL}">{auth}<input type="hidden" name="scenario" value="bilingual">'
                '<button name="action" value="create">Thử báo giá song ngữ</button></form></section>'
                '<section class="panel"><h2>Cốm và viên nang</h2><p>Hai sản phẩm · Hai quy cách</p>'
                '<p>Thử phân bổ tồn kho, vật tư khách cấp và lượng mua tối thiểu với biểu phí minh họa.</p>'
                f'<form method="post" action="{URL}">{auth}'
                '<button name="action" value="create">Tạo ví dụ đã điền</button></form></section></div>')
    data = json.loads(row['data'])
    identity, state = row['id'], row['state']
    form_start = f'<form method="post" action="{URL}">{auth}<input type="hidden" name="demo_id" value="{identity}">'
    estimate = data['estimate']
    bilingual = data.get('scenario') == 'bilingual'
    steps = STEPS if data.get('accepted_quantities') else {key: label for key, label in STEPS.items() if key != 'order'}
    if bilingual:
        steps = STEPS | {'order': 'Kinh doanh nhận PDF'}
    step = step if step in steps else 'sales'
    tabs = ''.join(f'<a href="{URL}?step={key}"{" aria-current=page" if key == step else ""}>'
                   f'{number}. {label}</a>' for number, (key, label) in enumerate(steps.items(), 1))
    header += (f'<p><strong>DEMO-BG-{identity:06d}</strong> · {escape(estimate["customer"])} · {STATES[state]}</p>'
               f'<nav class="cost-switcher" aria-label="Các bước minh họa">{tabs}</nav>')
    if bilingual:
        header += '<p class="subtle">Mẫu Việt – Anh · Giá vật tư và VAT giả định. Mọi thao tác chỉ áp dụng cho ví dụ.</p>'
    else:
        header += '<p class="subtle">Để thử mẫu viên nang song ngữ, chọn “Xóa hồ sơ mẫu” bên dưới rồi chọn “Thử báo giá song ngữ”.</p>'
    if 'order' not in steps:
        header += '<p class="subtle">Đây là ví dụ đã lưu trước. Xóa ví dụ để tạo mẫu hai sản phẩm.</p>'
    elif not estimate.get('labor_source'):
        header += '<p class="subtle">Ví dụ này dùng đơn giá gia công cố định. Để thử đơn giá giảm theo cỡ lô, chọn “Xóa hồ sơ mẫu” rồi “Tạo ví dụ đã điền”.</p>'
    if step == 'sales':
        due = escape(display_date(data['due']))
        body = (f'<section class="panel"><h2>Yêu cầu báo giá gia công</h2><p>Hạn khách cần báo giá {due}</p></section>'
                + summary(data['intake'], file_base=FILES_URL if data.get('files') else ''))
    elif step == 'inputs':
        body = volume_panel(estimate) if bilingual else inputs_panel(estimate)
    elif step == 'finance':
        action = (form_start + '<button name="action" value="finance_demo">Xác nhận thử và chuyển duyệt</button></form>'
                  if state == 'costed' else '')
        body = ('<section class="panel"><h2>Kế toán kiểm tra</h2><p>Rà giá vốn, các mức số lượng, VAT và khoản MOQ. '
                'ERP xuất PDF khi xác nhận.</p>' + action + '</section>' + cost_summary(estimate, lead_time=data['lead_time']))
    elif step == 'order':
        body = order_panel(row, data, form_start)
        if bilingual and state in ('approved', 'sent', 'ordered'):
            body = ('<section class="panel"><h2>Thư đã duyệt · Việt – Anh</h2>'
                    + attachment_links(PDF_URL, f'DEMO-BG-{identity:06d}.pdf') + '</section>' + body)
    else:
        details = ('<p>Xác nhận ở bước KT–NS để tạo PDF mẫu.</p>' if state == 'costed'
                   else f'<p>{attachment_links(PDF_URL, f"DEMO-BG-{identity:06d}.pdf")}</p>')
        if state == 'ready':
            details += (f'{form_start}<button name="action" value="approve">Duyệt thử PDF</button></form>'
                        f'<details class="action-panel"><summary>Trả KHVT–Kho trong ví dụ</summary>{form_start}'
                        '<label>Ghi chú<textarea name="note" maxlength="300" required></textarea></label>'
                        '<button name="action" value="return">Trả ví dụ</button></form></details>')
        elif state == 'approved' and 'order' in steps:
            label = 'Kinh doanh nhận PDF' if bilingual else 'Tiếp tục sang Đơn bán hàng'
            details += f'<p><a href="{URL}?step=order">{label}</a></p>'
        note = f'<p class="record-text">{escape(row["note"])}</p>' if row['note'] else ''
        body = f'<section class="panel"><h2>Duyệt thư báo giá mẫu</h2>{details}{note}</section>'
    if bilingual and step in ('sales', 'inputs'):
        target = 'inputs' if step == 'sales' else 'finance'
        body += f'<p><a class="back-link" href="{URL}?step={target}">Tiếp theo · {steps[target]} →</a></p>'
    delete = (f'<details class="panel action-panel"><summary>Xóa hồ sơ mẫu</summary>{form_start}'
              f'<p>Xóa ví dụ DEMO-BG-{identity:06d} và bản PDF của ví dụ.</p>'
              '<button class="quote-decline" name="action" value="delete">Xóa ví dụ</button></form></details>')
    return header + body + delete
