from html import escape

import sales_care as care
from daily_queue_views import hidden, QUEUE_URL


def label_day(value):
    return '/'.join(reversed(value.split('-')))


def due_input(value='', required=False):
    needed = ' required' if required else ''
    label = 'Ngày hẹn với khách' if required else 'Ngày hẹn với khách (nếu có)'
    return f'<label>{label}<input type="date" name="care_due" value="{escape(value)}"{needed}></label>'


def schedule_form(db, role, actor, csrf, kind, identity, version, product):
    if not role:
        return ''
    row = care.source(db, kind, identity, version)
    if role != 'manager' and actor != row[2]:
        return ''
    pending = db.execute("""SELECT due,id FROM sales_care WHERE kind=? AND source_id=? AND version=? AND result IS NULL""",
                         (kind, identity, version)).fetchone()
    title = 'Hẹn phản hồi báo giá' if kind == 'quote' else 'Hẹn tái đơn'
    if pending:
        return f'<p><a href="{QUEUE_URL}?care={pending[1]}#care-{pending[1]}">{title} · {escape(product)} · {label_day(pending[0])}</a></p>'
    fields = hidden('csrf', csrf) + hidden('action', 'care_schedule') + hidden('kind', kind) + hidden('source', identity) + hidden('version', version)
    return f"""<details class="action-panel"><summary>{title} · {escape(product)}</summary>
<form method="post" action="{QUEUE_URL}">{fields}{due_input(required=True)}<button>Lưu lịch hẹn</button></form></details>"""


def entry(row, csrf, current, manager, selected, draft):
    identity = row['id']
    values = draft if str(identity) == str(draft.get('appointment', '')) else {}
    kind = 'Phản hồi báo giá' if row['kind'] == 'quote' else 'Tái đơn'
    timing = 'Quá hạn' if row['due'] < current else 'Hôm nay' if row['due'] == current else 'Sắp tới'
    phone = f'<p>Điện thoại CRM · {escape(row["phone"])}</p>' if row['phone'] else ''
    person = ' · ' + escape(row['responsible']) if manager else ''
    options = ''.join(f'<option value="{key}"{" selected" if values.get("result") == key else ""}>{label}</option>'
                      for key, label in care.OUTCOMES.items())
    opened = ' open' if str(identity) == str(selected) or values else ''
    return f"""<details class="action-panel" id="care-{identity}"{opened}><summary>
<strong>{escape(row['customer'])}</strong> · {timing} {label_day(row['due'])}<br>
<small>{kind} · {escape(row['product'])}{person}</small></summary>{phone}
<form method="post" action="{QUEUE_URL}">{hidden('csrf', csrf)}{hidden('action', 'care_result')}{hidden('appointment', identity)}
<label>Kết quả liên hệ<select name="result" required><option value="">Chọn kết quả</option>{options}</select></label>
<label>Ghi chú<textarea name="note" rows="2" maxlength="600">{escape(values.get('note', ''))}</textarea></label>
{due_input(values.get('care_due', ''))}<small>Điền ngày nếu cần hẹn tiếp hoặc gọi lại.</small>
<label>Mã SO nếu đã có đơn<input name="order" maxlength="100" placeholder="SO-000123" value="{escape(values.get('order',''))}"></label>
<button>Lưu kết quả</button></form></details>"""


def desk(db, role, actor, csrf, current, selected='', draft=None, page='1', upcoming=False, *, reminders=''):
    if not role:
        return ''
    pending, stats, wins, history = care.desk_data(db, role, actor, current)
    if selected:
        match = next((r for r in pending if str(r['id']) == str(selected)), None)
        if match:
            upcoming = match['due'] > current
    due = [r for r in pending if r['due'] <= current]
    later = [r for r in pending if r['due'] > current]
    listing = later if upcoming else due
    size = 10
    pages = max(1, (len(listing) + size - 1) // size)
    page = min(pages, max(1, int(page))) if str(page).isascii() and str(page).isdigit() and len(str(page)) <= 6 else 1
    if selected:
        page = next((i // size + 1 for i, r in enumerate(listing) if str(r['id']) == str(selected)), page)
    base = QUEUE_URL + ('?care_tab=upcoming&' if upcoming else '?')
    due_active = '' if upcoming else ' aria-current="page"'
    later_active = ' aria-current="page"' if upcoming else ''
    content = (f'<nav class="desk-periods" aria-label="Lịch chăm sóc"><a href="{QUEUE_URL}#desk-care"{due_active}>Đến hạn ({len(due)})</a>'
               f'<a href="{QUEUE_URL}?care_tab=upcoming#desk-care"{later_active}>Sắp tới ({len(later)})</a></nav>')
    rows = listing[(page - 1) * size:page * size]
    content += ''.join(entry(r, csrf, current, role == 'manager', selected, draft or {}) for r in rows)
    if not rows:
        content += '<p>Chưa có lịch hẹn sắp tới.</p>' if upcoming else '<p>Hôm nay chưa có khách đến hẹn.</p>'
    if pages > 1:
        links = [f'Trang {page}/{pages}']
        for n, label in ((page - 1, 'Trang trước'), (page + 1, 'Trang sau')):
            if 1 <= n <= pages:
                links.append(f'<a href="{escape(base)}care_page={n}#desk-care">{label}</a>')
        content += '<nav aria-label="Trang lịch hẹn">' + ' · '.join(links) + '</nav>'
    if history:
        content += '<details><summary>Liên hệ gần đây</summary><ul>'
        for row in history:
            code = f" · SO-{row['order_id']:06d}" if row['order_id'] else ''
            content += (f"<li>{label_day(row['handled_on'])} · {escape(row['customer'])} · {escape(row['product'])} · "
                        f"{care.OUTCOMES[row['result']]}{code} · {escape(row['handled_by'])} {escape(row['note'])}</li>")
        content += '</ul></details>'
    if role == 'manager':
        content += f'<p class="subtle">28 ngày qua · Liên hệ đúng hẹn {stats[1]}/{stats[0]} lượt đến hạn · {wins} đơn đã đối chiếu.</p>'
    return f'<section class="panel" id="desk-care" tabindex="-1"><h2>Khách cần chăm sóc hôm nay</h2>{reminders}{content}</section>'
