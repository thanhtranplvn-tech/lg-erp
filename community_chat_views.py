from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urlencode

from auth import DEPARTMENTS
from community_chat import CHAT_URL, chat_conversations, chat_member, chat_messages, chat_participants, chat_people
from crm import search_text


VIETNAM_TIME = timezone(timedelta(hours=7))


def local_time(timestamp):
    return datetime.fromisoformat(timestamp).replace(tzinfo=timezone.utc).astimezone(VIETNAM_TIME)


def day_label(day, today):
    if day == today:
        return 'Hôm nay'
    if day == today - timedelta(days=1):
        return 'Hôm qua'
    return day.strftime('%d/%m/%Y')


def chat_avatar(label, avatar=None, *, group=False):
    initials = ''.join(part[0] for part in label.split()[-2:]).upper()
    image = f'<img src="/people/{escape(avatar)}/avatar" alt="" loading="lazy">' if avatar else escape(initials)
    css = ' chat-avatar-group' if group else ''
    return f'<span class="chat-avatar{css}" aria-hidden="true">{image}</span>'


def chat_inbox(db, username, active, today):
    links = []
    for thread, title, direct, name, person, dept, avatar, body, filename, sent, author, unread in chat_conversations(db, username):
        label = title or name
        preview = ' '.join((body or '').split()) or filename or ('Đã chia sẻ công việc' if sent else 'Chưa có tin nhắn')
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


def chat_sidebar(db, username, csrf, inbox, directory_query, values, *, active):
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
{chat_avatar(label)}{card}<span class="chat-contact-action">Nhắn tin</span></button></form></li>""")
    creating = values.get('action') == 'group'
    heading = 'h2' if active else 'h1'
    return f"""<aside class="chat-sidebar" aria-label="Cuộc trò chuyện và đồng nghiệp">
<div class="chat-sidebar-top"><div class="chat-sidebar-heading">
<a href="/community" class="chat-community-link">← Community</a><{heading}>Tin nhắn nội bộ</{heading}></div>
<form method="get" action="{CHAT_URL}" class="chat-search" data-chat-sidebar-search>
<label for="chat-sidebar-search" class="chat-sr-only">Tìm cuộc trò chuyện hoặc đồng nghiệp</label>
<input id="chat-sidebar-search" name="q" type="search" maxlength="160" placeholder="Tìm tên hoặc phòng ban"
value="{escape(directory_query)}"><button class="chat-quiet" type="submit">Tìm</button></form>
<div class="chat-sidebar-controls">
<div class="chat-tabs" role="group" aria-label="Hiển thị danh sách" data-chat-tabs hidden>
<button type="button" data-chat-tab="inbox" aria-pressed="true" aria-controls="chat-inbox-pane">Trò chuyện</button>
<button type="button" data-chat-tab="people" aria-pressed="false" aria-controls="chat-people-pane">Đồng nghiệp</button>
</div>
<details class="chat-group" data-chat-group{' open' if creating else ''}><summary>+ Nhóm</summary>
<form method="post" action="{CHAT_URL}" class="chat-popover">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="group">
<label>Tên nhóm<input name="title" maxlength="120" value="{escape(values.get('title', ''))}" required></label>
<label data-chat-group-search hidden>Tìm đồng nghiệp<input type="search" maxlength="160"></label>
<fieldset class="chat-members"><legend>Chọn đồng nghiệp</legend>{''.join(choices) or '<p>Chưa có đồng nghiệp.</p>'}</fieldset>
<p class="chat-selected" data-chat-selected role="status" hidden></p>
<button>Tạo nhóm</button></form></details></div></div>
<div class="chat-sidebar-list" tabindex="0" role="region" aria-label="Danh sách tin nhắn">
<div id="chat-inbox-pane" data-chat-pane="inbox"><h2>Trò chuyện</h2>{inbox}</div>
<div id="chat-people-pane" data-chat-pane="people"><h2>Đồng nghiệp</h2><ul class="chat-list">{''.join(contacts)}</ul>
<p class="chat-list-empty" data-chat-empty{' hidden' if matches else ''}>Không tìm thấy đồng nghiệp.</p></div>
</div></aside>"""


def chat_feed(db, username, csrf, thread, query, before, last_read, today, *, grouped):
    messages = chat_messages(db, thread, query, before)
    url = f'{CHAT_URL}/{thread}'
    entries = []
    previous_day = None
    for identity, name, body, linked, filename, sent, author in reversed(messages[:50]):
        outgoing = author == username
        sent_at = local_time(sent)
        if previous_day != sent_at.date():
            previous_day = sent_at.date()
            entries.append(f'<li class="chat-day">{day_label(previous_day, today)}</li>')
        heading = f'<strong class="chat-sender">{escape(name)}</strong>' if grouped and not outgoing else ''
        text = f'<p class="chat-message-text">{escape(body)}</p>' if body else ''
        link = f'<a class="chat-message-link" href="{linked}">Mở công việc liên quan ↗</a>' if linked else ''
        file = f'<a class="chat-message-link" href="{url}/file/{identity}" download>Tải {escape(filename)}</a>' if filename else ''
        side = ' chat-sent' if outgoing else ''
        entries.append(f"""<li class="chat-message{side}" data-chat-message="{identity}">{heading}
<div class="chat-bubble">{text}{link}{file}
<time datetime="{sent_at.isoformat()}">{sent_at.strftime('%H:%M')}</time></div></li>""")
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
        SELECT 1 FROM community_messages WHERE thread=? AND id>? AND author<>? LIMIT 1
    """, (thread, last_read, username)).fetchone():
        read_form = f"""<form method="post" action="{url}" class="chat-read" data-chat-read>
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="read">
<input type="hidden" name="through" value="{latest}"><button class="chat-quiet">Đánh dấu đã đọc</button></form>"""
    empty = 'Không tìm thấy tin nhắn phù hợp.' if query else 'Chưa có tin nhắn. Hãy gửi lời chào!'
    return f"""<div data-chat-feed{' data-chat-latest="' + str(latest) + '"' if live else ''}>
{state}{older}<ol class="chat-messages" aria-label="Tin nhắn">{''.join(entries)}</ol>
{f'<p class="chat-feed-empty">{empty}</p>' if not entries else ''}
{read_form}<div data-chat-end aria-hidden="true"></div></div>"""


def chat_header(thread, title, direct, people, query):
    url = f'{CHAT_URL}/{thread}'
    label = title or (people[0][1] if people else 'Cuộc trò chuyện')
    members = ''
    if direct is None:
        caption = f'{len(people) + 1} thành viên'
        roster = ''.join(f'<li>{escape(name)}</li>' for _, name, _, _ in people)
        members = f"""<details class="chat-roster"><summary>{caption}</summary>
<div class="chat-popover"><ul>{roster}<li>Bạn</li></ul></div></details>"""
    else:
        caption = DEPARTMENTS.get(people[0][2], 'Đồng nghiệp') if people else 'Đồng nghiệp'
    avatar = chat_avatar(label, people[0][3] if direct is not None and people else None, group=direct is None)
    subtitle = f'<small>{escape(caption)}</small>' if direct is not None else members
    return f"""<header class="chat-header">
<a class="chat-back" href="{CHAT_URL}" aria-label="Về danh sách cuộc trò chuyện">←</a>
{avatar}<div class="chat-header-name"><h1>{escape(label)}</h1>{subtitle}</div>
<details class="chat-lookup"{' open' if query else ''}><summary>Tìm tin</summary>
<form method="get" action="{url}" class="chat-popover">
<label>Tìm tin nhắn hoặc tệp<input type="search" name="q" maxlength="160" value="{escape(query)}" required></label>
<button>Tìm</button></form></details></header>"""


def chat_compose(thread, csrf, values):
    link = values.get('work_link', '')
    return f"""<form class="chat-compose" method="post" enctype="multipart/form-data" action="{CHAT_URL}/{thread}" data-chat-compose>
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="action" value="message">
<div class="chat-compose-text"><label class="chat-sr-only" for="chat-compose-body">Nội dung tin nhắn</label>
<textarea id="chat-compose-body" name="body" maxlength="2000" rows="2" placeholder="Nhập tin nhắn…">{escape(values.get('body', '')[:2000])}</textarea></div>
<div class="chat-compose-toolbar">
<label class="chat-file-control"><span>Đính kèm</span>
<input class="chat-sr-only" type="file" name="attachment" aria-label="Đính kèm tài liệu hoặc hình ảnh, tối đa 4 MB"></label>
<details class="chat-compose-link"{' open' if link else ''}><summary>Liên kết</summary>
<label class="chat-popover">Đường dẫn công việc<input name="work_link" maxlength="120"
placeholder="/workplace/9" value="{escape(link)}"></label></details>
<button type="submit" class="chat-send">Gửi</button></div>
<div class="chat-file-state" data-chat-file-state hidden><span data-chat-filename></span>
<button class="chat-quiet" type="button" data-chat-file-clear>Bỏ tệp</button></div></form>"""


def chat_page(db, username, csrf, thread, query, before, *, error='', values=None, refresh=False):
    today = datetime.now(VIETNAM_TIME).date()
    room = ''
    feed = ''
    if thread:
        title, direct, last_read = chat_member(db, thread, username)
        feed = chat_feed(db, username, csrf, thread, query, before, last_read, today, grouped=direct is None)
        if not refresh:
            top = chat_header(thread, title, direct, chat_participants(db, thread, username), query)
            room = f"""{top}<div class="chat-scroll" data-chat-scroll tabindex="0" role="region"
aria-label="Lịch sử tin nhắn">{feed}</div><button class="chat-jump" type="button" data-chat-jump hidden>Tin mới ↓</button>
{chat_compose(thread, csrf, values or {})}"""
    inbox = chat_inbox(db, username, thread, today)
    if refresh:
        return inbox + feed
    if not room:
        room = """<div class="chat-welcome"><span aria-hidden="true">•••</span>
<h2>Chọn một cuộc trò chuyện</h2><p>Hoặc tìm đồng nghiệp theo tên để bắt đầu nhắn tin.</p></div>"""
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    layout = 'chat-open' if thread else 'chat-home'
    sidebar = chat_sidebar(db, username, csrf, inbox, '' if thread else query, values or {}, active=bool(thread))
    return f"""{notice}<div class="chat-layout {layout}" data-chat-layout>{sidebar}
<section class="chat-room" aria-label="Cuộc trò chuyện đang mở">{room}</section></div>
<script defer src="/community-chat.js"></script>"""
