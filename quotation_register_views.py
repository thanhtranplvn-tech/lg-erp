import json
from collections import Counter
from datetime import date
from html import escape
from urllib.parse import urlencode

from crm import search_text
from products import today
from quote_intake_views import display_date
from quotations import STATES, quote_list_rows, quote_visible, state_label


URL = '/quotations'
PAGE_SIZE = 25
STAGES = {'': 'Tất cả trạng thái', 'active': 'Đang xử lý', **STATES}
DEADLINES = {'': 'Tất cả hạn', 'overdue': 'Quá hạn'}
UNASSIGNED = '@none'


def link(**filters):
    params = {key: value for key, value in filters.items() if value}
    return URL + ('?' + urlencode(params) if params else '')


def choices(options, selected):
    return ''.join(f'<option value="{escape(key)}"{" selected" if key == selected else ""}>{escape(label)}</option>'
                   for key, label in options.items())


def overdue(row, current):
    if row['state'] == 'sent' or not row['due']:
        return False
    try:
        return date.fromisoformat(row['due']) < current
    except ValueError:
        return False


def matches(row, terms):
    if not terms:
        return True
    codes = [f'BG-{row["id"]:06d}', f'KH-{row["customer_id"]:06d}']
    searchable = search_text(' '.join(codes + [code.replace('-', '') for code in codes]
                                      + [row[key] or '' for key in ('customer', 'product', 'owner_name', 'owner')]))
    if all(term in searchable for term in terms):
        return True
    if not row['intake_data']:
        return False
    try:
        intake = json.loads(row['intake_data'])
    except ValueError:
        return False
    products = ' '.join(item['name'] for item in intake.get('products', ()))
    searchable += ' ' + search_text(products)
    return all(term in searchable for term in terms)


def summary(visible, filters):
    counts = Counter(row['state'] for row, _ in visible)
    cards = (
        ('Đang xử lý', len(visible) - counts['sent'], {'state': 'active'}),
        ('Quá hạn', sum(late for _, late in visible), {'deadline': 'overdue'}),
        ('Chờ KT–NS', counts['finance_review'], {'state': 'finance_review'}),
        ('Chờ duyệt cuối', counts['final_review'], {'state': 'final_review'}),
    )
    tiles = []
    for label, count, target in cards:
        state, deadline = target.get('state', ''), target.get('deadline', '')
        selected = (' aria-current="true"' if not filters['q'] and not filters['owner']
                    and filters['state'] == state and filters['deadline'] == deadline else '')
        tone = ' decision-overdue' if deadline and count else ''
        tiles.append(f'<a class="decision-card{tone}" href="{escape(link(**target))}"{selected}>'
                     f'<span>{label}</span><strong>{count}</strong></a>')
    return f'<nav class="decision-grid quote-register-kpis" aria-label="Tóm tắt báo giá">{"".join(tiles)}</nav>'


def filter_form(filters, owners):
    count = sum(bool(filters[key]) for key in ('state', 'owner', 'deadline'))
    return f"""<form class="quote-register-filters" method="get" action="{URL}">
<label>Tìm báo giá<input type="search" name="q" maxlength="120" value="{escape(filters['q'])}"
placeholder="Mã, khách hàng, sản phẩm"></label>
<div class="quote-register-filter-actions"><button>Lọc</button><a href="{URL}">Xóa lọc</a></div>
<details class="quote-more-filters"{' open' if count else ''}>
<summary>Bộ lọc nâng cao{' · ' + str(count) if count else ''}</summary>
<div class="profile-fields">
<label>Trạng thái<select name="state">{choices(STAGES, filters['state'])}</select></label>
<label>Người xử lý<select name="owner">{choices(owners, filters['owner'])}</select></label>
<label>Hạn báo giá<select name="deadline">{choices(DEADLINES, filters['deadline'])}</select></label>
</div></details>
</form>"""


def quote_item(row, late):
    deadline = (f'<time datetime="{escape(row["due"])}">{escape(display_date(row["due"]))}</time>'
                if row['due'] else '—')
    return f"""<li><a class="quote-register-row" href="{URL}/{row['id']}">
<span class="quote-register-ident"><small>BG-{row['id']:06d}</small><strong>{escape(row['product'])}</strong>
<span>KH-{row['customer_id']:06d} · {escape(row['customer'])}</span></span>
<span class="quote-register-state"><span class="quote-status">{escape(state_label(row))}</span></span>
<span class="quote-register-owner"><small>Người xử lý</small>{escape(row['owner_name'] or 'Chưa phân công')}</span>
<span class="quote-register-due{' is-overdue' if late else ''}"><small>Hạn báo giá</small>{deadline}
{'<span>Quá hạn</span>' if late else ''}</span></a></li>"""


def register(db, role, user, query):
    q = query.get('q', [''])[0].strip()[:120]
    terms = search_text(q).split()
    current = date.fromisoformat(today())
    visible = [(row, overdue(row, current)) for row in quote_list_rows(db, search_products=bool(terms))
               if role != 'finance' or (user and quote_visible(row, user, role))]
    assigned = {row['owner']: row['owner_name'] for row, _ in visible if row['owner']}
    owners = {'': 'Tất cả người xử lý', UNASSIGNED: 'Chưa phân công'}
    owners.update(sorted(assigned.items(), key=lambda item: (search_text(item[1]), item[0])))
    filters = {'q': q}
    for name, options in (('state', STAGES), ('deadline', DEADLINES), ('owner', owners)):
        selected = query.get(name, [''])[0]
        filters[name] = selected if selected in options else ''
    state, deadline, owner = filters['state'], filters['deadline'], filters['owner']
    rows = [(row, late) for row, late in visible
            if (not state or (row['state'] != 'sent' if state == 'active' else row['state'] == state))
            and (not deadline or late)
            and (not owner or (not row['owner'] if owner == UNASSIGNED else row['owner'] == owner))
            and matches(row, terms)]
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    requested = query.get('page', ['1'])[0]
    page = min(pages, max(1, int(requested))) if requested.isascii() and requested.isdigit() and len(requested) <= 6 else 1
    items = ''.join(quote_item(row, late) for row, late in rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE])
    if items:
        results = ('<div class="quote-register-columns" aria-hidden="true"><span>Hồ sơ</span><span>Trạng thái</span>'
                   f'<span>Người xử lý</span><span>Hạn báo giá</span></div><ul class="quote-register-rows">{items}</ul>')
    else:
        message = 'Không tìm thấy báo giá phù hợp.' if any(filters.values()) else 'Chưa có yêu cầu báo giá.'
        results = f'<p class="quote-register-empty">{message}</p>'
    paging = ''.join(f'<a href="{escape(link(**filters, page=target))}">{label}</a>'
                     for target, label in ((page - 1, 'Trang trước'), (page + 1, 'Trang sau')) if 1 <= target <= pages)
    navigation = (f'<nav class="exec-pagination" aria-label="Phân trang"><span>Trang {page}/{pages}</span>{paging}</nav>'
                  if paging else '')
    return f"""{summary(visible, filters)}
<section class="panel quote-register-panel">
<div class="panel-heading"><h2>Danh sách báo giá</h2><span>{len(rows)} hồ sơ</span></div>
{filter_form(filters, owners)}{results}{navigation}</section>"""
