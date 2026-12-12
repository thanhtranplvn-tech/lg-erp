from html import escape
from pathlib import PurePath
from urllib.parse import urlencode
from datetime import datetime, timedelta

from crm import search_text
from document_submissions import URL as SUBMISSION_URL
from file_views import attachment_links, batch_upload
from legal_documents import CATEGORIES, LEGAL_URL, REGULATORY, SECTIONS, SHARING, applies, can_correct_expiry, expiry_notices, products, status, visible


def options(items, selected):
    return ''.join(f'<option value="{escape(str(k))}"{" selected" if str(k)==str(selected) else ""}>{escape(str(label))}</option>'
                   for k,label in items)

def upload(db, access, csrf, section, values, current=None, *, opened=False, error=''):
    def value(key):
        return str(values.get(key, '') or '')
    def inp(key,label,limit,required=False):
        return (f'<label>{label}<input name="{key}" maxlength="{limit}" value="{escape(value(key))}"'
                f'{" required" if required else ""}></label>')
    def pick(key,label,items):
        return f'<label>{label}<select name="{key}">{options(items,value(key))}</select></label>'
    def day(key,label):
        return f'<label>{label}<input type="date" name="{key}" value="{escape(value(key))}"></label>'
    correcting = bool(current and current['revoked_by'])
    base = ''
    metadata = ''
    target = LEGAL_URL
    if current:
        target += f"/{current['document']}"
        metadata = inp('reference','Số hiệu của phiên bản này',80)
        if correcting:
            categories = list(dict.fromkeys([*CATEGORIES[section], current['category']]))
            metadata = inp('title','Tên hồ sơ',160,True) + pick('category','Loại hồ sơ',[(c,c) for c in categories]) + metadata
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
    file_hint = ''
    if correcting:
        heading = 'Sửa hồ sơ đã thu hồi'
        file_hint = '<p>Giữ tệp hiện có bằng cách để trống ô chọn tệp. Nếu cần thay, chọn đủ tệp mới cho nhóm bản chia sẻ hoặc bản gốc nội bộ.</p>'
    form_error = (f'<p class="alert" role="alert">{escape(error)} Nếu vừa chọn tệp mới, hãy chọn lại tệp trước khi lưu.</p>'
                  if error else '')
    groups = ''
    if not current and len(access.sections)>1:
        groups = '<nav class="upload-groups" aria-label="Lưu hồ sơ vào nhóm">' + ''.join(
            f'<a href="{LEGAL_URL}?section={key}&amp;upload=1#tai-ho-so"'
            f'{" aria-current=page" if key==section else ""}>{label}</a>'
            for key,label in SECTIONS.items() if key in access.sections) + '</nav>'
    return f"""<section class="panel library-upload" aria-labelledby="upload-title" id="tai-ho-so">
<header><h2 id="upload-title">{heading}</h2><span>{SECTIONS[section]}</span></header>
{form_error}{groups}<form method="post" enctype="multipart/form-data" action="{target}"><input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="action" value="{'revise' if correcting else 'upload'}"><input type="hidden" name="section" value="{section}">{base}
{file_hint}<div class="library-picker">{batch_upload('Chọn tệp từ thiết bị',removable=True)}</div>
<details open class="library-upload-fields" {'data-keep-open' if opened else ''} {'data-edit-revoked' if correcting else ''}>
<summary>Thông tin hồ sơ và liên kết video</summary>
<div class="profile-fields">{metadata}{share}{inp('holder','Đơn vị đứng tên',200)}{inp('issuer','Cơ quan cấp',200)}
{day('issued','Ngày cấp')}{day('expires','Ngày hết hiệu lực (nếu có)')}{extra}{inp('scope','Phạm vi áp dụng',500)}</div>
<details><summary>Đính kèm bản gốc dành riêng cho bộ phận quản lý</summary>
<label>Bản gốc nội bộ<input type="file" name="original" multiple></label><small>Tổng cộng tối đa 5 tệp cho một phiên bản.</small></details>
<label>Liên kết video YouTube (nếu có)<input name="video" type="url" maxlength="1024" value="{escape(value('video'))}"></label>
<label>Ghi chú phiên bản<textarea name="note" maxlength="1000">{escape(value('note'))}</textarea></label>
<button>{'Lưu bản sửa để duyệt' if correcting else 'Lưu để duyệt'}</button></details></form></section>"""


def expiry_date(value):
    return escape('/'.join(value.split('-')[::-1])) if value else 'Chưa đặt ngày hết hiệu lực'


def expiry_editor(row, csrf, history, opened):
    revision = row['id']
    last_change = history[0][0] if history else 0
    return f"""<details class="expiry-editor" id="hieu-luc-{revision}"{' open' if opened else ''}>
<summary>Sửa ngày hết hiệu lực</summary><form method="post" action="{LEGAL_URL}/{row['document']}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="correct_expiry">
<input type="hidden" name="version" value="{revision}"><input type="hidden" name="last_change" value="{last_change}">
<label>Ngày hết hiệu lực mới<input type="date" name="expires" value="{escape(row['expires'])}" min="{escape(row['issued'] or '')}"></label>
<small>Để trống nếu hồ sơ không ghi ngày hết hiệu lực.</small><button>Lưu ngày hết hiệu lực</button></form></details>"""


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
    file_style = {'.pdf':'pdf','.xlsx':'sheet','.csv':'sheet','.docx':'word','.pptx':'slides'}.get(suffix,'other')
    cover = f'<span class="vault-file {file_style}" aria-hidden="true">{icon}</span>'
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
    sub = ' · '.join(x for x in (escape(row['category']), client) if x)
    state = status(row)
    tone = {'Đang sử dụng':'good','Chờ duyệt':'wait','Sắp hết hiệu lực':'wait','Hết hiệu lực':'late','Đã thu hồi':'late'}.get(state,'')
    expiry_action = (f'<a href="{detail}?edit_expiry={row["id"]}#hieu-luc-{row["id"]}">Sửa ngày hết hiệu lực</a>'
                     if manage and not row['revoked_by'] else '')
    if manage and row['revoked_by']:
        expiry_action = f'<a href="{detail}#tai-ho-so">Sửa để phát hành lại</a>'
    return f"""<article class="library-card vault-row"><div class="vault-identity">{check}
<a class="vault-file-link" href="{preview_url}" aria-label="{action} {title}">{cover}</a>
<div><h3><a href="{detail}">{title}</a></h3><small>{sub}</small></div></div>
<div class="vault-state"><span class="vault-status {tone}">{state}</span><small>Phiên bản {row['version']}</small>
<small>{'Hết hạn ' + expiry_date(row['expires']) if row['expires'] else ''}</small>{expiry_action}</div>
<a class="vault-preview" href="{preview_url}" aria-label="{action} {title}">{action}<span aria-hidden="true"> ↗</span></a></article>"""


def upload_link(label):
    return f'<a class="vault-upload-button" href="#tai-ho-so" data-open-upload><span aria-hidden="true">↑</span>{label}</a>'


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
        upload_error = (bool(error) and values.get('action') in ('upload','revise')
                        and values.get('base', str(current['id'])) == str(current['id']))
        upload_values = current if current['revoked_by'] else {**current,'video':'','note':''}
        if upload_error:
            upload_values = {**values,'coverage':values.get('coverage','')}
        panel = upload(db,access,csrf,current['section'],upload_values,current,opened=upload_error,error=error if upload_error else '') if manage else ''
        if upload_error:
            alert = ''
        edit_target = values.get('version') if error and values.get('action') == 'correct_expiry' else query.get('edit_expiry',[''])[0]
        saved_revision = query.get('expiry_saved',[''])[0] if manage else ''
        history_by_revision = {}
        if manage:
            for revision, *change in db.execute('''SELECT h.revision,h.id,h.previous,h.replacement,h.actor,h.changed_at
                FROM legal_expiry_changes h JOIN legal_document_versions v ON v.id=h.revision
                WHERE v.document=? ORDER BY h.id DESC''',(identity,)):
                history_by_revision.setdefault(revision,[]).append(change)
        items = []
        for row in rows:
            key = row['id']
            url = f'{LEGAL_URL}/{identity}/file/{key}'
            links = attachment_links(url,row['filename']) if row['filename'] else ''
            for fid,name,internal in db.execute('SELECT id,filename,internal FROM legal_extra_files WHERE revision=? AND (internal=0 OR ?) ORDER BY id',(key,manage)):
                links += ('<span>Bản gốc nội bộ</span>' if internal else '') + attachment_links(f'{url}/{fid}',name)
            if row['video']:
                links += f'<a target="_blank" rel="noopener noreferrer" href="{escape(row["video"])}">Xem video YouTube</a><button type="button" hidden data-copy-video="{escape(row["video"])}">Sao chép liên kết</button>'
            details = ' · '.join(escape(str(row[k])) for k in ('title','category','reference','holder','issuer','site','scope','regulatory') if row[k])
            dates = (f"Cấp ngày {expiry_date(row['issued'])} · " if row['issued'] else '') + (
                'Hết hạn ' + expiry_date(row['expires']) if row['expires'] else expiry_date(''))
            history = history_by_revision.get(key,[])
            editing = str(key) == edit_target
            edit = expiry_editor(row,csrf,history,editing) if manage and can_correct_expiry(row,current['id']) else ''
            changes = ''
            if history:
                lines = []
                for _,before,after,actor,stamp in history:
                    local_stamp = (datetime.fromisoformat(stamp) + timedelta(hours=7)).strftime('%d/%m/%Y %H:%M')
                    lines.append(f'<li>{escape(actor)} · {local_stamp} · {expiry_date(before)} → {expiry_date(after)}</li>')
                changes = f'<details><summary>Lịch sử sửa ngày ({len(history)})</summary><ul>{"".join(lines)}</ul></details>'
            audit = f"Lập bởi {escape(row['author'])} · {row['uploaded_at']} UTC"
            if row['approved_by']:
                audit += f" · Duyệt bởi {escape(row['approved_by'])} · {row['approved_at']} UTC"
            if row['revoked_by']:
                audit += f" · Thu hồi bởi {escape(row['revoked_by'])} · {row['revoked_at']} UTC"
            action = ''
            if manage:
                if row is current and not row['approved_by']:
                    reissue = any(v['revoked_by'] and v['id'] == row['published'] for v in rows)
                    action,label = 'approve','Duyệt phát hành lại' if reissue else 'Duyệt phiên bản'
                elif key == row['published'] and not row['revoked_by']:
                    action,label = 'revoke','Thu hồi phiên bản'
                if action:
                    action = f'<form method="post"><input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="version" value="{key}"><button name="action" value="{action}">{label}</button></form>'
            saved_note = '<p role="status">Đã lưu ngày hết hiệu lực.</p>' if saved_revision == str(key) else ''
            items.append(f"""<details class="vault-version" id="phien-ban-{key}"{' open' if row is current or editing or saved_note else ''}><summary>Phiên bản {row['version']}<span>{status(row)}</span></summary><div>
<p>{SHARING[row['sharing']]} · {dates}</p>{saved_note}{edit}{changes}<p>{details}</p><div class="filters">{links}</div>
<p class="record-text">{escape(row['note'])}</p><small>{audit}</small>{action}</div></details>""")
        subtitle = ' · '.join(escape(current[k]) for k in ('category','reference','customer_name','product_name') if current[k])
        return f"""<a href="{LEGAL_URL}" class="vault-back">← Thư viện hồ sơ</a>
<header class="vault-hero"><div><h1>{escape(current['title'])}</h1><p>{subtitle}</p></div>
{upload_link('Sửa để phát hành lại' if current['revoked_by'] else 'Tải phiên bản mới') if manage else ''}</header>{alert}
<section class="vault-results"><header><h2>Tài liệu và phiên bản</h2></header>{''.join(items)}</section>
<nav class="vault-related"><a href="{SUBMISSION_URL}/new?kind=contract&amp;legal={identity}">Trình hồ sơ liên quan</a></nav>{panel}"""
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
    form = upload(db,access,csrf,create_section,values,opened=bool(error) or param('upload')=='1') if create_section in access.sections else ''
    def link(s):
        filters = {k:v for k,v in [('section',s),('customer',customer),('q',term),('product',product),('mode',mode)] if v}
        return LEGAL_URL+'?'+escape(urlencode(filters))
    totals = {}
    for record in rows:
        totals.setdefault(record['section'],set()).add(record['document'])
    counts = {key:len(group) for key,group in totals.items()}
    counts[''] = sum(counts.values())
    tabs = ''.join(f'<a class="vault-folder group-{s or "all"}" href="{link(s)}"{" aria-current=page" if s==section else ""}><span class="folder-symbol" aria-hidden="true"></span><span>{label}</span><small>{counts.get(s,0)}</small></a>'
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
    if entries:
        body = '<div class="library-cards">' + ''.join(entries) + '</div>'
    else:
        empty = 'Chưa tìm thấy hồ sơ phù hợp. Hãy thử tên khác hoặc đổi bộ lọc.'
        if not rows and not (term or customer or product or mode):
            empty = ('Thư viện đang trống. Chọn “Tải hồ sơ lên” để thêm tài liệu đầu tiên.'
                     if create_section in access.sections else 'Chưa có hồ sơ được chia sẻ với tài khoản của anh/chị.')
        body = f'<p class="library-empty">{empty}</p>'
    if mode=='share' and entries:
        body = f'<form action="{LEGAL_URL}/bundle"><input type="hidden" name="customer" value="{escape(customer)}"><input type="hidden" name="product" value="{escape(product)}">{body}<button>Tải bộ hồ sơ đã chọn (.zip)</button></form>'
    can_upload = create_section in access.sections
    button = upload_link('Tải hồ sơ lên') if can_upload else '<span class="vault-read">Tài khoản có quyền tra cứu</span>'
    advanced = bool(customer or product or mode)
    filter_count = sum(bool(v) for v in (customer,product,mode))
    reset = f'<a href="{LEGAL_URL}?section={section}">Xóa bộ lọc</a>' if term or advanced else ''
    active_label = SECTIONS.get(section,'Tất cả hồ sơ')
    return f"""<header class="vault-hero vault-home"><div><h1>Thư viện hồ sơ</h1>
<p>Hồ sơ doanh nghiệp, chứng nhận nhà máy và tài liệu sản phẩm.</p></div>{button}</header>
<nav class="vault-folders" aria-label="Nhóm hồ sơ">{tabs}</nav>{alert}
<section class="vault-results" aria-labelledby="results-title"><header><h2 id="results-title">{active_label}</h2><span>{len(entries)} hồ sơ</span></header>
<form method="get" class="vault-search" action="{LEGAL_URL}"><input type="hidden" name="section" value="{section}">
<div class="vault-query"><label><span class="vault-sr">Tìm hồ sơ</span><input type="search" name="q" value="{escape(term)}" placeholder="Tìm theo tên hồ sơ, số hiệu…"></label><button>Tìm</button></div>
<details class="vault-filters"{' open' if advanced else ''}><summary>Bộ lọc{' · ' + str(filter_count) if filter_count else ''}</summary>
<div><label>Khách hàng<select name="customer">{customer_options}</select></label><label>Sản phẩm<select name="product">{product_options}</select></label>
<label>Hiển thị<select name="mode">{mode_options}</select></label><button>Áp dụng</button></div></details>{reset}</form>{body}</section>
<nav class="vault-related" aria-label="Trình ký"><a href="{SUBMISSION_URL}/new?kind=contract">Trình hợp đồng</a>
<a href="{SUBMISSION_URL}/new?kind=appendix">Trình phụ lục</a><a href="{SUBMISSION_URL}">Hồ sơ tôi trình</a></nav>{form if can_upload else ''}"""


def expiry_panel(db,access):
    links = ''.join(f'<li><a href="{LEGAL_URL}/{doc}">{escape(title)}</a> · Hết hiệu lực ngày {expires}</li>'
                    for _,doc,title,expires,_ in expiry_notices(db,access))
    return f'<section class="panel"><h2>Hồ sơ sắp hết hiệu lực</h2><ul>{links}</ul></section>' if links else ''
