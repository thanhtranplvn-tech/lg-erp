"""CRM inbox for website enquiries. Only web_leads decides visibility and actions."""
from datetime import datetime
from html import escape
import re
from urllib.parse import quote, urlencode

from crm import MARKETS, search_text
from daily_queue_views import hidden
from home_chrome import home_icon
import web_leads as leads
from web_leads import URL


PAGE_SIZE = 15
ACTIVE = ('review', 'pending')
DAYS = ('Thứ 2', 'Thứ 3', 'Thứ 4', 'Thứ 5', 'Thứ 6', 'Thứ 7', 'Chủ nhật')
ACTIONS = {'ingest': 'Tiếp nhận', 'assign': 'Phân công', 'recheck': 'Đối chiếu lại',
           'contact': 'Liên hệ lần đầu', 'convert': 'Tạo cơ hội', 'close': 'Đóng yêu cầu'}
LEVELS = {15: 'Nhắc liên hệ', 30: 'Báo quản lý', 120: 'Ưu tiên khẩn'}
MARKET_FILTER = {**MARKETS, 'unknown': 'Chưa xác định'}


def _url(**filters):
    args = urlencode({k: v for k, v in filters.items() if v and (k, v) not in (('status', 'all'), ('page', 1))})
    return URL + ('?' + escape(args) if args else '')


def _stamp(value):
    if not value:
        return 'Chưa ghi nhận'
    stamp = datetime.fromisoformat(value)
    return f'<time datetime="{escape(value)}">{stamp:%H:%M · %d/%m/%Y}</time>'


def _waiting(row):
    if row['contacted_at']:
        return f"Liên hệ sau {row['minutes']} phút"
    if row['status'] == 'closed':
        return 'Đóng trước khi liên hệ'
    return f"{LEVELS.get(row['sla'], 'Đang chờ')} · {row['minutes']} phút"


def _priority(row):
    # Stable sort keeps the source order (latest first) within equal priorities.
    return (-row['sla'], {'review': 0, 'pending': 1, 'contacted': 2}.get(row['status'], 3),
            -row['minutes'] if _unanswered(row) else 0)


def _unanswered(row):
    # A CRM handover can put an already contacted enquiry back into review.
    return row['status'] in ACTIVE and not row['contacted_at']


def _notify(row, role, actor):
    if not _unanswered(row):
        return False
    return row['owner'] == actor or (role == 'manager' and (row['status'] == 'review' or row['sla'] >= 30))


def _active(db, role, actor, now):
    if role not in ('manager', 'sales'):
        return []
    return leads.records(db, role, actor, now, only_active=True)


def notice_summary(db, role, actor, now):
    ids = [r['id'] for r in _active(db, role, actor, now) if _notify(r, role, actor)]
    return len(ids), max(ids, default=0)


def notifications(db, role, actor, now):
    rows = [r for r in _active(db, role, actor, now) if _notify(r, role, actor)]
    if not rows:
        return ''
    items = ''.join(f'<li><a href="{URL}?id={r["id"]}">WEB-{r["id"]:06d} · {leads.STATUSES[r["status"]]}'
                    f' · {_waiting(r)}</a></li>' for r in sorted(rows, key=_priority)[:5])
    return (f'<section class="panel"><h2>Khách từ website ({len(rows)})</h2>'
            '<p class="subtle">Nhắc đến khi xử lý. Thời gian tính theo phút làm việc.</p>'
            f'<ul>{items}</ul><a class="panel-link" href="{URL}?status=alerts">Mở danh sách cần xử lý</a></section>')


def desk(db, role, actor, now):
    if role not in ('sales', 'manager'):
        return ''
    rows = _active(db, role, actor, now)
    review = sum(r['status'] == 'review' for r in rows)
    counts = f'{len(rows) - review} chờ liên hệ'
    if review:
        counts += f' · {review} chờ rà soát'
    urgent = sum(r['sla'] >= 120 for r in rows)
    if urgent:
        counts += f' · {urgent} ưu tiên khẩn'
    target = _url(status='unanswered') if rows else URL
    return f'<p><a href="{target}"><strong>Khách từ website</strong> · {counts} →</a></p>'


def _select(name, label, choices, value, placeholder, *, required=False):
    options = ''.join(f'<option value="{escape(k)}"{" selected" if k == value else ""}>{escape(v)}</option>'
                      for k, v in choices.items())
    return (f'<label>{label}<select name="{name}"{" required" if required else ""}>'
            f'<option value="">{placeholder}</option>{options}</select></label>')


def _heading(title, sub, links):
    navigation = f'<nav aria-label="Khách từ website">{links}</nav>' if links else ''
    return (f'<header class="page-intro module-heading"><div><h1>{escape(title)}</h1><p>{escape(sub)}</p></div>'
            f'{navigation}</header>')


def _back(filters):
    return f'<a href="{_url(**filters)}">← Hộp thư</a>'


def _scope(query, manager):
    status = query.get('status', ['all'])[0]
    market = query.get('market', [''])[0]
    site = query.get('site', [''])[0].strip().lower()
    return dict(q=query.get('q', [''])[0].strip()[:120],
                status=status if status in (*leads.STATUSES, 'unanswered', 'alerts') else 'all',
                market=market if market in MARKET_FILTER else '',
                site=site if site in leads.SITES else '',
                owner=query.get('owner', [''])[0][:120] if manager else '')


def _matches(row, market, owner, site, term):
    if site and site != row['site']:
        return False
    if (market and market != (row['market'] or 'unknown')) or (owner and owner != row['owner']):
        return False
    if not term:
        return True
    text = ' '.join(row[key] or '' for key in ('name', 'phone', 'email', 'company', 'customer', 'product',
                                                 'owner_name', 'campaign', 'source', 'form_name', 'country', 'site'))
    return term in search_text(f'WEB-{row["id"]:06d} {text}')


def _search(filters, people, groups):
    more = filters['market'] or filters['owner'] or filters['site'] or filters['status'] not in groups
    clear = f'<a href="{URL}">Xóa bộ lọc</a>' if filters['q'] or more or filters['status'] != 'all' else ''
    options = {'unanswered': 'Chưa liên hệ', 'alerts': 'Nhắc tôi', **leads.STATUSES}
    if people is None:
        del options['review']
    owners = (_select('owner', 'Phụ trách', people, filters['owner'], 'Mọi nhân viên')
              if people is not None else '')
    return f"""<form class="wl-search" method="get" action="{URL}" role="search">
<div class="wl-query"><input name="q" type="search" aria-label="Tìm khách, sản phẩm, nguồn hoặc website"
placeholder="Tên, mã, sản phẩm, nguồn, website…" maxlength="120" value="{escape(filters['q'])}">
<button>{home_icon('search')} Tìm</button>{clear}</div>
<details{' open' if more else ''}><summary>{home_icon('filter')} Bộ lọc</summary><div class="wl-fields">
{_select('site', 'Website', {s: s for s in leads.SITES}, filters['site'], 'Mọi website')}
{_select('status', 'Trạng thái', options, filters['status'], 'Mọi trạng thái')}
{_select('market', 'Thị trường', MARKET_FILTER, filters['market'], 'Mọi thị trường')}{owners}
<button>Áp dụng</button></div></details></form>"""


def _row(row, filters, number):
    name = row['name'] or row['company'] or 'Chưa có tên'
    product = row['product'] or row['message'] or 'Chưa ghi nhu cầu'
    market = MARKET_FILTER.get(row['market'], 'Chưa xác định')
    owner = row['owner_name'] or row['owner'] or 'Chưa phân công'
    return f"""<li><a class="wl-row" href="{_url(id=row['id'], **filters, page=number)}">
<span class="wl-client"><strong>{escape(name)}</strong><small>{escape(row['site'])}</small>
<span>{escape(product[:140])}</span></span>
<span class="wl-owner"><span>{escape(owner)}</span><small>{market} · WEB-{row['id']:06d}</small></span>
<span class="wl-age" data-level="{row['sla']}"><strong>{leads.STATUSES[row['status']]}</strong>
<span>{_waiting(row)}</span><small>{_stamp(row['submitted_at'])}</small></span>
{home_icon('arrow-right')}</a></li>"""


def _site_status(connected):
    # A legacy True carries no information about which sites have keys.
    if connected is True:
        return ''
    enabled = set(connected or ()) & set(leads.SITES)
    hint = ('Khóa chỉ cho biết cấu hình phía ERP. Lọc theo website để xem yêu cầu đã nhận.' if enabled else
            'Chưa bật kết nối website. ERP chưa tự nhận yêu cầu mới.')
    items = ''.join(f'<span>{escape(site)} · <strong>{"đã có khóa" if site in enabled else "chưa có khóa"}</strong></span>'
                    for site in leads.SITES)
    return f'<div class="wl-sites">{items}<small>{hint}</small></div>'


def _inbox(db, role, actor, now, query, filters, connected):
    manager = role == 'manager'
    links = (f'<a href="{URL}/report">{home_icon("chart")} Báo cáo</a>'
             f'<a href="{URL}?settings=1">{home_icon("users")} Phân công</a>') if manager else ''
    scope = 'Toàn phòng' if manager else 'Khách tôi phụ trách'
    heading = _heading('Khách từ website', f'{scope} · {now:%H:%M · %d/%m/%Y}', links)
    if manager:
        heading += _site_status(connected)
    rows = leads.records(db, role, actor, now)
    people = {r['owner']: r['owner_name'] or r['owner'] for r in rows if r['owner']} if manager else None
    term = search_text(filters['q'])
    base = [r for r in rows if _matches(r, filters['market'], filters['owner'], filters['site'], term)]
    groups = {'all': ('Tất cả', base),
              'unanswered': ('Chưa liên hệ', [r for r in base if _unanswered(r)])}
    if manager:
        groups['alerts'] = ('Nhắc tôi', [r for r in base if _notify(r, role, actor)])
        groups['review'] = ('Chờ rà soát', [r for r in base if r['status'] == 'review'])
    else:
        groups['contacted'] = ('Đã liên hệ', [r for r in base if r['status'] == 'contacted'])
    status = filters['status']
    tabs = ''.join(f'<a href="{_url(**{**filters, "status": key})}"'
                   f'{" aria-current=page" if key == status else ""}>{label}<strong>{len(items)}</strong></a>'
                   for key, (label, items) in groups.items())
    if status in groups:
        label, results = groups[status]
    elif status == 'alerts':
        label, results = 'Nhắc tôi', [r for r in base if _notify(r, role, actor)]
    else:
        label, results = leads.STATUSES[status], [r for r in base if r['status'] == status]
    raw = query.get('page', ['1'])[0]
    pages = max(1, (len(results) + PAGE_SIZE - 1) // PAGE_SIZE)
    number = min(pages, max(1, int(raw))) if re.fullmatch('[0-9]{1,6}', raw) else 1
    subset = sorted(results, key=_priority)[(number - 1) * PAGE_SIZE:number * PAGE_SIZE]
    content = ''.join(_row(r, filters, number) for r in subset)
    if not rows:
        content = '<li>Chưa có yêu cầu từ website trong phạm vi của bạn.</li>'
    elif not content:
        content = f'<li>Không có yêu cầu phù hợp. <a href="{URL}">Xem tất cả</a></li>'
    paging = ''
    if pages > 1:
        prev_next = ''.join(f'<a href="{_url(**filters, page=n)}">{name}</a>'
                            for n, name in ((number - 1, 'Trang trước'), (number + 1, 'Trang sau')) if 1 <= n <= pages)
        paging = f'<nav class="wl-pages" aria-label="Trang kết quả">Trang {number}/{pages}{prev_next}</nav>'
    return f"""{heading}<nav class="wl-counts" aria-label="Lọc nhanh">{tabs}</nav>
<section class="panel wl-inbox">{_search(filters, people, groups)}
<div class="wl-meta"><h2>{label} · {len(results)}</h2><small>Ưu tiên theo thời gian chờ trong giờ làm việc</small></div>
<ul>{content}</ul>{paging}</section>"""


def _contact_links(row):
    # Treat all form fields as untrusted, even after a submission matched CRM.
    links = []
    if row['phone']:
        phone = re.sub(r'[\s().-]', '', row['phone'])
        value = escape(row['phone'])
        links.append(f'<a class="button" href="tel:{phone}">Gọi {value}</a>'
                     if re.fullmatch(r'\+?[0-9]{7,15}', phone) else f'<span>Điện thoại · {value}</span>')
    if row['email']:
        email = row['email']
        links.append(f'<a class="button secondary" href="mailto:{quote(email, safe="@.+")}">{escape(email)}</a>'
                     if re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email) else f'<span>Email · {escape(email)}</span>')
    return ''.join(links) or 'Thiếu thông tin liên hệ'


def _crm_links(row, linked_quotes):
    customer, opportunity = row['customer_id'], row['opportunity_id']
    if not customer:
        if row['status'] == 'review':
            return '<a href="/crm#customer-list">Đối chiếu trong CRM</a>'
        if row['status'] == 'closed':
            return '<small>Yêu cầu đã đóng và chưa được liên kết với CRM.</small>'
        return '<small>Thông tin khách mới chỉ có trong hộp thư riêng. CRM sẽ hiển thị khách khi tạo cơ hội.</small>'
    kind = 'Khách mới' if row['new_customer'] else 'Đã có trong CRM'
    links = f'<a href="/crm?q=KH-{customer:06d}#customer-{customer}">{kind} · KH-{customer:06d} · {escape(row["customer"])}</a>'
    if opportunity:
        links += f'<a href="/crm#opportunity-{opportunity}">Mở cơ hội #{opportunity}</a>'
        if linked_quotes is not None:
            quote_id = linked_quotes.get(opportunity)
            links += (f'<a href="/quotations/{quote_id}">Mở báo giá BG-{quote_id:06d}</a>' if quote_id
                      else f'<a href="/quotations/new?opportunity={opportunity}">Tạo yêu cầu báo giá</a>')
    return links


def _schedule(row):
    days = ('Hằng ngày' if row['days'] == '1234567' else
            ', '.join(day for i, day in enumerate(DAYS, 1) if str(i) in row['days']))
    hours = '24 giờ' if row['start'] == row['end'] else f"{row['start']}–{row['end']}"
    return escape(f'{days} · {hours}')


def _facts(row):
    names = {'vi': 'Tiếng Việt', 'en': 'Tiếng Anh', 'zh': 'Tiếng Trung'}
    fields = [('Ngôn ngữ', names.get(row['lang'])), ('Biểu mẫu', row['form_name'] or row['form_id']),
              ('Trang gửi', row['page_path']), ('Trang ghi nhận nguồn', row['landing_path']),
              ('Trang giới thiệu', row['referrer']), ('Nguồn', row['source']), ('Kênh', row['medium']),
              ('Chiến dịch', row['campaign'])]
    facts = ''.join(f'<div><dt>{key}</dt><dd>{escape(value or "Chưa ghi nhận")}</dd></div>' for key, value in fields)
    return (f'<details><summary>Nguồn và thời gian tiếp nhận</summary><dl class="wl-facts">'
            f'<div><dt>Khách gửi</dt><dd>{_stamp(row["submitted_at"])}</dd></div>'
            f'<div><dt>ERP nhận</dt><dd>{_stamp(row["received_at"])}</dd></div>{facts}</dl></details>')


def _log(row):
    events = ''.join(f'<li><strong>{ACTIONS.get(e["action"], "Cập nhật")} · {escape(e["actor"] or "Hệ thống")}</strong>'
                     f'<small>{_stamp(e["created_at"])}</small><span>{escape(e["note"])}</span></li>' for e in row['events'])
    history = ''.join(f'<li><a href="{URL}?id={r["id"]}">WEB-{r["id"]:06d} · {leads.STATUSES[r["status"]]}'
                      f' · {escape(r["site"])} · {_stamp(r["submitted_at"])}</a><span>{escape(r["product"])}</span></li>'
                      for r in row['history'])
    related = (f'<details><summary>Yêu cầu khác của khách ({len(row["history"])})</summary><ul>{history}</ul></details>'
               if history else '')
    return f'<section class="panel wl-stack"><h2>Lịch sử xử lý</h2><ul>{events}</ul>{related}{_facts(row)}</section>'


def _form(action, csrf, row, values, people):
    fields = hidden('csrf', csrf) + hidden('action', action) + hidden('id', row['id'])
    description = ''
    if action in ('contact', 'close', 'assign'):
        note = {'contact': 'Cách liên hệ và kết quả', 'close': 'Lý do đóng', 'assign': 'Lý do phân công'}[action]
        fields += (f'<label>{note}<textarea name="note" rows="2" maxlength="600" required>'
                   f'{escape(values.get("note", ""))}</textarea></label>')
    if action in ('assign', 'convert'):
        fields += _select('market', 'Thị trường', MARKETS, values.get('market', row['market']), 'Chọn thị trường', required=True)
        if action == 'assign':
            fields += _select('owner', 'Phụ trách', people, values.get('owner'), 'Chọn nhân viên', required=True)
        else:
            fields += (f'<label>Quốc gia hoặc vùng lãnh thổ (bắt buộc nếu quốc tế)<input name="country" maxlength="200" '
                       f'value="{escape(values.get("country", row["country"]))}"></label>'
                       f'<label>Sản phẩm<input name="product" required maxlength="200" '
                       f'value="{escape(values.get("product", row["product"]))}"></label>')
            description = ' aria-describedby="wl-convert-visibility"'
            if not row['customer_id']:
                fields += ('<p id="wl-convert-visibility" class="wl-caution">Khi tạo cơ hội, người có quyền CRM sẽ thấy tên, số điện thoại, '
                           'email của khách và sản phẩm. ERP giữ nguyên thông tin khách đã có trong CRM.</p>')
            else:
                fields += ('<small id="wl-convert-visibility">Người có quyền CRM sẽ thấy cơ hội và sản phẩm. '
                           'Thông tin khách hiện tại giữ nguyên.</small>')
            fields += ('<div class="wl-confirm"><label><input type="checkbox" name="confirm_need" value="1" '
                       f'required autocomplete="off"{description}>Tôi đã xác nhận nhu cầu và sản phẩm với khách</label></div>')
    captions = {'contact': 'Ghi nhận đã liên hệ', 'assign': 'Phân công yêu cầu', 'close': 'Đóng yêu cầu',
                'recheck': 'Đối chiếu lại và phân công', 'convert': 'Tạo cơ hội trong CRM'}
    return f'<form action="{URL}" method="post">{fields}<button{description}>{captions[action]}</button></form>'


def _actions(db, row, role, actor, csrf, draft):
    sections = []
    for action, title in (('contact', 'Liên hệ lần đầu'), ('convert', 'Tạo cơ hội'), ('assign', 'Phân công thủ công'),
                          ('recheck', 'Kiểm tra lại sau khi cập nhật CRM hoặc nhóm'), ('close', 'Đóng yêu cầu')):
        if not row['can_' + action] or (action in ('assign', 'recheck') and role != 'manager'):
            continue
        values = draft if draft.get('action') == action else {}
        people = leads.settings(db, role, actor)['people'] if action == 'assign' else {}
        fields = _form(action, csrf, row, values, people)
        if action == 'contact':
            fields = '<small>Ghi nhận sau khi đã liên hệ thực tế. ERP lưu thời điểm bạn bấm nút.</small>' + fields
        if action == 'assign':
            fields = '<small>Áp dụng cả cho các yêu cầu riêng cùng liên hệ và người phụ trách.</small>' + fields
        if action == 'recheck':
            fields = '<small>ERP đối chiếu với CRM và phân công lại nếu xác định được người nhận.</small>' + fields
        opened = bool(values) or (not draft and action in ('contact', 'convert'))
        sections.append(f'<details{" open" if opened else ""}><summary>{title}</summary>{fields}</details>')
    return '<section class="panel wl-stack"><h2>Xử lý</h2>' + ''.join(sections) + '</section>' if sections else ''


def _guidance(row, actor):
    if row['owner'] != actor:
        return ''
    if row['status'] == 'pending':
        return """<details class="wl-coaching"><summary>Gợi ý cuộc gọi đầu</summary>
<p>“Em chào anh chị, em gọi từ Life Gift về yêu cầu tư vấn trên website. Anh chị có tiện trao đổi vài phút không ạ?”</p>
<ol><li>Anh chị muốn làm loại sản phẩm nào, đã có công thức hay cần bộ phận R&amp;D hỗ trợ?</li>
<li>Anh chị dự kiến đóng gói theo quy cách nào và cần bao nhiêu sản phẩm?</li>
<li>Anh chị cần mẫu hoặc lô hàng đầu tiên vào thời điểm nào?</li></ol>
<p>Ghi vào ô kết quả những điểm đã thống nhất và giờ hẹn trao đổi tiếp, nếu có.
Chờ bộ phận chuyên môn xác nhận trước khi hứa về giá, pháp lý hoặc ngày giao.</p></details>"""
    if row['status'] == 'contacted':
        return '<p class="wl-message">Chỉ tạo cơ hội khi đã làm rõ nhu cầu thực tế và sản phẩm khách muốn làm.</p>'
    if row['status'] == 'converted':
        return ('<p class="wl-message">Khi bàn giao để báo giá, nêu rõ công thức, quy cách, số lượng dự kiến '
                'và những điểm còn chờ khách xác nhận.</p>')
    return ''


def _detail(db, role, actor, now, csrf, raw, draft, filters, linked_quotes):
    if not re.fullmatch('[1-9][0-9]{0,17}', raw):
        raise LookupError
    row = leads.detail(db, role, actor, int(raw), now)
    heading = _heading(row['name'] or row['company'] or 'Chưa có tên',
                       f'WEB-{row["id"]:06d} · {leads.STATUSES[row["status"]]} · {row["site"]}', _back(filters))
    owner = escape(row['owner_name'] or row['owner'] or 'Chưa phân công')
    market = MARKET_FILTER.get(row['market'], 'Chưa xác định')
    company = ' · '.join(filter(None, [row['company'], market, row['country']]))
    reason = f'<p class="wl-caution">{escape(row["reason"])}</p>' if row['reason'] else ''
    contact = (f'<span>Liên hệ lần đầu · {_stamp(row["contacted_at"])} · {escape(row["contacted_by"])}</span>'
               if row['contacted_at'] else '')
    action = _actions(db, row, role, actor, csrf, draft)
    return f"""{heading}<div class="wl-detail"><section class="panel wl-stack">
<div class="wl-meta"><h2>{escape(row['product'] or 'Nhu cầu tư vấn')}</h2>
<strong data-level="{row['sla']}">{_waiting(row)}</strong></div>
<p>{escape(company)}</p><div class="wl-links">{_contact_links(row)}</div>
<p class="wl-message">{escape(row['message'] or 'Khách không để lại lời nhắn.')}</p>
<strong>Phụ trách · {owner}</strong>{reason}
<div class="wl-links">{_crm_links(row, linked_quotes)}</div>{_guidance(row, actor)}
<small>Khách gửi · {_stamp(row['submitted_at'])}</small>{contact}
<small>Tính phút làm việc từ lúc khách gửi theo giờ Việt Nam. {_schedule(row)}</small>
</section>{action}{_log(row)}</div>"""


def _checkbox(key, name, selected):
    return (f'<label><input type="checkbox" name="{escape(key)}" value="1"{" checked" if selected else ""}>'
            f'{escape(name)}</label>')


def _settings(db, role, actor, csrf, draft, connected):
    config = leads.settings(db, role, actor)
    if draft.get('revision') != str(config['revision']):
        draft = {}
    heading = _heading('Phân công khách từ website', 'Khách cũ giữ người phụ trách trong CRM.', _back({}))
    heading += _site_status(connected)
    rosters = ''
    for key, label in MARKETS.items():
        choices = ''.join(_checkbox(f'{key}_{username}', f'{name} · {username}',
                                    draft.get(f'{key}_{username}') == '1' if draft else username in config[key])
                          for username, name in config['people'].items())
        languages = 'Tiếng Việt' if key == 'domestic' else 'Tiếng Anh, tiếng Trung'
        rosters += (f'<fieldset><legend>{label} · {languages}</legend><div class="wl-people">'
                    f'{choices or "Chưa có nhân viên Kinh doanh được dùng CRM."}</div></fieldset>')
    days = ''.join(_checkbox(f'day_{i}', label, draft.get(f'day_{i}') == '1' if draft else str(i) in config['days'])
                   for i, label in enumerate(DAYS, 1))
    times = ''.join(f'<label>{label}<input type="time" required name="{key}" value="{escape(draft.get(key, config[key]))}"></label>'
                    for key, label in (('start', 'Bắt đầu'), ('end', 'Kết thúc')))
    return f"""{heading}<form method="post" action="{URL}" class="wl-stack">
{hidden('csrf', csrf)}{hidden('action', 'settings')}{hidden('revision', config['revision'])}
<section class="panel wl-stack"><h2>Nhóm nhận khách mới</h2>
<p>Các website dùng chung nhóm nhận khách. Chia luân phiên theo ngôn ngữ biểu mẫu. Nhóm để trống hoặc chưa rõ ngôn ngữ sẽ chờ quản lý rà soát.
Khách mới chỉ xuất hiện trong CRM khi tạo cơ hội.</p>
<div class="wl-fields">{rosters}</div></section>
<section class="panel wl-stack"><h2>Giờ làm việc</h2>
<p>Theo giờ Việt Nam. Lịch mới chỉ áp dụng cho yêu cầu nhận sau khi lưu.</p>
<fieldset><legend>Ngày làm việc</legend><div class="wl-days">{days}</div></fieldset>
<div class="wl-fields">{times}</div>
<small>Để cả hai mốc là 00:00 nếu tính đủ 24 giờ mỗi ngày đã chọn. Mặc định tính cả 7 ngày.</small>
<p class="wl-message">Khi chưa liên hệ, ERP nhắc sau 15 phút làm việc, báo quản lý sau 30 phút và đánh dấu khẩn sau 120 phút.</p>
<button>Lưu phân công và giờ làm việc</button></section></form>"""


def page(db, role, actor, now, csrf, query, *, error='', draft=None, linked_quotes=None, connected=True):
    if role not in ('manager', 'sales'):
        raise PermissionError
    draft = draft or {}
    raw = draft.get('id') or query.get('id', [''])[0]
    filters = _scope(query, role == 'manager')
    if draft.get('action') == 'settings' or query.get('settings') == ['1']:
        if role != 'manager':
            raise PermissionError
        content = _settings(db, role, actor, csrf, draft, connected)
    elif raw:
        page_no = query.get('page', [''])[0]
        if re.fullmatch('[0-9]{1,6}', page_no):
            filters['page'] = int(page_no)
        content = _detail(db, role, actor, now, csrf, raw, draft, filters, linked_quotes)
    else:
        content = _inbox(db, role, actor, now, query, filters, connected)
    message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    if not error and query.get('saved') == ['1']:
        message = '<p class="wl-message" role="status">Đã lưu thay đổi.</p>'
    return f'<div class="web-leads">{message}{content}</div>'
