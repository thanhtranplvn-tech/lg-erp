from datetime import date, datetime, timedelta
from html import escape
from urllib.parse import urlencode


QUEUE_URL = '/workplace/queue'
PAGE_SIZE = 25
PERIODS = {'all': 'Tất cả việc cần xử lý', 'overdue': 'Đã quá hạn hồ sơ',
           'soon': 'Đến hạn trong 7 ngày', 'no-date': 'Chưa có hạn'}
MODULES = {
    'quotations': 'Báo giá', 'production-plans': 'Kế hoạch sản xuất', 'procurement-requests': 'Đề xuất mua/sửa',
    'leave': 'Nghỉ phép', 'salary-advances': 'Ứng lương', 'design': 'Thiết kế',
    'workplace': 'Bàn làm việc', 'personal-plans': 'Kế hoạch cá nhân', 'supplier-payments': 'Thanh toán NCC',
    'research-requests': 'Yêu cầu nghiên cứu', 'manufacturing-orders': 'Lệnh sản xuất', 'training': 'Lịch đào tạo',
    'meetings': 'Lịch họp', 'quality-lots': 'Chất lượng theo lô',
}


def entry_module(path):
    parts = path.lstrip('/').split('#', 1)[0].split('/')
    if parts[0] == 'records' and parts[1:2] == ['design']:
        return 'design'
    if parts[0] == 'records' and parts[1:2] and parts[1] in ('research-requests', 'manufacturing-orders', 'training', 'quality-lots'):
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
    cards = ''.join(f'<a class="decision-card{" decision-overdue" if key == "overdue" else ""}" '
                    f'href="{QUEUE_URL}?period={key}"><span>{label}</span><strong>{count}</strong></a>'
                    for key, label, count in metrics)
    return f'<div class="decision-grid dashboard-kpis daily-queue-summary" aria-label="Chờ tôi xử lý">{cards}</div>'


def decision_entries(entries):
    return [item for item in entries if any(part.startswith(('Duyệt', 'Phê duyệt')) for part in item[2].split(' · '))]


def queue_page(entries, today, query):
    current = date.fromisoformat(today)
    period = query.get('period', ['all'])[0]
    module = query.get('module', [''])[0]
    decisions = query.get('work') == ['decisions']
    work = 'decisions' if decisions else ''
    if decisions:
        entries = decision_entries(entries)
    if period not in PERIODS:
        period = 'all'
    if module not in MODULES:
        module = ''
    rows = [(path, title, detail, due, entry_module(path), deadline_group(due, current))
            for path, title, detail, due in entries]
    filtered = [row for row in rows if (not module or row[4] == module) and (period == 'all' or row[5] == period)]
    requested_page = query.get('page', ['1'])[0]
    page = max(1, int(requested_page)) if requested_page.isascii() and requested_page.isdigit() and len(requested_page) <= 6 else 1
    last_page = max(1, (len(filtered) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, last_page)
    period_choices = ''.join(f'<option value="{key}"{" selected" if key == period else ""}>{label}</option>'
                             for key, label in PERIODS.items())
    module_choices = ''.join(f'<option value="{key}"{" selected" if key == module else ""}>{label}</option>'
                             for key, label in MODULES.items())
    items = []
    for path, title, action, due, category, group in filtered[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]:
        dated = group != 'no-date'
        day = '/'.join(reversed(due[:10].split('-'))) if dated else ''
        label = f'{due[11:16]} · {day}' if dated and 'T' in due else day
        date_text = f'<time datetime="{escape(due)}">{label}</time>' if dated else 'Chưa có hạn'
        tone = ' queue-overdue' if group == 'overdue' else ''
        deadline = ('Quá hạn · ' if group == 'overdue' else 'Hạn hồ sơ · ' if dated else '') + date_text
        items.append(f'''<li><a class="priority-item" href="{escape(path)}">
<span><strong>{escape(title)}</strong><small>{escape(MODULES.get(category, "Nghiệp vụ"))} · {escape(action)}</small></span>
<small class="queue-deadline{tone}">{deadline}</small></a></li>''')
    pages = ''
    if last_page > 1:
        parts = [f'<span>Trang {page}/{last_page}</span>']
        for next_page, label in ((page - 1, 'Trang trước'), (page + 1, 'Trang sau')):
            if 1 <= next_page <= last_page:
                url = escape(QUEUE_URL + '?' + urlencode(dict(period=period, module=module, page=next_page, work=work)))
                parts.append(f'<a href="{url}">{label}</a>')
        pages = f'<nav class="filters" aria-label="Phân trang hàng chờ">{"".join(parts)}</nav>'
    result = f'<ul class="dashboard-priority">{"".join(items)}</ul>' if items else '<p>Không có hồ sơ cần xử lý theo bộ lọc này.</p>'
    heading = '<p>Chờ tôi quyết định · <a href="/workplace/queue">Xem mọi việc liên quan</a></p>' if decisions else ''
    work_field = '<input type="hidden" name="work" value="decisions">' if decisions else ''
    return f'''<header class="page-intro"><h1>Bàn làm việc</h1>{heading}</header>
<section class="panel"><form class="operations-filter" action="{QUEUE_URL}" method="get">
{work_field}
<label>Hạn hồ sơ<select name="period">{period_choices}</select></label>
<label>Phân hệ<select name="module"><option value="">Tất cả phân hệ</option>{module_choices}</select></label>
<button>Lọc</button></form></section>
<section class="panel"><h2>Hồ sơ cần xử lý <small>({len(filtered)})</small></h2>{result}{pages}</section>'''
