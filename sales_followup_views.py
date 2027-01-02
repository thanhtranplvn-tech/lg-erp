"""Quote handoffs by assignee and customer follow-up by CRM owner."""
from collections import Counter
from html import escape

from daily_queue_views import hidden, QUEUE_URL
import sales_followup as follow
from sales_followup import URL
from sales_care_views import label_day, schedule_form, schedule_fields
from home_chrome import home_icon


def desk(db, role, actor, current, *, user=None, allowed=None):
    if not role:
        return ''
    groups = follow.customer_groups(follow.quote_rows(db, role, actor, current), current)
    due = sum(g['count'] for g in groups)
    expiry = sum(r['priority'] == 0 for g in groups for r in g['rows'])
    repeat = len(follow.forecasts(db, role, actor, current))
    pending = follow.pending_groups(db, user, allowed, current)
    review = (f'<a href="{follow.PENDING_URL}"><strong>Báo giá quá hẹn</strong>'
              f'<span>{len(pending)} khách · {sum(g["count"] for g in pending)} hồ sơ cần xử lý</span>'
              f'{home_icon("arrow-right")}</a>' if pending else '')
    extra = f' · {expiry} sắp hết hạn' if expiry else ''
    more = f'<a href="{URL}?tab=repeat">{repeat} gợi ý tái đơn →</a>' if repeat else ''
    return (f'<div class="desk-follow">{review}<a href="{URL}?tab=due"><strong>Theo dõi sau báo giá</strong>'
            f'<span>{len(groups)} khách cần xem · {due} báo giá{extra}</span>{home_icon("arrow-right")}</a>{more}</div>')


def form(row, csrf, draft):
    focused = draft.get('quote') == str(row['id'])
    values = draft if focused else {}
    options = ''.join(f'<option value="{key}"{" selected" if values.get("outcome")==key else ""}>{name}</option>'
                      for key, name in follow.OUTCOMES.items()
                      if (key == 'open') == (row['outcome'] in ('lost', 'signed'))
                      and not (row['so'] and key in ('wait','lost')))
    fields = (hidden('csrf', csrf) + hidden('quote', row['id']) + hidden('version', row['version'])
              + hidden('event', row['event_id'] or 0))
    return f"""<details class="action-panel"{' open' if focused else ''}><summary>Ghi kết quả <span>BG-{row['id']:06d}</span></summary>
<form method="post" action="{URL}">{fields}<div class="follow-fields">
<label>Kết quả<select name="outcome" required><option value="">Chọn kết quả</option>{options}</select></label>
<label>Ngày hỏi lại hoặc ngày ký<input name="on_day" type="date" value="{escape(values.get('on_day',''))}"></label></div>
<label>Lý do hoặc số hợp đồng<textarea name="note" maxlength="600" required rows="2">{escape(values.get('note',''))}</textarea></label>
<small>Ngày hỏi lại là nhắc nội bộ. Khi đã ký, nhập ngày ký và số hợp đồng. Lưu ở đây chỉ cập nhật báo giá này.</small>
<button>Lưu kết quả</button></form></details>"""


def quote_card(row, events, allowed, manager, csrf, draft, *, grouped=False, can_schedule=False):
    code = f"BG-{row['id']:06d} · V{row['version']}"
    if 'quote-register' in allowed:
        code = f'<a href="/quotations/{row["id"]}">{code}</a>'
    label = ' · '.join(row['reminders'])
    badges = []
    if row['signed']:
        badges.append('Đã ký · CRM' if row['stage']=='contracted' else 'Đã ký · NVKD ghi nhận')
    if row['so']:
        badges.append(f"Đã có SO-{row['so']:06d}")
    if row['lost']:
        badges.append('Không chốt')
    if not badges and row['outcome'] == 'wait':
        badges.append('Hỏi lại ' + label_day(row['on_day']))
    if row['paused_until']:
        badges.append('CRM tạm dừng đến ' + label_day(row['paused_until']))
    if row['stage'] == 'lost':
        badges.append('CRM · ' + (row['lost_reason'] or 'Không thành công'))
    dates = ' · '.join([f'Gửi {label_day(row["sent"])}' if row['sent'] else 'Thiếu ngày gửi',
                        f'Hạn {label_day(row["valid_until"])}' if row['valid_until'] else 'Xem hạn trên tệp'])
    if manager:
        dates += ' · ' + row['responsible']
    note = f'<p>{escape(row["note"])}</p>' if row['note'] and row['stage'] not in ('lost','contracted') else ''
    if row['pending']:
        note += f'<p><a href="{QUEUE_URL}?care={row["appointment"]}#care-{row["appointment"]}">Lịch hẹn {escape(label_day(row["care_due"]))}</a></p>'
    if row['stage'] not in ('contracted','lost'):
        note += form(row, csrf, draft)
    if can_schedule and not row['pending']:
        note += schedule_fields(csrf, 'quote', row['id'], row['version'], 'Đặt lịch khi khách đồng ý')
    if events:
        rows = ''.join(f'<li>V{ver} · {escape(actor)} · {escape(stamp)} · {follow.OUTCOMES[state]} '
                       f'{escape(label_day(day))} · {escape(text)}</li>' for ver,state,text,day,actor,stamp in events)
        note += f'<details><summary>Lịch sử theo dõi ({len(events)})</summary><ul>{rows}</ul></details>'
    status = ' · '.join(filter(None, [label, *badges])) or 'Đang theo dõi'
    name = row['product'] if grouped else row['customer'] + ' · ' + row['product']
    return f"""<article class="follow-row" id="quote-{row['id']}">
<p class="follow-tag">{escape(status)}</p><h3>{escape(name)}</h3>
<p>{code} · {escape(dates)}</p>{note}</article>"""


def forecast_card(db, row, role, actor, csrf):
    title = ' · '.join(filter(None, [row[k] for k in ('customer','product','dosage','packaging','unit')]))
    name = f' · {escape(row["responsible"])}' if role=='manager' else ''
    return f"""<article class="follow-row" id="reorder-{row['line']}"><p class="follow-tag">Dự kiến {label_day(row['due'])}{name}</p>
<h3>{escape(title)}</h3><p>Đơn gần nhất {label_day(row['placed'])} · {row['count']} ngày đặt hàng · Chu kỳ {row['interval']} ngày</p>
{schedule_form(db, role, actor, csrf, 'reorder', row['line'], 0, row['product'])}</article>"""


ACTIONS = {
    'appointment': 'Đến hẹn', 'scheduled': 'Đã có lịch', 'recent': 'Đã liên hệ',
    'expired': 'Rà lại hiệu lực', 'check': 'Kiểm tra dữ liệu', 'contact': 'Hỏi phản hồi',
    'updated': 'Vừa cập nhật',
}


def customer_card(group, history, allowed, manager, csrf, draft, focus, pending=None):
    rows = group['rows']
    key = group['customer_id']
    action = group['action']
    appointment = group['appointment']
    people = ', '.join(dict.fromkeys(r['responsible'] for r in rows))
    owner = f' · {escape(people)}' if manager else ''
    opened = ' open' if focus == str(key) else ''
    label = ACTIONS[action]
    if group['updated_today'] and action in ('expired', 'check'):
        label += ' · Có cập nhật hôm nay'
    if appointment and group['care_due']:
        label += ' ' + label_day(group['care_due'])
    if action == 'scheduled' and not appointment:
        label = 'Nhắc nội bộ'
    hint = f'<a href="{URL}?tab=all&amp;customer={key}">Tất cả báo giá của khách →</a>'
    guidance = group['guidance']
    if pending:
        hint += f'<a href="{escape(pending["href"])}">Rà {pending["count"]} hồ sơ quá hẹn →</a>'
        guidance = 'Kiểm tra hồ sơ quá hẹn của cùng khách trước khi liên hệ. ' + guidance
    if appointment:
        hint += (f'<a href="{QUEUE_URL}?care={appointment}#care-{appointment}">'
                f'Mở lịch hẹn {escape(label_day(group["care_due"]))} →</a>')
    cards = ''.join(quote_card(r, history[r['id']], allowed, manager, csrf, draft,
                               grouped=True, can_schedule=not appointment) for r in rows)
    return f"""<details class="follow-customer" id="customer-{key}"{opened}>
<summary><span class="follow-name"><strong>{escape(group["customer"])}</strong>
<small>KH-{key:06d}{owner} · {group['count']} báo giá cần xem</small></span>
<span class="follow-step" data-action="{action}"><b>{label}</b>
<span>{escape(guidance)}</span></span>{home_icon('arrow-right')}</summary>
<div class="follow-quotes">{hint}{cards}</div></details>"""


def pending_card(group, focus, sent):
    key = group['customer_id']
    opened = ' open' if focus == str(key) else ''
    links = ''
    if group['appointment']:
        appointment = group['appointment']
        links += (f'<a href="{QUEUE_URL}?care={appointment}#care-{appointment}">'
                  f'Mở lịch hẹn {label_day(group["care_due"])} →</a>')
    if sent:
        links += f'<a href="{URL}?tab=all&amp;customer={key}">Rà các báo giá đã gửi →</a>'
    items = []
    for r in group['rows']:
        title, tip = follow.PENDING_STEPS[r['state']]
        handler = escape(r['handler']) if r['assigned'] else 'Cần xác nhận người xử lý'
        items.append(f"""<article class="follow-row follow-pending">
<div><p class="follow-tag">{title} · Khách cần {label_day(r['due'])}</p>
<h3>{escape(r['product'])}</h3><p>Người xử lý · {handler}</p><p>{tip}</p></div>
<a class="button" href="/quotations/{r['id']}">Mở BG-{r['id']:06d} · V{r['version']}</a></article>""")
    first = follow.PENDING_STEPS[group['rows'][0]['state']][0]
    return f"""<details class="follow-customer" id="customer-{key}"{opened}>
<summary><span class="follow-name"><strong>{escape(group['customer'])}</strong>
<small>KH-{key:06d} · {group['count']} hồ sơ · Hạn sớm nhất {label_day(group['due'])}</small></span>
<span class="follow-step" data-action="check"><b>{first}</b>
<span>{escape(group['guidance'])}</span></span>{home_icon('arrow-right')}</summary>
<div class="follow-quotes">{links}{''.join(items)}</div></details>"""


def page(db, role, actor, allowed, current, csrf, query, *, draft=None, error='', user=None):
    draft = draft or {}
    quotes = sorted(follow.quote_rows(db, role, actor, current),
                    key=lambda r:(r['priority'], r['valid_until'] or '9999', -r['id']))
    groups = follow.customer_groups(quotes, current)
    pending = follow.pending_groups(db, user, allowed, current)
    pending_by_customer = {g['customer_id']: g for g in pending}
    due = sum(group['count'] for group in groups)
    repeat = follow.forecasts(db, role, actor, current)
    signed = [r for r in quotes if r['signed']]
    lost = [r for r in quotes if r['lost']]
    orders = sum(bool(r['so']) for r in quotes)
    rate = (f'{100 * len(signed)/len(quotes):.1f}%'.replace('.', ',') if quotes else '—')
    tabs = {'due':('Cần xem', groups), 'repeat':('Tái đơn', repeat), 'all':('Đã gửi', quotes),
            'signed':('Đã ký', signed), 'lost':('Không chốt', lost)}
    if pending or query.get('tab') == ['pending']:
        tabs = {'pending': ('Quá hẹn báo giá', pending), **tabs}
    default = 'due' if due or not repeat else 'repeat'
    if pending and not due:
        default = 'pending'
    key = query.get('tab',[default])[0]
    if key not in tabs:
        key = 'due'
    raw = query.get('page',['1'])[0]
    number = max(1,int(raw)) if raw.isascii() and raw.isdigit() and len(raw)<=6 else 1
    focus = draft.get('quote') or query.get('focus',[''])[0]
    match = next((r for r in quotes if str(r['id']) == focus), None)
    customer = str(match['customer_id']) if match else ''
    if draft:
        key = 'due' if match and match['reminders'] else 'all'
    elif query.get('saved') == ['1']:
        key = 'due' if any(str(g['customer_id']) == customer for g in groups) else 'all'
    title, rows = tabs[key]
    customer_filter = query.get('customer', [''])[0] if key == 'all' and not draft else ''
    suffix = ''
    if customer_filter:
        rows = [r for r in rows if str(r['customer_id']) == customer_filter]
        if rows:
            title = f"{rows[0]['customer']} · KH-{rows[0]['customer_id']:06d} · {len(rows)} báo giá"
            suffix = f"&amp;customer={rows[0]['customer_id']}"
    if key == 'pending':
        customer = query.get('customer', [''])[0]
        number = next((i//10+1 for i,g in enumerate(rows) if str(g['customer_id']) == customer), number)
    elif focus:
        field = 'customer_id' if key == 'due' else 'line' if key == 'repeat' else 'id'
        wanted = customer if key == 'due' else focus
        number = next((i//10+1 for i, row in enumerate(rows) if str(row[field]) == wanted), number)
    nav = ''.join(f'<a href="{URL}?tab={k}"{" aria-current=page" if key==k else ""}>{label} ({len(entries)})</a>'
                  for k,(label,entries) in tabs.items())
    pages = max(1, (len(rows)+9)//10)
    number = min(number, pages)
    subset = rows[(number-1)*10:number*10]
    if key == 'pending':
        counts = Counter(r['state'] for g in pending for r in g['rows'])
        title = f'{len(pending)} khách · {sum(counts.values())} hồ sơ quá hẹn'
        description = ('Đã qua ngày khách cần báo giá và ERP chưa ghi nhận gửi. Kiểm tra trao đổi thực tế '
                       'và thống nhất một người liên hệ cho mỗi khách.')
        sent = {r['customer_id'] for r in quotes}
        cards = ''.join(pending_card(g, customer, g['customer_id'] in sent) for g in subset)
        if cards:
            steps = ''.join(f'<li><b>{counts[state]}</b> {step}</li>'
                            for state,(step, _) in follow.PENDING_STEPS.items() if counts[state])
            cards = f'<ul class="follow-counts" aria-label="Hồ sơ theo bước xử lý">{steps}</ul>' + cards
    elif key == 'repeat':
        description = ('Gợi ý từ 7 ngày trước kỳ dự kiến. Dùng trung vị dưới của khoảng cách giữa tối đa 6 ngày đặt '
                       'cùng sản phẩm và quy cách. Chỉ hẹn khi khách xác nhận.')
        cards = ''.join(forecast_card(db, row, role, actor, csrf) for row in subset)
    elif key == 'due':
        title = f'{len(groups)} khách cần xem · {due} báo giá'
        description = ('Mở từng khách, xem lịch trước khi gọi và ghi kết quả từng báo giá.'
                       if groups else 'Xem lịch hẹn đã xác nhận tại Bàn làm việc.')
        history = follow.history(db, [r['id'] for g in subset for r in g['rows']])
        cards = ''.join(customer_card(g, history, allowed, role=='manager', csrf, draft, customer,
                                      pending_by_customer.get(g['customer_id']))
                        for g in subset)
    else:
        description = 'Mỗi dòng là một báo giá. Chọn Cần xem để xử lý theo khách hàng.'
        history = follow.history(db, [r['id'] for r in subset])
        cards = ''.join(quote_card(r, history[r['id']], allowed, role=='manager', csrf, draft) for r in subset)
    if customer_filter:
        description = 'Chỉ hiện báo giá của khách này trong phạm vi được xem. Chọn Đã gửi để bỏ lọc.'
    if not cards:
        cards = '<p>Chưa có mục nào trong danh sách này.</p>'
    if pages > 1:
        links = ''.join(f'<a href="{URL}?tab={key}{suffix}&amp;page={n}">{label}</a>'
                        for n,label in ((number-1,'Trang trước'),(number+1,'Trang sau')) if 1<=n<=pages)
        cards += f'<nav aria-label="Trang kết quả">Trang {number}/{pages}{links}</nav>'
    message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    if not error and query.get('saved') == ['1'] and match:
        target = f'#customer-{customer}' if key == 'due' else f'#quote-{match["id"]}'
        go = 'Xem tiếp khách này' if key == 'due' else 'Xem kết quả vừa lưu'
        message = (f'<p class="follow-saved" role="status">Đã lưu kết quả BG-{match["id"]:06d}. '
                   f'<a href="{target}">{go} →</a></p>')
    scope = 'Toàn phòng' if role == 'manager' else 'Khách tôi phụ trách'
    if key == 'pending' and role != 'manager':
        scope = 'Hồ sơ tôi xử lý'
    heading = 'Báo giá cần xử lý' if key == 'pending' else 'Theo dõi sau báo giá'
    return f"""<div class="follow">
<header class="page-intro"><div><h1>{heading}</h1><p>{scope} · {label_day(current)}</p></div>
<a href="{QUEUE_URL}#desk-care">{home_icon('calendar')} Lịch hẹn</a></header>
<nav aria-label="Lọc báo giá">{nav}</nav>{message}
<section class="panel"><h2>{escape(title)}</h2><p class="subtle">{description}</p>{cards}</section>
<details class="follow-info"><summary>Thống kê và cách nhắc việc</summary>
<div class="follow-metrics"><div>Đã gửi<b>{len(quotes)}</b></div><div>Đánh dấu đã ký<b>{len(signed)}</b></div>
<div>Tỷ lệ ký<b>{rate}</b></div><div>Có đơn liên kết<b>{orders}</b></div></div>
<p>Đếm theo báo giá đã gửi ở phiên bản hiện tại. Trạng thái ký lấy từ cơ hội CRM hoặc xác nhận của nhân viên.
Nhiều báo giá có thể cùng một hợp đồng. Đơn bán hàng được đếm riêng.</p>
<p>Nhắc nội bộ sau 2 ngày gửi và trong 3 ngày trước hạn. Báo giá hết hạn cần kiểm tra lại.
Lịch khách xác nhận được quản lý tại Bàn làm việc.</p></details></div>"""
