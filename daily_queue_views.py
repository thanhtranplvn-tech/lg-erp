from datetime import date, datetime, timedelta
from html import escape
from urllib.parse import urlencode

from home_chrome import home_icon
from crm import search_text
from work_actions import DecisionAction


QUEUE_URL = '/workplace/queue'
PAGE_SIZE = 25
PERIODS = {'all': 'Tất cả', 'today': 'Hôm nay', 'overdue': 'Quá hạn', 'pinned': 'Đã ghim',
           'soon': '7 ngày tới', 'no-date': 'Chưa có hạn'}
MODULES = {
    'quotations': 'Báo giá', 'production-plans': 'Kế hoạch sản xuất', 'procurement-requests': 'Đề xuất mua/sửa',
    'leave': 'Nghỉ phép', 'salary-advances': 'Ứng lương', 'design': 'Thiết kế',
    'workplace': 'Bàn làm việc', 'personal-plans': 'Kế hoạch cá nhân', 'supplier-payments': 'Thanh toán NCC',
    'research-requests': 'Yêu cầu nghiên cứu', 'manufacturing-orders': 'Lệnh sản xuất', 'training': 'Lịch đào tạo',
    'quality-incidents': 'Sự cố và khiếu nại', 'deliveries': 'Giao hàng',
    'meetings': 'Lịch họp', 'quality-lots': 'Chất lượng theo lô', 'document-submissions': 'Trình hồ sơ',
}


def entry_module(path):
    parts = path.lstrip('/').split('#', 1)[0].split('/')
    if parts[0] == 'records' and parts[1:2] == ['design']:
        return 'design'
    if parts[0] == 'records' and parts[1:2] and parts[1] in MODULES:
        return parts[1]
    if parts[0] == 'account' and parts[1:2] == ['salary-advances']:
        return 'salary-advances'
    if parts[0] == 'workplace' and parts[1:2] == ['plans']:
        return 'personal-plans'
    return parts[0]


def deadline_group(due, current):
    if not due:
        return 'no-date'
    try:
        precise = datetime.fromisoformat(due) if 'T' in due else None
        deadline = precise.date() if precise else date.fromisoformat(due)
    except ValueError:
        return 'no-date'
    if deadline < current or (precise and precise.tzinfo and deadline == current and precise <= datetime.now(precise.tzinfo)):
        return 'overdue'
    if deadline <= current + timedelta(days=6):
        return 'soon'
    return 'later'


def queue_summary(entries, today):
    current = date.fromisoformat(today)
    groups = [deadline_group(entry[3], current) for entry in entries]
    metrics = (('all', 'Chờ tôi xử lý', len(groups)), ('overdue', 'Quá hạn hồ sơ', groups.count('overdue')),
               ('soon', 'Đến hạn trong 7 ngày', groups.count('soon')))
    cards = ''.join(f'<a class="decision-card{" decision-overdue" if key == "overdue" and count else ""}" '
                    f'href="{QUEUE_URL}?period={key}#desk-queue"><span>{label}</span><strong>{count}</strong></a>'
                    for key, label, count in metrics)
    return f'<div class="decision-grid dashboard-kpis daily-queue-summary" aria-label="Chờ tôi xử lý">{cards}</div>'


def decision_entries(entries):
    return [item for item in entries if isinstance(item, DecisionAction)]


def queue_filters(query):
    period = query.get('period', ['all'])[0]
    module = query.get('module', [''])[0]
    requested_page = query.get('page', ['1'])[0]
    page = max(1, int(requested_page)) if requested_page.isascii() and requested_page.isdigit() and len(requested_page) <= 6 else 1
    work = query.get('work', [''])[0]
    return dict(period=period if period in PERIODS else 'all', module=module if module in MODULES else '',
                q=query.get('q', [''])[0].strip()[:120], work=work if work in ('decisions', 'waiting') else '',
                page=page)


def queue_link(filters, **changes):
    values = {**filters, **changes}
    query = urlencode({key: value for key, value in values.items() if value and (key, value) != ('page', 1)})
    return QUEUE_URL + ('?' + query if query else '')


def hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{escape(str(value))}">'


def matches_period(row, period, today, pinned):
    if period == 'all':
        return True
    if period == 'pinned':
        return row[0] in pinned
    if period == 'today':
        return row[5] != 'no-date' and row[3][:10] == today
    return row[5] == period


def queue_row(row, pinned, csrf, filters, current):
    path, title, action, due, category, group = row
    dated = group != 'no-date'
    day = '/'.join(reversed(due[:10].split('-'))) if dated else ''
    label = f'{due[11:16]} · {day}' if dated and 'T' in due else day
    if dated:
        gap = (current - date.fromisoformat(due[:10])).days
        if group == 'overdue':
            label = f'Quá hạn {gap} ngày' if gap else 'Quá hạn hôm nay'
        elif gap == 0:
            label = 'Hôm nay'
        if gap == 0 and 'T' in due:
            label += ' · ' + due[11:16]
    deadline = (f'<time datetime="{escape(due)}" title="{escape(day)}">{escape(label)}</time>'
                if dated else 'Chưa có hạn')
    status = ' desk-deadline-late' if group == 'overdue' else ' desk-deadline-soon' if group == 'soon' else ''
    pin_label = 'Bỏ ghim' if pinned else 'Ghim'
    pin_action = 'unpin' if pinned else 'pin'
    watching = filters['work'] == 'waiting'
    pin = '' if watching else f"""<form method="post" action="{QUEUE_URL}" class="desk-pin-form">
{hidden('csrf', csrf)}{hidden('target', path)}{''.join(hidden(key, value) for key, value in filters.items() if value)}
<button name="action" value="{pin_action}" title="{pin_label}" aria-label="{pin_label} {escape(title)}">{home_icon("pin")}</button></form>"""
    return f"""<li class="desk-queue-row{' desk-row-pinned' if pinned else ''}" data-deadline="{group}">
<a class="desk-row-link" href="{escape(path)}"><span class="desk-row-details"><small>{escape(MODULES.get(category, 'Nghiệp vụ'))}</small>
<strong>{escape(title)}</strong><span class="desk-row-action">{escape(action)}</span></span>
<span class="desk-row-end"><span class="desk-deadline{status}">{deadline}</span>
<span class="desk-go">{'Theo dõi' if watching else 'Mở xử lý'}{home_icon('arrow-right')}</span></span></a>{pin}</li>"""


def queue_page(entries, today, filters, pinned, csrf, *, has_updates=False, waiting=None):
    current = date.fromisoformat(today)
    period, module, query = (filters[key] for key in ('period', 'module', 'q'))
    work = filters['work']
    watching = work == 'waiting'
    search = search_text(query)
    def matches(entry):
        return ((not module or entry_module(entry[0]) == module)
                and (not search or search in search_text(f'{entry[1]} {entry[2]}')))

    mine = [entry for entry in entries if matches(entry)]
    groups = {'': ('Cần xử lý', mine), 'decisions': ('Cần phê duyệt', decision_entries(mine))}
    if waiting is not None:
        groups['waiting'] = ('Đang chờ', [entry for entry in waiting if matches(entry)])
    elif watching:
        work, watching = '', False
        filters = dict(filters, work='')
    tabs = []
    for key, (label, values) in groups.items():
        selected = ' aria-current="page"' if work == key else ''
        title = f' title="{len(values)} chờ tôi quyết định"' if key == 'decisions' else ''
        url = escape(queue_link(filters, work=key, period='all', page=1))
        tabs.append(f'<a href="{url}#desk-queue"{selected}{title}>{label} <strong>{len(values)}</strong></a>')
    matching = [(path, title, detail, due, entry_module(path), deadline_group(due, current))
                for path, title, detail, due in groups.get(work, ('', ()))[1]]
    if watching:
        pinned = ()
    pinned_order = {target: rank for rank, target in enumerate(pinned)}
    filtered = [row for row in matching if matches_period(row, period, today, pinned_order)]

    def priority(row):
        rank = pinned_order.get(row[0], len(pinned_order))
        if period == 'pinned':
            return (rank,)
        urgency = 0 if row[5] == 'overdue' else 1 if row[5] != 'no-date' and row[3][:10] == today else 2
        return urgency, rank, row[3] or '9999-12-31'

    filtered.sort(key=priority)
    last_page = max(1, (len(filtered) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(filters['page'], last_page)
    filters = dict(filters, page=page)
    module_choices = ''.join(f'<option value="{key}"{" selected" if key == module else ""}>{label}</option>'
                             for key, label in MODULES.items())
    periods = []
    extra_periods = []
    primary_keys = ('all', 'today', 'overdue')
    keys = (*primary_keys, 'pinned', 'soon', 'no-date')
    for key in keys:
        if watching and key == 'pinned':
            continue
        count = sum(matches_period(row, key, today, pinned_order) for row in matching)
        current_flag = ' aria-current="true"' if period == key else ''
        href = escape(queue_link(filters, period=key, page=1))
        if key in primary_keys:
            icon = {'all': 'layers', 'today': 'calendar', 'overdue': 'clock'}[key]
            muted = ' data-empty="true"' if count == 0 else ''
            periods.append(f'<a data-period="{key}"{current_flag}{muted} href="{href}#desk-queue">'
                           f'<span>{home_icon(icon)}{PERIODS[key]}</span><strong>{count}</strong></a>')
        else:
            extra_periods.append(f'<a{current_flag} href="{href}#desk-queue">{PERIODS[key]} <strong>{count}</strong></a>')
    pages = ''
    if last_page > 1:
        parts = [f'<span>Trang {page}/{last_page}</span>']
        for next_page, label in ((page - 1, 'Trang trước'), (page + 1, 'Trang sau')):
            if 1 <= next_page <= last_page:
                url = escape(queue_link(filters, page=next_page))
                parts.append(f'<a href="{url}#desk-queue">{label}</a>')
        pages = f'<nav class="filters" aria-label="Phân trang hàng chờ">{"".join(parts)}</nav>'
    items = [queue_row(row, row[0] in pinned_order, csrf, filters, current)
             for row in filtered[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]]
    empty = ('Chưa có việc chờ phản hồi hoặc phối hợp.' if watching and period == 'all' and not module and not query
             else 'Không tìm thấy việc phù hợp với bộ lọc.' if period != 'all' or module or query or work
             else 'Không còn hồ sơ chờ xử lý. Xem các mục cần cập nhật ở trên.' if has_updates
             else 'Anh/chị đã xử lý hết việc cần làm.')
    result = f'<ul class="desk-queue-list">{"".join(items)}</ul>' if items else f'<p class="desk-empty">{empty}</p>'
    heading = {'decisions': 'Chờ tôi quyết định', 'waiting': 'Chờ phản hồi và phối hợp'}.get(work, 'Hồ sơ cần xử lý')
    hint = ('<p class="desk-wait-hint">Việc đã giao, đã chuyển hoặc đang chờ người phối hợp. '
            'Hạn hiển thị thuộc công việc hoặc người nhận.</p>' if watching else '')
    expanded = ' open' if query or module or period not in primary_keys else ''
    work_field = hidden('work', work) if work else ''
    return f"""<section class="panel desk-queue" aria-labelledby="desk-queue-title" id="desk-queue" tabindex="-1">
<div class="desk-list-heading"><h2 id="desk-queue-title">{home_icon('clipboard')}{heading} <small>({len(filtered)})</small></h2></div>
<nav class="desk-scopes" aria-label="Chọn nhóm công việc">{''.join(tabs)}</nav>{hint}
<div class="desk-filter-bar"><nav class="desk-periods" aria-label="Lọc việc theo hạn">{''.join(periods)}</nav>
<details class="desk-filter"{expanded}><summary aria-label="Bộ lọc">{home_icon("filter")}<span>Bộ lọc</span></summary>
<div class="desk-filter-sheet"><nav class="desk-periods" aria-label="Lọc bổ sung">{''.join(extra_periods)}</nav>
<form class="desk-search" action="{QUEUE_URL}#desk-queue" method="get">{work_field}{hidden('period', period)}
<label>Tìm việc<input type="search" name="q" maxlength="120" value="{escape(query)}" placeholder="Tên hồ sơ"></label>
<label>Phân hệ<select name="module"><option value="">Tất cả</option>{module_choices}</select></label>
<button>Tìm</button></form>
<a href="{escape(queue_link({}, work=filters['work']))}#desk-queue">Xóa bộ lọc</a></div></details></div>
{result}{pages}</section>"""
