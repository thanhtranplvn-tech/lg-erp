from html import escape
from pathlib import PurePath
from urllib.parse import urlencode

from crm import search_text
from document_submissions import URL as SUBMISSION_URL
from file_views import attachment_links, batch_upload
from legal_documents import CATEGORIES, LEGAL_URL, REGULATORY, SECTIONS, SHARING, applies, expiry_notices, products, status, visible


def options(items, selected):
    return ''.join(f'<option value="{escape(str(k))}"{" selected" if str(k)==str(selected) else ""}>{escape(str(label))}</option>'
                   for k,label in items)

def upload(db, access, csrf, section, values, current=None, *, opened=False):
    def value(key):
        return str(values.get(key, '') or '')
    def inp(key,label,limit,required=False):
        return (f'<label>{label}<input name="{key}" maxlength="{limit}" value="{escape(value(key))}"'
                f'{" required" if required else ""}></label>')
    def pick(key,label,items):
        return f'<label>{label}<select name="{key}">{options(items,value(key))}</select></label>'
    def day(key,label):
        return f'<label>{label}<input type="date" name="{key}" value="{escape(value(key))}"></label>'
    base = ''
    metadata = ''
    target = LEGAL_URL
    if current:
        target += f"/{current['document']}"
        metadata = inp('reference','Số hiệu của phiên bản này',80)
        base = f'<input type="hidden" name="base" value="{current["id"]}">'
    else:
        metadata = inp('title','Tên hồ sơ',160,True) + pick('category','Loại hồ sơ',[(c,c) for c in CATEGORIES[section]])
        metadata += inp('reference','Số hiệu văn bản',80)
        if section == 'product':
            metadata += '<label>Tìm sản phẩm CRM<input type="search" data-legal-product-search placeholder="Tên sản phẩm hoặc khách hàng"></label>'
            choices = [('', 'Chọn khách hàng · sản phẩm')]
            choices.extend((p,f'KH-{c:06d} · {name} · {prod} (#{p})') for p,prod,c,name in products(db, access))
            metadata += pick('product','Sản phẩm trong CRM',choices)
    extra = inp('site','Tên và địa chỉ cơ sở sản xuất',300) if section=='factory' else ''
    if section=='factory':
        selected = set(value('coverage').split(','))
        if current and 'coverage' not in values:
            selected = {str(k) for k, in db.execute('SELECT product FROM legal_coverage WHERE revision=?',(current['id'],))}
        choices = ''.join(f'<label><input type="checkbox" name="coverage" value="{p}"{" checked" if str(p) in selected else ""}> {escape(name)} · {escape(prod)} (#{p})</label>'
                          for p,prod,c,name in products(db,access,for_coverage=True))
        extra += f'<details><summary>Sản phẩm áp dụng</summary>{choices or "Chưa có sản phẩm CRM."}</details>'
    if section=='product':
        extra += pick('regulatory','Tình trạng thủ tục',[(s,s or 'Chưa ghi nhận') for s in REGULATORY])
    share = pick('sharing','Quyền sử dụng bản này',SHARING.items())
    if section != 'product':
        clients = db.execute('SELECT id,name FROM customers ORDER BY name,id')
        share += pick('recipient','Khách nhận (khi chọn chia sẻ đích danh)',
                      [('', 'Chọn khách hàng')] + [(i,f'KH-{i:06d} · {n}') for i,n in clients])
    heading = 'Tải phiên bản mới' if current else 'Tải hồ sơ lên'
    return f"""<section class="panel library-upload" aria-labelledby="upload-title" id="tai-ho-so">
<header><h2 id="upload-title">{heading}</h2><span>{SECTIONS[section]}</span></header>
<form method="post" enctype="multipart/form-data" action="{target}"><input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="action" value="upload"><input type="hidden" name="section" value="{section}">{base}
<div class="library-picker">{batch_upload('Chọn tệp từ thiết bị',removable=True)}</div>
<details open class="library-upload-fields" {'data-keep-open' if opened else ''}>
<summary>Thông tin hồ sơ và liên kết video</summary>
<div class="profile-fields">{metadata}{share}{inp('holder','Đơn vị đứng tên',200)}{inp('issuer','Cơ quan cấp',200)}
{day('issued','Ngày cấp')}{day('expires','Ngày hết hiệu lực (nếu có)')}{extra}{inp('scope','Phạm vi áp dụng',500)}</div>
<details><summary>Đính kèm bản gốc dành riêng cho bộ phận quản lý</summary>
<label>Bản gốc nội bộ<input type="file" name="original" multiple></label><small>Tổng cộng tối đa 5 tệp cho một phiên bản.</small></details>
<label>Liên kết video YouTube (nếu có)<input name="video" type="url" maxlength="1024" value="{escape(value('video'))}"></label>
<label>Ghi chú phiên bản<textarea name="note" maxlength="1000">{escape(value('note'))}</textarea></label>
<button>Lưu để duyệt</button></details></form></section>"""


def document_card(db, row, manage, check):
    detail = f'{LEGAL_URL}/{row["document"]}'
    url = f'{detail}/file/{row["id"]}'
    name = row['filename']
    if not name and not row['video'] and manage:
        private = db.execute('SELECT id,filename FROM legal_extra_files WHERE revision=? ORDER BY id LIMIT 1',
                             (row['id'],)).fetchone()
        if private:
            url += f'/{private[0]}'
            name = private[1]
    suffix = PurePath(name).suffix.lower()
    icon = escape(suffix[1:].upper()[:5] or ('VIDEO' if row['video'] else 'HS'))
    cover = f'<span class="library-file-icon" aria-hidden="true">{icon}</span>'
    if suffix in ('.jpg','.jpeg','.png'):
        cover = f'<img loading="lazy" decoding="async" alt="" src="{url}?preview=inline">'
    if name:
        preview_url, action = url+'?preview=1', 'Xem trước'
    elif row['video']:
        preview_url, action = escape(row['video']), 'Xem video'
    else:
        preview_url, action = detail, 'Mở hồ sơ'
    title = escape(row['title'])
    client = ' · '.join(escape(row[k]) for k in ('customer_name','product_name','reference') if row[k])
    context = f'<small>{client}</small>' if client else ''
    state = status(row)
    return f"""<article class="library-card"><a class="library-cover" href="{preview_url}" aria-label="{action} {title}">{cover}</a>
<div class="library-card-content"><small>{escape(row['category'])}</small><h3><a href="{detail}">{title}</a></h3>{context}
<p>{state} · Phiên bản {row['version']}</p><div class="library-card-actions">{check}<a href="{preview_url}">{action}</a>
<a href="{detail}">Chi tiết</a></div></div></article>"""


def legal_page(db, identity, csrf, access, query, *, values=None, error=''):
    query = query or {}
    values = values or {}
    alert = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    rows = visible(db,access,identity)
    if identity is not None:
        if not rows:
            raise LookupError
        current = rows[0]
        manage = current['section'] in access.sections
        panel = upload(db,access,csrf,current['section'],values or {**current,'video':'','note':''},current,opened=bool(error)) if manage else ''
        items = []
        for row in rows:
            key = row['id']
            url = f'{LEGAL_URL}/{identity}/file/{key}'
            links = attachment_links(url,row['filename']) if row['filename'] else ''
            for fid,name,internal in db.execute('SELECT id,filename,internal FROM legal_extra_files WHERE revision=? AND (internal=0 OR ?) ORDER BY id',(key,manage)):
                links += ('<span>Bản gốc nội bộ</span>' if internal else '') + attachment_links(f'{url}/{fid}',name)
            if row['video']:
                links += f'<a target="_blank" rel="noopener noreferrer" href="{escape(row["video"])}">Xem video YouTube</a><button type="button" hidden data-copy-video="{escape(row["video"])}">Sao chép liên kết</button>'
            details = ' · '.join(escape(str(row[k])) for k in ('reference','holder','issuer','site','scope','regulatory') if row[k])
            dates = ' · '.join(f'{label} {escape(row[k])}' for k,label in (('issued','Cấp ngày'),('expires','Hết hạn')) if row[k])
            audit = f"Lập bởi {escape(row['author'])} · {row['uploaded_at']} UTC"
            if row['approved_by']:
                audit += f" · Duyệt bởi {escape(row['approved_by'])} · {row['approved_at']} UTC"
            if row['revoked_by']:
                audit += f" · Thu hồi bởi {escape(row['revoked_by'])} · {row['revoked_at']} UTC"
            action = ''
            if manage:
                if row is current and not row['approved_by']:
                    action,label = 'approve','Duyệt phiên bản'
                elif key == row['published'] and not row['revoked_by']:
                    action,label = 'revoke','Thu hồi phiên bản'
                if action:
                    action = f'<form method="post"><input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="version" value="{key}"><button name="action" value="{action}">{label}</button></form>'
            items.append(f"""<section class="panel"><h2>Phiên bản {row['version']} · {status(row)}</h2>
<p>{SHARING[row['sharing']]} · {dates}</p><p>{details}</p><div class="filters">{links}</div>
<p class="record-text">{escape(row['note'])}</p><small>{audit}</small>{action}</section>""")
        subtitle = ' · '.join(escape(current[k]) for k in ('category','reference','customer_name','product_name') if current[k])
        return f"""<a href="{LEGAL_URL}" class="back-link">← Thư viện hồ sơ</a><header class="page-intro"><h1>{escape(current['title'])}</h1>
<p>{subtitle}</p><a href="{SUBMISSION_URL}/new?kind=contract&amp;legal={identity}">Trình hồ sơ liên quan</a></header>{alert}{panel}{''.join(items)}"""
    def param(k):
        return query.get(k,[''])[0][:160]
    section = values.get('section') or param('section')
    if section not in SECTIONS:
        section = ''
    term = param('q')
    customer = param('customer')
    product = param('product')
    if product and not customer:
        associated = db.execute("""SELECT c.id FROM opportunities o JOIN customers c ON c.id=o.customer_id
            WHERE o.id=? AND (? OR c.owner=?)""",(product,access.all_customers,access.actor)).fetchone()
        if associated:
            customer = str(associated[0])
    mode = param('mode')
    create_section = section or next((s for s in SECTIONS if s in access.sections),'')
    form = upload(db,access,csrf,create_section,values,opened=bool(error)) if create_section in access.sections else ''
    if not form:
        form = '<p class="library-read-scope">Tài khoản của anh/chị có quyền tra cứu trong nhóm hồ sơ này.</p>'
    def link(s):
        filters = {k:v for k,v in [('section',s),('customer',customer),('q',term),('product',product),('mode',mode)] if v}
        return LEGAL_URL+'?'+escape(urlencode(filters))
    tabs = ''.join(f'<a class="button" href="{link(s)}"{" aria-current=page" if s==section else ""}>{label}</a>'
                   for s,label in [('', 'Tất cả'),*SECTIONS.items()])
    customers = db.execute('SELECT id,name FROM customers WHERE ? OR owner=? ORDER BY name,id',
                           (access.all_customers,access.actor)).fetchall()
    customer_options = options([('', 'Tất cả khách hàng')]+[(k,f'KH-{k:06d} · {name}') for k,name in customers],customer)
    product_options = options([('', 'Tất cả sản phẩm')]+[(p,f'{name} · {prod} (#{p})') for p,prod,c,name in products(db,access)
                                                         if not customer or customer==str(c)],product)
    mode_options = options([('', 'Tất cả trạng thái'),('share','Được gửi khách'),('pending','Chờ duyệt'),
                            ('expiry','Sắp hết hiệu lực'),('expired','Hết hiệu lực')],mode)
    if mode == 'share':
        rows = visible(db,access,shared=True)
    seen = set()
    entries = []
    for row in rows:
        if row['document'] in seen:
            continue
        if mode == 'expiry' and status(row)!='Sắp hết hiệu lực':
            continue
        seen.add(row['document'])
        if section and row['section'] != section:
            continue
        if customer and row['customer_id'] and str(row['customer_id'])!=customer:
            continue
        if product and not applies(db,row,product):
            continue
        if mode in ('pending','expired') and status(row)!={'pending':'Chờ duyệt','expired':'Hết hiệu lực'}[mode]:
            continue
        if search_text(term) not in search_text(' '.join(str(row[k] or '') for k in ('title','category','reference','customer_name','product_name','site','scope'))):
            continue
        check = ''
        if mode=='share' and (not row['customer_id'] or str(row['customer_id'])==customer):
            check = f'<input type="checkbox" name="v" value="{row["id"]}" aria-label="Chọn {escape(row["title"])}">'
        entries.append(document_card(db, row, row['section'] in access.sections, check))
    body = '<div class="library-cards">' + ''.join(entries) + '</div>' if entries else (
        '<p class="library-empty">Chưa có hồ sơ phù hợp với lựa chọn hiện tại.</p>')
    if mode=='share' and entries:
        body = f'<form action="{LEGAL_URL}/bundle"><input type="hidden" name="customer" value="{escape(customer)}"><input type="hidden" name="product" value="{escape(product)}">{body}<button>Tải bộ hồ sơ đã chọn (.zip)</button></form>'
    return f"""<header class="page-intro"><h1>Thư viện hồ sơ doanh nghiệp</h1><div class="filters"><a href="{SUBMISSION_URL}/new?kind=contract">Trình hợp đồng</a>
<a href="{SUBMISSION_URL}/new?kind=appendix">Trình phụ lục</a><a href="{SUBMISSION_URL}">Hồ sơ tôi trình</a></div></header>
<nav class="panel filters legal-library-tabs" aria-label="Nhóm hồ sơ">{tabs}</nav>{alert}{form}
<section class="panel"><h2>Danh sách hồ sơ</h2><form method="get" class="library-search" action="{LEGAL_URL}">
<input type="hidden" name="section" value="{section}"><div class="profile-fields"><label>Tìm hồ sơ<input type="search" name="q" value="{escape(term)}" placeholder="Tên, số hiệu, cơ sở…"></label>
<label>Khách hàng<select name="customer">{customer_options}</select></label><label>Sản phẩm<select name="product">{product_options}</select></label>
<label>Hiển thị<select name="mode">{mode_options}</select></label></div><button>Lọc</button></form>{body}</section>"""

def expiry_panel(db,access):
    links = ''.join(f'<li><a href="{LEGAL_URL}/{doc}">{escape(title)}</a> · Hết hiệu lực ngày {expires}</li>'
                    for _,doc,title,expires,_ in expiry_notices(db,access))
    return f'<section class="panel"><h2>Hồ sơ sắp hết hiệu lực</h2><ul>{links}</ul></section>' if links else ''
