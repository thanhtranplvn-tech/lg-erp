"""SO and production planning controls. Rendering does not create any relationships."""
from collections import defaultdict
from html import escape

from daily_queue_views import hidden
from manufacturing_orders import ORDER_URL, PO_URL, can_track_po, sales_order_code
from production_plans import rows
from so_tracking_views import date_label, form, number
import so_plan_links as links


def draft_source(db, scope, values):
    raw = values.get('so_line')
    if not raw:
        return values, ''
    try:
        line, available = links.seed(db, scope, raw)
    except ValueError as error:
        return {}, f'<p class="alert">{escape(str(error))}</p>'
    except PermissionError:
        return {}, '<p class="alert">Dòng đơn không còn phù hợp. Kiểm tra lại đơn bán hàng trước khi tạo kế hoạch.</p>'
    if 'so_revision' not in values:
        values = {k:line[k] for k in ('product','unit','dosage','packaging','customer_id','delivery')}
        values.update(quantity=available, so_revision=line['revision'])
    source = (hidden('so_line',raw) + hidden('so_revision',values['so_revision'])
              + f'<p><a href="{PO_URL}/{line["po_id"]}#so-plan-{line["id"]}">{sales_order_code(line["po_id"])}'
                f' · Dòng #{line["id"]}</a> · {escape(line["customer"])}</p>'
                f'<p>Đơn còn {number(available)} {escape(line["unit"])} cần lập kế hoạch. '
                'Sau khi phát hành, KHVT xác nhận liên kết trên đơn bán hàng.</p>')
    return values, source


def sale_links(db, scope, plan):
    if not scope:
        return ''
    # The viewer needs access to both the selected plan version and the originating SO.
    result = []
    for line, po, owner, ordered, action, version in db.execute("""
        WITH related AS (
          SELECT line_id,1 AS ordered,'order' AS action,NULL AS version FROM manufacturing_orders
           WHERE plan_id=:plan AND line_id IS NOT NULL
          UNION ALL
          SELECT e.line_id,0,e.action,e.version FROM so_plan_events e WHERE e.plan_id=:plan
           AND e.id=(SELECT max(id) FROM so_plan_events WHERE plan_id=:plan) AND e.action<>'unlink')
        SELECT DISTINCT l.id,l.po_id,c.owner,r.ordered,r.action,r.version FROM related r
        JOIN customer_po_lines l ON l.id=r.line_id JOIN customer_pos p ON p.id=l.po_id
        JOIN customers c ON c.id=p.customer_id ORDER BY ordered DESC, l.id""", dict(plan=plan['id'])):
        if not can_track_po(scope,owner):
            continue
        if action == 'draft' and not scope['plan_editor'] and not (scope['planning'] and plan['published_version']):
            continue
        if action=='link' and version>plan['version']:
            continue
        if ordered:
            label = 'Theo lệnh sản xuất'
        elif action=='draft':
            label = 'Nguồn lập nháp · Chưa nối'
        else:
            label = f'KHVT đã nối bản V{version}'
            if version != plan['published_version']:
                label += ' · Cần đối chiếu lại'
        href = f'{PO_URL}/{po}#so-plan-{line}'
        if all(href not in link for link in result):
            result.append(f'<a href="{href}">{sales_order_code(po)} · Dòng #{line} · {label}</a>')
    return f'<nav class="filters" aria-label="Đơn bán hàng liên quan">{"".join(result)}</nav>' if result else ''


def load(db, scope, row):
    sale = row['id']
    orders = defaultdict(dict)
    for line, plan, version in db.execute("""
        SELECT DISTINCT l.id,p.id,p.published_version FROM customer_po_lines l
        JOIN manufacturing_orders m ON m.line_id=l.id
        JOIN production_plans p ON p.id=m.plan_id WHERE l.po_id=? AND p.published_version IS NOT NULL""", (sale,)):
        orders[line][plan] = version
    history = defaultdict(list)
    if scope['planning'] or scope['plan_editor'] or scope['director']:
        for ev in rows(db, """
            SELECT e.*,p.published_version,datetime(e.stamp,'+7 hours') AS local_time
              FROM so_plan_events e JOIN customer_po_lines l ON l.id=e.line_id
              JOIN production_plans p ON p.id=e.plan_id
             WHERE l.po_id=? AND (p.published_version IS NOT NULL OR ?)
             ORDER BY e.id DESC""", (sale,scope['plan_editor'])):
            history[ev['line_id']].append(ev)
    offers = links.available_plans(db, row['customer_id']) if scope['planning'] else []
    return links.statuses(db), orders, history, offers


def line_panel(data, scope, sale, line, csrf, values):
    states, orders, history, offers = data
    key = line['id']
    assigned = states.get(key,[])
    available = line['quantity'] - line['allocated'] - links.pending(assigned)
    can_link = scope['planning']
    can_draft = scope['plan_editor'] and available>0
    active = values.get('line')==str(key) and values.get('action') in ('so_plan_link','so_plan_unlink')
    content = []
    seen = set()
    prefix = hidden('line', key)
    for x in assigned:
        plan, version = x['plan_id'],x['version']
        seen.add(plan)
        href = f'/production-plans/{plan}?version={version}'
        state = 'Đã có lệnh' if x['ordered'] else 'Dự kiến · Chưa có lệnh'
        label = (f'<p><a href="{href}">KHSX-{plan:06d} · V{version}</a> · '
                 f'{number(x["quantity"])} {escape(x["unit"])} · {state}</p>')
        if x['issue']:
            label += f'<p class="alert">{escape(x["issue"])}</p>'
        elif can_link and x['quantity']>x['used']:
            label += f'<p>Còn {number(x["quantity"]-x["used"])} {escape(x["unit"])} cần lập lệnh.</p>'
            label += (f'<div class="filters"><a href="{ORDER_URL}/new?line={key}&amp;plan={plan}">'
                      'Lập lệnh theo kế hoạch này →</a></div>')
        if can_link and (not x['ordered'] or x['issue']):
            target = f'{plan}:{version}:{x["id"]}'
            retry = active and values.get('action')=='so_plan_unlink' and values.get('target')==target
            reason = escape(values.get('reason','')) if retry else ''
            fields = (prefix + hidden('target',target)
                      + f'<label>Lý do gỡ<input name="reason" value="{reason}" required maxlength="240"></label>')
            label += (f'<details{" open" if retry else ""}><summary>Gỡ liên kết dự kiến</summary>'
                      '<p>Giữ nguyên kế hoạch và mọi lệnh đã lập.</p>'
                      + form(sale,csrf,'so_plan_unlink',fields,'Xác nhận gỡ') + '</details>')
        content.append(label)
    for plan,version in orders[key].items():
        if plan not in seen:
            content.append(f'<p><a href="/production-plans/{plan}?version={version}">KHSX-{plan:06d}</a> · Theo lệnh sản xuất</p>')
    tools = []
    if can_link and available>0:
        retry = active and values.get('action')=='so_plan_link'
        options = []
        for plan in offers:
            if plan['quantity'] > available or links.mismatch(plan,dict(line,customer_id=sale['customer_id'])):
                continue
            value = f'{plan["id"]}:{plan["version"]}:{plan["event"]}'
            selected = ' selected' if retry and values.get('target')==value else ''
            delivery = '/'.join(reversed(plan['delivery'].split('-')))
            label = (f'KHSX-{plan["id"]:06d} · V{plan["version"]} · {number(plan["quantity"])} {plan["unit"]} '
                     f'· Lô {plan["lot"]} · Giao {delivery}')
            options.append(f'<option value="{value}"{selected}>{escape(label)}</option>')
        if options:
            reason = escape(values.get('reason','')) if retry else ''
            fields = (prefix + '<label>Kế hoạch đã phát hành<select required name="target">'
                      '<option value="">Chọn kế hoạch</option>' + ''.join(options) + '</select></label>'
                      + f'<label>Căn cứ đối chiếu<input name="reason" value="{reason}" required maxlength="240" '
                        'placeholder="Số hợp đồng, xác nhận sản xuất…"></label>')
            tools.append(form(sale,csrf,'so_plan_link',fields,'Liên kết kế hoạch'))
        else:
            tools.append('<p>Chưa có kế hoạch phát hành phù hợp. Đối chiếu mã khách, sản phẩm, quy cách, đơn vị và số lượng.</p>')
    draft = next((ev for ev in history[key] if ev['action']=='draft' and not ev['published_version']),None)
    if draft:
        tools.append(f'<p><a href="/production-plans/{draft["plan_id"]}">Mở KHSX-{draft["plan_id"]:06d} đang chờ phát hành →</a></p>')
    elif can_draft:
        tools.append(f'<div class="filters"><a href="/production-plans/new?so_line={key}">Lập kế hoạch từ dòng đơn này →</a></div>')
    if tools:
        title = 'Liên kết kế hoạch sản xuất' if can_link else 'Lập kế hoạch sản xuất'
        content.append(f'<details{" open" if active or draft else ""}><summary>{title}</summary>'
                       f'<p>Còn {number(available)} {escape(line["unit"])} chưa lên kế hoạch hoặc lệnh.</p>'
                       + ''.join(tools) + '</details>')
    if history[key]:
        trail = []
        for event in history[key]:
            plan,version = event['plan_id'],event['version']
            label = {'draft':'Lập nháp','link':'Liên kết','unlink':'Gỡ'}[event['action']]
            trail.append(f'<li>{label} <a href="/production-plans/{plan}?version={version}">KHSX-{plan:06d} · V{version}</a>'
                         f' · {escape(event["actor"])} · {escape(event["local_time"])} · {escape(event["reason"])}</li>')
        content.append('<details><summary>Lịch sử liên kết kế hoạch</summary><ol>' + ''.join(trail) + '</ol></details>')
    return f'<div id="so-plan-{key}">{"".join(content)}</div>'
