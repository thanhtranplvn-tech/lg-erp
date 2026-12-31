import json
from html import escape
from products import today
import revenue_sources

from daily_queue_views import hidden
from so_tracking import TEAMS, collection_status, financials, pricing_basis, records
from decimal import Decimal


def date_label(value):
    if not value:
        return 'Chưa xác nhận'
    day = value[:10]
    return f'<time datetime="{escape(day)}">{escape("/".join(reversed(day.split("-"))))}</time>'


def number(value):
    return f'{value:,}'.replace(',', '.')


def stat(label, value, unit='', *, main=False):
    css = ' class="so-primary"' if main else ''
    suffix = f' <small>{escape(unit)}</small>' if unit else ''
    return f'<div{css}><dt>{label}</dt><dd>{value}{suffix}</dd></div>'


def form(row, csrf, action, fields, button):
    return (f'<form method="post" action="/records/customer-pos/{row["id"]}" class="so-form">'
            + hidden('csrf', csrf) + hidden('revision', row['revision']) + hidden('action', action) + fields
            + f'<button>{button}</button></form>')


def forecast_form(row, line, item, csrf, values):
    forecast = item['forecast']
    saved = dict(forecast) if forecast else {}
    active = values.get('action') == 'so_forecast' and values.get('line') == str(line['id'])
    if active:
        saved.update(values)
    options = ''.join(f'<option value="{key}"{" selected" if saved.get("team", "planning") == key else ""}>{label}</option>'
                    for key, label in TEAMS.items())
    fields = (hidden('line', line['id']) + f'<label>Phòng xử lý tiếp<select name="team">{options}</select></label>'
            f'<label>Hạn phòng phản hồi<input type="date" name="response_due" value="{escape(saved.get("response_due", ""))}"></label>'
            f'<label>Ngày dự kiến giao tiếp<input type="date" name="next_delivery" value="{escape(saved.get("next_delivery", saved.get("expected", "")))}"></label>'
            f'<label>Việc đang chờ<input maxlength="240" name="blocker" value="{escape(saved.get("blocker", ""))}" '
            'placeholder="Ví dụ: chờ xác nhận bản in hộp"></label>')
    return (f'<details{" open" if active else ""}><summary>Cập nhật dự kiến giao</summary>'
            + form(row, csrf, 'so_forecast', fields, 'Lưu tiến độ') + '</details>')


def product(row, line, item, scope, csrf, values, detail, care, planning=''):
    unit = line['unit']
    metrics = (stat('Đã đặt', number(line['quantity']), unit) + stat('Đã chốt sản lượng', number(item['made']), unit)
             + stat('Sản lượng lô QA duyệt', number(item['released']), unit) + stat('Đã xuất kho', number(item['sent']), unit)
             + stat('Khách đã nhận', number(item['received']), unit)
             + stat('Có thể giao ngay', number(item['ready']), unit, main=True))
    if not item['lots']:
        metrics = stat('Đã đặt', number(line['quantity']), unit) + stat('Có thể giao ngay', '0', unit, main=True)
    forecast = item['forecast']
    pending = max(0, line['quantity'] - item['sent'])
    steps = ' · '.join(item['steps']) or 'KHVT – Kho · Chưa có lệnh liên kết với dòng này'
    if item['received'] >= line['quantity']:
        headline = 'Đã giao đủ số lượng đặt'
    elif not pending:
        headline = 'Đã xuất đủ · Chờ xác nhận khách nhận hàng'
    elif item['ready']:
        blocked = [step for step in item['steps'] if step not in ('Kho có thể giao', 'Đã xuất hết lô')]
        headline = 'Phần còn lại · ' + ' · '.join(escape(step) for step in blocked) if blocked else 'Sẵn sàng giao hàng'
    else:
        headline = escape(steps)
    remaining = ''
    if pending:
        expected = forecast['expected'] if forecast else ''
        eta = 'Dự kiến giao tiếp ' + date_label(expected) if expected else 'KHVT – Kho đang xác nhận ngày giao tiếp'
        remaining = f'<p>Còn phải xuất <strong>{number(pending)} {escape(unit)}</strong> · {eta}</p>'
        if forecast:
            note = escape(forecast['blocker'])
            response = ' · Hạn phản hồi ' + date_label(forecast['response_due']) if forecast['response_due'] else ''
            remaining += f'<p>{TEAMS[forecast["team"]]}{(" · " + note) if note else ""}{response}</p>'

    evidence = ''
    if item['lots']:
        lots = []
        for mo, code, step, quality_id in item['lots']:
            title = escape(code or 'Chưa có số lô')
            if quality_id and scope['quality_view']:
                title = f'<a href="/records/quality-lots/{quality_id}">{title}</a>'
            lots.append(f'<li>{escape(mo)} · {title} · {escape(step)}</li>')
        evidence = '<ul>' + ''.join(lots) + '</ul>'
    if item['sent'] > item['received']:
        remaining += f'<p>Đã xuất, chờ khách xác nhận · {number(item["sent"]-item["received"])} {escape(unit)}</p>'
    receipts = ''.join(f'<li>Xuất {date_label(r["happened"])} · {escape(r["reference"])} · Lô {escape(r["lot_code"])} · '
                     f'{number(r["quantity"])} {escape(unit)} · Đã nhận {number(r["received"])} · '
                     f'Lần nhận cuối {date_label(r["received_on"])}'
                     + (f' · <a href="/deliveries/{r["delivery_id"]}">GH-{r["delivery_id"]:06d}</a>'
                        if r['delivery_id'] and any(scope.get(k) for k in ('sales','finance','director','admin','planning')) else '')
                     + '</li>' for r in item['receipts'])
    if receipts:
        evidence += f'<h4>Các đợt giao</h4><ul>{receipts}</ul>'
    edit = forecast_form(row, line, item, csrf, values) if scope['admin'] or scope['planning'] else ''
    spec = ' · '.join(escape(line[k]) for k in ('dosage', 'packaging') if line[k])
    return (f'<article class="panel so-product" id="so-line-{line["id"]}"><header><h2>{escape(line["product"])}</h2>'
            f'<span>{spec}</span></header><p class="so-state">{headline}</p><dl class="so-metrics">{metrics}</dl>'
            f'{remaining}{planning}<details><summary>Lô, chứng từ và thao tác</summary>{evidence}{detail}{care}</details>{edit}</article>')


def margin_panel(db, row, scope, csrf, values):
    editable = scope['finance'] or scope['admin']
    if not editable and not scope['director'] and scope['quote_role'] != 'management':
        return ''
    history = list(records(db, 'SELECT * FROM so_margin_reviews WHERE po_id=? ORDER BY id DESC', (row['id'],)))
    from factory_controls import plan_costs
    approved = plan_costs(db, row['id'])
    basis, _, _ = pricing_basis(db, row['id'])
    main = '<p>Chưa xác nhận đủ chi phí.</p>'
    trail = []
    for item in history:
        actual = item['materials'] + item['production'] + item['other']
        net = item['revenue']
        profit = net - actual
        rate = f'{Decimal(profit) * 100 / net:.2f}'.replace('.', ',') + '%'
        if not trail:
            if item['basis'] != basis:
                main = '<p class="alert">Đơn đã thay đổi. Kế toán cần đối chiếu lại chi phí.</p>'
            else:
                metrics = (stat('Doanh thu thuần', number(net) + ' đ') + stat('Giá vốn thực tế', number(actual) + ' đ')
                           + stat('Lãi gộp', number(profit) + ' đ', main=True) + stat('Biên lãi gộp', rate))
                diff = actual - item['planned']
                main = f'<dl class="so-metrics">{metrics}</dl>'
                if diff:
                    label = 'vượt' if diff > 0 else 'thấp hơn'
                    main += f'<p>Giá vốn {label} dự toán {number(abs(diff))} đ.</p>'
        trail.append(f'<li>{escape(item["recorded"])} UTC · {escape(item["actor"])} · {escape(item["reference"])}'
                     f'<p>Doanh thu {number(net)} · Dự toán {number(item["planned"])} · Vật tư {number(item["materials"])}'
                     f' · Sản xuất {number(item["production"])} · Khác {number(item["other"])}'
                     f' · Lãi gộp {number(profit)} đ ({rate})</p></li>')
    if approved:
        net, cost = approved
        base_rate = Decimal(net-cost)*100/net
        main += (f'<p>Phương án đã duyệt · Dự toán {number(cost)} đ · Biên theo bảng tính '
                 f'{base_rate:.2f}% trước VAT. Kiểm tra cùng phạm vi chi phí trước khi so sánh.</p>')
        if history and history[0]['basis'] == basis:
            last=history[0]
            change = (1 - Decimal(last['materials']+last['production']+last['other']) / last['revenue'])*100 - base_rate
            main += f'<p>Biên thực tế so với báo giá {change:+.2f} điểm phần trăm.</p>'
    if trail:
        main += f'<details><summary>Lịch sử đối chiếu · {len(trail)}</summary><ol>{"".join(trail)}</ol></details>'
    if editable:
        draft = values if values.get('action') == 'so_margin' else {}
        if approved and not draft:
            draft = {'planned': str(approved[1])}
        fields = ''.join(f'<label>{label} (đ)<input name="{key}" required inputmode="numeric" maxlength="20" '
                         f'value="{escape(draft.get(key, ""))}"></label>'
                         for key, label in [('revenue', 'Doanh thu thuần chưa VAT'), ('planned', 'Tổng giá vốn dự toán'),
                                            ('materials', 'Vật tư Life Gift thực dùng'), ('production', 'Chi phí sản xuất'),
                                            ('other', 'Chi phí khác tính vào giá vốn')])
        fields += (f'<label>Chứng từ và căn cứ phân bổ<input name="reference" required maxlength="240" '
                   f'value="{escape(draft.get("reference", ""))}"></label>'
                   '<label><input type="checkbox" name="confirmed" value="1" required> Đã đối chiếu đủ chi phí, '
                   'loại trừ khoản trùng và vật tư khách cấp.</label>')
        main += (f'<details{" open" if draft else ""}><summary>Xác nhận lãi gộp</summary>'
                 '<p>Nhập số lũy kế của toàn đơn cho cùng kỳ. Mỗi lần xác nhận sẽ lưu một bản mới.</p>'
                 + form(row, csrf, 'so_margin', fields, 'Lưu đối chiếu') + '</details>')
    return '<h3>Lãi gộp theo đơn</h3>' + main


def collection_editor(row, csrf, values, state):
    from manufacturing_orders import form_rows
    from manufacturing_views import line_controls, repeatable

    def installment(i, draft):
        suffix = f'_{i}' if i > 1 else ''
        due = escape(draft.get('due_on', ''))
        amount = escape(draft.get('planned_amount', ''))
        return line_controls(i, 'Đợt', (
            f'<label>Hạn thu<input type="date" name="due_on{suffix}" value="{due}" required></label>'
            f'<label>Số tiền gồm VAT (đ)<input name="planned_amount{suffix}" value="{amount}" '
            'placeholder="2.000.000" maxlength="20" inputmode="numeric" required></label>'))

    active = values.get('action') == 'so_collections' and values.get('revision') == str(row['revision'])
    withdrawing = active and values.get('withdraw') == '1'
    editing = active and not withdrawing
    rows = [dict(due_on=d,planned_amount=number(v)) for d,v in state['terms']] or [{}]
    plan = state['plan']
    reference = plan['reference'] if state['terms'] else ''
    if editing:
        try:
            rows = list(form_rows(values, ('due_on','planned_amount')))
            reference = values.get('reference','')
        except ValueError:
            # Invalid row indices must not break rendering of the existing plan.
            editing = False
    reason = escape(values.get('reason','')) if active else ''
    fields = (f'<label>Hợp đồng hoặc phụ lục<input name="reference" value="{escape(reference)}" '
              'maxlength="120" required></label>')
    if plan:
        fields += (f'<label>Lý do cập nhật<input name="reason" maxlength="240" '
                   f'value="{reason if editing else ""}" required></label>')
    fields += repeatable(rows, installment, 'Thêm đợt thu')
    button = 'Lưu lịch dự thu'
    title = 'Lập lịch dự thu'
    if state['terms']:
        title = 'Đối chiếu và sửa lịch thu'
        button = 'Xác nhận lịch đã đối chiếu'
    panel = (f'<details{" open" if editing else ""}><summary>{title}</summary>'
             f'<p>Nhập lịch theo giá trị hợp đồng <strong>{number(state["total"])} đ</strong>, '
             f'kể cả tiền cọc và các khoản đã thu ({number(state["received"])} đ). '
             'Lưu lịch không ghi nhận tiền thu.</p>'
             '<p>Xếp hạn từ sớm đến muộn. Tiền đã thu được trừ vào đợt sớm nhất, kể cả khi mới lập một phần lịch.</p>'
             + form(row, csrf, 'so_collections', fields, button) + '</details>')
    if state['terms']:
        withdraw = (hidden('withdraw', 1) + '<label>Lý do gỡ lịch<input name="reason" maxlength="240" '
                    f'value="{reason if withdrawing else ""}" required></label>')
        panel += (f'<details{" open" if withdrawing else ""}><summary>Gỡ lịch dự thu</summary>'
                  '<p>Giữ nguyên chứng từ và lịch sử. Số còn thu sẽ chuyển về nhóm chưa có lịch.</p>'
                  + form(row, csrf, 'so_collections', withdraw, 'Xác nhận gỡ lịch') + '</details>')
    return panel


def collection_panel(db, row, scope, csrf, values, summary):
    may_edit = scope['finance'] or scope['admin']
    if not (may_edit or scope.get('ceo')):
        return ''
    current = today()
    state = collection_status(db, row['id'], current, summary)
    parts = ['<h3 id="so-collections">Lịch dự thu theo hợp đồng</h3>']
    if state['stale'] or state['void_alert']:
        reasons = []
        if state['stale']:
            reasons.append('căn cứ đơn đã đổi')
        if state['void_alert']:
            reasons.append('có khoản thu bị hủy')
        parts.append('<p class="alert" role="alert"><strong>Tạm ngừng tính lịch thu</strong> vì ' + ' và '.join(reasons)
                     + '. Kế toán cần đối chiếu và xác nhận lại.</p>')
    if state['valid']:
        plan = state['plan']
        parts.append(f'<p>{escape(plan["reference"])} · Cọc và tiền thu được trừ từ đợt đến hạn sớm nhất.</p>')
        lines = []
        for index, (due, amount) in enumerate(state['terms'], 1):
            owing = state['collection_days'].get(due, 0)
            label = 'Đã thu đủ' if not owing else ('Quá hạn' if due < current else 'Còn thu') + f' {number(owing)} đ'
            badge = ' class="tag overdue-pill"' if owing and due < current else ''
            lines.append(f'<li><span>Đợt {index} · {date_label(due)} · {number(amount)} đ</span>'
                         f'<strong{badge}>{label}</strong></li>')
        parts.append('<ol>' + ''.join(lines) + '</ol>')
    if state['unscheduled']:
        parts.append(f'<p>Còn <strong>{number(state["unscheduled"])} đ</strong> chưa có lịch thu hợp lệ.</p>')
    if not state['total']:
        parts.append('<p>Chỉ lập lịch khi đã có giá trị đơn gồm VAT.</p>')
    elif may_edit:
        parts.append(collection_editor(row, csrf, values, state))
    if state['plan']:
        history = []
        for item in records(db, """SELECT *,datetime(recorded,'+7 hours') AS stamp FROM so_collection_plans
                                   WHERE po_id=? ORDER BY id DESC""", (row['id'],)):
            terms = ' · '.join(f'{date_label(d)} {number(v)} đ' for d,v in json.loads(item['installments']))
            reason = ' · ' + escape(item['reason']) if item['reason'] else ''
            history.append(f'<li>{date_label(item["stamp"])} {escape(item["stamp"][11:])} · {escape(item["actor"])}'
                           f' · {escape(item["reference"])} · Giá trị đơn {number(item["total"])} đ{reason}'
                           f'<p>{terms or "Đã gỡ lịch"}</p></li>')
        parts.append(f'<details><summary>Lịch sử dự thu ({len(history)})</summary><ol>{"".join(history)}</ol></details>')
    return ''.join(parts)


def cash_panel(db, row, lines, scope, csrf, values):
    summary = financials(db, row['id'])
    def cash(value):
        return 'Chưa xác nhận' if value is None else number(value) + ' đ'
    balance = summary['balance']
    metrics = (stat('Giá trị đơn gồm VAT', cash(summary['total'])) + stat('Tiền cọc đã nhận', cash(summary['deposit']))
             + stat('Tổng đã thu (gồm cọc)', cash(summary['received']))
             + stat('Thu vượt giá trị đơn' if balance is not None and balance < 0 else 'Còn phải thu theo đơn',
                   cash(abs(balance) if balance is not None else None), main=True))
    may_edit = scope['finance'] or scope['admin']
    entries = []
    for e in summary['entries']:
        label = {'deposit':'Tiền cọc', 'receipt':'Thu tiền', 'value':'Chốt giá trị đơn'}[e['kind']]
        desc = f'{date_label(e["day"])} · {label} · {cash(e["amount"])} · {escape(e["reference"])} · {escape(e["actor"])}'
        if e['void_by']:
            desc += f' · Đã hủy bởi {escape(e["void_by"])} · {escape(e["void_reason"])}'
        elif may_edit and e['kind'] != 'value':
            fields = hidden('entry', e['id']) + '<label>Lý do hủy<input name="reason" required maxlength="240"></label>'
            desc += '<details><summary>Hủy ghi nhận</summary>' + form(row, csrf, 'so_void', fields, 'Xác nhận hủy') + '</details>'
        entries.append('<li>' + desc + '</li>')
    trail = '<details><summary>Chứng từ và lịch sử</summary><ul>' + ''.join(entries) + '</ul></details>' if entries else ''
    edits = ''
    if may_edit:
        for action, label in [('so_cash', 'Ghi nhận khoản thu'), ('so_value', 'Xác nhận giá trị theo hợp đồng')]:
            if action == 'so_value' and all(line['accepted_pricing'] for line in lines):
                continue
            active = values.get('action') == action
            draft = values if active else {}
            fields = ''
            if action == 'so_cash':
                mark = ' selected' if draft.get('kind') == 'receipt' else ''
                fields = (f'<label>Loại khoản thu<select name="kind"><option value="deposit">Tiền cọc</option>'
                        f'<option value="receipt"{mark}>Thanh toán</option></select></label>'
                        f'<label>Ngày thực thu<input name="day" type="date" required value="{escape(draft.get("day", ""))}"></label>')
            ref = 'Số chứng từ thu' if action == 'so_cash' else 'Hợp đồng hoặc phụ lục'
            fields += (f'<label>Số tiền (đ)<input name="amount" required maxlength="20" inputmode="numeric" '
                     f'placeholder="2.000.000" value="{escape(draft.get("amount", ""))}"></label>'
                     f'<label>{ref}<input name="reference" required maxlength="120" value="{escape(draft.get("reference", ""))}"></label>')
            edits += f'<details{" open" if active else ""}><summary>{label}</summary>' + form(row, csrf, action, fields, 'Lưu') + '</details>'
    if may_edit and today() >= '2027-01-01':
        current = today()[:7]
        history = revenue_sources.by_order(db, row['id'])
        log = ''.join(f'<li>{month[5:]}/{month[:4]} · {number(value)} đ · {escape(ref)} · {escape(actor)}</li>'
                      for month, value, _, ref, actor in history)
        active = values.get('action') == 'so_revenue'
        draft = values if active else {}
        fields = (f'<label>Tháng ghi nhận<input type="month" name="period" required min="2027-01" max="{current}" '
                  f'value="{escape(draft.get("period", current))}"></label>'
                  f'<label>Doanh thu thuần tháng này (đ)<input name="net" required inputmode="numeric" '
                  f'maxlength="20" value="{escape(draft.get("net", ""))}"></label>'
                  f'<label>Hợp đồng và chứng từ ghi nhận<input name="reference" maxlength="120" required '
                  f'value="{escape(draft.get("reference", ""))}"></label>'
                  '<label><input type="checkbox" name="confirmed" required value="1"> '
                  'Đã đối chiếu phần doanh thu chưa VAT của đơn trong tháng.</label>')
        edits += (f'<details{" open" if active else ""}><summary>Doanh thu theo hợp đồng</summary>'
                  '<p>Chỉ ghi phần đã đủ căn cứ theo tháng, không tính tiền cọc. Nhập lại cùng tháng sẽ thay số cũ. '
                  'Nhập 0 để điều chỉnh về 0.</p>'
                  + (f'<ul>{log}</ul>' if log else '') + form(row, csrf, 'so_revenue', fields, 'Xác nhận doanh thu') + '</details>')
    guidance = ''
    if summary['total'] is None:
        guidance = '<p class="subtle">KT–NS cần xác nhận giá trị hợp đồng trước khi tính số tiền còn phải thu.</p>'
    elif not any(e['kind'] != 'value' and not e['void_by'] for e in summary['entries']):
        guidance = '<p class="subtle">Chưa có chứng từ thu được ghi nhận trên ERP cho đơn này.</p>'
    collections = collection_panel(db, row, scope, csrf, values, summary)
    return (f'<section class="panel so-finance" id="so-finance"><h2>Thanh toán của đơn</h2>{guidance}'
            f'<dl class="so-metrics">{metrics}</dl>{collections}{edits}{trail}'
            f'{margin_panel(db, row, scope, csrf, values)}</section>')
