from datetime import date
from html import escape

from community_chat import CHAT_URL
from auth import is_ceo
import ceo_brief
import executive_reports
from sales_followup import URL as FOLLOWUP_URL
from daily_queue_views import QUEUE_URL, hidden, queue_link, queue_page
from document_submissions import URL as SUBMISSION_URL
from home_chrome import home_icon
from legal_documents import LEGAL_URL
from meetings import MEETING_URL
from personal_plans import PATH as PERSONAL_PLAN_URL
from procurement_requests import URL as PROCUREMENT_URL
from quality_incidents import URL as INCIDENT_URL
from training import URL as TRAINING_URL


WEEKDAYS = ('Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy', 'Chủ nhật')


def date_label(value):
    return '/'.join(reversed(value[:10].split('-')))


def desk_header(today, filters, csrf, avatar, *, name, can_assign, has_tasks, unread, brief=''):
    quick = escape(queue_link(filters, new=1)) + '#desk-quick'
    assignment = ''
    if has_tasks:
        label = 'Giao việc' if can_assign else 'Chuyển việc cho phòng'
        assignment = f'<a href="/workplace#assign-task">{label}</a>'
    badge = (f'<small aria-label="{unread} cuộc trò chuyện chưa đọc">{min(unread, 99)}{"+" if unread > 99 else ""}</small>'
             if unread else '')
    weekday = WEEKDAYS[date.fromisoformat(today).weekday()]
    choices = ''.join(f'<button name="avatar" value="{value}" aria-pressed="{str(avatar == value).lower()}">'
                      f'<span class="desk-portrait" aria-hidden="true"></span>{label}</button>'
                      for value, label in (('man', 'Nam'), ('woman', 'Nữ')))
    context = ''.join(hidden(k, v) for k, v in filters.items() if v)
    return f"""<header class="order-banner desk-hero" data-avatar="{avatar}"><div class="desk-console"><div class="desk-hero-text"><h1>Chào {escape(name)}</h1>
<time datetime="{today}">{home_icon("calendar")}<span><span class="desk-weekday">{weekday} · </span>{date_label(today)}</span></time></div>
<div class="desk-command" role="group" aria-label="Thao tác trên bàn làm việc">{brief}
<a class="desk-action" href="{CHAT_URL}">{home_icon("chat")}Tin nhắn{badge}</a>
<details class="desk-more"><summary class="desk-action desk-action-primary">{home_icon("plus")}Tạo mới</summary>
<div class="desk-shortcuts"><a href="{quick}">Ghi việc cá nhân</a>{assignment}<a href="{MEETING_URL}/new">Tạo lịch họp</a></div></details></div>
<nav class="desk-dock" aria-label="Màn hình bàn làm việc">
<a href="#desk-queue" title="Hồ sơ cần xử lý">{home_icon("clipboard")}Hồ sơ</a><a href="#desk-agenda" title="Lịch họp và đào tạo trong 7 ngày tới">{home_icon("calendar")}Lịch</a>
<a href="#desk-tools" title="Nghiệp vụ và tra cứu">{home_icon("menu")}Nghiệp vụ</a>
<a href="#desk-personal" title="Việc cá nhân">{home_icon("user")}Cá nhân</a></nav></div>
<div class="desk-station">
<button type="button" class="desk-avatar-toggle" popovertarget="desk-avatar-choice"
        aria-label="Đổi nhân vật" title="Đổi nhân vật"><span class="desk-portrait" aria-hidden="true"></span>{home_icon("user-edit")}</button>
<form id="desk-avatar-choice" class="desk-avatar-choice" popover="auto" method="post" action="{QUEUE_URL}" aria-label="Chọn nhân vật">
{hidden('csrf', csrf)}{hidden('action', 'set_avatar')}{context}{choices}</form>
<div class="desk-motto"><span>Life Gift Việt Nam</span><strong>Cùng nhau phát triển</strong></div>
</div></header>"""


def task_navigation(has_tasks, team_board, has_care, *, morning=False):
    links = []
    if morning:
        links.append(f'<a href="/module/reports?section=morning">{home_icon("calendar")}Bản tin sáng</a>')
    if has_tasks:
        links.extend([f'<a href="/workplace/mine">{home_icon("clipboard")}Việc được giao</a>',
                      f'<a href="/workplace/sent?status=waiting">{home_icon("clock")}Việc tôi giao · Chờ tiếp nhận</a>'])
    if team_board:
        links.append(f'<a href="/workplace?team=own">{home_icon("users")}Việc của phòng</a>')
    if has_care:
        links.extend([f'<a href="{FOLLOWUP_URL}?tab=due">{home_icon("briefcase")}Theo dõi sau báo giá</a>',
                      f'<a href="#desk-care">{home_icon("calendar")}Lịch hẹn khách</a>'])
    return '<nav class="desk-task-nav" aria-label="Theo dõi công việc">' + ''.join(links) + '</nav>' if links else ''


def tools_panel(has_library, ask):
    links = [(SUBMISSION_URL,'file','Trình hồ sơ'), (PROCUREMENT_URL,'box','Đề xuất mua sắm/sửa chữa'),
             (INCIDENT_URL,'alert','Sự cố và khiếu nại')]
    if has_library:
        links.append((LEGAL_URL,'layers','Thư viện hồ sơ doanh nghiệp'))
    items = ''.join(f'<a href="{url}">{home_icon(icon)}<span>{label}</span></a>' for url,icon,label in links)
    return f"""<section class="panel desk-tools" id="desk-tools" tabindex="-1" aria-labelledby="desk-tools-title">
<h2 id="desk-tools-title">{home_icon('menu')}Nghiệp vụ và tra cứu</h2>{ask}<nav aria-label="Nghiệp vụ và tra cứu">{items}</nav></section>"""


def ready_lot_review(gaps):
    if not gaps:
        return ''
    count = sum(total for _, total in gaps)
    links = ''.join(f'<a href="/crm#customer-{key}">KH-{key:06d} · {total} lô{home_icon("arrow-right")}</a>'
                    for key, total in gaps)
    return f"""<details class="panel desk-review"><summary>{count} lô cần kiểm tra người phụ trách CRM</summary>
<p>Lô đã được QA duyệt xuất xưởng. Kiểm tra phân công khách hàng và quyền giao hàng của nhân viên Kinh doanh.</p>
<nav aria-label="Khách hàng cần kiểm tra phân công">{links}</nav></details>"""


def oversight_panel(user, has_tasks, reports):
    links = []
    if is_ceo(user) and has_tasks:
        links.extend((ceo_brief.link('tasks', key, anchor='#brief-rows'), label)
                     for key, label in (('late', 'Việc quá hạn xử lý'), ('cooperation', 'Việc chờ phối hợp')))
    for section, state, label in (('production', 'risk', 'Nguy cơ trễ sản xuất'),
                                  ('quality', 'hold', 'Lô cần rà soát chất lượng')):
        if section in reports:
            links.append((escape(executive_reports.link(section, state=state)), label))
    if not links:
        return ''
    items = ''.join(f'<a href="{href}">{label}{home_icon("arrow-right")}</a>' for href, label in links)
    return (f'<section class="panel desk-review"><h2>{home_icon("alert")}Rà soát điều hành</h2>'
            f'<nav aria-label="Rà soát điều hành">{items}</nav></section>')


def quick_plan_form(csrf, filters, today, draft, error):
    fields = ''.join(hidden(key, value) for key, value in filters.items() if value)
    alert = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    cancel = escape(queue_link(filters))
    return f"""<section class="panel desk-quick" id="desk-quick" tabindex="-1" aria-labelledby="desk-quick-title">
<div class="panel-heading"><h2 id="desk-quick-title">{home_icon('plus')}Ghi việc cá nhân</h2><a href="{cancel}">Đóng</a></div>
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
    return f"""<section class="panel desk-side-panel" id="desk-agenda" tabindex="-1" aria-labelledby="desk-agenda-title">
<div class="panel-heading"><h2 id="desk-agenda-title">{home_icon('calendar')}Lịch sắp tới</h2><a href="{MEETING_URL}">Lịch của tôi</a></div>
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
    return f"""<section class="panel desk-side-panel" id="desk-personal" tabindex="-1" aria-labelledby="desk-personal-title">
<div class="panel-heading"><h2 id="desk-personal-title">{home_icon('user')}Việc cá nhân</h2><a href="{PERSONAL_PLAN_URL}">Kế hoạch của tôi</a></div>{listing}</section>"""


def desk_page(user, csrf, today, filters, entries, pinned, plans, agenda, *, has_library=False, can_assign=False, has_assistant=False,
              has_tasks=False, unread=0, draft=None, error='', quick=False, recent=None, team_board=False, care_panel='', avatar='man', trend='', reward_panel='',
              updates='', brief='', reports=(), waiting=None):
    form = quick_plan_form(csrf, filters, today, draft or {}, error) if quick else ''
    notice = f'<p role="alert" class="alert">{escape(error)}</p>' if error and not quick else ''
    header = desk_header(today, filters, csrf, avatar, name=user[3] or user[0],
                         can_assign=can_assign, has_tasks=has_tasks, unread=unread, brief=brief)
    reminder = ''
    if agenda:
        start, href, title, _, _ = agenda[0]
        day = 'Hôm nay' if start[:10] == today else date_label(start)
        reminder = (f'<a class="desk-today-meeting" href="{escape(href)}">{home_icon("calendar")}'
                    f'<time datetime="{escape(start)}">{escape(start[11:16])} · {day}</time>'
                    f'<strong>{escape(title)}</strong></a>')
    ask = (f"""<form id="assistant-quick" hidden role="search" aria-label="Hỏi nhanh trợ lý ERP" autocomplete="off">
{home_icon('chat')}<input type="search" required maxlength="1200" aria-label="Câu hỏi trong ERP" spellcheck="false"
placeholder="Hỏi ERP hoặc tìm tài liệu…"><button type="submit">Hỏi ERP</button></form>""" if has_assistant else '')
    schedule = agenda_panel(agenda, today)
    personal = plan_panel(plans, user[0], csrf, today, filters, recent)
    compact = not care_panel and not updates and len(entries) < 3
    return f"""<div class="work-desk">
{header}{task_navigation(has_tasks, team_board, bool(care_panel), morning=is_ceo(user))}{reminder}
{notice}{form}
<div class="desk-layout">
<div class="desk-main-column">
{updates}
{queue_page(entries, today, filters, pinned, csrf, has_updates=bool(updates), waiting=waiting)}
{care_panel}{schedule + personal if compact else ''}</div>
<aside class="desk-side" aria-label="Lịch, nghiệp vụ và việc cá nhân">
{tools_panel(has_library, ask)}
{oversight_panel(user, has_tasks, reports)}
{'' if compact else schedule}{reward_panel}
{'' if compact else personal}{trend}
</aside></div></div>"""
