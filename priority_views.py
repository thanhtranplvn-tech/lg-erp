from decimal import Decimal
from html import escape as e
from urllib.parse import urlencode

import priority_alerts as alerts
from auth import DEPARTMENTS
from home_chrome import home_icon
from workplace import TASK_STATES


PAGE_SIZE = 6


def link(group='', view='', page=1):
    query = dict(priority=group, assigned=view, batch=page if page > 1 else '')
    return '/?' + e(urlencode({k: v for k, v in query.items() if v})) + '#priority-list'


def total(items):
    if not items:
        return '0'
    units = {r['unit'].strip().casefold() for r in items}
    if len(units) != 1 or '' in units:
        return f'{len(items)} cảnh báo'
    amount = sum(Decimal(r['amount']) for r in items)
    if units == {'đ'} and amount and amount % 1_000_000 == 0:
        return f'{amount // 1_000_000:,} triệu đ'.replace(',', '.')
    whole, _, fraction = format(amount, ',f').partition('.')
    fraction = fraction.rstrip('0')
    number = whole.replace(',', '.') + (',' + fraction if fraction else '')
    return f"{number} {items[0]['unit']}"


def options(people, team):
    return ''.join(f'<option value="{e(username)}">{e(name)} ({e(username)})</option>'
                   for username, name in people.get(team, {}).items())


def form(group, item, previous, people, scope, csrf, day):
    if people is None:
        return ''
    people, partners = people
    if not people.get(group.lead):
        return '<p>Phòng phụ trách chưa có người nhận việc có quyền xem hồ sơ nguồn.</p>'
    staff = ''
    if scope in ('*', group.lead):
        staff = (f'<label>Người phụ trách<select name="assignee"><option value="">Giao phòng tiếp nhận</option>'
                 f'{options(people, group.lead)}</select></label>')
        if scope == '*' and partners.get(group.partner):
            staff += (f'<label>Phối hợp · {e(DEPARTMENTS[group.partner])}<select name="partner">'
                      f'<option value="">Không chọn</option>{options(partners, group.partner)}</select></label>'
                      '<small>Để thêm người phối hợp, chọn người phụ trách chính.</small>')
    label = 'Giao kiểm tra lại' if previous else 'Giao kiểm tra'
    return f"""<form method="post" action="{alerts.ASSIGN_URL}" class="pa-form">
<input type="hidden" name="csrf" value="{e(csrf)}">
<input type="hidden" name="group" value="{group.code}">
<input type="hidden" name="alert" value="{e(item['key'])}">
<input type="hidden" name="basis" value="{alerts.basis(item)}">
<input type="hidden" name="previous" value="{previous}">
<h3>Giao cho {e(DEPARTMENTS[group.lead])}</h3>
{staff}<label>Hạn phản hồi lần đầu (nếu có)<input type="date" name="response_due" min="{day}"></label>
<label>Hạn xử lý<input type="date" name="due" value="{day}" min="{day}" required></label>
<button type="submit">{home_icon('send')}{label}</button>
<small>Tạo việc trên Bàn làm việc. Hồ sơ nguồn giữ nguyên trạng thái.</small></form>"""


def alert_row(group, item, task, people, scope, csrf, day):
    active = task.get('active')
    tone = '' if active else 'is-risk' if group in (alerts.DELIVERY, alerts.SOURCE) else 'is-warn'
    state = 'Đã giao' if active else group.status
    source = f'<a href="{e(item["href"])}">Mở hồ sơ nguồn {home_icon("arrow-up-right")}</a>'
    if group == alerts.SOURCE:
        source += '<a href="/factory-controls?tab=suppliers">Xem sổ nhà cung cấp</a>'
    tracking = ''
    if task and not task['removed'] and people is not None:
        owner = task['owner'] or DEPARTMENTS[task['team']]
        status = TASK_STATES[task['state']]
        notice = ''
        if task['basis'] != alerts.basis(item):
            notice = '<p>Căn cứ đã thay đổi từ lúc giao. Kiểm tra lại hồ sơ nguồn.</p>'
        elif not active:
            notice = '<p>Việc trước đã kết thúc. Hồ sơ nguồn vẫn còn cảnh báo.</p>'
        tracking = (f'<div class="pa-tracking"><a href="/workplace/{task["id"]}">Công việc #{task["id"]} · {status}</a>'
                    f'<p>{e(owner)} · Hạn {e("/".join(reversed(task["due"].split("-"))))}</p>{notice}</div>')
    assignment = '' if active else form(group, item, task.get('id', 0), people, scope, csrf, day)
    return f"""<details class="pa-item">
<summary class="home-row">{home_icon(group.icon, tone)}
<span class="home-row-copy"><strong>{e(item['title'])}</strong><small>{e(item['meta'])}</small></span>
<span class="home-status {tone}">{state}</span>{home_icon('arrow-right','home-arrow')}</summary>
<div class="pa-body">
<h3>{group.label}</h3><strong>{e(item['title'])}</strong><p>{e(item['meta'])}</p><p>{e(item['detail'])}</p>
<div class="pa-advice"><strong>{e(DEPARTMENTS[group.lead])}</strong>
<p>{group.action}</p><p>{group.outcome}</p></div>
<div class="pa-links">{source}</div>{tracking}{assignment}</div></details>"""


def board(db, user, allowed_modules, scope, csrf, day, query):
    allowed = allowed_modules(user)
    groups = alerts.groups_for(user, allowed)
    if not groups:
        return None
    sources = {g: list(g.source(db)) for g in groups}
    count = sum(map(len, sources.values()))
    if not count:
        titles = ' · '.join(g.label for g in groups)
        return dict(count=0, panel=f'<section class="home-panel pa-clear" id="priority-list"><h2>{home_icon("shield")}Cảnh báo ưu tiên</h2>'
                    f'<p>Chưa có cảnh báo trong {len(groups)} nhóm được xem.</p><small>{titles}</small></section>')
    tasks = alerts.last_tasks(db)
    people = alerts.recipients(db, user[0], allowed_modules) if 'tasks' in allowed else None
    selected = next((g for g in groups if g.code == query.get('priority', [''])[0]), None)
    view = query.get('assigned', [''])[0]
    tabs = {'': 'Tất cả', 'no': 'Chưa giao', 'yes': 'Đã giao'}
    if view not in tabs:
        view = ''
    cards, teams, matches = [], [], []
    assigned = 0
    for group, items in sources.items():
        active = sum(bool(tasks.get(item['key'], {}).get('active')) for item in items)
        assigned += active
        tone = ('is-risk' if group in (alerts.DELIVERY, alerts.SOURCE) else 'is-warn') if items else ''
        current = ' aria-current="true"' if group == selected else ''
        target = link(group.code)
        cards.append(f'<a class="home-metric" href="{target}"{current}>'
                     f'<span class="home-metric-head">{home_icon(group.icon,tone)}{home_icon("arrow-up-right","home-arrow")}</span>'
                     f'<strong>{e(total(items))}</strong><span class="home-metric-label">{group.label}</span></a>')
        if items:
            teams.append(f'<li><a class="home-row" href="{target}">{home_icon(group.icon)}<span class="home-row-copy">'
                         f'<strong>{e(DEPARTMENTS[group.lead])}</strong><small>{group.label} · Đã giao {active}/{len(items)}</small>'
                         f'</span>{home_icon("arrow-right","home-arrow")}</a></li>')
        if selected and selected != group:
            continue
        for item in items:
            task = tasks.get(item['key'], {})
            if not view or (view == 'yes') == bool(task.get('active')):
                matches.append((group, item, task))
    selected_code = selected.code if selected else ''
    nav = ''
    for key, label in tabs.items():
        current = ' aria-current="true"' if key == view else ''
        nav += f'<a href="{link(selected_code,key)}"{current}>{label}</a>'
    if selected:
        nav += f'<a href="{link()}">Bỏ lọc</a>'
    pages = max(1, (len(matches) + PAGE_SIZE - 1) // PAGE_SIZE)
    raw = query.get('batch', [''])[0]
    page = min(pages, max(1, int(raw))) if raw.isdecimal() and len(raw) < 8 else 1
    rows = ''.join(alert_row(g, item, task, people, scope, csrf, day)
                   for g, item, task in matches[(page-1)*PAGE_SIZE:page*PAGE_SIZE])
    paging = ''
    if pages > 1:
        before = f'<a href="{link(selected_code,view,page-1)}">Trang trước</a>' if page > 1 else ''
        after = f'<a href="{link(selected_code,view,page+1)}">Trang sau</a>' if page < pages else ''
        paging = f'<div class="home-panel-links">{before}<span>Trang {page}/{pages}</span>{after}</div>'
    title = selected.label if selected else 'Cảnh báo ưu tiên'
    panel = f"""<section class="home-panel pa-list" id="priority-list" tabindex="-1">
<div class="home-section-heading"><h2>{home_icon("alert")}{title}</h2><span>{len(matches)} việc</span></div>
<div class="pa-tabs" role="group" aria-label="Lọc theo tình trạng giao việc">{nav}</div>
{rows or '<p class="home-empty">Không có cảnh báo trong bộ lọc này.</p>'}{paging}
</section><script src="/priority-alerts.js" defer></script>"""
    contacts = ('<section class="home-panel pa-contacts"><div class="home-section-heading">'
                f'<h2>{home_icon("users")}Đầu mối xử lý</h2></div><ul class="home-list">{"".join(teams)}</ul></section>')
    return dict(count=count, panel=panel, contacts=contacts, cards=''.join(cards), assigned=assigned)
