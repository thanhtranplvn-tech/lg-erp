from datetime import date
from html import escape

import executive_reports as reports
import training
from auth import DEPARTMENTS, job_title
from daily_queue_views import MODULES, QUEUE_URL, deadline_group, decision_entries, entry_module
from executive_report_views import money
from home_chrome import home_icon
from meetings import MEETING_URL, meeting_rows


WEEKDAYS = ('Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy', 'Chủ nhật')
WORK_ICONS = {
    'quotations': 'file', 'production-plans': 'factory', 'procurement-requests': 'box',
    'leave': 'calendar', 'salary-advances': 'wallet', 'supplier-payments': 'wallet',
    'research-requests': 'flask', 'quality-lots': 'shield', 'meetings': 'calendar', 'training': 'calendar',
}


def heading(title, icon, path='', label='Xem tất cả'):
    link = f'<a href="{escape(path)}">{label}{home_icon("arrow-right", "home-arrow")}</a>' if path else ''
    return f'<div class="home-section-heading"><h2>{home_icon(icon)}{title}</h2>{link}</div>'


def metric(path, label, value, icon, tone='', meta=''):
    if value == 0:
        tone = ''
    note = f'<small>{escape(meta)}</small>' if meta else ''
    return f"""<a class="home-metric" href="{escape(path)}">
<span class="home-metric-head">{home_icon(icon, tone)}{home_icon('arrow-up-right', 'home-arrow')}</span>
<strong>{escape(str(value))}</strong><span class="home-metric-label">{label}</span>{note}</a>"""


def row(path, title, detail, icon, *, status='', tone='', time='', when=''):
    start = (f'<time class="home-time" datetime="{escape(when)}">{escape(time)}</time>' if time
             else home_icon(icon, tone))
    end = f'<span class="home-status {tone}">{escape(status)}</span>' if status else ''
    return f"""<li><a class="home-row" href="{escape(path)}">{start}
<span class="home-row-copy"><strong>{escape(title)}</strong><small>{escape(detail)}</small></span>
{end}{home_icon('arrow-right', 'home-arrow')}</a></li>"""


def listing(rows, empty, empty_class='home-empty'):
    return f'<ul class="home-list">{rows}</ul>' if rows else f'<p class="{empty_class}">{empty}</p>'


def work_rows(entries, day, *, risk=False):
    rows = []
    for path, title, detail, due in entries:
        key = entry_module(path)
        group = deadline_group(due, day)
        due_day = group != 'no-date' and due[:10] == day.isoformat()
        badge = ''
        if group == 'overdue':
            badge = 'Quá hạn'
        elif due_day:
            badge = due[11:16] or 'Hôm nay'
        elif group != 'no-date':
            badge = '/'.join(reversed(due[:10].split('-')))
        tone = 'is-risk' if risk or group == 'overdue' else 'is-warn' if due_day else ''
        label = ' · '.join(filter(None, (MODULES.get(key), detail)))
        rows.append(row(path, title, label, WORK_ICONS.get(key, 'clipboard'), status=badge, tone=tone))
    return ''.join(rows)


def priorities(entries, day, title, url):
    items = listing(work_rows(entries[:4], day), 'Không có hồ sơ hoặc công việc đang chờ bạn xử lý.')
    return f'<section class="home-panel home-priority">{heading(title, "clipboard", url)}{items}</section>'


def alerts(items, links='', *, empty='Chưa có vướng mắc cần xử lý.'):
    listing_html = listing(items, empty)
    more = f'<div class="home-panel-links">{links}</div>' if links else ''
    return (f'<section class="home-panel home-alerts">{heading("Cảnh báo vận hành", "alert")}'
            f'{listing_html}{more}</section>')


def agenda(db, user, now, schedule):
    current = now[:10]
    meetings = meeting_rows(db, user[0], day=current, limit=3)
    sessions = list(training.upcoming_sessions(db, schedule, now, limit=3))
    events = [(item['start'], f'{MEETING_URL}/{item["id"]}', item['title'], item['location'] or 'Lịch họp')
              for item in meetings]
    for item in sessions:
        if item['start'][:10] == current:
            events.append((item['start'], f'{training.URL}/{item["id"]}', item['title'],
                           DEPARTMENTS.get(item['department'], 'Toàn công ty')))
    today_rows = ''.join(row(path, title, detail, 'calendar', time=start[11:16], when=start)
                         for start, path, title, detail in sorted(events)[:3])
    upcoming = ''.join(
        row(f'{training.URL}/{item["id"]}', item['title'], DEPARTMENTS.get(item['department'], 'Toàn công ty'),
            'calendar', time=date.fromisoformat(item['start'][:10]).strftime(
                '%d/%m' if item['start'][:4] == current[:4] else '%d/%m/%Y'), when=item['start'])
        for item in sessions if item['start'][:10] != current
    )
    upcoming_html = f'<h3>Đào tạo sắp tới</h3>{listing(upcoming, "")}' if upcoming else ''
    return f"""<section class="home-panel home-agenda" id="dashboard-training">
{heading('Lịch hôm nay', 'calendar', MEETING_URL, 'Xem lịch')}
<time class="home-agenda-date" datetime="{current}">{day_label(date.fromisoformat(current))}</time>
{listing(today_rows, 'Không có lịch họp hoặc đào tạo hôm nay.', 'dashboard-training-empty')}
{upcoming_html}<div class="home-panel-links"><a href="{training.URL}">Lịch đào tạo</a></div></section>"""


def day_label(day):
    return f'{WEEKDAYS[day.weekday()]}, {day:%d/%m/%Y}'


def layout(title, day, summary, url, metrics, priority, alert_panel, calendar, pipeline, shortcuts, extra='', *,
           has_work=True, board=None, morning=False):
    action = 'Xem việc cần xử lý' if has_work else 'Mở bàn làm việc'
    if not has_work:
        url = QUEUE_URL
    if board and board['count']:
        summary += f' · {board["count"] - board["assigned"]} cảnh báo chưa giao · {board["assigned"]} đã giao'
        if not has_work:
            action, url = 'Xem cảnh báo', '#priority-list'
        columns = f"""<div class="home-metrics" aria-label="Các nhóm cảnh báo ưu tiên">{board['cards']}</div>
<div class="pa-columns">
<div class="pa-column">{priority}{board['panel']}</div>
<div class="pa-column">{board['contacts']}{calendar}</div>
</div><div class="home-metrics pa-other" aria-label="Chỉ số vận hành">{metrics}</div>
<div class="pa-other">{alert_panel}</div>"""
    else:
        if board:
            priority = f'<div class="pa-column home-priority">{priority}{board["panel"]}</div>'
        columns = f'{priority}<div class="home-metrics" aria-label="Việc và chỉ số ưu tiên">{metrics}</div>{alert_panel}{calendar}'
    brief = ('<a class="home-brief" href="/module/reports?section=morning">Bản tin sáng →</a>' if morning else '')
    return f"""<div class="home-page">
<header class="home-hero"><div><div class="home-date">{home_icon('calendar')}
<time datetime="{day}">{day_label(day)}</time>{brief}</div>
<h1>{title}</h1><p>{summary}</p></div>
<a class="home-cta" href="{escape(url)}">{action}{home_icon('arrow-right')}</a></header>
{columns}{pipeline}
<section class="home-secondary home-panel">{heading('Lối tắt', 'layers')}
<div class="home-shortcuts">{shortcuts}{extra}</div>
<div class="home-panel-links"><a href="/?view=phong-ban#operations-list">Xem hồ sơ vận hành theo phòng</a></div></section>
</div>"""


def executive_home(db, allowed, sections, entries, day, calendar, pipeline, shortcuts, *, board=None, morning=False):
    current = day.isoformat()
    decisions = decision_entries(entries)
    production = 'production' in sections
    quality = 'quality' in sections
    finance = 'finance' in sections
    risks = sorted((item for item in reports.plan_entries(db, current) if 'risk' in item.groups),
                   key=lambda item: (item.day or '9999-12-31', item.title)) if production else []
    quality_rows = list(reports.quality_entries(db, allowed, current)) if quality else []
    holds = [item for item in quality_rows if 'hold' in item.groups]
    cash = [item for item in reports.finance_entries(db, current) if 'due' in item.groups] if finance else []
    queue = f'{QUEUE_URL}?work=decisions#desk-queue'
    metrics = metric(queue, 'Hồ sơ chờ duyệt', len(decisions), 'clipboard')
    if production:
        metrics += metric(reports.link('production', state='risk'), 'Kế hoạch có nguy cơ trễ', len(risks), 'truck', 'is-warn')
    if quality:
        metrics += metric(reports.link('quality', state='hold'), 'Lô cần xử lý chất lượng', len(holds), 'shield', 'is-risk')
    if finance:
        metrics += metric(reports.link('finance', state='due'), 'Thanh toán NCC đến hạn',
                          money(sum(item.amount for item in cash)), 'wallet', meta=f'{len(cash)} phiếu trong 7 ngày hoặc đã quá hạn')
    attention = ''.join(
        row(item.href, item.title, ' · '.join(filter(None, (item.origin, item.detail))),
            'shield' if 'hold' in item.groups else 'truck', status=item.status,
            tone='is-risk' if 'hold' in item.groups or item.status == 'Trễ hạn giao' else 'is-warn')
        for item in [*risks[:3], *holds[:2]]
    )
    attention_links = ''.join(
        f'<a href="{escape(reports.link(section, state=state))}">{label}</a>'
        for enabled, section, state, label in ((production, 'production', 'risk', 'Kế hoạch giao'),
                                               (quality, 'quality', 'hold', 'Lô cần xử lý')) if enabled
    )
    report_link = f'<a class="dashboard-plan-link" href="{escape(reports.link(sections[0]))}"><strong>{reports.TITLE}</strong></a>'
    if any('stock' in item.groups for item in quality_rows):
        report_link += (f'<a class="dashboard-plan-link" href="{escape(reports.link("quality", state="stock"))}">'
                        '<strong>Cảnh báo tồn sản phẩm Life Gift</strong></a>')
    today_total = sum((item[3] or '')[:10] == current for item in decisions)
    summary = f'{len(decisions)} hồ sơ chờ duyệt · {today_total} hồ sơ đến hạn hôm nay'
    return layout('Tổng quan điều hành', day, summary, queue, metrics,
                  priorities(decisions, day, 'Chờ tôi quyết định', queue),
                  alerts(attention, attention_links, empty='Chưa có cảnh báo bổ sung về kế hoạch hoặc chất lượng.'),
                  calendar, pipeline, shortcuts, report_link,
                  has_work=bool(decisions), board=board, morning=morning)


def personal_home(user, entries, day, calendar, pipeline, shortcuts, risks, quality_risks):
    lead = job_title(user).startswith(('truong phong', 'pho phong', 'giam doc'))
    title = 'Tổng quan phòng' if lead else 'Việc của tôi'
    current = day.isoformat()
    available_today = sum((item[3] or '')[:10] == current for item in entries)
    periods = [deadline_group(item[3], day) for item in entries]
    metrics = ''.join(
        metric(f'{QUEUE_URL}?period={key}#desk-queue', label, number, icon, tone)
        for key, label, number, icon, tone in (
            ('all', 'Chờ tôi xử lý', len(entries), 'clipboard', ''),
            ('today', 'Đến hạn hôm nay', available_today, 'calendar', 'is-warn'),
            ('overdue', 'Việc quá hạn', periods.count('overdue'), 'clock', 'is-risk'),
            ('soon', 'Đến hạn trong 7 ngày', periods.count('soon'), 'calendar', ''),
        )
    )
    attention = work_rows([*risks[:3], *quality_risks[:2]], day, risk=True)
    summary = f'{len(entries)} việc cần xử lý · {available_today} việc đến hạn hôm nay'
    queue = f'{QUEUE_URL}#desk-queue'
    return layout(title, day, summary, queue, metrics,
                  priorities(entries, day, 'Việc ưu tiên', queue), alerts(attention), calendar, pipeline, shortcuts,
                  has_work=bool(entries))
