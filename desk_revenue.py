"""Monthly company totals explicitly released for staff. Never infer revenue from orders or receipts."""
import re
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from itertools import groupby

from leave_requests import review_scope
import revenue_sources


URL = '/workplace/revenue'


def initialize(db):
    revenue_sources.initialize(db)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS desk_revenue_publications (
            id INTEGER PRIMARY KEY, month TEXT NOT NULL, actual INTEGER, target INTEGER,
            actor TEXT NOT NULL, published TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (target IS NULL OR (actual IS NOT NULL AND target>0))
        );
        CREATE INDEX IF NOT EXISTS desk_revenue_month ON desk_revenue_publications(month,id);
    """)


def can_publish(user):
    return user[1] == 'admin' or review_scope(user)[0] in ('ceo', 'hr')


def months(current):
    day = date.fromisoformat(current).replace(day=1)
    result = []
    for _ in range(6):
        day = (day - timedelta(days=1)).replace(day=1)
        result.append(day.isoformat()[:7])
    return result[::-1]


def series(db, current):
    periods = months(current)
    rows = db.execute("""SELECT month,id,actual,target,datetime(published,'+7 hours')
                         FROM desk_revenue_publications WHERE id IN (
                            SELECT max(id) FROM desk_revenue_publications
                            WHERE month BETWEEN ? AND ? GROUP BY month)""", (periods[0], periods[-1]))
    data = {month: (version, actual, target, stamp) for month, version, actual, target, stamp in rows}
    return {month: data.get(month, (0, None, None, '')) for month in periods}


def label(month):
    return month[5:] + '/' + month[:4]


def amount(value, month, *, target=False):
    raw = value.strip()
    if not raw:
        return None
    if not re.fullmatch(r'-?(?:[0-9]{1,15}|[1-9][0-9]{0,2}(?:\.[0-9]{3}){1,4})', raw):
        raise ValueError(f'Tháng {label(month)} · Nhập số tiền bằng đồng, ví dụ 8.400.000.000.')
    number = int(raw.replace('.', ''))
    if target and number <= 0:
        raise ValueError(f'Tháng {label(month)} · Kế hoạch cần lớn hơn 0 hoặc để trống.')
    return number


def publish(db, user, current, fields):
    if not can_publish(user):
        raise PermissionError
    if fields.get('confirm') != 'yes':
        raise ValueError('Vui lòng xác nhận số liệu để công bố cho toàn công ty.')
    if fields.get('action') in ('publish_statement', 'withdraw_statement'):
        return revenue_sources.publish_statement(db, user[0], current, fields, amount)
    with db:
        db.execute('BEGIN IMMEDIATE')
        changes = []
        for month, (version, actual, target, _) in series(db, current).items():
            if fields.get('version_' + month) != str(version):
                raise ValueError('Bảng đã thay đổi. Vui lòng kiểm tra lại số liệu mới nhất bên dưới.')
            if 'actual_' + month not in fields or 'target_' + month not in fields:
                raise ValueError('Dữ liệu chưa đầy đủ. Vui lòng tải lại bảng trước khi công bố.')
            if fields.get('withdraw_' + month) == 'yes' and actual is not None:
                value, goal = None, None
            else:
                value = amount(fields.get('actual_' + month, ''), month)
                goal = amount(fields.get('target_' + month, ''), month, target=True)
                if value is None and (actual is not None or goal is not None):
                    raise ValueError(f'Tháng {label(month)} · Nhập doanh thu đã chốt hoặc chọn thu hồi số đã công bố.')
            if (actual, target) != (value, goal):
                changes.append((month, value, goal, user[0]))
        if not changes:
            raise ValueError('Chưa có thay đổi để công bố.')
        db.executemany("""INSERT INTO desk_revenue_publications(month,actual,target,actor)
                          VALUES (?,?,?,?)""", changes)


def money(value):
    return '' if value is None else f'{value:,}'.replace(',', '.')


def rounded(value, precision):
    return format(value.quantize(Decimal(precision), rounding=ROUND_HALF_UP), 'f').rstrip('0').rstrip('.').replace('.', ',')


def percent(value, target):
    if not target:
        return '—'
    rate = Decimal(value) * 100 / target
    shown = rounded(rate, '0.1')
    if shown == '100' and value != target:
        return ('<100' if value < target else '>100') + '%'
    return shown + '%'


def compact(value):
    for base, unit in ((10**12, 'nghìn tỷ'), (10**9, 'tỷ đồng'), (10**6, 'triệu'), (1000, 'nghìn')):
        if abs(value) >= base:
            return rounded(Decimal(value) / base, '0.01'), unit
    return str(value), 'đồng'


def plot(data, selected):
    values = [v for _, actual, goal, _ in data.values() for v in (actual, goal) if v is not None]
    low, high = min(values), max(values)
    spread = max(high - low, abs(high) * .25, abs(low) * .25, 1)

    def ordinate(value):
        return None if value is None else round(50 - (value - (low + high) / 2) / spread * 72, 2)

    points = []
    controls = []
    for i, (month, (_, actual, goal, _)) in enumerate(data.items()):
        x = 25 + 50 * i
        points.append((x, ordinate(actual), ordinate(goal)))
        short = 'T' + str(int(month[5:]))
        if actual is None:
            controls.append(f'<span class="trend-gap" title="Chưa công bố">{short}</span>')
            continue
        number, unit = compact(actual)
        status = escape(percent(actual, goal)) + ' kế hoạch' if goal else 'Chưa có mục tiêu'
        description = f'Tháng {label(month)} · {money(actual)} đ · {status}'
        controls.append(f'<button type="button" data-period-label="{label(month)}" '
                        f'data-amount="{number}" data-unit="{unit}" data-achieved="{status}" '
                        f'aria-pressed="{str(month == selected).lower()}" title="{description}" '
                        f'aria-label="{description}">{short}</button>')
    chart = ['<defs><linearGradient id="trend-fill" x2="0" y2="1">'
             '<stop stop-color="#4eebd4" stop-opacity=".46"/><stop offset="1" stop-color="#4eebd4" stop-opacity=".02"/>'
             '</linearGradient></defs><path d="M6 15H294 M6 50H294 M6 85H294" stroke="#bee7ee" opacity=".16"/>']
    for column, color in ((1, '#61e6d1'), (2, '#fbd497')):
        for present, group in groupby(points, key=lambda point: point[column] is not None):
            if not present:
                continue
            segment = list(group)
            coords = ' '.join(f'{p[0]},{p[column]}' for p in segment)
            if len(segment) == 1:
                if column == 2:
                    x, _, y = segment[0]
                    chart.append(f'<path d="M{x-12} {y}h24" stroke="{color}" stroke-width="2" stroke-dasharray="4 3"/>')
                continue
            if column == 1:
                chart.append(f'<polygon points="{segment[0][0]},100 {coords} {segment[-1][0]},100" fill="url(#trend-fill)"/>')
            line = 'stroke-width="3"' if column == 1 else 'stroke-width="1.8" stroke-dasharray="5 5"'
            chart.append(f'<polyline points="{coords}" fill="none" stroke="{color}" {line} stroke-linejoin="round"/>')
    selected_index = list(data).index(selected)
    for i, (x, y, _) in enumerate(points):
        if y is not None:
            active = ' class="chosen"' if i == selected_index else ''
            chart.append(f'<circle data-point="{i}"{active} cx="{x}" cy="{y}" r="4"/>')
    return (f'<div class="trend-plot"><svg viewBox="0 0 300 100" preserveAspectRatio="none" aria-hidden="true">'
            + ''.join(chart) + '</svg><div class="trend-months" role="group" aria-label="Chọn tháng">'
            + ''.join(controls) + '</div></div>')


def cumulative_panel(period, value, prior):
    number, unit = compact(value)
    title = f'T01–{period[5:]}/2026'
    amount_text = f'{money(value)} đồng'
    if prior is not None:
        maximum = max(value, prior, 1)
        bars = ''.join(f'<rect x="0" y="{y}" width="180" height="10" rx="5" fill="#265064"/>'
                       f'<rect x="0" y="{y}" width="{180*n/maximum:.2f}" height="10" rx="5" fill="{color}"/>'
                       for n, y, color in [(value, 1, '#65ead3'), (prior, 22, '#f4cb81')])
        compare = (f'<div class="statement-chart"><span>Kỳ này</span><span>Kỳ trước</span>'
                   f'<svg viewBox="0 0 180 33" preserveAspectRatio="none" aria-hidden="true">{bars}</svg></div>')
        amount_text += f' · Kỳ trước {money(prior)} đồng'
    else:
        compare = '<div class="statement-single">Life Gift<br>Việt Nam</div>'
    return f"""<a class="desk-trend statement-trend" href="{URL}" title="{amount_text}"
aria-label="Doanh thu thuần {title} · {amount_text}">
<div class="trend-score"><span>Doanh thu thuần</span><strong>{number} <small>{unit}</small></strong>
<span data-achieved>Lũy kế {title} ↗</span></div>{compare}</a>"""


def desk_panel(data, manager, statement=None):
    """Keep published figures separate from the welcome message. Zero is a published value."""
    count = sum(actual is not None for _, actual, _, _ in data.values())
    status = (f'Đã công bố đủ {count} tháng' if count == len(data)
              else f'Chưa đủ dữ liệu · Đã công bố {count}/{len(data)} tháng')
    if not count and (not statement or statement[2] is None):
        link = 'Công bố doanh thu' if manager else 'Chờ công bố doanh thu'
        return (f'<section class="panel desk-revenue"><h2>Doanh thu công ty</h2><p>{status}</p>'
                f'<a href="{URL}">{link} →</a></section>')
    return (f'<details class="panel desk-revenue"><summary>Doanh thu công ty<small>{status}</small></summary>'
            f'{monitor(data, manager, statement)}<a href="{URL}">Xem bảng doanh thu →</a></details>')


def monitor(data, manager, statement=None):
    selected = next((key for key in reversed(data) if data[key][1] is not None), None)
    if statement and statement[2] is not None and not selected:
        return cumulative_panel(*statement[1:])
    if not selected:
        link = 'Công bố doanh thu →' if manager else 'Chờ công bố doanh thu →'
        return f'<a href="{URL}">{link}</a>'
    _, value, goal, _ = data[selected]
    number, unit = compact(value)
    status = escape(percent(value, goal)) + ' kế hoạch' if goal else 'Chưa có mục tiêu'
    return f"""<div class="desk-trend" data-trend>
<a class="trend-score" href="{URL}" aria-live="polite" title="Xem bảng doanh thu sáu tháng">
<span>Doanh thu · <span data-label>{label(selected)}</span></span>
<strong><span data-amount>{number}</span> <small data-unit>{unit}</small></strong>
<span data-achieved>{status}</span></a>
{plot(data, selected)}</div><script defer src="/desk-revenue.js"></script>"""


def page(db, user, current, csrf, *, error='', draft=None, saved=False):
    data = series(db, current)
    statement_draft = draft
    draft = draft or {}
    if any(draft.get('version_' + month) != str(values[0]) for month, values in data.items()):
        draft = {}
    manager = can_publish(user)
    suggestions = revenue_sources.monthly_totals(db, data) if manager else {}
    rows, inputs = [], []
    for month, (version, actual, target, stamp) in data.items():
        when = f'{stamp[8:10]}/{stamp[5:7]}/{stamp[:4]}' if actual is not None else ''
        show = money(actual) if actual is not None else 'Chưa công bố'
        rate = escape(percent(actual, target)) if actual is not None else '—'
        rows.append(f'<tr><th scope="row">{label(month)}</th><td data-name="Doanh thu">{show}</td>'
                    f'<td data-name="Kế hoạch">{money(target) or "—"}</td>'
                    f'<td data-name="Đạt">{rate}</td><td data-name="Cập nhật">{when or "—"}</td></tr>')
        if not manager:
            continue
        fields = []
        for key, title, original in [('actual', 'Doanh thu thuần', actual), ('target', 'Kế hoạch', target)]:
            name = key + '_' + month
            value = escape(draft.get(name, money(original)))
            fields.append(f'<label>{title}<input name="{name}" value="{value}" inputmode="numeric" '
                          f'maxlength="20" aria-label="{title} {label(month)}" placeholder="Đồng"></label>')
        withdraw = (f'<label class="rev-check"><input type="checkbox" name="withdraw_{month}" value="yes" '
                    f'aria-label="Thu hồi tháng {label(month)}">Thu hồi</label>'
                    if actual is not None else '')
        hint = ''
        if month in suggestions:
            if suggestions[month] is None:
                hint = '<small>Đơn đã thay đổi. Cần đối chiếu lại giá trị hợp đồng.</small>'
            else:
                total = money(suggestions[month])
                hint = (f'<button type="button" class="rev-suggest" data-fill-month="{month}" data-net="{total}">'
                        f'Dùng tổng đã xác nhận từ đơn bán hàng · {total} đ</button>')
        inputs.append(f'<div class="rev-month"><strong>{label(month)}</strong>{"".join(fields)}{withdraw}{hint}'
                      f'<input type="hidden" name="version_{month}" value="{version}"></div>')
    jump = '<a class="back-link" href="#cong-bo">Đến phần cập nhật ↓</a>' if manager else ''
    _, period, net, prior = revenue_sources.statement(db)
    info = ''
    if net is not None:
        comparison = f'<p>Kỳ trước theo báo cáo · {money(prior)} đ</p>' if prior is not None else ''
        info = (f'<section class="panel rev-panel statement-note"><h2>Lũy kế tháng 01–{period[5:]}/2026</h2>'
                f'<strong>{money(net)} đ</strong>{comparison}'
                '<p>Doanh thu thuần · B02-DN, mã 10. Số tạm theo kỳ báo cáo, không cộng vào các tháng.</p></section>')
    if not manager:
        info += '<p class="subtle">Bạn đang xem với quyền đọc. Quản trị viên, Tổng giám đốc hoặc Trưởng phòng KT–NS có thể công bố doanh thu.</p>'
    else:
        info += revenue_sources.statement_form(db, current, csrf, URL, money, statement_draft)
        info += '<script defer src="/desk-revenue.js"></script>'
        if error:
            info = f'<p role="alert" class="alert">{escape(error)}</p>' + info
        elif saved:
            info = '<p role="status">Đã cập nhật bảng doanh thu trên Bàn làm việc.</p>' + info
    result = (f'<a class="back-link" href="/workplace/queue">← Bàn làm việc</a><h1>Doanh thu toàn công ty</h1>{info}'
              '<section class="panel rev-panel"><h2>Doanh thu thuần và kế hoạch</h2>'
              '<p>Đơn vị đồng · Sáu tháng đã kết thúc. Đường xanh thể hiện doanh thu, nét đứt màu vàng là kế hoạch. '
              'Tháng chưa công bố được để trống trên biểu đồ.</p>'
              f'{jump}<div class="rev-table"><table><thead><tr><th>Tháng</th><th>Doanh thu</th><th>Kế hoạch</th>'
              '<th>Đạt</th><th>Cập nhật</th></tr></thead><tbody>' + ''.join(reversed(rows)) + '</tbody></table></div></section>')
    if not inputs:
        return result
    history = []
    for month, actual, target, actor, stamp in db.execute("""
        SELECT month,actual,target,actor,datetime(published,'+7 hours')
        FROM desk_revenue_publications WHERE month BETWEEN ? AND ? ORDER BY id DESC
    """, (min(data), max(data))):
        action = 'Thu hồi' if actual is None else f'{money(actual)} đ · Kế hoạch {money(target) or "—"}'
        history.append(f'<li>{stamp[8:10]}/{stamp[5:7]}/{stamp[:4]} {stamp[11:16]} · {escape(actor)} · '
                       f'{label(month)} · {action}</li>')
    opened = ' open' if (error and draft) or (not history and current[:4] != '2026') else ''
    return result + f"""<details id="cong-bo" class="panel rev-panel"{opened}><summary>Cập nhật doanh thu và kế hoạch</summary>
<p>Nhập tổng doanh thu thuần đã đối chiếu với Kế toán, chưa gồm VAT. Ví dụ 8.400.000.000 đồng.
Để trống kế hoạch nếu chưa giao chỉ tiêu. Chọn Thu hồi để ẩn số đã công bố của tháng đó.</p>
<form method="post" action="{URL}"><input type="hidden" name="csrf" value="{csrf}">
{''.join(reversed(inputs))}<label class="rev-check"><input type="checkbox" name="confirm" value="yes" required>
Tôi đã đối chiếu và đồng ý cập nhật số liệu hiển thị cho toàn thể nhân viên.</label>
<button>Cập nhật bảng toàn công ty</button></form></details>
<details class="panel rev-panel"><summary>Lịch sử cập nhật · {len(history)}</summary><ul>{''.join(history)}</ul></details>"""
