import re
from calendar import monthrange
from datetime import date
from html import escape
from urllib.parse import urlencode

from auth import DEPARTMENTS, is_ceo, job_title
from products import today
from records import field


KINDS = {'annual': 'Nghỉ phép năm', 'unpaid': 'Nghỉ không lương', 'other': 'Nghỉ khác'}
PERIODS = {'full': 'Cả ngày', 'morning': 'Buổi sáng (½ ngày)', 'afternoon': 'Buổi chiều (½ ngày)'}
PERIOD_MASKS = {'full': 3, 'morning': 1, 'afternoon': 2}
STATES = {
    'department': 'Chờ duyệt · Trưởng phòng',
    'hr': 'Chờ duyệt · Trưởng phòng Nhân sự – Kế toán',
    'ceo': 'Chờ duyệt · Tổng Giám đốc',
    'approved': 'Đã duyệt',
    'rejected': 'Từ chối',
}
APPROVAL_STAGES = ('department', 'hr', 'ceo')
MISSING_REVIEWER = 'Chưa có người đủ quyền duyệt ở bước này. Liên hệ quản trị viên để cập nhật quyền.'


def initialize_leave(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS leave_requests (
            id INTEGER PRIMARY KEY,
            applicant TEXT NOT NULL REFERENCES users(username),
            department TEXT NOT NULL,
            kind TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            reason TEXT NOT NULL,
            stage TEXT NOT NULL CHECK (stage IN ('department','hr','ceo','approved','rejected')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS leave_applicant ON leave_requests(applicant, id DESC);
        CREATE INDEX IF NOT EXISTS leave_queue ON leave_requests(stage, department, id DESC);
        CREATE TABLE IF NOT EXISTS leave_decisions (
            id INTEGER PRIMARY KEY,
            request_id INTEGER NOT NULL REFERENCES leave_requests(id),
            reviewer TEXT NOT NULL REFERENCES users(username),
            stage TEXT NOT NULL,
            action TEXT NOT NULL CHECK (action IN ('approve','reject')),
            note TEXT NOT NULL,
            decided_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS leave_history ON leave_decisions(request_id, id);
        CREATE TABLE IF NOT EXISTS leave_notice_reads (
            request_id INTEGER NOT NULL REFERENCES leave_requests(id),
            recipient TEXT NOT NULL REFERENCES users(username),
            stage TEXT NOT NULL,
            PRIMARY KEY(request_id,recipient,stage)
        );
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if 'period' not in {row[1] for row in db.execute('PRAGMA table_info(leave_requests)')}:
            db.execute("""ALTER TABLE leave_requests ADD COLUMN period TEXT NOT NULL DEFAULT 'full'
                          CHECK(period IN ('full','morning','afternoon'))""")
        if 'hr_then_ceo' not in {row[1] for row in db.execute('PRAGMA table_info(leave_requests)')}:
            db.execute('ALTER TABLE leave_requests ADD COLUMN hr_then_ceo INTEGER NOT NULL DEFAULT 0')


def leave_dates(start, end, period):
    dates = escape(start) if start == end else f'{escape(start)} → {escape(end)}'
    return f'{dates} · {PERIODS[period]}' if period != 'full' else dates


def review_scope(user):
    if is_ceo(user):
        return ('ceo', '')
    if user[4] in DEPARTMENTS and re.match(r'^truong phong(?:$| )', job_title(user)):
        return ('hr' if user[4] == 'finance-hr' else '', user[4])
    return ('', '')


def active_reviewers(db):
    reviewers = {}
    for user in db.execute("""
        SELECT username,role,modules,full_name,department,position FROM users
        WHERE active=1 AND department<>'' ORDER BY full_name,username
    """):
        stage, department = review_scope(user)
        person = (user[0], user[3] or user[0])
        if stage:
            reviewers.setdefault((stage, ''), []).append(person)
        if department:
            reviewers.setdefault(('department', department), []).append(person)
    return reviewers


def reviewer_names(reviewers, applicant, stage, department=''):
    key = (stage, department if stage == 'department' else '')
    return [name for username, name in reviewers.get(key, ()) if username != applicant]


def require_reviewer(db, applicant, stage, department=''):
    if stage in APPROVAL_STAGES and not reviewer_names(active_reviewers(db), applicant, stage, department):
        raise ValueError(f'{MISSING_REVIEWER} {STATES[stage]}.')


def reviewer_summary(reviewers, applicant, stage, department='', *, heading='Người duyệt ở bước này'):
    if stage not in APPROVAL_STAGES:
        return ''
    names = reviewer_names(reviewers, applicant, stage, department)
    if not names:
        return f'<p class="alert"><strong>{heading}</strong> · {MISSING_REVIEWER}</p>'
    return f'<p><strong>{heading}</strong> · {escape(", ".join(names))}</p>'


def blocked_review_panel(reviewers, requests):
    items = ''.join(f'<li>{escape(label)} · {STATES[stage]}</li>'
                    for label, applicant, stage, department in requests
                    if not reviewer_names(reviewers, applicant, stage, department))
    return (f'<details class="panel" open><summary>Hồ sơ thiếu người duyệt</summary><ul>{items}</ul>'
            '<a href="/account/approve">Mở quản lý nhân sự để kiểm tra quyền</a></details>') if items else ''


def leave_schedule_scope(user):
    if user[1] == 'admin' or is_ceo(user) or review_scope(user)[0] == 'hr':
        return ''
    return user[4] if user[4] in DEPARTMENTS else None


def leave_today_count(db, current):
    return db.execute("""SELECT count(DISTINCT r.applicant) FROM leave_requests r JOIN users u ON u.username=r.applicant
                         WHERE r.stage='approved' AND u.active=1 AND r.start_date<=? AND r.end_date>=?""",
                      (current, current)).fetchone()[0]


def approved_entries(db, first, last, department, employee=''):
    return db.execute("""
        SELECT u.username,COALESCE(NULLIF(u.full_name,''),u.username),u.department,r.start_date,r.end_date,r.period,r.kind
        FROM leave_requests r JOIN users u ON u.username=r.applicant
        WHERE r.stage='approved' AND r.start_date<=? AND r.end_date>=?
          AND (?='' OR u.department=?) AND (?='' OR u.username=?)
        ORDER BY 2,1
    """, (last, first, department, department, employee, employee))


def leave_days(start, end, first, last):
    return range(date.fromisoformat(max(start, first)).toordinal(),
                 date.fromisoformat(min(end, last)).toordinal() + 1)


def days_text(halves):
    return f'{halves // 2}{",5" if halves % 2 else ""}'


def year_statistics(db, year, current, department):
    first, last = f'{year}-01-01', f'{year}-12-31'
    today_number = date.fromisoformat(current).toordinal()
    totals = {}
    for username, name, _, start, end, period, _ in approved_entries(db, first, last, department):
        _, days = totals.setdefault(username, (name, {}))
        for day in leave_days(start, end, first, last):
            days[day] = days.get(day, 0) | PERIOD_MASKS[period]

    approved_total, elapsed_total = 0, 0
    body = []
    for name, days in totals.values():
        approved = sum(value.bit_count() for value in days.values())
        elapsed = sum(value.bit_count() for day, value in days.items() if day <= today_number)
        approved_total += approved
        elapsed_total += elapsed
        body.append(f'<tr><th scope="row">{escape(name)}</th><td>{days_text(elapsed)}</td><td>{days_text(approved)}</td></tr>')
    return f'''<section class="panel" id="leave-year"><div class="panel-heading"><h2>Thống kê nghỉ năm {year}</h2>
<span class="tag">{days_text(elapsed_total)} ngày đến hôm nay · {days_text(approved_total)} ngày đã duyệt</span></div>
<p>Tính theo ngày lịch của đơn đã duyệt. Nửa ngày tính 0,5 ngày. Cột cả năm gồm cả lịch nghỉ sắp tới.</p>
<div class="directory-scroll" tabindex="0" role="region" aria-label="Số ngày nghỉ theo nhân viên">
<table class="directory-table"><thead><tr><th scope="col">Nhân viên</th><th scope="col">Số ngày đến hôm nay</th>
<th scope="col">Số ngày cả năm</th></tr></thead>
<tbody>{''.join(body) or '<tr><td colspan="3">Chưa có đơn đã duyệt trong năm.</td></tr>'}</tbody></table></div></section>'''


def pay_period(first, last, current, *, mode, month, year):
    if mode == 'month':
        month = month or current[:7]
        if not re.fullmatch(r'[1-9][0-9]{3}-(0[1-9]|1[0-2])', month):
            raise ValueError('Chọn tháng thống kê hợp lệ.')
        year_number, month_number = map(int, month.split('-'))
        days = monthrange(year_number, month_number)[1]
        return f'{month}-01', f'{month}-{days:02d}'
    if mode == 'year':
        year = year or current[:4]
        if not re.fullmatch(r'[1-9][0-9]{3}', year):
            raise ValueError('Chọn năm thống kê hợp lệ.')
        return f'{year}-01-01', f'{year}-12-31'
    if mode != 'range':
        raise ValueError('Chọn cách xem kỳ thống kê hợp lệ.')
    if not first and not last:
        return current[:7] + '-01', current
    try:
        start, end = date.fromisoformat(first), date.fromisoformat(last)
    except ValueError:
        raise ValueError('Chọn đủ ngày bắt đầu và ngày kết thúc của kỳ thống kê.') from None
    if end < start or (end - start).days >= 366:
        raise ValueError('Ngày kết thúc phải từ ngày bắt đầu trở đi. Kỳ thống kê tối đa 366 ngày.')
    return start.isoformat(), end.isoformat()


def pay_period_totals(db, first, last, department, employee):
    people = {}
    for username, name, team, start, end, period, kind in approved_entries(db, first, last, department, employee):
        _, _, days = people.setdefault(username, (name, team, {}))
        kind = kind if kind in KINDS else 'other'
        for day in leave_days(start, end, first, last):
            types = days.setdefault(day, {})
            types[kind] = types.get(kind, 0) | PERIOD_MASKS[period]

    totals = []
    for username, (name, team, days) in people.items():
        buckets = dict.fromkeys(KINDS, 0)
        conflicts = 0
        for masks in days.values():
            occupied = overlap = 0
            for mask in masks.values():
                overlap |= occupied & mask
                occupied |= mask
            conflicts += overlap.bit_count()
            for kind, mask in masks.items():
                buckets[kind] += (mask & ~overlap).bit_count()
        totals.append((username, name, team, buckets, conflicts))
    return totals


def pay_period_controls(first, last, mode, filters):
    options = (
        ('month', 'Theo tháng', {'month': first[:7]}),
        ('year', 'Theo năm', {'pay_year': first[:4]}),
        ('range', 'Khoảng ngày', {'start': first, 'end': last}),
    )
    links = []
    for value, label, dates in options:
        query = urlencode(dict(filters, period=value, **dates))
        current = ' aria-current="page"' if mode == value else ''
        links.append(f'<a href="/leave/schedule?{escape(query)}#leave-pay-period"{current}>{label}</a>')
    nav = f'<nav class="leave-pay-modes" aria-label="Cách xem kỳ thống kê">{"".join(links)}</nav>'
    if mode == 'month':
        fields = f'<label>Tháng<input type="month" name="month" value="{first[:7]}" required></label>'
    elif mode == 'year':
        fields = (f'<label>Năm<input type="number" name="pay_year" min="1000" max="9999"'
                  f' value="{first[:4]}" required></label>')
    else:
        fields = (f'<label>Từ ngày<input name="start" type="date" value="{first}" required></label>'
                  f'<label>Đến ngày<input name="end" type="date" value="{last}" required></label>')
    return nav, fields


def pay_employee_options(db, department, employee):
    people = db.execute("""
        SELECT username, COALESCE(NULLIF(full_name,''),username), department
        FROM users WHERE active=1 OR EXISTS (
            SELECT 1 FROM leave_requests r WHERE r.applicant=users.username AND r.stage='approved'
        )
        ORDER BY 2,1
    """).fetchall()
    if employee:
        teams = {username: team for username, _, team in people}
        if employee not in teams:
            raise ValueError('Chọn nhân viên có trong danh sách.')
        if department and teams[employee] != department:
            employee = ''

    groups = {}
    for username, name, team in people:
        label = name if name == username else f'{name} · {username}'
        groups.setdefault(team if team in DEPARTMENTS else '', []).append(
            f'<option value="{escape(username)}"{" selected" if username == employee else ""}>{escape(label)}</option>'
        )
    visible, others = [], []
    for key, name in {**DEPARTMENTS, '': 'Chưa phân phòng'}.items():
        if key in groups:
            target = visible if not department or key == department else others
            target.append(f'<optgroup label="{escape(name)}" data-team="{key}">{"".join(groups[key])}</optgroup>')
    placeholder = 'Tất cả nhân viên' if visible else 'Phòng chưa có nhân viên'
    picker = (f'<label>Nhân viên<select name="employee"><option value="">{placeholder}</option>'
              f'{"".join(visible)}</select></label><template id="leave-other-teams">{"".join(others)}</template>')
    return employee, picker


def pay_period_report(db, first, last, department, employee, selected, year, department_choices, employee_picker, *, mode):
    totals = pay_period_totals(db, first, last, department, employee)
    has_conflict = any(conflicts for *_, conflicts in totals)
    note = ('<p class="leave-pay-conflict">Có buổi nghỉ trùng nhiều loại. Cột Cần đối chiếu ghi phần trùng. '
            'Tổng ngày nghỉ chỉ tính mỗi buổi một lần.</p>' if has_conflict else '')
    headings = ['Nhân viên', 'Phòng ban', *KINDS.values()]
    if has_conflict:
        headings.append('Cần đối chiếu')
    headings.append('Tổng ngày nghỉ')
    columns = ''.join(f'<th scope="col" role="columnheader">{label}</th>' for label in headings)
    body, total_halves = [], 0
    for username, name, team, buckets, conflicts in totals:
        halves = sum(buckets.values()) + conflicts
        total_halves += halves
        values = [DEPARTMENTS.get(team, 'Chưa phân phòng'), *(days_text(n) for n in buckets.values())]
        cells = ''.join(f'<td role="cell" data-label="{label}">{escape(value)}</td>'
                        for label, value in zip(('Phòng ban', *KINDS.values()), values))
        if has_conflict:
            emphasis = ' class="leave-pay-conflict-cell"' if conflicts else ''
            cells += f'<td role="cell"{emphasis} data-label="Cần đối chiếu">{days_text(conflicts)}</td>'
        account = f'<small>{escape(username)}</small>' if name != username else ''
        body.append(f'<tr role="row"><th scope="row" role="rowheader">{escape(name)}{account}</th>{cells}'
                    f'<td role="cell" class="leave-pay-total" data-label="Tổng ngày nghỉ">{days_text(halves)}</td></tr>')
    listing = (f'<div class="directory-scroll leave-pay-results" tabindex="0" role="region" aria-label="Số ngày nghỉ trong kỳ">'
               f'<table class="directory-table" role="table"><thead role="rowgroup"><tr role="row">{columns}</tr></thead>'
               f'<tbody role="rowgroup">{"".join(body)}</tbody></table></div>'
               if body else '<p class="leave-pay-empty">Không có ngày nghỉ đã duyệt theo bộ lọc.</p>')
    filters = dict(date=selected, year=year, department=department, employee=employee)
    nav, fields = pay_period_controls(first, last, mode, filters)
    reset = '/leave/schedule?' + urlencode(dict(filters, period=mode)) + '#leave-pay-period'
    start_label, end_label = (date.fromisoformat(day).strftime('%d/%m/%Y') for day in (first, last))
    return f"""<section class="panel leave-pay-period" id="leave-pay-period" aria-labelledby="leave-pay-period-title">
<div class="panel-heading"><h2 id="leave-pay-period-title">Số ngày nghỉ theo kỳ lương</h2>
<span class="tag">{len(totals)} nhân viên · {days_text(total_halves)} ngày nghỉ</span></div>{nav}
<form class="leave-pay-filter" method="get" action="/leave/schedule#leave-pay-period">
<input type="hidden" name="date" value="{selected}"><input type="hidden" name="year" value="{year}">
<input type="hidden" name="period" value="{mode}">{fields}
<label>Phòng ban<select name="department">{department_choices}</select></label>
{employee_picker}
<div class="leave-pay-filter-actions"><button>Lọc kỳ lương</button><a href="{escape(reset)}">Kỳ hiện tại</a></div></form>
<p class="leave-filter-notice" role="status" hidden></p>
<script defer src="/leave-schedule.js"></script>
<p class="subtle"><strong>{start_label} đến {end_label}</strong> · Tính theo ngày lịch trong đơn đã duyệt. Nửa ngày tính 0,5 ngày.</p>
{note}{listing}</section>"""


def leave_schedule(db, scope, selected, department, year='', *, start='', end='', employee='',
                   period='range', month='', pay_year=''):
    current = today()
    try:
        selected = date.fromisoformat(selected).isoformat() if selected else current
    except ValueError:
        raise ValueError('Ngày xem lịch nghỉ không hợp lệ.') from None
    department = scope or (department if department in DEPARTMENTS else '')
    year = year or current[:4]
    if not scope and not re.fullmatch(r'[1-9][0-9]{3}', year):
        raise ValueError('Chọn năm thống kê hợp lệ.')
    rows = db.execute("""
        SELECT DISTINCT r.applicant,COALESCE(NULLIF(u.full_name,''),u.username),u.department,r.start_date,r.end_date,r.period
        FROM leave_requests r JOIN users u ON u.username=r.applicant
        WHERE r.stage='approved' AND u.active=1 AND r.start_date<=? AND r.end_date>=?
          AND (?='' OR u.department=?)
        ORDER BY 2,1,4,5
    """, (selected, selected, department, department)).fetchall()
    departments = {'': 'Tất cả phòng ban', **DEPARTMENTS}
    choices = ''.join(
        f'<option value="{key}"{" selected" if key == department else ""}>{escape(label)}</option>'
        for key, label in departments.items()
    )
    picker = f'<label>Phòng ban<select name="department">{choices}</select></label>' if not scope else ''
    people = len({row[0] for row in rows})
    records = ''.join(
        f'<tr><th scope="row">{escape(name)}</th><td>{escape(DEPARTMENTS.get(team, "Chưa phân phòng"))}</td>'
        f'<td>{escape(start)}</td><td>{escape(end)}</td><td>{PERIODS[period]}</td></tr>'
        for _, name, team, start, end, period in rows
    )
    listing = f"""<div class="directory-scroll" tabindex="0" role="region" aria-label="Danh sách nghỉ phép">
<table class="directory-table"><thead><tr><th scope="col">Nhân viên</th><th scope="col">Phòng ban</th>
<th scope="col">Từ ngày</th><th scope="col">Đến ngày</th><th scope="col">Buổi nghỉ</th></tr></thead><tbody>{records}</tbody></table></div>""" if records else (
        '<p>Không có nhân viên nghỉ phép trong ngày đã chọn.</p>'
    )
    heading = 'Đang nghỉ hôm nay' if selected == current else 'Nghỉ trong ngày đã chọn'
    year_picker = f'<label>Năm thống kê<input type="number" name="year" min="1000" max="9999" value="{year}"></label>' if not scope else ''
    statistics, payroll, payroll_link, pay_fields = '', '', '', ''
    if not scope:
        first, last = pay_period(start, end, current, mode=period, month=month, year=pay_year)
        employee, picker_html = pay_employee_options(db, department, employee)
        payroll = pay_period_report(db, first, last, department, employee, selected, year, choices,
                                    picker_html, mode=period)
        statistics = year_statistics(db, year, current, department)
        payroll_link = '<a class="back-link" href="#leave-pay-period">Số ngày nghỉ theo kỳ lương</a>'
        active_period = {'month': {'month': first[:7]}, 'year': {'pay_year': first[:4]},
                         'range': {'start': first, 'end': last}}[period]
        pay_fields = ''.join(f'<input type="hidden" name="{name}" value="{escape(value)}">'
                             for name, value in dict(active_period, period=period, employee=employee).items())
    return f"""<header class="page-intro"><a class="back-link" href="/leave">← Đơn nghỉ phép</a>
<h1>Ai đang nghỉ phép</h1><p>{escape(departments[department])} · Lịch nghỉ đã duyệt</p>{payroll_link}</header>
<section class="panel"><div class="panel-heading"><h2>{heading}</h2><span class="tag">{people} nhân viên</span></div>
<form class="directory-filter leave-day-filter" method="get" action="/leave/schedule">
{pay_fields}<label>Ngày xem<input name="date" type="date" value="{selected}" required></label>{picker}{year_picker}
<div class="leave-day-actions"><button>Xem lịch và thống kê</button><a class="back-link" href="/leave/schedule">Hôm nay</a></div></form>{listing}</section>{payroll}{statistics}"""


PENDING_APPROVAL = """
    FROM leave_requests r JOIN users u ON u.username=r.applicant
    WHERE r.applicant<>:actor
      AND (r.stage=:approval OR (r.stage='department' AND :department<>'' AND r.department=:department))
"""
PENDING_NOTICE = PENDING_APPROVAL + """
      AND NOT EXISTS (
          SELECT 1 FROM leave_notice_reads n WHERE n.request_id=r.id AND n.recipient=:actor AND n.stage=r.stage
      )
"""


def leave_notice_scope(user):
    stage, department = review_scope(user)
    return {'actor': user[0], 'approval': stage, 'department': department}


def leave_notice_summary(db, user):
    return db.execute('SELECT count(*),coalesce(max(r.id),0) ' + PENDING_NOTICE, leave_notice_scope(user)).fetchone()


def read_leave_notices(db, user, identity=None, stage=None):
    scope = leave_notice_scope(user)
    condition = ''
    if identity is not None:
        condition = ' AND r.id=:identity AND r.stage=:stage'
        scope.update(identity=identity, stage=stage)
    with db:
        saved = db.execute(
            'INSERT OR IGNORE INTO leave_notice_reads(request_id,recipient,stage) SELECT r.id,:actor,r.stage '
            + PENDING_NOTICE + condition, scope,
        )
        return bool(saved.rowcount or (identity is not None and db.execute(
            'SELECT 1 ' + PENDING_APPROVAL + condition, scope,
        ).fetchone()))


def leave_notice_inbox(db, user, csrf):
    rows = db.execute(
        "SELECT r.id, r.stage, COALESCE(NULLIF(u.full_name,''),r.applicant), r.start_date, r.end_date, r.period "
        + PENDING_NOTICE + ' ORDER BY r.id DESC', leave_notice_scope(user),
    )
    cards = ''.join(f"""<li><strong>{escape(name)}</strong><span>Nghỉ {leave_dates(start, end, period)}</span>
<form method="post" action="/notifications/leave"><input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="request_id" value="{identity}"><input type="hidden" name="stage" value="{stage}">
<button class="notice-open">Mở đơn #{identity}</button></form></li>"""
                    for identity, stage, name, start, end, period in rows)
    return f'<section class="panel"><h2>Đơn nghỉ phép chờ duyệt</h2><ul>{cards}</ul></section>' if cards else ''


def submit_leave(db, user, fields):
    period = fields.get('period', 'full')
    if period not in PERIODS:
        raise ValueError('Chọn cả ngày, buổi sáng hoặc buổi chiều.')
    try:
        start = date.fromisoformat(field(fields, 'start', 10, required=True))
        end = date.fromisoformat(field(fields, 'end', 10) or start.isoformat())
    except ValueError:
        raise ValueError('Chọn ngày bắt đầu và ngày kết thúc hợp lệ.') from None
    if period != 'full' and end != start:
        raise ValueError('Đơn nghỉ nửa ngày chỉ áp dụng cho một ngày. Bỏ trống ô Đến ngày.')
    if end < start:
        raise ValueError('Ngày kết thúc phải từ ngày bắt đầu trở đi.')
    kind = fields.get('kind', '')
    if kind not in KINDS:
        raise ValueError('Chọn loại nghỉ phép.')
    reason = field(fields, 'reason', 800, required=True)
    stage = 'ceo' if review_scope(user)[0] == 'hr' else 'hr'
    if user[4] not in DEPARTMENTS:
        raise ValueError('Cần cập nhật phòng ban trong hồ sơ trước khi gửi đơn.')
    with db:
        db.execute('BEGIN IMMEDIATE')
        require_reviewer(db, user[0], stage)
        db.execute("""
            INSERT INTO leave_requests (applicant, department, kind, start_date, end_date, reason, stage, period, hr_then_ceo)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (user[0], user[4], kind, start.isoformat(), end.isoformat(), reason, stage, period, not is_ceo(user)))


def approved_leave_stage(stage, hr_then_ceo):
    if stage == 'department':
        return 'hr'
    return 'ceo' if stage == 'hr' and hr_then_ceo else 'approved'


def decide_leave(db, user, fields):
    identity = fields.get('request_id', '')
    action, stage = fields.get('action'), fields.get('stage')
    if not re.fullmatch(r'[1-9][0-9]{0,17}', identity) or action not in ('approve', 'reject'):
        raise ValueError('Thao tác duyệt đơn không hợp lệ.')
    review_stage, review_department = review_scope(user)
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT applicant, department, stage, hr_then_ceo FROM leave_requests WHERE id = ?', (identity,)).fetchone()
        if not row or row[0] == user[0] or not (
            stage in ('hr', 'ceo') and stage == review_stage
            or stage == 'department' and row[1] and row[1] == review_department
        ):
            raise PermissionError
        if stage != row[2]:
            previous = db.execute("""
                SELECT 1 FROM leave_decisions WHERE request_id = ? AND reviewer = ? AND stage = ?
            """, (identity, user[0], stage)).fetchone()
            if previous:
                raise ValueError('Đơn đã chuyển trạng thái. Vui lòng kiểm tra lại.')
            raise PermissionError
        note = field(fields, 'note', 500, required=action == 'reject')
        next_stage = 'rejected' if action == 'reject' else approved_leave_stage(stage, row[3])
        require_reviewer(db, row[0], next_stage, row[1])
        db.execute('UPDATE leave_requests SET stage = ? WHERE id = ?', (next_stage, identity))
        db.execute("""
            INSERT INTO leave_decisions (request_id, reviewer, stage, action, note) VALUES (?, ?, ?, ?, ?)
        """, (identity, user[0], stage, action, note))


def leave_page(db, user, csrf, *, error='', values=None):
    values = values or {}
    draft = values if values.get('action') == 'apply' else {}
    hidden = f'<input type="hidden" name="csrf" value="{csrf}">'
    choices = ''.join(
        f'<option value="{key}"{" selected" if draft.get("kind") == key else ""}>{label}</option>'
        for key, label in KINDS.items()
    )
    periods = ''.join(f'<option value="{key}"{" selected" if draft.get("period", "full") == key else ""}>{label}</option>'
                      for key, label in PERIODS.items())
    review_stage, department = review_scope(user)
    reviewers = active_reviewers(db)
    recipient = reviewer_summary(reviewers, user[0], 'ceo' if review_stage == 'hr' else 'hr')
    blocked = ''
    if user[1] == 'admin':
        queued = db.execute("""SELECT id,applicant,stage,department FROM leave_requests
                               WHERE stage IN ('department','hr','ceo') ORDER BY id DESC""")
        blocked = blocked_review_panel(reviewers, (
            (f'Đơn nghỉ phép #{identity}', applicant, stage, division)
            for identity, applicant, stage, division in queued
        ))
    requests = db.execute("""
        SELECT r.id, r.applicant, COALESCE(NULLIF(u.full_name, ''), r.applicant), r.department,
               r.kind, r.start_date, r.end_date, r.reason, r.stage, r.period, r.hr_then_ceo
        FROM leave_requests r JOIN users u ON u.username = r.applicant
        WHERE r.applicant = ? OR r.stage = ? OR (r.stage = 'department' AND r.department = ? AND ? <> '')
        ORDER BY r.id DESC
    """, (user[0], review_stage, department, department)).fetchall()
    history = {}
    for request_id, name, action, note in db.execute("""
        SELECT d.request_id, COALESCE(NULLIF(u.full_name, ''), d.reviewer), d.action, d.note
        FROM leave_decisions d JOIN leave_requests r ON r.id = d.request_id JOIN users u ON u.username = d.reviewer
        WHERE r.applicant = ? OR r.stage = ? OR (r.stage = 'department' AND r.department = ? AND ? <> '')
        ORDER BY d.id
    """, (user[0], review_stage, department, department)):
        decision = 'Duyệt' if action == 'approve' else 'Từ chối'
        history.setdefault(request_id, []).append(f'<li>{escape(name)} · {decision} {escape(note)}</li>')
    own, pending = [], []
    for identity, applicant, name, division, kind, start, end, reason, stage, period, hr_then_ceo in requests:
        entries = ''.join(history.get(identity, ()))
        trail = f'<ul>{entries}</ul>' if entries else ''
        assigned = reviewer_summary(reviewers, applicant, stage, division)
        card = f"""<section class="panel" id="leave-{identity}"><h3>Đơn #{identity} · {KINDS[kind]}</h3>
<p>{escape(name)} · {escape(DEPARTMENTS.get(division, 'Chưa phân phòng'))}</p>
<p>{leave_dates(start, end, period)} · <strong>{STATES[stage]}</strong></p>
{assigned}<p>{escape(reason)}</p>{trail}"""
        if applicant == user[0]:
            own.append(card + '</section>')
        else:
            next_recipient = reviewer_summary(reviewers, applicant, approved_leave_stage(stage, hr_then_ceo),
                                              division, heading='Người nhận sau khi duyệt')
            note = values.get('note', '')[:500] if values.get('request_id') == str(identity) else ''
            pending.append(card + f"""<form method="post" action="/leave">{hidden}
<input type="hidden" name="request_id" value="{identity}">
<input type="hidden" name="stage" value="{stage}">
{next_recipient}<label>Ghi chú duyệt (bắt buộc khi từ chối)<textarea name="note" maxlength="500" rows="2">{escape(note)}</textarea></label>
<div class="panel-heading"><button name="action" value="approve">Duyệt</button>
<button name="action" value="reject">Từ chối</button></div></form></section>""")
    queue = f'<h2>Đơn cần duyệt</h2>{"".join(pending) or "<p>Chưa có đơn chờ bạn duyệt.</p>"}' if review_stage or department else ''
    alert = f'<p role="alert">{escape(error)}</p>' if error else ''
    schedule_link = ('<p><a class="crm-list-link" href="/leave/schedule">Ai đang nghỉ phép</a></p>'
                     if leave_schedule_scope(user) is not None else '')
    return f"""<a class="back-link" href="/account">← Tài khoản</a><h1>Đơn nghỉ phép</h1>{schedule_link}{alert}
{blocked}{queue}<section class="panel"><h2>Nộp đơn nghỉ phép</h2>{recipient}
<form method="post" action="/leave">{hidden}
<input type="hidden" name="action" value="apply">
<label>Loại nghỉ<select name="kind" required>{choices}</select></label>
<div class="profile-fields">
<label>Thời gian nghỉ<select name="period">{periods}</select></label>
<label>Từ ngày<input type="date" name="start" value="{escape(draft.get('start', '')[:10])}" required></label>
<label>Đến ngày (nếu nghỉ nhiều ngày)<input type="date" name="end" value="{escape(draft.get('end', '')[:10])}"></label>
</div><label>Lý do<textarea name="reason" maxlength="800" rows="3" required>{escape(draft.get('reason', '')[:800])}</textarea></label>
<button>Gửi đơn</button></form></section>
<h2>Đơn của tôi</h2>{''.join(own) or '<p>Bạn chưa có đơn nghỉ phép.</p>'}"""
