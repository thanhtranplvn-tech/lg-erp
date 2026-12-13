from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urlencode

from auth import DEPARTMENTS
import chat_storage
from community_chat import (
    CHAT_URL, MEMBER_LIMIT, REACTIONS, chat_conversations, chat_member, chat_messages, chat_participants,
    chat_people, chat_reactions, unread_chat_threads,
)
from crm import search_text
from home_chrome import home_icon
from records import MAX_FILE, MAX_FILE_MB


VIETNAM_TIME = timezone(timedelta(hours=7))
COMPOSE_EMOJIS = (
    ('😊', 'Vui vẻ'), ('😁', 'Cười rạng rỡ'), REACTIONS['laugh'], ('😅', 'Cười ngượng'),
    REACTIONS['love'], ('😍', 'Mắt trái tim'), ('🥰', 'Thương mến'), ('😉', 'Nháy mắt'),
    REACTIONS['wow'], ('🤔', 'Suy nghĩ'), REACTIONS['sad'], ('😔', 'Thất vọng'),
    REACTIONS['angry'], ('😌', 'Nhẹ nhõm'), REACTIONS['like'], ('🙏', 'Cảm ơn'),
    ('👏', 'Vỗ tay'), ('🙌', 'Hoan hô'), ('💪', 'Cố lên'), ('🤝', 'Bắt tay'),
    ('✅', 'Đồng ý'), ('🎉', 'Chúc mừng'), ('✨', 'Lấp lánh'), ('👋', 'Vẫy tay'),
)


def local_time(timestamp):
    return datetime.fromisoformat(timestamp).replace(tzinfo=timezone.utc).astimezone(VIETNAM_TIME)


def day_label(day, today):
    if day == today:
        return 'Hôm nay'
    if day == today - timedelta(days=1):
        return 'Hôm qua'
    return day.strftime('%d/%m/%Y')


def chat_notice_panel(db, username):
    links = ''.join(f'<li><a class="priority-item" href="{CHAT_URL}/{identity}"><strong>{escape(title)}</strong>'
                    f'<small>{count} tin mới</small></a></li>' for identity, title, count in unread_chat_threads(db, username))
    return f'<section class="panel"><h2>Tin nhắn chưa đọc</h2><ul class="dashboard-priority">{links}</ul></section>' if links else ''


def chat_avatar(label, avatar=None, *, group=False):
    initials = ''.join(part[0] for part in label.split()[-2:]).upper()
    image = f'<img src="/people/{escape(avatar)}/avatar" alt="" loading="lazy">' if avatar else escape(initials)
    css = ' chat-avatar-group' if group else ''
    return f'<span class="chat-avatar{css}" aria-hidden="true">{image}</span>'


def chat_inbox(db, username, active, today):
    links = []
    for thread, title, direct, name, person, dept, avatar, body, filename, sent, author, recalled, unread in chat_conversations(db, username):
        label = title or name
        preview = ' '.join((body or '').split()) or filename or ('Đã chia sẻ công việc' if sent else 'Chưa có tin nhắn')
        if recalled:
            preview = 'Tin nhắn đã được thu hồi'
        preview = f'Bạn: {preview}' if author == username else preview
        stamp = ''
        if sent:
            sent_at = local_time(sent)
            short = sent_at.strftime('%H:%M' if sent_at.date() == today else '%d/%m')
            stamp = f'<time datetime="{sent_at.isoformat()}">{short}</time>'
        badge = f'<span class="chat-badge" aria-hidden="true">{min(unread, 99)}{"+" if unread > 99 else ""}</span>' if unread else ''
        current = ' aria-current="page"' if str(thread) == str(active) else ''
        key = search_text(f'{label} {person or ""} {DEPARTMENTS.get(dept, "")}')
        links.append(f"""<li data-chat-match="{escape(key)}"><a class="chat-row" href="{CHAT_URL}/{thread}"{current}>
{chat_avatar(label, avatar, group=direct is None)}
<span class="chat-row-details"><strong>{escape(label)}</strong><small>{escape(preview[:100])}</small>
<span class="chat-sr-only">{unread} tin mới</span></span><span class="chat-row-status">{stamp}{badge}</span></a></li>""")
    return f"""<div data-chat-inbox>
<ul class="chat-list">{''.join(links)}</ul>
<p class="chat-list-empty" data-chat-empty{' hidden' if links else ''}>Chưa có cuộc trò chuyện.</p></div>"""


def chat_sidebar(db, username, csrf, inbox, directory_query, values, *, active, manage):
    usage = (f'<a href="{chat_storage.STORAGE}" class="chat-community-link">{home_icon("layers")}Dung lượng</a>'
             if manage else '')
    choices, contacts = [], []
    matches = 0
    query_key = search_text(directory_query)
    selected = {person for key, person in values.items() if key.startswith('member_')}
    for person, label, dept in chat_people(db, username):
        dept_name = DEPARTMENTS.get(dept, 'Life Gift')
        normalized = search_text(f'{label} {dept_name} {person}')
        key = escape(normalized)
        matched = query_key in normalized
        matches += matched
        shown = '' if matched else ' hidden'
        checked = ' checked' if person in selected else ''
        person_value = escape(person)
        card = f'<span class="chat-row-details"><strong>{escape(label)}</strong><small>{escape(dept_name)}</small></span>'
        choices.append(f"""<label class="chat-person" data-chat-person="{key}">
<input type="checkbox" name="member_{person_value}" value="{person_value}"{checked}>{card}</label>""")
        contacts.append(f"""<li data-chat-match="{key}"{shown}><form method="post" action="{CHAT_URL}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="direct">
<input type="hidden" name="person" value="{person_value}">
<button class="chat-row" aria-label="Nhắn tin cho {escape(label)}">
{chat_avatar(label)}{card}{home_icon("chat", "chat-contact-action")}</button></form></li>""")
    creating = values.get('action') == 'group'
    heading = 'h2' if active else 'h1'
    return f"""<aside class="chat-sidebar" aria-label="Cuộc trò chuyện và đồng nghiệp">
<div class="chat-sidebar-top"><div class="chat-sidebar-heading">
<{heading}>Tin nhắn</{heading}>
<details class="chat-group" data-chat-group{' open' if creating else ''}><summary>{home_icon('plus')}Tạo nhóm</summary>
<form method="post" action="{CHAT_URL}" class="chat-popover">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="group">
<label>Tên nhóm<input name="title" maxlength="120" value="{escape(values.get('title', ''))}" required></label>
<label data-chat-group-search hidden>Tìm đồng nghiệp<input type="search" maxlength="160"></label>
<fieldset class="chat-members"><legend>Chọn đồng nghiệp</legend>{''.join(choices) or '<p>Chưa có đồng nghiệp.</p>'}</fieldset>
<p class="chat-selected" data-chat-selected role="status" hidden></p>
<button>Tạo nhóm</button></form></details></div>
<form method="get" action="{CHAT_URL}" class="chat-search" data-chat-sidebar-search>
<button class="chat-quiet" type="submit" aria-label="Tìm" title="Tìm">{home_icon("search")}</button>
<label for="chat-sidebar-search" class="chat-sr-only">Tìm cuộc trò chuyện hoặc đồng nghiệp</label>
<input id="chat-sidebar-search" name="q" type="search" maxlength="160" placeholder="Tìm tên hoặc phòng ban"
value="{escape(directory_query)}"></form>
<div class="chat-tabs" role="group" aria-label="Hiển thị danh sách" data-chat-tabs hidden>
<button type="button" data-chat-tab="inbox" aria-pressed="true" aria-controls="chat-inbox-pane">Tất cả</button>
<button type="button" data-chat-tab="unread" aria-pressed="false" aria-controls="chat-inbox-pane">Chưa đọc<span data-chat-count hidden></span></button>
<button type="button" data-chat-tab="people" aria-pressed="false" aria-controls="chat-people-pane">Đồng nghiệp</button>
</div></div>
<div class="chat-sidebar-list" tabindex="0" role="region" aria-label="Danh sách tin nhắn">
<div id="chat-inbox-pane" data-chat-pane="inbox"><h2>Trò chuyện</h2>{inbox}</div>
<div id="chat-people-pane" data-chat-pane="people"><h2>Đồng nghiệp</h2><ul class="chat-list">{''.join(contacts)}</ul>
<p class="chat-list-empty" data-chat-empty{' hidden' if matches else ''}>Không tìm thấy đồng nghiệp.</p></div>
</div><nav class="chat-footer" aria-label="Tiện ích trò chuyện">
<a href="{chat_storage.SAVED}" class="chat-community-link">{home_icon("bookmark")}Đã lưu</a>
{usage}<a href="/community" class="chat-community-link">{home_icon("users")}Bảng tin</a></nav></aside>"""


def chat_message_tools(url, csrf, identity, reactions, outgoing, recalled, saved, archive):
    counters = []
    choices = []
    for key, (icon, label) in REACTIONS.items():
        count, mine = reactions.get(key, (0, False))
        if count:
            counters.append(f'<span class="chat-reaction-count{" chat-reaction-mine" if mine else ""}" '
                            f'role="img" aria-label="{label} · {count}" title="{label} · {count}">{icon} {count}</span>')
        choice = 'clear' if mine else key
        choices.append(f'<button class="chat-reaction-button" name="reaction" value="{choice}" '
                       f'aria-label="{label}" title="{label}" aria-pressed="{str(mine).lower()}">{icon}</button>')
    fields = f'<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="message_id" value="{identity}">'
    form = f'<form method="post" action="{url}" data-chat-mutation data-chat-message-form>'
    picker = (f'{form}{fields}<input type="hidden" name="action" value="react">'
              f'<div class="chat-reaction-picker" role="group" aria-label="Cảm xúc">{"".join(choices)}</div></form>') if not recalled else ''
    actions = []
    if not recalled:
        action, label = ('unsave', 'Bỏ lưu') if saved else ('save', 'Lưu tin quan trọng')
        actions.append(f'<button class="chat-quiet" name="action" value="{action}">{home_icon("bookmark")}{label}</button>')
        if archive:
            actions.append(f'<a href="{url}/archive/{identity}" class="chat-archive">{home_icon("briefcase")}Lưu vào công việc</a>')
    if outgoing:
        if not recalled:
            actions.append('<button class="chat-quiet" name="action" value="recall">Thu hồi với mọi người</button>')
        actions.append('<button class="chat-quiet" name="action" value="delete">Xóa phía tôi</button>')
    managing = f'{form}{fields}<div class="chat-message-actions">{"".join(actions)}</div></form>' if actions else ''
    tools = (f'<details class="chat-message-menu" name="chat-message-menu">'
             f'<summary aria-label="Thao tác tin nhắn" title="Cảm xúc, lưu tin và tệp">{home_icon("smile")}</summary>'
             f'<div class="chat-message-controls">{picker}{managing}</div></details>') if picker or managing else ''
    return ''.join(counters), tools


def chat_feed(db, username, csrf, thread, query, before, last_read, visible_after, revision, today, *, grouped, can_archive):
    messages = chat_messages(db, thread, username, visible_after, query, before)
    reactions = chat_reactions(db, [entry[0] for entry in messages[:50] if not entry[-1]], username)
    url = f'{CHAT_URL}/{thread}'
    entries = []
    previous_day = None
    for identity, name, body, linked, filename, sent, author, expired, saved, deadline, recalled in reversed(messages[:50]):
        outgoing = author == username
        sent_at = local_time(sent)
        if previous_day != sent_at.date():
            previous_day = sent_at.date()
            entries.append(f'<li class="chat-day">{day_label(previous_day, today)}</li>')
        heading = f'<strong class="chat-sender">{escape(name)}</strong>' if grouped and not outgoing else ''
        text = '<p class="chat-recalled">Tin nhắn đã được thu hồi</p>' if recalled else (
            f'<p class="chat-message-text">{escape(body)}</p>' if body else '')
        link = f'<a class="chat-message-link" href="{escape(linked)}">Mở công việc liên quan ↗</a>' if linked else ''
        file = f'<a class="chat-message-link" href="{url}/file/{identity}" download>Tải {escape(filename)}</a>' if filename else ''
        if filename and expired:
            file = f'<small class="chat-expiry">{escape(filename)} · Tệp đã hết hạn</small>'
        elif filename and deadline:
            file += f'<small class="chat-expiry">Hết hạn {local_time(deadline):%H:%M %d/%m/%Y} · Lưu tin để giữ tệp</small>'
        side = ' chat-sent' if outgoing else ''
        counters, tools = chat_message_tools(url, csrf, identity, reactions.get(identity, {}), outgoing, recalled,
                                            saved, can_archive and filename and not expired)
        if saved:
            counters += f'<a href="{chat_storage.SAVED}" aria-label="Tin đã lưu" class="chat-saved">{home_icon("bookmark")}</a>'
        entries.append(f"""<li class="chat-message{side}" data-chat-message="{identity}" id="tin-{identity}">{heading}
<div class="chat-bubble">{text}{link}{file}
<div class="chat-message-meta">{f'<div class="chat-reaction-counts">{counters}</div>' if counters else ''}
<time datetime="{sent_at.isoformat()}">{sent_at.strftime('%H:%M')}</time>{tools}</div>
</div></li>""")
    older = ''
    if len(messages) > 50:
        more = escape(urlencode({'before': messages[49][0], 'q': query}))
        older = f'<p class="chat-history"><a href="{url}?{more}">Xem tin cũ hơn</a></p>'
    back = f'<a href="{url}">Về tin nhắn mới nhất</a>' if query or before else ''
    state = f'<p class="chat-history">Kết quả "{escape(query)}" · {back}</p>' if query else (
        f'<p class="chat-history">{back}</p>' if back else '')
    live = before is None and not query
    latest = messages[0][0] if messages else 0
    read_form = ''
    if live and latest > last_read and db.execute("""
        SELECT 1 FROM community_messages WHERE thread=? AND id>? AND author<>? AND recalled=0 LIMIT 1
    """, (thread, last_read, username)).fetchone():
        read_form = f"""<form method="post" action="{url}" class="chat-read" data-chat-read>
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="read">
<input type="hidden" name="through" value="{latest}"><button class="chat-quiet">Đánh dấu đã đọc</button></form>"""
    empty = 'Không tìm thấy tin nhắn phù hợp.' if query else 'Chưa có tin nhắn. Hãy gửi lời chào!'
    marker = f' data-chat-latest="{latest}" data-chat-version="{revision}"' if live else ''
    return f"""<div data-chat-feed{marker}>
{state}{older}<ol class="chat-messages" aria-label="Tin nhắn">{''.join(entries)}</ol>
{f'<p class="chat-feed-empty">{empty}</p>' if not entries else ''}
{read_form}<div data-chat-end aria-hidden="true"></div></div>"""


def chat_roster(db, username, creator, url, csrf, people, error, values):
    managing = username == creator
    rows = []
    for person, name, _, _ in people:
        detail = ' · Người tạo nhóm' if person == creator else ''
        remove = f"""<form method="post" action="{url}" data-chat-remove-member>
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="member_remove">
<input type="hidden" name="person" value="{escape(person)}"><button class="chat-quiet" aria-label="Gỡ {escape(name)}">Gỡ</button></form>""" if managing else ''
        rows.append(f'<li><span>{escape(name)}{detail}</span>{remove}</li>')
    add = ''
    if managing and len(people) + 1 < MEMBER_LIMIT:
        present = {member[0] for member in people}
        options = ''.join(
            f'<option value="{escape(person)}">{escape(name)} · {escape(DEPARTMENTS.get(department, person))}</option>'
            for person, name, department in chat_people(db, username) if person not in present
        )
        if options:
            add = f"""<form method="post" action="{url}" class="chat-add-member">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="member_add">
<label>Thêm đồng nghiệp<select name="person" required>
<option value="">Chọn đồng nghiệp</option>{options}</select></label>
<button>Thêm</button></form>"""
    own = 'Bạn · Người tạo nhóm' if managing else 'Bạn'
    caption = f'Quản lý thành viên · {len(people) + 1}' if managing else f'{len(people) + 1} thành viên'
    show = ' open' if error and values.get('action') in ('member_add', 'member_remove') else ''
    roster_key = ','.join(person for person, _, _, _ in people)
    return f"""<details class="chat-roster" data-chat-roster="{escape(roster_key)}"{show}><summary>{caption}</summary>
<div class="chat-popover">{add}<ul class="chat-member-roster"><li>{own}</li>{''.join(rows)}</ul></div></details>"""


def chat_header(thread, title, direct, people, query, members):
    url = f'{CHAT_URL}/{thread}'
    label = title or (people[0][1] if people else 'Cuộc trò chuyện')
    caption = DEPARTMENTS.get(people[0][2], 'Đồng nghiệp') if people else 'Đồng nghiệp'
    avatar = chat_avatar(label, people[0][3] if direct is not None and people else None, group=direct is None)
    subtitle = f'<small>{escape(caption)}</small>' if direct is not None else members
    return f"""<header class="chat-header">
<a class="chat-back" href="{CHAT_URL}" aria-label="Về danh sách cuộc trò chuyện">←</a>
{avatar}<div class="chat-header-name"><h1>{escape(label)}</h1>{subtitle}</div>
<details class="chat-lookup"{' open' if query else ''}><summary aria-label="Tìm tin nhắn" title="Tìm tin nhắn">{home_icon('search')}</summary>
<form method="get" action="{url}" class="chat-popover">
<label>Tìm tin nhắn hoặc tệp<input type="search" name="q" maxlength="160" value="{escape(query)}" required></label>
<button>Tìm</button></form></details></header>"""


def chat_compose(thread, csrf, values):
    link = values.get('work_link', '')
    emojis = ''.join(f'<button type="button" data-chat-emoji aria-label="{label}" title="{label}">{symbol}</button>'
                     for symbol, label in COMPOSE_EMOJIS)
    return f"""<form class="chat-compose" method="post" enctype="multipart/form-data" action="{CHAT_URL}/{thread}" data-chat-compose data-max-size="{MAX_FILE}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="message">
<div class="chat-compose-text"><label class="chat-sr-only" for="chat-compose-body">Nội dung tin nhắn</label>
<textarea id="chat-compose-body" name="body" maxlength="2000" rows="1" placeholder="Nhập tin nhắn…">{escape(values.get('body', '')[:2000])}</textarea></div>
<div class="chat-compose-toolbar">
<details class="chat-compose-emoji" name="chat-compose-panel" data-chat-emoji-picker hidden>
<summary aria-label="Chèn emoji" title="Chèn emoji">{home_icon('smile')}</summary>
<div class="chat-popover"><div class="chat-emoji-grid" role="group" aria-label="Chọn emoji">{emojis}</div>
<p data-chat-emoji-status role="status"></p></div></details>
<label class="chat-file-control" title="Đính kèm tệp hoặc ảnh">{home_icon('paperclip')}
<input class="chat-sr-only" type="file" name="attachment" aria-label="Đính kèm tài liệu hoặc hình ảnh, tối đa {MAX_FILE_MB} MB"></label>
<details class="chat-compose-link" name="chat-compose-panel"{' open' if link else ''}><summary aria-label="Liên kết công việc" title="Liên kết công việc">{home_icon('link')}</summary>
<label class="chat-popover">Đường dẫn công việc<input name="work_link" maxlength="120"
placeholder="/workplace/9" value="{escape(link)}"></label></details>
</div><button type="submit" class="chat-send" aria-label="Gửi" title="Gửi">{home_icon('send')}</button>
<div class="chat-file-state" data-chat-file-state hidden><span data-chat-filename aria-live="polite"></span>
<label class="chat-original" hidden><input type="checkbox" data-chat-original>Ảnh gốc</label>
<button class="chat-quiet" type="button" data-chat-file-clear>Bỏ tệp</button></div></form>"""


def chat_page(db, username, csrf, thread, query, before, *, error='', values=None, refresh=False, manage=False, can_archive=False):
    values = values or {}
    today = datetime.now(VIETNAM_TIME).date()
    room = ''
    feed = ''
    roster = ''
    if thread:
        title, direct, last_read, creator, visible_after, revision = chat_member(db, thread, username)
        feed = chat_feed(db, username, csrf, thread, query, before, last_read, visible_after, revision, today, grouped=direct is None, can_archive=can_archive)
        people = chat_participants(db, thread, username)
        if direct is None:
            roster = chat_roster(db, username, creator, f'{CHAT_URL}/{thread}', csrf, people, error, values)
        if not refresh:
            top = chat_header(thread, title, direct, people, query, roster)
            room = f"""{top}<div class="chat-scroll" data-chat-scroll tabindex="0" role="region"
aria-label="Lịch sử tin nhắn">{feed}</div><div class="chat-feed-controls">
<p role="status" data-chat-action-status></p><button class="chat-jump" type="button" data-chat-jump hidden>Tin mới ↓</button></div>
{chat_compose(thread, csrf, values)}"""
    inbox = chat_inbox(db, username, thread, today)
    if refresh:
        return inbox + roster + feed
    if not room:
        room = f"""<div class="chat-welcome">
<svg width="164" height="116" viewBox="0 0 164 116" aria-hidden="true">
<circle cx="79" cy="56" r="54" fill="#dfefee"/>
<path d="M76 44h51q16 0 16 16v14q0 15-15 15v13l-19-13H76q-14 0-14-15V60q0-16 14-16" fill="#123956"/>
<path d="M36 17h54q16 0 16 16v23q0 16-16 16H58L38 86V72q-18 0-18-16V33q0-16 16-16Z" fill="#087479" stroke="#f3f9f9" stroke-width="4"/>
<g fill="white"><circle cx="46" cy="45" r="4"/><circle cx="63" cy="45" r="4"/><circle cx="80" cy="45" r="4"/></g>
<path d="M117 63h12m-24 11h24" stroke="#b8e2df" stroke-width="4" stroke-linecap="round"/>
<path d="m131 11 3 8 8 3-8 3-3 8-3-8-8-3 8-3Z" fill="#b38a4a"/></svg>
<h2>Trò chuyện cùng đồng nghiệp</h2><p>Chọn cuộc trò chuyện ở danh sách bên phải.</p>
<a href="#chat-sidebar-search" data-chat-start>{home_icon('search')}Tìm đồng nghiệp</a></div>"""
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    layout = 'chat-open' if thread else 'chat-home'
    sidebar = chat_sidebar(db, username, csrf, inbox, '' if thread else query, values, active=bool(thread), manage=manage)
    return f"""{notice}<div class="chat-layout {layout}" data-chat-layout>
<section class="chat-room" aria-label="Trò chuyện">{room}</section>{sidebar}</div>
<script defer src="/community-chat.js"></script>"""
