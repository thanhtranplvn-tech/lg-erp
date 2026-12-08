import re
from datetime import date
from html import escape

from auth import is_ceo
from leave_requests import active_reviewers, blocked_review_panel, require_reviewer, review_scope, reviewer_summary
from products import integer, today
from records import field


ADVANCE_URL = '/account/salary-advances'
STATES = {
    'finance': 'Chờ Trưởng phòng Kế toán – Nhân sự duyệt', 'ceo': 'Chờ Tổng Giám đốc duyệt',
    'returned': 'Cần bổ sung', 'approved': 'Đã duyệt · Chờ chi',
    'paid': 'Đã xác nhận chi', 'rejected': 'Từ chối',
}
TRANSITIONS = {
    'finance': {'review': ('ceo', 'Duyệt và chuyển Tổng Giám đốc'), 'return': ('returned', 'Yêu cầu bổ sung')},
    'ceo': {'approve': ('approved', 'Duyệt'), 'return': ('returned', 'Yêu cầu bổ sung'),
            'reject': ('rejected', 'Từ chối')},
    'approved': {'pay': ('paid', 'Xác nhận đã chi')},
}
REVIEW_STAGES = {'finance': 'hr', 'ceo': 'ceo'}


def initialize_advances(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS salary_advances (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            applicant TEXT NOT NULL REFERENCES users(username),
            amount INTEGER NOT NULL CHECK(amount>0),
            wanted TEXT NOT NULL, reason TEXT NOT NULL, state TEXT NOT NULL,
            paid_on TEXT NOT NULL DEFAULT '', deduction_month TEXT NOT NULL DEFAULT '',
            revision INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS salary_advance_queue ON salary_advances(state,applicant,id);
        CREATE TABLE IF NOT EXISTS salary_advance_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id INTEGER NOT NULL REFERENCES salary_advances(id),
            actor TEXT NOT NULL REFERENCES users(username), state TEXT NOT NULL, note TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS salary_advance_event_request ON salary_advance_events(request_id,id);
        CREATE TABLE IF NOT EXISTS salary_advance_notice_reads (
            event_id INTEGER NOT NULL REFERENCES salary_advance_events(id),
            recipient TEXT NOT NULL REFERENCES users(username),
            PRIMARY KEY(event_id,recipient)
        );
    """)


def advance_scope(user, allowed):
    finance = user[4] == 'finance-hr' and 'finance' in allowed
    return {'actor': user[0], 'finance': finance, 'hr_lead': review_scope(user)[0] == 'hr', 'ceo': is_ceo(user),
            'admin': user[1] == 'admin'}


QUEUE = """
    (a.applicant<>:actor AND ((:hr_lead AND a.state='finance') OR (:finance AND a.state='approved') OR (:ceo AND a.state='ceo')))
"""


def advance_date(value, label):
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError(f'{label} không hợp lệ.') from None


def applicant_values(fields):
    return (
        integer(fields, 'amount', 'Số tiền đề xuất', 1_000_000_000),
        advance_date(fields.get('wanted', ''), 'Ngày muốn nhận'),
        field(fields, 'reason', 1000, required=True),
    )


def save_advance(db, scope, fields):
    actor, action = scope['actor'], fields.get('action', '')
    initial_state = 'ceo' if scope['hr_lead'] else 'finance'
    with db:
        db.execute('BEGIN IMMEDIATE')
        if action == 'submit':
            state = initial_state
            values = applicant_values(fields)
            require_reviewer(db, actor, REVIEW_STAGES[state])
            identity = db.execute("""
                INSERT INTO salary_advances(applicant,amount,wanted,reason,state) VALUES (?,?,?,?,?)
            """, (actor, *values, state)).lastrowid
            note = ''
        else:
            identity = integer(fields, 'id', 'Mã đề xuất', 1_000_000_000)
            record = db.execute("""SELECT a.applicant,a.state,a.revision,u.department,u.position FROM salary_advances a
                                  JOIN users u ON u.username=a.applicant WHERE a.id=?""", (identity,)).fetchone()
            if not record:
                raise PermissionError
            applicant, state, revision, department, position = record
            resubmit = applicant == actor and state == 'returned' and action == 'resubmit'
            reviewer = applicant != actor and (
                scope['hr_lead'] and state == 'finance' or scope['finance'] and state == 'approved' or scope['ceo'] and state == 'ceo'
            )
            if not resubmit and not reviewer:
                raise PermissionError
            if fields.get('revision') != str(revision):
                raise ValueError('Đề xuất vừa thay đổi. Vui lòng kiểm tra lại.')
            if resubmit:
                state = initial_state
                note = ''
                db.execute('UPDATE salary_advances SET amount=?,wanted=?,reason=? WHERE id=?', (*applicant_values(fields), identity))
            else:
                transition = TRANSITIONS[state].get(action)
                if not transition:
                    raise PermissionError
                state, _ = transition
                if action == 'review' and is_ceo((applicant, '', '', '', department, position)):
                    state = 'approved'
                note = field(fields, 'note', 1000, required=action in ('return', 'reject'))
                if action == 'pay':
                    paid = advance_date(fields.get('paid_on', ''), 'Ngày chi')
                    if paid > today():
                        raise ValueError('Ngày xác nhận chi không thể ở tương lai.')
                    month = fields.get('deduction_month', '')
                    if not re.fullmatch(r'[1-9][0-9]{3}-(0[1-9]|1[0-2])', month):
                        raise ValueError('Chọn kỳ lương khấu trừ hợp lệ.')
                    db.execute('UPDATE salary_advances SET paid_on=?,deduction_month=? WHERE id=?', (paid, month, identity))
            require_reviewer(db, applicant, REVIEW_STAGES.get(state))
            db.execute('UPDATE salary_advances SET state=?,revision=revision+1 WHERE id=?', (state, identity))
        db.execute('INSERT INTO salary_advance_events(request_id,actor,state,note) VALUES (?,?,?,?)',
                   (identity, actor, state, note))
    return identity


VISIBLE_NOTICE = """
    FROM salary_advance_events e JOIN salary_advances a ON a.id=e.request_id
    WHERE e.id=(SELECT max(id) FROM salary_advance_events WHERE request_id=a.id)
      AND ((a.applicant=:actor AND e.actor<>:actor) OR """ + QUEUE + """)
"""
UNREAD_NOTICE = VISIBLE_NOTICE + """
    AND NOT EXISTS (SELECT 1 FROM salary_advance_notice_reads n WHERE n.event_id=e.id AND n.recipient=:actor)
"""


def advance_notice_summary(db, scope):
    return db.execute('SELECT count(*),coalesce(max(e.id),0) ' + UNREAD_NOTICE, scope).fetchone()


def read_advance_notices(db, scope, event=None):
    params = dict(scope, event=event)
    if event is not None:
        row = db.execute('SELECT a.id ' + VISIBLE_NOTICE + ' AND e.id=:event', params).fetchone()
        if not row:
            return None
    with db:
        db.execute('INSERT OR IGNORE INTO salary_advance_notice_reads SELECT e.id,:actor '
                   + UNREAD_NOTICE + ' AND (:event IS NULL OR e.id=:event)', params)
    return row[0] if event is not None else None


def advance_notice_inbox(db, scope, csrf):
    cards = ''.join(
        f'<li><strong>Đề xuất ứng lương #{identity}</strong><span>{STATES[state]}</span>'
        '<form method="post" action="/notifications/salary-advance">'
        f'<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="event" value="{event}">'
        '<button class="notice-open">Mở đề xuất</button></form></li>'
        for event, identity, state in db.execute(
            'SELECT e.id,a.id,a.state ' + UNREAD_NOTICE + ' ORDER BY e.id DESC', scope,
        )
    )
    return f'<section class="panel"><h2>Ứng lương</h2><ul>{cards}</ul></section>' if cards else ''


def advance_inputs(values):
    amount, wanted, reason = values
    return f"""<div class="profile-fields">
<label>Số tiền đề xuất (VND)<input name="amount" inputmode="numeric" maxlength="10" value="{escape(str(amount))}" required></label>
<label>Ngày muốn nhận<input name="wanted" type="date" value="{escape(wanted)}" required></label></div>
<label>Lý do<textarea name="reason" maxlength="1000" rows="3" required>{escape(reason)}</textarea></label>"""


def advance_page(db, scope, csrf, *, error='', draft=None):
    draft = draft or {}
    hidden = f'<input type="hidden" name="csrf" value="{csrf}">'
    form_start = f'<form method="post" action="{ADVANCE_URL}">{hidden}'
    reviewers = active_reviewers(db)
    recipient = reviewer_summary(reviewers, scope['actor'], 'ceo' if scope['hr_lead'] else 'hr')
    blocked = ''
    if scope['admin']:
        queued = db.execute("""SELECT id,applicant,state FROM salary_advances
                               WHERE state IN ('finance','ceo') ORDER BY id DESC""")
        blocked = blocked_review_panel(reviewers, (
            (f'Đề xuất ứng lương #{identity}', applicant, REVIEW_STAGES[state], '')
            for identity, applicant, state in queued
        ))
    requests = db.execute("""
        SELECT a.id,a.applicant,COALESCE(NULLIF(u.full_name,''),u.username),a.amount,a.wanted,
               a.reason,a.state,a.paid_on,a.deduction_month,a.revision,u.department,u.position
        FROM salary_advances a JOIN users u ON u.username=a.applicant
        WHERE a.applicant=:actor OR (:finance AND a.state='paid') OR """ + QUEUE + ' ORDER BY a.id DESC', scope)
    own, queue, paid_history = [], [], []
    for identity, applicant, name, amount, wanted, reason, state, paid, month, revision, department, position in requests:
        self_request = applicant == scope['actor']
        headers = (f'<input type="hidden" name="id" value="{identity}">'
                   f'<input type="hidden" name="revision" value="{revision}">')
        money = f'{amount:,}'.replace(',', '.')
        history = ''.join(
            f'<li>{STATES[event_state]} · {escape(actor)}'
            + (f'<p class="record-text">{escape(note)}</p>' if note else '') + '</li>'
            for event_state, actor, note in db.execute("""
                SELECT e.state,COALESCE(NULLIF(u.full_name,''),u.username),e.note
                FROM salary_advance_events e JOIN users u ON u.username=e.actor
                WHERE e.request_id=? ORDER BY e.id DESC
            """, (identity,))
        )
        current = draft if draft.get('id') == str(identity) else {}
        controls = ''
        if self_request and state == 'returned':
            values = tuple(current.get(key, value) for key, value in zip(('amount', 'wanted', 'reason'), (amount, wanted, reason)))
            controls = form_start + headers + recipient + advance_inputs(values) + '<button name="action" value="resubmit">Gửi lại</button></form>'
        elif not self_request and state in TRANSITIONS:
            applicant_ceo = is_ceo((applicant, '', '', '', department, position))
            next_recipient = (reviewer_summary(reviewers, applicant, 'ceo', heading='Người nhận sau khi duyệt')
                              if state == 'finance' and not applicant_ceo else '')
            actions = ''.join(f'<button name="action" value="{key}">{"Duyệt" if key == "review" and applicant_ceo else label}</button>'
                              for key, (_, label) in TRANSITIONS[state].items())
            if state == 'approved':
                fields = f"""<div class="profile-fields"><label>Ngày chi<input type="date" name="paid_on" value="{escape(current.get('paid_on', ''))}" required></label>
<label>Kỳ lương khấu trừ<input type="month" name="deduction_month" value="{escape(current.get('deduction_month', ''))}" required></label></div>"""
            else:
                fields = ''
            controls = (form_start + headers + next_recipient + fields
                        + f'<label>Ghi chú<textarea name="note" maxlength="1000" rows="2">{escape(current.get("note", ""))}</textarea></label>'
                          f'<div class="filters">{actions}</div></form>')
        payment = f'<p>Ngày chi {escape(paid)} · Kỳ lương khấu trừ {escape(month)}</p>' if paid else ''
        assigned = reviewer_summary(reviewers, applicant, REVIEW_STAGES.get(state))
        card = f"""<section class="panel" id="advance-{identity}"><div class="panel-heading">
<h3>Đề xuất #{identity} · {escape(name)}</h3><span class="tag">{STATES[state]}</span></div>
<p><strong>{money} ₫</strong> · Muốn nhận ngày {escape(wanted)}</p>
{assigned}<p class="record-text">{escape(reason)}</p>{payment}{controls}
<details><summary>Lịch sử xử lý</summary><ul>{history}</ul></details></section>"""
        (own if self_request else paid_history if state == 'paid' else queue).append(card)
    pending = (f'<h2>Đề xuất cần xử lý</h2>{"".join(queue) or "<p>Chưa có đề xuất cần xử lý.</p>"}'
               if scope['finance'] or scope['hr_lead'] or scope['ceo'] else '')
    alert = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    payments = f'<details class="panel"><summary>Đề xuất đã chi ({len(paid_history)})</summary>{"".join(paid_history)}</details>' if paid_history else ''
    values = tuple(draft.get(key, '') if draft.get('action') == 'submit' else '' for key in ('amount', 'wanted', 'reason'))
    return f"""<header class="page-intro"><a class="back-link" href="/account">← Tài khoản</a>
<h1>Đề xuất ứng lương</h1><p>Gửi đề xuất và theo dõi tình trạng xử lý.</p></header>{alert}{blocked}{pending}
<section class="panel"><h2>Tạo đề xuất</h2>{recipient}{form_start}{advance_inputs(values)}
<button name="action" value="submit">Gửi đề xuất</button></form></section>
<section class="panel"><h2>Đề xuất của tôi</h2>{''.join(own) or '<p>Chưa có đề xuất.</p>'}</section>{payments}"""
