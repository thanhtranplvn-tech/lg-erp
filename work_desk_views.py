from datetime import date
from html import escape

from auth import DEPARTMENTS
from community_chat import CHAT_URL
from daily_queue_views import QUEUE_URL, hidden, queue_link, queue_page
from document_submissions import URL as SUBMISSION_URL
from home_chrome import home_icon
from meetings import MEETING_URL
from personal_plans import PATH as PERSONAL_PLAN_URL
from procurement_requests import URL as PROCUREMENT_URL
from quality_incidents import URL as INCIDENT_URL
from training import URL as TRAINING_URL


WEEKDAYS = ('Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy', 'Chủ nhật')


def date_label(value):
    return '/'.join(reversed(value[:10].split('-')))


def desk_profile(user, today, avatar, commands):
    display_name = user[3] or user[0]
    initials = ''.join(word[0] for word in display_name.split()[-2:]).upper()
    face = '<img src="/account/avatar" width="56" height="56" alt="">' if avatar else escape(initials)
    department = DEPARTMENTS.get(user[4], '')
    heading = f'{WEEKDAYS[date.fromisoformat(today).weekday()]} · {date_label(today)}'
    return f"""<header class="desk-hero">
<span class="desk-avatar" aria-hidden="true">{face}</span>
<div class="desk-hero-text"><h1>Bàn làm việc</h1>
<p><strong>{escape(display_name)}</strong>{f' · {escape(department)}' if department else ''}
 · <time datetime="{today}">{heading}</time></p></div>{commands}
</header>"""


def desk_shortcuts(filters, *, can_assign, has_tasks, unread, team_board):
    quick = escape(queue_link(filters, new=1)) + '#desk-quick'
    primary_url = '/workplace#assign-task' if can_assign else quick
    main_label = ('Giao việc' if can_assign else
                  '<span class="desk-full-label">Ghi việc cá nhân</span><span class="desk-short-label">Ghi việc</span>')
    badge = (f'<small aria-label="{unread} cuộc trò chuyện chưa đọc">{min(unread, 99)}{"+" if unread > 99 else ""}</small>'
             if unread else '')
    secondary = (f'<a href="{SUBMISSION_URL}">Trình hồ sơ</a><a href="#desk-agenda">Lịch sắp tới</a>'
                 f'<a href="{PROCUREMENT_URL}">Đề xuất mua/sửa</a>'
                 f'<a href="{INCIDENT_URL}">Sự cố và khiếu nại</a>')
    if has_tasks:
        secondary = '<a href="/workplace/sent?status=waiting">Chờ phản hồi</a>' + secondary
        if can_assign:
            secondary = '<a href="/workplace/mine">Việc được giao</a>' + secondary
        else:
            secondary = '<a href="/workplace#assign-task">Chuyển việc cho phòng</a>' + secondary
    if team_board:
        secondary = '<a href="/workplace?team=own">Việc của phòng</a>' + secondary
    personal = f'<a href="{quick}">Ghi việc cá nhân</a>' if can_assign else ''
    if has_tasks and not can_assign:
        secondary = '<a href="/workplace/mine">Việc được giao</a>' + secondary
    return f"""<nav class="desk-command" aria-label="Thao tác trên bàn làm việc">
<a class="desk-action desk-action-primary" href="{primary_url}">{home_icon("plus")}{main_label}</a>
<a class="desk-action" href="{CHAT_URL}">{home_icon("chat")}Tin nhắn{badge}</a>
<details class="desk-more"><summary class="desk-action" aria-label="Thêm thao tác">{home_icon("more")}<span class="desk-full-label">Thêm</span></summary>
<div class="desk-shortcuts">{personal}<a href="{MEETING_URL}/new">Tạo lịch họp</a>{secondary}</div></details></nav>"""


def quick_plan_form(csrf, filters, today, draft, error):
    fields = ''.join(hidden(key, value) for key, value in filters.items() if value)
    alert = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    cancel = escape(queue_link(filters))
    return f"""<section class="panel desk-quick" id="desk-quick" aria-labelledby="desk-quick-title">
<div class="panel-heading"><h2 id="desk-quick-title">Ghi việc cá nhân</h2><a href="{cancel}">Đóng</a></div>
{alert}<form method="post" action="{QUEUE_URL}" class="desk-quick-form">
{hidden('csrf', csrf)}{fields}{hidden('action', 'quick_plan')}
<label>Việc cần làm<input name="title" maxlength="180" value="{escape(draft.get('title', '')[:180])}" required></label>
<label>Hạn hoàn thành<input type="date" name="due" min="{today}" value="{escape(draft.get('due') or today)}"></label>
<label class="desk-quick-note">Ghi chú<textarea name="description" rows="2" maxlength="2000">{escape(draft.get('description', '')[:2000])}</textarea></label>
<button>Lưu việc</button></form></section>"""


def agenda_panel(items, today):
    rows = ''.join(
        f'<li><a href="{escape(href)}"><time datetime="{escape(start)}">'
        f'<strong>{escape(start[11:16])}</strong><small>{"Hôm nay" if start[:10] == today else escape(date_label(start))}</small></time>'
        f'<span><strong>{escape(title)}</strong><small>{escape(kind)}'
        f'{f" · {escape(location)}" if location else ""}</small></span></a></li>'
        for start, href, title, kind, location in items
    )
    listing = f'<ul class="desk-agenda">{rows}</ul>' if rows else '<p class="desk-empty">Chưa có lịch trong 7 ngày tới.</p>'
    return f"""<section class="panel desk-side-panel" id="desk-agenda" aria-labelledby="desk-agenda-title">
<div class="panel-heading"><h2 id="desk-agenda-title">Lịch sắp tới</h2><a href="{MEETING_URL}">Lịch của tôi</a></div>
{listing}<div class="desk-side-links"><a href="{TRAINING_URL}">Lịch đào tạo</a></div></section>"""


def plan_panel(plans, actor, csrf, today, filters, recent):
    rows = []
    for identity, title, due, owner, name, progress in plans:
        done = ''
        if owner == actor:
            done = f"""<form method="post" action="{QUEUE_URL}" class="desk-personal-done">
{hidden('csrf', csrf)}{hidden('plan', identity)}{''.join(hidden(key, value) for key, value in filters.items() if value)}
<button name="action" value="complete_plan" aria-label="Hoàn thành {escape(title)}">Hoàn thành</button></form>"""
        deadline = 'Hôm nay' if due == today else date_label(due)
        detail = f'{deadline} · {progress}%' + (f' · {name}' if owner != actor else '')
        badge = '<small class="desk-saved">Đã lưu</small>' if identity == recent and owner == actor else ''
        rows.append(f"""<li><a href="{PERSONAL_PLAN_URL}#personal-plan-{identity}"><strong>{escape(title)}</strong>
<small>{escape(detail)}</small>{badge}</a>{done}</li>""")
    listing = f'<ul class="desk-personal-list">{"".join(rows)}</ul>' if rows else '<p class="desk-empty">Chưa có việc cá nhân đang thực hiện.</p>'
    return f"""<section class="panel desk-side-panel" id="desk-personal" aria-labelledby="desk-personal-title">
<div class="panel-heading"><h2 id="desk-personal-title">Việc cá nhân</h2><a href="{PERSONAL_PLAN_URL}">Kế hoạch của tôi</a></div>{listing}</section>"""


def desk_page(user, csrf, today, filters, entries, pinned, plans, agenda, *, avatar=False, can_assign=False,
              has_tasks=False, unread=0, draft=None, error='', quick=False, recent=None, team_board=False):
    form = quick_plan_form(csrf, filters, today, draft or {}, error) if quick else ''
    notice = f'<p role="alert" class="alert">{escape(error)}</p>' if error and not quick else ''
    commands = desk_shortcuts(filters, can_assign=can_assign, has_tasks=has_tasks, unread=unread, team_board=team_board)
    next_today = next((item for item in agenda if item[0][:10] == today), None)
    reminder = ''
    if next_today:
        start, href, title, _, _ = next_today
        reminder = (f'<a class="desk-today-meeting" href="{escape(href)}">{home_icon("calendar")}'
                    f'<time datetime="{escape(start)}">Hôm nay · {escape(start[11:16])}</time>'
                    f'<strong>{escape(title)}</strong></a>')
    return f"""<div class="work-desk">
{desk_profile(user, today, avatar, commands)}{reminder}
{notice}{form}
<div class="desk-layout">
{queue_page(entries, today, filters, pinned, csrf)}
<aside class="desk-side" aria-label="Lịch và việc cá nhân">
{agenda_panel(agenda, today)}
{plan_panel(plans, user[0], csrf, today, filters, recent)}
</aside></div></div>"""
