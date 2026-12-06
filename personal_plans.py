import re
from datetime import date
from html import escape

from records import field
from procurement_requests import STATES as PROCUREMENT_STATES, URL as PROCUREMENT_URL


PATH = '/workplace/plans'
RESPONSES = {'pending': 'Chờ phản hồi', 'accepted': 'Đã chấp nhận', 'declined': 'Đã từ chối'}
PLAN_STATES = {'active': 'Đang thực hiện', 'complete': 'Hoàn thành', 'closed': 'Đã kết thúc'}


def initialize_personal_plans(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS personal_plans (
            id INTEGER PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(username),
            title TEXT NOT NULL, description TEXT NOT NULL, starts TEXT NOT NULL, due TEXT NOT NULL,
            progress INTEGER NOT NULL DEFAULT 0 CHECK(progress BETWEEN 0 AND 100)
        );
        CREATE TABLE IF NOT EXISTS personal_plan_invites (
            plan INTEGER NOT NULL REFERENCES personal_plans(id), username TEXT NOT NULL REFERENCES users(username),
            response TEXT NOT NULL DEFAULT 'pending' CHECK(response IN ('pending','accepted','declined')),
            seen INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(plan, username)
        );
        CREATE INDEX IF NOT EXISTS personal_invites_user ON personal_plan_invites(username,response,plan);
        CREATE INDEX IF NOT EXISTS personal_plans_owner ON personal_plans(owner,due);
    """)
    with db:
        db.execute('BEGIN IMMEDIATE')
        columns = {row[1] for row in db.execute('PRAGMA table_info(personal_plans)')}
        if 'status' not in columns:
            db.execute("""ALTER TABLE personal_plans ADD COLUMN status TEXT NOT NULL DEFAULT 'active'
                       CHECK(status IN ('active','complete','closed'))""")
            db.execute("UPDATE personal_plans SET status='complete' WHERE progress=100")
            db.execute("ALTER TABLE personal_plans ADD COLUMN resolution_note TEXT NOT NULL DEFAULT ''")
            db.execute("ALTER TABLE personal_plans ADD COLUMN resolved_at TEXT NOT NULL DEFAULT ''")


def save_personal_plan(db, actor, fields):
    action = fields.get('action')
    identity = fields.get('plan', '')
    if action != 'create' and not re.fullmatch(r'[0-9]{1,18}', identity):
        raise ValueError('Chọn kế hoạch hợp lệ.')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if action == 'create':
            try:
                starts, due = (date.fromisoformat(fields.get(key, '')).isoformat() for key in ('starts', 'due'))
            except ValueError as error:
                raise ValueError('Nhập ngày bắt đầu và hạn hoàn thành hợp lệ.') from error
            if due < starts:
                raise ValueError('Hạn hoàn thành phải từ ngày bắt đầu trở đi.')
            title = field(fields, 'title', 180, required=True)
            description = field(fields, 'description', 2000)
            identity = db.execute('INSERT INTO personal_plans(owner,title,description,starts,due) VALUES (?,?,?,?,?)',
                                  (actor, title, description, starts, due)).lastrowid
            owner, progress = actor, 0
        else:
            plan = db.execute("SELECT owner,progress FROM personal_plans WHERE id=? AND status='active'",
                              (identity,)).fetchone()
            if not plan:
                raise PermissionError
            owner, progress = plan
        if action not in ('accepted', 'declined') and owner != actor:
            raise PermissionError
        if action in ('create', 'invite'):
            invitees = [key.removeprefix('invite_') for key, value in fields.items()
                        if key.startswith('invite_') and value == '1']
            if len(invitees) > 50:
                raise ValueError('Mỗi lần mời tối đa 50 đồng nghiệp.')
            for username in invitees:
                if username == actor or not db.execute('SELECT 1 FROM users WHERE username=? AND active=1', (username,)).fetchone():
                    raise ValueError('Danh sách mời có tài khoản không hợp lệ.')
                db.execute('INSERT INTO personal_plan_invites(plan,username) VALUES (?,?) ON CONFLICT DO NOTHING',
                           (identity, username))
        elif action in ('accepted', 'declined'):
            if not db.execute("""UPDATE personal_plan_invites SET response=?
                                 WHERE plan=? AND username=? AND response='pending'""", (action, identity, actor)).rowcount:
                raise PermissionError
        elif action in ('progress', 'complete', 'close'):
            note = ''
            if action == 'progress':
                raw = fields.get('progress', '')
                if not re.fullmatch(r'[0-9]{1,3}', raw) or int(raw) > 100:
                    raise ValueError('Tiến độ phải từ 0 đến 100%.')
                progress = int(raw)
            elif action == 'complete':
                progress = 100
            else:
                note = field(fields, 'note', 2000)
                if not note:
                    raise ValueError('Nhập lý do kết thúc kế hoạch.')
            status = 'closed' if action == 'close' else 'complete' if progress == 100 else 'active'
            db.execute("""UPDATE personal_plans SET progress=?,status=?,resolution_note=?,
                          resolved_at=CASE WHEN ?='active' THEN '' ELSE CURRENT_TIMESTAMP END WHERE id=?""",
                       (progress, status, note, status, identity))
        else:
            raise ValueError('Thao tác không hợp lệ.')
    return int(identity)


def plan_counts(db, actor, today):
    due = db.execute("""SELECT count(*) FROM personal_plans p WHERE p.due=? AND p.status='active'
                       AND (p.owner=? OR EXISTS(SELECT 1 FROM personal_plan_invites i
                       WHERE i.plan=p.id AND i.username=? AND i.response='accepted'))""", (today, actor, actor)).fetchone()[0]
    return due, invitation_count(db, actor)


def invitation_count(db, actor, *, unread=False):
    return db.execute("""SELECT count(*) FROM personal_plan_invites i JOIN personal_plans p ON p.id=i.plan
                         WHERE i.username=? AND i.response='pending' AND p.status='active' AND (?=0 OR i.seen=0)""",
                      (actor, unread)).fetchone()[0]


def unread_invitations(db, actor):
    return invitation_count(db, actor, unread=True)


def plan_invite_inbox(db, actor, csrf):
    entries = ''.join(f'<li><form method="post" action="/notifications"><input type="hidden" name="csrf" value="{csrf}">'
                      f'<input type="hidden" name="plan" value="{identity}"><button class="notice-open" name="action"'
                      f' value="open_personal_plan">{escape(title)}</button></form></li>'
                      for identity, title in db.execute("""SELECT p.id,p.title FROM personal_plan_invites i
                          JOIN personal_plans p ON p.id=i.plan
                          WHERE i.username=? AND i.response='pending' AND i.seen=0 AND p.status='active'
                          ORDER BY i.rowid DESC""", (actor,)))
    return f'<section class="panel"><h2>Lời mời kế hoạch cá nhân</h2><ul>{entries}</ul></section>' if entries else ''


def personal_plan_page(db, actor, csrf, error='', *, history=False, values=None):
    values = values or {}
    hidden = f'<input type="hidden" name="csrf" value="{csrf}">'
    coworkers = db.execute('SELECT username,full_name FROM users WHERE active=1 AND username<>? ORDER BY full_name,username',
                           (actor,)).fetchall()
    invitations = ''.join(f'<label><input type="checkbox" name="invite_{escape(name)}" value="1"> {escape(full or name)}</label>'
                          for name, full in coworkers)
    picker = f'<details><summary>Mời đồng nghiệp</summary><div class="permissions personal-invite-options">{invitations}</div></details>' if invitations else ''
    cards, finished = [], []
    for identity, owner, name, title, description, starts, due, progress, response, status, note, resolved in db.execute("""
        SELECT p.id,p.owner,u.full_name,p.title,p.description,p.starts,p.due,p.progress,i.response,
            p.status,p.resolution_note,strftime('%d/%m/%Y %H:%M',p.resolved_at,'+7 hours')
        FROM personal_plans p JOIN users u ON u.username=p.owner
        LEFT JOIN personal_plan_invites i ON i.plan=p.id AND i.username=?
        WHERE p.owner=? OR i.response='accepted' OR (i.response='pending' AND p.status='active')
        ORDER BY CASE WHEN i.response='pending' THEN 0 ELSE 1 END,
                 CASE WHEN p.status<>'active' THEN p.resolved_at END DESC,p.due,p.id DESC
    """, (actor, actor)):
        controls = ''
        form = f'<form method="post" action="{PATH}">{hidden}<input type="hidden" name="plan" value="{identity}">'
        if response == 'pending':
            controls = form + '<button name="action" value="accepted">Chấp nhận</button> <button name="action" value="declined">Từ chối</button></form>'
        if owner == actor:
            people = ''.join(f'<li>{escape(full or username)} · '
                             f'{RESPONSES[state] if state != "pending" or status == "active" else "Lời mời đã hết hiệu lực"}</li>'
                             for username, full, state in db.execute(
                '''SELECT i.username,u.full_name,i.response FROM personal_plan_invites i JOIN users u USING(username)
                   WHERE i.plan=? ORDER BY u.full_name,i.username''', (identity,)))
            if status == 'active':
                closing = error and values.get('plan') == str(identity) and values.get('action') == 'close'
                reason = escape(values.get('note', '')[:2000]) if closing else ''
                controls = f'''<div class="workplace-resolution">
{form}<button name="action" value="complete">Hoàn thành</button></form>
<details{' open' if closing else ''}><summary>Kết thúc có lý do</summary>
{form}<label>Lý do kết thúc<textarea name="note" rows="3" maxlength="2000" required>{reason}</textarea></label>
<button name="action" value="close">Xác nhận kết thúc</button></form></details></div>
{form}<label>Tiến độ (%)<input type="number" name="progress" min="0" max="100" required value="{progress}"></label>
<button name="action" value="progress">Lưu tiến độ</button></form>'''
            if people:
                controls += f'<ul>{people}</ul>'
            if picker and status == 'active':
                controls += form + picker + '<button name="action" value="invite">Gửi lời mời</button></form>'
        linked = ''
        if not response or response == 'accepted':
            rows = ''.join(f'<li><a href="{PROCUREMENT_URL}/{request}">{escape(label)}</a> · {PROCUREMENT_STATES[state]}</li>'
                           for request, label, state in db.execute(
                               'SELECT id,title,state FROM procurement_requests WHERE plan=? AND author=? ORDER BY id DESC',
                               (identity, actor)))
            if status == 'active':
                linked = f'<p><a href="{PROCUREMENT_URL}/new?plan={identity}">+ Tạo đề xuất mua/sửa</a></p>'
            linked += f'<ul>{rows}</ul>' if rows else ''
        result = f'<p><small>Ghi nhận lúc {resolved}</small></p>' if resolved else ''
        if note:
            result += f'<p class="record-text"><strong>Lý do kết thúc</strong><br>{escape(note)}</p>'
        card = f'''<section class="panel" id="personal-plan-{identity}"><h2>{escape(title)}</h2>
<p>{escape(name or owner)} · {starts} → {due} · <strong>{PLAN_STATES[status]}</strong> · {progress}%
{f' · {RESPONSES[response]}' if response else ''}</p>
<p class="record-text">{escape(description)}</p>{result}{controls}{linked}</section>'''
        (cards if status == 'active' else finished).append(card)
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    archive = (f'<details class="workplace-history"{" open" if history else ""}><summary>Lịch sử kế hoạch · {len(finished)}</summary>'
               f'<div>{"".join(finished)}</div></details>') if finished else ''
    return f'''<header class="page-intro"><h1>Kế hoạch của tôi</h1></header>
{notice}<section class="panel"><details{' open' if error and values.get('action') == 'create' else ''}><summary>+ Tạo kế hoạch</summary>
<form method="post" action="{PATH}">{hidden}
<label>Tên kế hoạch<input name="title" required maxlength="180"></label>
<label>Nội dung<textarea name="description" maxlength="2000"></textarea></label>
<div class="profile-fields"><label>Ngày bắt đầu<input type="date" name="starts" required></label>
<label>Hạn hoàn thành<input type="date" name="due" required></label></div>{picker}
<button name="action" value="create">Lưu kế hoạch</button></form></details></section>
{''.join(cards) or '<p>Chưa có kế hoạch đang thực hiện hoặc lời mời.</p>'}{archive}'''
