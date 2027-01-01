"""Follow-up queue and conversion, scoped to the current CRM owner."""
from html import escape

from daily_queue_views import hidden, QUEUE_URL
import sales_followup as follow
from sales_followup import URL
from sales_care_views import label_day, schedule_form


def desk(db, role, actor, current):
    if not role:
        return ''
    due = [r for r in follow.quote_rows(db, role, actor, current) if r['reminders']]
    expiry = sum(r['priority'] == 0 for r in due)
    repeat = len(follow.forecasts(db, role, actor, current))
    return (f'<p><a href="{URL}"><strong>Theo dõi sau báo giá</strong> · {len(due)} cần xem'
            f' · {expiry} sắp hết hạn · {repeat} gợi ý tái đơn →</a></p>')


def form(row, csrf, draft):
    focused = draft.get('quote') == str(row['id'])
    values = draft if focused else {}
    options = ''.join(f'<option value="{key}"{" selected" if values.get("outcome")==key else ""}>{name}</option>'
                      for key, name in follow.OUTCOMES.items()
                      if (key == 'open') == (row['outcome'] in ('lost', 'signed'))
                      and not (row['so'] and key in ('wait','lost')))
    fields = (hidden('csrf', csrf) + hidden('quote', row['id']) + hidden('version', row['version'])
              + hidden('event', row['event_id'] or 0))
    return f"""<details class="action-panel"{' open' if focused else ''}><summary>Cập nhật kết quả</summary>
<form method="post" action="{URL}">{fields}<div class="follow-fields">
<label>Kết quả<select name="outcome" required><option value="">Chọn kết quả</option>{options}</select></label>
<label>Ngày hỏi lại hoặc ngày ký<input name="on_day" type="date" value="{escape(values.get('on_day',''))}"></label></div>
<label>Lý do hoặc số hợp đồng<textarea name="note" maxlength="600" required rows="2">{escape(values.get('note',''))}</textarea></label>
<small>Khách cân nhắc cần ngày hỏi lại. Đã ký cần ngày ký và số hợp đồng. Ghi nhận này chỉ dùng để theo dõi.</small>
<button>Lưu kết quả</button></form></details>"""


def quote_card(row, events, allowed, manager, csrf, draft):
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
    if events:
        rows = ''.join(f'<li>V{ver} · {escape(actor)} · {escape(stamp)} · {follow.OUTCOMES[state]} '
                       f'{escape(label_day(day))} · {escape(text)}</li>' for ver,state,text,day,actor,stamp in events)
        note += f'<details><summary>Lịch sử theo dõi ({len(events)})</summary><ul>{rows}</ul></details>'
    status = ' · '.join(filter(None, [label, *badges])) or 'Đang theo dõi'
    return f"""<article class="follow-row" id="quote-{row['id']}">
<p class="follow-tag">{escape(status)}</p><h3>{escape(row['customer'])} · {escape(row['product'])}</h3>
<p>{code} · {escape(dates)}</p>{note}</article>"""


def forecast_card(db, row, role, actor, csrf):
    title = ' · '.join(filter(None, [row[k] for k in ('customer','product','dosage','packaging','unit')]))
    name = f' · {escape(row["responsible"])}' if role=='manager' else ''
    return f"""<article class="follow-row" id="reorder-{row['line']}"><p class="follow-tag">Dự kiến {label_day(row['due'])}{name}</p>
<h3>{escape(title)}</h3><p>Đơn gần nhất {label_day(row['placed'])} · {row['count']} ngày đặt hàng · Chu kỳ {row['interval']} ngày</p>
{schedule_form(db, role, actor, csrf, 'reorder', row['line'], 0, row['product'])}</article>"""


def page(db, role, actor, allowed, current, csrf, query, *, draft=None, error=''):
    draft = draft or {}
    quotes = sorted(follow.quote_rows(db, role, actor, current),
                    key=lambda r:(r['priority'], r['valid_until'] or '9999', -r['id']))
    due = [r for r in quotes if r['reminders']]
    repeat = follow.forecasts(db, role, actor, current)
    signed = [r for r in quotes if r['signed']]
    lost = [r for r in quotes if r['lost']]
    orders = sum(bool(r['so']) for r in quotes)
    rate = (f'{100 * len(signed)/len(quotes):.1f}%'.replace('.', ',') if quotes else '—')
    tabs = {'due':('Cần xem', due), 'repeat':('Tái đơn', repeat), 'all':('Đã gửi', quotes),
            'signed':('Đã ký', signed), 'lost':('Không chốt', lost)}
    key = query.get('tab',['due' if due or not repeat else 'repeat'])[0]
    if key not in tabs:
        key = 'due'
    raw = query.get('page',['1'])[0]
    number = max(1,int(raw)) if raw.isascii() and raw.isdigit() and len(raw)<=6 else 1
    if draft:
        key = 'all'
        number = next((i//10+1 for i,r in enumerate(quotes) if str(r['id']) == draft.get('quote')), 1)
    title, rows = tabs[key]
    focus = query.get('focus', [''])[0]
    if focus and not draft:
        field = 'line' if key == 'repeat' else 'id'
        number = next((i//10+1 for i, row in enumerate(rows) if str(row[field]) == focus), number)
    nav = ''.join(f'<a href="{URL}?tab={k}"{" aria-current=page" if key==k else ""}>{label} ({len(entries)})</a>'
                  for k,(label,entries) in tabs.items())
    pages = max(1, (len(rows)+9)//10)
    number = min(number, pages)
    subset = rows[(number-1)*10:number*10]
    if key == 'repeat':
        description = ('Gợi ý từ 7 ngày trước kỳ dự kiến. Dùng trung vị dưới của khoảng cách giữa tối đa 6 ngày đặt '
                       'cùng sản phẩm và quy cách. Chỉ hẹn khi khách xác nhận.')
        cards = ''.join(forecast_card(db, row, role, actor, csrf) for row in subset)
    else:
        description = ('Nhắc sau 2 ngày gửi và trong 3 ngày trước hạn. Lịch đã hẹn được giữ tại Bàn làm việc. '
                       'Các nhắc việc chỉ hiển thị nội bộ.')
        history = follow.history(db, [r['id'] for r in subset])
        cards = ''.join(quote_card(r, history[r['id']], allowed, role=='manager', csrf, draft) for r in subset)
    if not cards:
        cards = '<p>Chưa có mục nào trong danh sách này.</p>'
    if pages > 1:
        links = ''.join(f'<a href="{URL}?tab={key}&amp;page={n}">{label}</a>'
                        for n,label in ((number-1,'Trang trước'),(number+1,'Trang sau')) if 1<=n<=pages)
        cards += f'<nav aria-label="Trang kết quả">Trang {number}/{pages}{links}</nav>'
    message = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    if query.get('saved') == ['1']:
        message = '<p role="status">Đã lưu kết quả vào lịch sử theo dõi.</p>'
    scope = 'Toàn phòng' if role == 'manager' else 'Khách tôi phụ trách'
    return f"""<div class="follow"><a href="{QUEUE_URL}#desk-care">← Lịch hẹn tại Bàn làm việc</a>
<header class="page-intro"><h1>Theo dõi sau báo giá</h1><p>{scope} · {label_day(current)}</p></header>
<div class="follow-metrics"><div>Đã gửi<b>{len(quotes)}</b></div><div>Đã ký hợp đồng<b>{len(signed)}</b></div>
<div>Tỷ lệ ký<b>{rate}</b></div><div>Có đơn liên kết<b>{orders}</b></div></div>
<p class="subtle">Tính trên các báo giá có phiên bản hiện tại đã gửi. Hợp đồng dựa trên cơ hội đã ký trong CRM hoặc xác nhận của NVKD. Đơn bán hàng được đếm riêng.</p>
<nav aria-label="Lọc báo giá">{nav}</nav>{message}
<section class="panel"><h2>{title}</h2><p class="subtle">{description}</p>{cards}</section></div>"""
