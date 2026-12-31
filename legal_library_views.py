from html import escape
import json
import sop_training
from pathlib import PurePath
from urllib.parse import urlencode
from datetime import datetime, timedelta

from crm import search_text
from drive_links import drive_link, viewer
from document_submissions import URL as SUBMISSION_URL
from file_views import attachment_links, batch_upload
from home_chrome import home_icon
from library_uploads import PART_SIZE, URL as PART_URL
from records import MAX_ATTACHMENTS
from product_register_views import PRODUCTS_URL, product_details, product_form, register_table
from legal_documents import (
    CATEGORIES, LEGAL_URL, LIBRARY_EXTENSIONS, LIBRARY_BATCH_LIMIT, library_file_limit,
    PRODUCT_CLASSES, REGULATORY, SALES_COLLECTIONS, SECTIONS, product_classification,
    SHARING, applies, can_correct_metadata, expiry_notices, products, status, visible, youtube_embed_url,
    is_declaration, product_link_events,
)


COLLECTION_INFO = {
    'profile': ('factory', 'Giới thiệu công ty', 'HSNL company profile giới thiệu công ty'),
    'catalogue': ('book-open', 'Danh mục sản phẩm', 'catalog cataloug catalogues danh mục sản phẩm'),
    'kit': ('briefcase', 'Bộ tài liệu bán hàng', 'sales kit salekit bộ tài liệu bán hàng'),
    'video': ('video-play', 'YouTube', 'youtube giới thiệu công ty'),
}
SEARCH_ALIASES = {name: COLLECTION_INFO[key][2] for key, name in SALES_COLLECTIONS.items()}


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
    selected_category = (current['category'] if current and not correcting else
                         value('category') or CATEGORIES[section][0])
    limits = {name:library_file_limit(section,name) for name in (*CATEGORIES[section],selected_category)}
    picker = batch_upload('Chọn tệp từ thiết bị', extensions=LIBRARY_EXTENSIONS, removable=True,
                          max_total=min(LIBRARY_BATCH_LIMIT,MAX_ATTACHMENTS*limits[selected_category]),
                          max_size=limits[selected_category], dynamic_limit=True)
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
        metadata = pick('category','Loại hồ sơ',[(c,c) for c in CATEGORIES[section]]) + inp('title','Tên hồ sơ',160,True)
        metadata += inp('reference','Số hiệu văn bản',80)
        if section == 'product':
            metadata += '<label>Tìm sản phẩm CRM<input type="search" data-legal-product-search placeholder="Tên sản phẩm hoặc khách hàng"></label>'
            choices = [('', 'Chọn khách hàng · sản phẩm')]
            choices.extend((p,f'KH-{c:06d} · {name} · {prod} (#{p})') for p,prod,c,name in products(db, access))
            metadata += pick('product','Sản phẩm trong CRM',choices)
    extra = inp('site','Tên và địa chỉ cơ sở sản xuất',300) if section=='factory' else ''
    if section=='factory':
        extra += '<small>SOP cần giao đọc phải có tệp đính kèm và chọn Tra cứu nội bộ.</small>'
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
    extra_info = inp('holder','Đơn vị đứng tên',200) + inp('issuer','Cơ quan cấp',200)
    extra_info += day('issued','Ngày cấp') + day('expires','Ngày hết hiệu lực (nếu có)') + extra + inp('scope','Phạm vi áp dụng',500)
    if section == 'company':
        extra_info = (f'<details{" open" if correcting or opened and error else ""}><summary>Thông tin cấp và thời hạn (nếu có)</summary>'
                      f'<div class="profile-fields">{extra_info}</div></details>')
    else:
        extra_info = f'<div class="profile-fields">{extra_info}</div>'
    return f"""<section class="panel library-upload" aria-labelledby="upload-title" id="tai-ho-so">
<header><h2 id="upload-title">{heading}</h2><span>{SECTIONS[section]}</span></header>
{form_error}{groups}<form method="post" enctype="multipart/form-data" action="{target}"><input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="action" value="{'revise' if correcting else 'upload'}"><input type="hidden" name="section" value="{section}">{base}
{file_hint}<div class="profile-fields">{metadata}</div>
<div class="library-picker" data-library-limits="{escape(json.dumps(limits,ensure_ascii=False))}"
data-total-limit="{LIBRARY_BATCH_LIMIT}" data-part-url="{PART_URL}" data-part-size="{PART_SIZE}">{picker}
<small role="status" data-upload-total></small>
<progress hidden data-transfer-progress aria-label="Tiến độ tải tài liệu"></progress>
<small>PDF, PowerPoint (.pptx), Word, Excel, ảnh hoặc văn bản. Có thể chọn nhiều tệp cho một bộ Sale kit.</small>
<small>Tệp tải lên được giữ nguyên nội dung. Với tài liệu lớn đã lưu trên Drive, chỉ cần dán liên kết và kiểm tra quyền xem.</small>
<label>Liên kết Google Drive hoặc Google Slides<input name="drive_url" type="url" maxlength="1024" placeholder="https://drive.google.com/file/d/…" value="{escape(value('drive_url'))}"></label>
<small>Chỉ cần dán link tệp hoặc thư mục. ERP lưu đường dẫn. Dùng link mới cho mỗi phiên bản cần duyệt và kiểm tra quyền trên Google trước khi chia sẻ.</small>
<label>Liên kết video YouTube (nếu có)<input name="video" type="url" maxlength="1024" placeholder="https://youtu.be/…" value="{escape(value('video'))}"></label></div>
<div class="library-upload-fields" {'data-keep-open' if opened else ''}>
<div class="profile-fields">{share}</div>
<small>Chỉ bản đã duyệt, còn hiệu lực và được phép gửi khách mới có trong bộ tải xuống. Với Drive, bộ hồ sơ chứa đường dẫn, kể cả khi liên kết tới cả thư mục.</small>
{extra_info}
<details><summary>Đính kèm bản gốc dành riêng cho bộ phận quản lý</summary>
<label>Bản gốc nội bộ<input type="file" name="original" accept="{','.join(sorted(LIBRARY_EXTENSIONS))}" multiple></label><small>Tổng cộng tối đa 5 tệp cho một phiên bản.</small></details>
<label>Ghi chú phiên bản<textarea name="note" maxlength="1000">{escape(value('note'))}</textarea></label>
<button>{'Lưu bản sửa để duyệt' if correcting else 'Lưu để duyệt'}</button></div></form></section>"""


def expiry_date(value):
    return escape('/'.join(value.split('-')[::-1])) if value else 'Chưa đặt ngày hết hiệu lực'


def title_editor(row, csrf, history, opened):
    revision = row['id']
    last_change = history[0][0] if history else 0
    return f"""<details class="expiry-editor title-editor" id="ten-{revision}"{' open' if opened else ''}>
<summary>Sửa tên hồ sơ</summary><form method="post" action="{LEGAL_URL}/{row['document']}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="correct_title">
<input type="hidden" name="version" value="{revision}"><input type="hidden" name="last_change" value="{last_change}">
<label>Tên hồ sơ hoặc chứng nhận<input name="title" value="{escape(row['title'])}" maxlength="160" required></label>
<small>Chỉ đổi tên hiển thị của phiên bản {row['version']}. Giữ nguyên tệp, liên kết và trạng thái duyệt.</small>
<div class="filters"><button>Lưu tên hồ sơ</button><a href="{LEGAL_URL}/{row['document']}#phien-ban-{revision}">Hủy</a></div>
</form></details>"""


def correction_history(history, label, render):
    if not history:
        return ''
    lines = []
    for _, before, after, actor, stamp in history:
        local = (datetime.fromisoformat(stamp) + timedelta(hours=7)).strftime('%d/%m/%Y %H:%M')
        lines.append(f'<li>{escape(actor)} · {local} · {render(before)} → {render(after)}</li>')
    return f'<details><summary>{label} ({len(history)})</summary><ul>{"".join(lines)}</ul></details>'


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
    if not name and not row['video'] and not row['drive_url'] and manage:
        private = db.execute('SELECT id,filename FROM legal_extra_files WHERE revision=? ORDER BY id LIMIT 1',
                             (row['id'],)).fetchone()
        if private:
            url += f'/{private[0]}'
            name = private[1]
    suffix = PurePath(name).suffix.lower()
    icon = escape(suffix[1:].upper()[:5] or ('DRIVE' if row['drive_url'] else 'VIDEO' if row['video'] else 'HS'))
    file_style = {'.pdf':'pdf','.xlsx':'sheet','.csv':'sheet','.docx':'word','.pptx':'slides'}.get(suffix,'other')
    cover = f'<span class="vault-file {file_style}" aria-hidden="true">{icon}</span>'
    if suffix in ('.jpg','.jpeg','.png'):
        cover = f'<img loading="lazy" decoding="async" alt="" src="{url}?preview=inline">'
    if name:
        preview_url, action = url+'?preview=1', 'Xem trước'
    elif row['drive_url']:
        preview_url, action = f'{detail}#drive-{row["id"]}', 'Xem Drive'
    elif row['video']:
        preview_url = f'{detail}#video-{row["id"]}' if youtube_embed_url(row['video']) else escape(row['video'])
        action = 'Xem video'
    else:
        preview_url, action = detail, 'Mở hồ sơ'
    title = escape(row['title'])
    client = ' · '.join(escape(row[k]) for k in ('customer_name','product_name','reference') if row[k])
    sub = ' · '.join(x for x in (escape(row['category']), client) if x)
    usage = SHARING[row['sharing']]
    if row['customer_id'] and row['sharing'] in ('external','customer'):
        usage = 'Chỉ gửi đúng khách hàng'
    state = status(row)
    if state not in ('Đang sử dụng','Sắp hết hiệu lực'):
        usage = 'Chưa được gửi khách'
    actions = f'<a class="vault-preview" href="{preview_url}" aria-label="{action} {title}">{action}</a>'
    if row['category'] == SALES_COLLECTIONS['kit']:
        actions = f'<a class="vault-preview" href="{detail}" aria-label="Xem trọn bộ {title}">Xem bộ</a>'
        if not row['customer_id'] and row['sharing'] == 'external' and state in ('Đang sử dụng','Sắp hết hiệu lực'):
            actions += f'<a href="{LEGAL_URL}/bundle?v={row["id"]}" download aria-label="Tải trọn bộ {title}">Tải trọn bộ</a>'
    elif row['filename']:
        actions += f'<a href="{url}" download aria-label="Tải tệp chính của {title}">Tải tệp</a>'
    tone = {'Đang sử dụng':'good','Chờ duyệt':'wait','Sắp hết hiệu lực':'wait','Hết hiệu lực':'late','Đã thu hồi':'late'}.get(state,'')
    expiry_action = (f'<a href="{detail}?edit_expiry={row["id"]}#hieu-luc-{row["id"]}">Sửa ngày hết hiệu lực</a>'
                     if manage and not row['revoked_by'] else '')
    if manage and row['revoked_by']:
        expiry_action = f'<a href="{detail}#tai-ho-so">Sửa để phát hành lại</a>'
    return f"""<article class="library-card vault-row"><div class="vault-identity">{check}
<a class="vault-file-link" href="{preview_url}" aria-label="{action} {title}">{cover}</a>
<div><h3><a href="{detail}">{title}</a></h3><small>{sub}</small><small class="vault-usage">{usage}</small></div></div>
<div class="vault-state"><span class="vault-status {tone}">{state}</span><small>Phiên bản {row['version']}</small>
<small>{'Hết hạn ' + expiry_date(row['expires']) if row['expires'] else ''}</small>{expiry_action}</div>
<div class="vault-actions">{actions}</div></article>"""


def upload_link(label):
    return f'<a class="vault-upload-button" href="#tai-ho-so" data-open-upload>{home_icon("plus")}{label}</a>'


def sales_shelf(rows, active, link):
    counts = dict.fromkeys(SALES_COLLECTIONS.values(), 0)
    for row in rows:
        if row['section'] == 'company' and row['category'] in counts:
            counts[row['category']] += 1
    tiles = []
    for key, name in SALES_COLLECTIONS.items():
        icon, description, _ = COLLECTION_INFO[key]
        current = ' aria-current="page"' if key == active else ''
        tiles.append(f'''<a class="shelf-{key}" href="{link("",key)}"{current}>
<span class="shelf-art">{home_icon(icon)}</span>
<span><strong>{name}</strong><small>{description}</small></span><b>{counts[name]}</b></a>''')
    return '<nav class="vault-shelf" aria-label="Tài liệu giới thiệu và bán hàng">' + ''.join(tiles) + '</nav>'


def product_links(db, access, current, csrf, *, opened=False):
    if 'product' not in access.sections or not is_declaration(current):
        return ''
    if not (access.ra_records or (access.own_skus and current['classification'])):
        return ''
    document = current['document']
    events = product_link_events(db, document, access, current)
    active, history = {}, []
    for _, record, sku, linked, actor, reason, when, version in events:
        target = f'ra:{record}' if record else f'sku:{sku}'
        active.setdefault(target, linked)
        history.append(f'<li>{escape(when)} · {escape(actor)} · {"Gắn" if linked else "Gỡ"} '
                       f'{"RA #" + str(record) if record else "SKU #" + str(sku)} · V{version} {escape(reason)}</li>')
    targets = []
    if access.ra_records:
        for identity, code, title, state in db.execute("""SELECT id,code,title,status FROM work_records
                      WHERE module='ra' AND kind='live' ORDER BY id DESC"""):
            label = code or f'HS-{identity:04d}'
            targets.append((f'ra:{identity}', f'RA · {label} · {title} · {state}',
                            f'/records/ra/{identity}', state != 'Đã hủy'))
    if access.own_skus and current['classification']:
        for identity, code, name, pack in db.execute('SELECT id,sku,name,pack FROM own_skus ORDER BY sku'):
            targets.append((f'sku:{identity}', f'{code} · {name} · {pack}', f'/module/products?sku={identity}', True))
    hidden = (f'<input type="hidden" name="csrf" value="{escape(csrf)}">'
              f'<input type="hidden" name="version" value="{current["id"]}">'
              f'<input type="hidden" name="last_link" value="{events[0][0] if events else 0}">')
    cards, choices = [], []
    for target, label, href, available in targets:
        if active.get(target):
            cards.append(f"""<li><a href="{href}">{escape(label)}</a>
<details><summary>Gỡ liên kết</summary><form method="post" action="{LEGAL_URL}/{document}">{hidden}
<input type="hidden" name="target" value="{target}">
<label>Lý do gỡ liên kết<input name="reason" maxlength="400" required></label>
<button name="action" value="unlink_product">Xác nhận gỡ</button></form></details></li>""")
        elif available:
            choices.append(f'<option value="{target}">{escape(label)}</option>')
    controls = ''
    if choices and not current['revoked_by']:
        controls = f"""<form method="post" action="{LEGAL_URL}/{document}">{hidden}
<label>Liên kết thêm<select name="target" required><option value="">Chọn đúng mã trong danh sách</option>
{''.join(choices)}</select></label><button name="action" value="link_product">Lưu liên kết</button></form>"""
    if not cards and not choices:
        controls = '<p>Chưa có hồ sơ phù hợp để liên kết.</p>'
    audit = f'<details><summary>Lịch sử liên kết</summary><ul>{"".join(history)}</ul></details>' if history else ''
    title = 'Hồ sơ RA' if access.ra_records else ''
    if access.own_skus and current['classification']:
        title = 'Hồ sơ RA và mã SKU' if title else 'Mã SKU'
    return f"""<details class="panel action-panel" id="lien-ket-san-pham"{' open' if opened or cards else ''}>
<summary>{title} liên quan · {len(cards)}</summary>
<p class="subtle">Liên kết theo sản phẩm qua các phiên bản, không tự xác nhận công bố.</p>
<ul>{''.join(cards)}</ul>{controls}{audit}</details>"""


def legal_page(db, identity, csrf, access, query, *, values=None, error=''):
    query = query or {}
    values = values or {}
    alert = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    rows = visible(db,access,identity,shared=identity is None and query.get('mode',[''])[0] == 'share')
    if identity is not None:
        if not rows:
            raise LookupError
        current = rows[0]
        manage = current['section'] in access.sections
        upload_error = (bool(error) and values.get('action') in ('upload','revise')
                        and values.get('base', str(current['id'])) == str(current['id']))
        upload_values = current if current['revoked_by'] else {**current,'video':'','drive_url':'','note':''}
        if upload_error:
            upload_values = {**values,'coverage':values.get('coverage','')}
        is_profile = bool(current['classification'])
        panel = ''
        if manage and is_profile:
            panel = product_form(db, csrf, values if upload_error else {**current, 'note': ''}, current,
                                 error if upload_error else '')
        elif manage:
            panel = upload(db, access, csrf, current['section'], upload_values, current,
                           opened=upload_error, error=error if upload_error else '')
        if upload_error:
            alert = ''
        edit_target = values.get('version') if error and values.get('action') == 'correct_expiry' else query.get('edit_expiry',[''])[0]
        saved_revision = query.get('expiry_saved',[''])[0] if manage else ''
        title_target = values.get('version') if error and values.get('action') == 'correct_title' else query.get('edit_title',[''])[0]
        title_saved = query.get('title_saved',[''])[0] if manage else ''
        history_by_revision = {}
        title_history = {}
        if manage:
            for revision, *change in db.execute('''SELECT h.revision,h.id,h.previous,h.replacement,h.actor,h.changed_at
                FROM legal_title_changes h JOIN legal_document_versions v ON v.id=h.revision
                WHERE v.document=? ORDER BY h.id DESC''',(identity,)):
                title_history.setdefault(revision,[]).append(change)
            for revision, *change in db.execute('''SELECT h.revision,h.id,h.previous,h.replacement,h.actor,h.changed_at
                FROM legal_expiry_changes h JOIN legal_document_versions v ON v.id=h.revision
                WHERE v.document=? ORDER BY h.id DESC''',(identity,)):
                history_by_revision.setdefault(revision,[]).append(change)
        items = []
        for row in rows:
            key = row['id']
            url = f'{LEGAL_URL}/{identity}/file/{key}'
            links = ('<span>Tệp chính</span>' + attachment_links(url,row['filename'])) if row['filename'] else ''
            for fid,name,internal in db.execute('SELECT id,filename,internal FROM legal_extra_files WHERE revision=? AND (internal=0 OR ?) ORDER BY id',(key,manage)):
                links += ('<span>Bản gốc nội bộ</span>' if internal else '') + attachment_links(f'{url}/{fid}',name)
            player = ''
            drive = ''
            if item := drive_link(row['drive_url']):
                drive = f'<div id="drive-{key}">{viewer(item, row["title"])}</div>'
                links += f'<button type="button" hidden data-copy-video="{escape(item.url)}">Sao chép link Drive</button>'
            if row['video']:
                video = escape(row['video'])
                if source := youtube_embed_url(row['video']):
                    player = f'''<iframe class="vault-video" id="video-{key}" title="Video · {escape(row['title'])} · Phiên bản {row['version']}"
src="{escape(source)}" loading="lazy" referrerpolicy="strict-origin-when-cross-origin"
allow="encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>'''
                links += f'<a target="_blank" rel="noopener noreferrer" href="{video}">Mở trên YouTube</a><button type="button" hidden data-copy-video="{video}">Sao chép liên kết</button>'
            details = ' · '.join(escape(str(row[k])) for k in ('title','category','reference','holder','issuer','site','scope','regulatory') if row[k])
            dates = (f"Cấp ngày {expiry_date(row['issued'])} · " if row['issued'] else '') + (
                'Hết hạn ' + expiry_date(row['expires']) if row['expires'] else expiry_date(''))
            if is_profile:
                details = product_details(row)
                dates = 'Hết hạn ' + expiry_date(row['expires']) if row['expires'] else expiry_date('')
            else:
                details = f'<p>{details}</p>'
            history = history_by_revision.get(key,[])
            names = title_history.get(key, [])
            editing = str(key) in (edit_target, title_target)
            edit = ''
            if manage and can_correct_metadata(row, current['id']):
                if not is_profile:
                    edit = title_editor(row, csrf, names, str(key) == title_target)
                edit += expiry_editor(row, csrf, history, str(key) == edit_target)
            changes = correction_history(names, 'Lịch sử sửa tên', escape)
            changes += correction_history(history, 'Lịch sử sửa ngày', expiry_date)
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
            if title_saved == str(key):
                saved_note = '<p role="status">Đã lưu tên hồ sơ.</p>'
            items.append(f"""<details class="vault-version" id="phien-ban-{key}"{' open' if row is current or editing or saved_note else ''}><summary>Phiên bản {row['version']}<span>{status(row)}</span></summary><div>
<p>{SHARING[row['sharing']]} · {dates}</p>{saved_note}{edit}{changes}{details}{drive}{player}<div class="filters">{links}</div>
<p class="record-text">{escape(row['note'])}</p><small>{audit}</small>{action}{sop_training.panel(db,access,row,csrf)}</div></details>""")
        subtitle = ' · '.join(escape(current[k]) for k in ('category','reference','customer_name','product_name') if current[k])
        subtitle += f' · Phiên bản {current["version"]} · {status(current)}'
        tools = ''
        if manage:
            if not current['revoked_by'] and not is_profile:
                tools = f'<a class="vault-bundle-link" href="{LEGAL_URL}/{identity}?edit_title={current["id"]}#ten-{current["id"]}">Sửa tên hồ sơ</a>'
            tools += upload_link('Cập nhật sản phẩm' if is_profile else
                                 ('Sửa để phát hành lại' if current['revoked_by'] else 'Tải phiên bản mới'))
            tools = f'<div class="vault-tools">{tools}</div>'
        back = PRODUCTS_URL if current['section'] == 'product' else LEGAL_URL
        related = product_links(db, access, current, csrf, opened=values.get('action') in ('link_product','unlink_product'))
        return f"""<a href="{back}" class="vault-back">← {'Hồ sơ sản phẩm' if is_profile else 'Thư viện hồ sơ'}</a>
<header class="vault-hero"><div><h1>{escape(current['title'])}</h1><p>{subtitle}</p></div>
{tools}</header>{alert}{related}
<section class="vault-results"><header><h2>Tài liệu và phiên bản</h2></header>{''.join(items)}</section>
<nav class="vault-related"><a href="{SUBMISSION_URL}/new?kind=contract&amp;legal={identity}">Trình hồ sơ liên quan</a></nav>{panel}"""
    def param(k):
        return query.get(k,[''])[0][:160]
    section = values.get('section') or param('section')
    if section not in SECTIONS:
        section = ''
    if (section == 'product' and section in access.sections and
            (param('register') == '1' or values.get('company_product') == '1')):
        return (f'<a class="vault-back" href="{PRODUCTS_URL}">← Hồ sơ sản phẩm</a>'
                + product_form(db, csrf, values, error=error))
    collection = param('collection') if not section and param('collection') in SALES_COLLECTIONS else ''
    term = param('q').strip()
    customer = param('customer')
    product = param('product')
    if product and not customer:
        associated = db.execute("""SELECT c.id FROM opportunities o JOIN customers c ON c.id=o.customer_id
            WHERE o.id=? AND (? OR c.owner=?)""",(product,access.all_customers,access.actor)).fetchone()
        if associated:
            customer = str(associated[0])
    mode = param('mode')
    register = section == 'product' and mode != 'share'
    classification = product_classification(param('classification')) if register else ''
    create_section = 'company' if collection else section or next((s for s in SECTIONS if s in access.sections),'')
    if collection:
        values = {'category': SALES_COLLECTIONS[collection], **values}
    form = upload(db,access,csrf,create_section,values,opened=bool(error and values.get('action')) or param('upload')=='1',
                  error=error if values.get('action') else '') if create_section in access.sections else ''
    if form and values.get('action'):
        alert = ''
    def link(s, shelf='', *, view=mode, search=term):
        filters = {k:v for k,v in [('section',s),('collection',shelf),('customer',customer),('q',search),('product',product),('mode',view)] if v}
        return LEGAL_URL+'?'+escape(urlencode(filters))
    customers = db.execute('SELECT id,name FROM customers WHERE ? OR owner=? ORDER BY name,id',
                           (access.all_customers,access.actor)).fetchall()
    customer_options = options([('', 'Tất cả khách hàng')]+[(k,f'KH-{k:06d} · {name}') for k,name in customers],customer)
    product_options = options([('', 'Tất cả sản phẩm')]+[(p,f'{name} · {prod} (#{p})') for p,prod,c,name in products(db,access)
                                                         if not customer or customer==str(c)],product)
    mode_options = options([('', 'Tất cả trạng thái'),('share','Được gửi khách'),('pending','Chờ duyệt'),
                            ('expiry','Sắp hết hiệu lực'),('expired','Hết hiệu lực')],mode)
    seen = set()
    filtered = []
    needle = search_text(term)
    for row in rows:
        if row['document'] in seen:
            continue
        if mode == 'expiry' and status(row)!='Sắp hết hiệu lực':
            continue
        seen.add(row['document'])
        if customer and (row['classification'] or (row['customer_id'] and str(row['customer_id'])!=customer)):
            continue
        if product and not applies(db,row,product):
            continue
        if mode in ('pending','expired') and status(row)!={'pending':'Chờ duyệt','expired':'Hết hiệu lực'}[mode]:
            continue
        terms = ' '.join(str(row[k] or '') for k in (
            'title', 'category', 'reference', 'customer_name', 'product_name', 'site', 'scope', 'filename',
            'classification', 'uses', 'audience', 'ingredients', 'dosage_form', 'packaging', 'holder', 'issuer',
            'issued', 'regulatory'))
        if row['classification']:
            terms += ' ' + PRODUCT_CLASSES.get(row['classification'], '')
        if needle and needle not in search_text(terms + ' ' + SEARCH_ALIASES.get(row['category'],'')):
            continue
        filtered.append(row)
    shelf = '' if register else sales_shelf(filtered,collection,link)
    type_filter = ''
    if register:
        choices = options([('', 'Tất cả phân loại')] + [(code, code) for code in PRODUCT_CLASSES], classification)
        type_filter = f'<label><span class="vault-sr">Phân loại</span><select name="classification">{choices}</select></label>'
        if classification:
            filtered = [row for row in filtered if row['section'] != 'product' or row['classification'] == classification]
    counts = {key:sum(row['section']==key for row in filtered) for key in SECTIONS}
    counts[''] = len(filtered)
    tabs = ''.join(f'<a class="vault-folder" href="{link(s)}"{" aria-current=page" if s==section and not collection else ""}>{label}<small>{counts[s]}</small></a>'
                   for s,label in [('', 'Tất cả'),*SECTIONS.items()])
    entries = []
    profiles = []
    for row in filtered:
        if section and row['section'] != section:
            continue
        if collection and (row['section'] != 'company' or row['category'] != SALES_COLLECTIONS[collection]):
            continue
        if register and row['classification']:
            profiles.append(row)
            continue
        check = ''
        if mode=='share' and (not row['customer_id'] or str(row['customer_id'])==customer):
            check = f'<input type="checkbox" name="v" value="{row["id"]}" aria-label="Chọn {escape(row["title"])}">'
        entries.append(document_card(db, row, row['section'] in access.sections, check))
    if entries:
        body = '<div class="library-cards">' + ''.join(entries) + '</div>'
    else:
        empty = 'Chưa tìm thấy hồ sơ phù hợp. Hãy thử tên khác hoặc đổi bộ lọc.'
        if collection and not (term or customer or product or mode):
            empty = (f'Chưa có tài liệu trong mục {SALES_COLLECTIONS[collection]}. Chọn “Tải hồ sơ lên” để thêm tài liệu đầu tiên.'
                     if 'company' in access.sections else 'Chưa có tài liệu được chia sẻ trong mục này.')
        elif not rows and not (term or customer or product or mode):
            empty = ('Thư viện đang trống. Chọn “Tải hồ sơ lên” để thêm tài liệu đầu tiên.'
                     if create_section in access.sections else 'Chưa có hồ sơ được chia sẻ với tài khoản của anh/chị.')
        body = f'<p class="library-empty">{empty}</p>'
    if register and (profiles or ('product' in access.sections and not (product or customer))):
        table = register_table(profiles, bool(term or mode or classification))
        body = table + ('<h3 class="ra-crm-title">Hồ sơ theo khách hàng (CRM)</h3>' + body if entries else '')
    if mode=='share':
        if entries:
            body = f'''<form action="{LEGAL_URL}/bundle" data-vault-bundle>
<input type="hidden" name="customer" value="{escape(customer)}"><input type="hidden" name="product" value="{escape(product)}">
<input type="hidden" name="mode" value="share">{body}
<footer><span role="status"></span><button>Tải bộ hồ sơ đã chọn (.zip)</button></footer></form>'''
        body = '<p class="vault-hint">Chọn tài liệu để tải chung một tệp ZIP. Với tài liệu đích danh, chọn khách hàng trong bộ lọc trước.</p>' + body
    can_upload = create_section in access.sections
    button = upload_link('Tải hồ sơ lên') if can_upload else '<span class="vault-read">Tài khoản có quyền tra cứu</span>'
    if register and can_upload:
        button = (f'<a class="vault-upload-button" href="{PRODUCTS_URL}&amp;register=1">{home_icon("plus")}Thêm sản phẩm</a>'
                  '<a class="vault-bundle-link" href="#tai-ho-so" data-open-upload>Tải hồ sơ CRM</a>')
    advanced = bool(customer or product or (mode and mode != 'share'))
    filter_count = sum(bool(v) for v in (customer,product,mode))
    reset = f'<a href="{LEGAL_URL}?section={section}&amp;collection={collection}{"&amp;mode=share" if mode=="share" else ""}">Xóa bộ lọc</a>' if term or advanced or classification else ''
    active_label = SALES_COLLECTIONS.get(collection,SECTIONS.get(section,'Tất cả hồ sơ'))
    share_link = (f'<a class="vault-bundle-link" href="{link("",view="",search="")}">Quay lại thư viện</a>'
                  if mode=='share' else f'<a class="vault-bundle-link" href="{link("",view="share",search="")}">{home_icon("send")}Chọn bộ gửi khách</a>')
    heading = 'Hồ sơ sản phẩm' if register else 'Thư viện hồ sơ'
    intro = ('Tra cứu sản phẩm Life Gift và hồ sơ công bố theo khách hàng.' if register
             else 'Tài liệu bán hàng, giấy phép và chứng nhận của Life Gift.')
    placeholder = 'Tên sản phẩm, số công bố, công dụng…' if register else 'Tìm tên, loại tài liệu, số hiệu…'
    return f"""<header class="vault-hero vault-home"><div><h1>{heading}</h1>
<p>{intro}</p></div><div class="vault-tools">{button + share_link if register else share_link + button}</div></header>
{shelf}{alert}
<section class="vault-results" aria-labelledby="results-title">
<nav class="vault-folders" aria-label="Nhóm hồ sơ">{tabs}</nav>
<header><h2 id="results-title">{'Bộ gửi khách · ' if mode=='share' else ''}{active_label}</h2><span>{len(entries)+len(profiles)} hồ sơ</span></header>
<form method="get" class="vault-search" action="{LEGAL_URL}"><input type="hidden" name="section" value="{section}">
<input type="hidden" name="collection" value="{collection}">
<div class="vault-query"><label><span class="vault-sr">Tìm hồ sơ</span><input type="search" name="q" value="{escape(term)}" placeholder="{placeholder}"></label>{type_filter}<button>Tìm</button></div>
<details class="vault-filters"{' open' if advanced else ''}><summary>Bộ lọc{' · ' + str(filter_count) if filter_count else ''}</summary>
<div><label>Khách hàng<select name="customer">{customer_options}</select></label><label>Sản phẩm<select name="product">{product_options}</select></label>
<label>Hiển thị<select name="mode">{mode_options}</select></label><button>Áp dụng</button></div></details>{reset}</form>{body}</section>
<nav class="vault-related" aria-label="Trình ký"><a href="{SUBMISSION_URL}/new?kind=contract">Trình hợp đồng</a>
<a href="{SUBMISSION_URL}/new?kind=appendix">Trình phụ lục</a><a href="{SUBMISSION_URL}">Hồ sơ tôi trình</a></nav>{form if can_upload else ''}"""


def expiry_panel(db,access):
    links = ''.join(f'<li><a href="{LEGAL_URL}/{doc}">{escape(title)}</a> · Hết hiệu lực ngày {expires}</li>'
                    for _,doc,title,expires,_ in expiry_notices(db,access))
    return f'<section class="panel"><h2>Hồ sơ sắp hết hiệu lực</h2><ul>{links}</ul></section>' if links else ''
