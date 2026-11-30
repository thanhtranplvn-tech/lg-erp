from html import escape
from urllib.parse import urlsplit

from auth import DEPARTMENTS
from meetings import EVENTS, RESPONSES, STATES, invitation_candidates, meeting_rows, notifications
from quotation_views import text_area, text_input


MEETING_URL = '/meetings'


def date_label(value):
    return f'{value[8:10]}/{value[5:7]}/{value[:4]} {value[11:16]}'


def location_label(value):
    label = escape(value)
    try:
        url = urlsplit(value)
    except ValueError:
        return label
    if url.scheme in ('http', 'https') and url.hostname and not any(character.isspace() for character in value):
        return f'<a href="{label}" rel="noreferrer">Mở link họp</a>'
    return label


def schedule_fields(values):
    return (
        text_input('title', 'Tiêu đề cuộc họp', values.get('title', ''))
        + '<p class="subtle">Ngày giờ theo giờ Việt Nam (UTC+7).</p><div class="profile-fields">'
        + text_input('start', 'Bắt đầu', values.get('start', ''), kind='datetime-local')
        + text_input('end', 'Kết thúc', values.get('end', ''), kind='datetime-local')
        + '</div>' + text_input('location', 'Địa điểm hoặc link họp', values.get('location', ''), limit=400)
        + text_area('agenda', 'Nội dung trao đổi', values.get('agenda', ''), limit=2500)
        + text_area('support', 'Nội dung cần lãnh đạo hỗ trợ (nếu có)', values.get('support', ''), limit=1500, required=False)
    )


def invite_picker(db, actor, values, meeting=None):
    groups = {1: [], 0: []}
    for name, full_name, position, department, leadership in invitation_candidates(db, actor, meeting):
        label = ' · '.join(item for item in (full_name or name, DEPARTMENTS.get(department), position) if item)
        groups[leadership].append(
            f'<label class="quote-check"><input type="checkbox" name="invite_{escape(name)}" value="1"'
            f'{" checked" if values.get("invite_" + name) == "1" else ""}>'
            f'{escape(label)} ({escape(name)})</label>'
        )
    if not any(groups.values()):
        return ''
    return f"""<fieldset class="permissions"><legend>Mời người tham gia</legend>
<details open><summary>Lãnh đạo ({len(groups[1])})</summary>{''.join(groups[1]) or '<p>Chưa có lãnh đạo khả dụng.</p>'}</details>
<details{' open' if not groups[1] or any(key.startswith('invite_') for key in values) else ''}><summary>Đồng nghiệp ({len(groups[0])})</summary>{''.join(groups[0]) or '<p>Chưa có đồng nghiệp khả dụng.</p>'}</details>
</fieldset>"""


def meeting_form(db, actor, csrf, values, *, kind, can_create_customer):
    people = invite_picker(db, actor, values)
    title = 'Họp nội bộ' if kind == 'internal' else 'Họp khách hàng'
    alternate = ''
    if can_create_customer:
        links = ''.join(
            f'<a class="tag" href="{MEETING_URL}/new?kind={key}"'
            f'{" aria-current=true" if key == kind else ""}>{label}</a>'
            for key, label in (('customer', 'Họp khách hàng'), ('internal', 'Họp nội bộ'))
        )
        alternate = f'<nav class="filters" aria-label="Loại cuộc họp">{links}</nav>'
    customer_form = '' if kind == 'internal' else customer_fields(db, values)
    return f"""<h1>Đặt lịch · {title}</h1>{alternate}<section>
<form action="{MEETING_URL}/new" method="post"><input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="kind" value="{escape(kind)}">
<button hidden{' disabled' if not people else ''}>Tạo lịch và gửi lời mời</button>
{customer_form}{people or '<p>Chưa có tài khoản nội bộ khác đang hoạt động để mời.</p>'}
{schedule_fields(values)}
<button{' disabled' if not people else ''}>Tạo lịch và gửi lời mời</button></form></section>"""


def customer_fields(db, values):
    options = ''.join(
        f'<option value="{identity}"{" selected" if values.get("customer") == str(identity) else ""}>'
        f'KH-{identity:06d} · {escape(name)}</option>'
        for identity, name in db.execute('SELECT id,name FROM customers ORDER BY name,id')
    )
    opportunity = values.get('opportunity', '')
    linked = (f'<input type="hidden" name="opportunity" value="{escape(opportunity)}">'
              '<p class="subtle">Cuộc họp sẽ được liên kết với cơ hội CRM.</p>') if opportunity else ''
    new_customer = ''
    if not opportunity:
        inputs = ''.join(
            text_input(f'new_{key}', label, values.get(f'new_{key}', ''), kind=kind, limit=200, required=False)
            for key, label, kind in (
                ('name', 'Tên khách hàng', 'text'), ('phone', 'Điện thoại', 'tel'), ('email', 'Email', 'text'),
                ('tax_code', 'Mã số thuế', 'text'), ('address', 'Địa chỉ', 'text'),
            )
        )
        new_customer = f"""<details{' open' if values.get('action') == 'create_customer' else ''}>
<summary>Tạo khách hàng mới</summary><p class="subtle">Nhập tên và ít nhất một số điện thoại hoặc email.</p>
<div class="profile-fields">{inputs}</div>
<button name="action" value="create_customer" formnovalidate>Lưu khách hàng và tiếp tục</button></details>"""
    return f"""{linked}
<label>Khách hàng<select name="customer" required><option value="">Chọn khách hàng</option>{options}</select></label>
{new_customer}"""


def meeting_inbox(db, actor, csrf):
    unread = notifications(db, actor, limit=5)
    notices = ''.join(
        f'<li><form method="post" action="{MEETING_URL}/{identity}"><input type="hidden" name="csrf" value="{csrf}">'
        f'<button class="notice-open" name="action" value="read">{("Lời mời họp nội bộ" if internal and event == "invite" else EVENTS[event])} · {escape(title)}</button></form>'
        f'<small>{escape(sender)} {escape(note)}</small></li>'
        for identity, sender, event, note, title, internal in unread
    )
    return f"""<section class="panel"><div class="panel-heading"><h2>Thông báo lịch họp</h2>
<a href="{MEETING_URL}">Lịch của tôi</a></div>{f'<ul>{notices}</ul>' if notices else '<p>Không có thông báo mới.</p>'}</section>"""


def meeting_index(db, actor, csrf, can_create, customer=None, opportunity=None, *, admin=False, all_meetings=False):
    all_meetings = admin and all_meetings
    suffix = f'?customer={customer}' if customer else ''
    if opportunity:
        suffix = f'?opportunity={opportunity}'
    new = f'<a class="back-link" href="{MEETING_URL}/new?kind=internal">Đặt lịch họp nội bộ</a>'
    if can_create:
        new = f'<div class="filters"><a class="back-link" href="{MEETING_URL}/new{suffix}">Đặt lịch họp khách hàng</a>{new}</div>'
    entries = ''.join(
        f'<a class="work-row" href="{MEETING_URL}/{row["id"]}"><span>{date_label(row["start"])}</span>'
        f'<strong>{escape(row["customer_name"] or "Họp nội bộ")} · {escape(row["title"])}</strong>'
        f'<span class="tag">{STATES[row["state"]]}'
        + (f' · {RESPONSES[row["my_response"]]}' if row['state'] == 'scheduled' and row['my_response'] else '')
        + '</span></a>'
        for row in meeting_rows(db, actor, customer=customer, admin=all_meetings)
        if not opportunity or row['opportunity'] == opportunity
    )
    scope = ''
    if admin:
        scope = (f'<div class="filters"><a class="tag" href="{MEETING_URL}">Lịch của tôi</a>'
                 f'<a class="tag" href="{MEETING_URL}?scope=all">Quản lý tất cả lịch họp</a></div>')
    title = 'Quản lý tất cả lịch họp' if all_meetings else 'Lịch của tôi'
    return (f'<h1>{title}</h1>{scope}{new}{meeting_inbox(db, actor, csrf)}'
            f'<section class="panel"><h2>Lịch họp</h2>{entries or "<p>Chưa có cuộc họp.</p>"}</section>')


def meeting_detail(db, meeting, actor, csrf, *, admin=False, values=None):
    identity = meeting['id']
    values = values or {}

    def form(action, label, fields=''):
        style = ' class="quote-decline"' if action == 'delete' else ''
        markup = f"""<form method="post" action="{MEETING_URL}/{identity}">
<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="revision" value="{meeting['revision']}">
<input type="hidden" name="action" value="{action}">{fields}<button{style}>{label}</button></form>"""
        return f'<details{" open" if values.get("action") == action else ""}><summary>{label}</summary>{markup}</details>' if fields else markup

    actions = ''
    if meeting['state'] == 'scheduled':
        if actor == meeting['organizer'] or admin:
            actions = (form('edit', 'Sửa lịch họp', schedule_fields(values if values.get('action') == 'edit' else dict(meeting)))
                       + form('cancel', 'Hủy lịch', text_area('note', 'Lý do hủy', limit=1000)))
        if actor == meeting['organizer']:
            actions += form('complete', 'Ghi kết quả sau cuộc họp',
                            text_area('outcome', 'Kết quả', limit=3000) + text_area('next_step', 'Việc tiếp theo'))
        if meeting['my_response']:
            actions += (form('accept', RESPONSES['accept'])
                       + form('reschedule', RESPONSES['reschedule'], text_area('note', 'Giờ đề xuất hoặc lý do', limit=1000))
                       + form('decline', RESPONSES['decline'], text_area('note', 'Lý do từ chối', limit=1000)))
    attendees = ''.join(
        f'<li><strong>{escape(full_name or name)} · {RESPONSES[response]}</strong>'
        f'<span class="record-text">{escape(note)}</span></li>'
        for name, full_name, response, note in db.execute("""
            SELECT i.username,u.full_name,i.response,i.note FROM meeting_invitees i
            LEFT JOIN users u ON u.username=i.username WHERE i.meeting=? ORDER BY i.username
        """, (identity,))
    )
    if actor == meeting['organizer'] and meeting['state'] == 'scheduled':
        picker = invite_picker(db, actor, {}, identity)
        if picker and db.execute('SELECT count(*) FROM meeting_invitees WHERE meeting=?', (identity,)).fetchone()[0] < 12:
            actions = form('invite', 'Mời thêm người', picker) + actions
    read = ''
    if db.execute('SELECT 1 FROM meeting_notifications WHERE meeting=? AND recipient=? AND seen=0',
                  (identity, actor)).fetchone():
        read = form('read', 'Đánh dấu thông báo đã đọc')
    result = ''
    if meeting['state'] == 'complete':
        result = (f'<section class="panel"><h2>Kết quả và việc tiếp theo</h2>'
                  f'<p class="record-text">{escape(meeting["outcome"])}</p>'
                  f'<p class="record-text">{escape(meeting["next_step"])}</p></section>')
    elif meeting['state'] == 'cancelled':
        result = f'<p class="alert">Lý do hủy {escape(meeting["cancel_reason"])}</p>'
    deletion = ''
    if admin:
        code = f'LH-{identity:06d}'
        confirmation = ('<p>ERP sẽ xóa lịch, lời mời và phản hồi đã lưu.</p>'
                        + text_input('confirm_code', f'Nhập mã {code} để xác nhận xóa', limit=32))
        deletion = f'<section class="panel">{form("delete", "Xóa lịch họp", confirmation)}</section>'
    back = f'{MEETING_URL}?scope=all' if admin else MEETING_URL
    return f"""<a class="back-link" href="{back}">← Lịch họp</a>
<h1>{escape(meeting['title'])}</h1>
<section><p><strong>{escape(meeting['customer_name'] or 'Họp nội bộ')}</strong> · {STATES[meeting['state']]}</p>
<p>{date_label(meeting['start'])} → {date_label(meeting['end'])} (giờ Việt Nam)</p>
<p>{location_label(meeting['location'])}</p><p>Người tạo {escape(meeting['organizer'])}</p>
<h2>Nội dung trao đổi</h2><p class="record-text">{escape(meeting['agenda'])}</p>
<h2>Lãnh đạo cần hỗ trợ</h2><p class="record-text">{escape(meeting['support'])}</p><ul>{attendees}</ul>{read}</section>
{f'<section class="panel"><h2>Xử lý lịch họp</h2>{actions}</section>' if actions else ''}{result}{deletion}"""
