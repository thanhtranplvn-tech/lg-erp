import re
from datetime import date
from html import escape

from records import field
from procurement_requests import STATES as PROCUREMENT_STATES, URL as PROCUREMENT_URL


PATH = '/workplace/plans'
RESPONSES = {'pending': 'Chờ phản hồi', 'accepted': 'Đã chấp nhận', 'declined': 'Đã từ chối'}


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


def save_personal_plan(db, actor, fields):
    action = fields.get('action')
    identity = fields.get('plan', '')
    if action != 'create' and not re.fullmatch(r'[0-9]{1,18}', identity):
        raise ValueError('Chọn kế hoạch hợp lệ.')
    with db:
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
        if action in ('create', 'invite'):
            if not db.execute('SELECT 1 FROM personal_plans WHERE id=? AND owner=?', (identity, actor)).fetchone():
                raise PermissionError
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
        elif action == 'progress':
            raw = fields.get('progress', '')
            if not re.fullmatch(r'[0-9]{1,3}', raw) or int(raw) > 100:
                raise ValueError('Tiến độ phải từ 0 đến 100%.')
            if not db.execute('UPDATE personal_plans SET progress=? WHERE id=? AND owner=?',
                              (int(raw), identity, actor)).rowcount:
                raise PermissionError
        else:
            raise ValueError('Thao tác không hợp lệ.')


def plan_counts(db, actor, today):
    due = db.execute("""SELECT count(*) FROM personal_plans p WHERE p.due=? AND p.progress<100
                       AND (p.owner=? OR EXISTS(SELECT 1 FROM personal_plan_invites i
                       WHERE i.plan=p.id AND i.username=? AND i.response='accepted'))""", (today, actor, actor)).fetchone()[0]
    pending = db.execute("SELECT count(*) FROM personal_plan_invites WHERE username=? AND response='pending'",
                         (actor,)).fetchone()[0]
    return due, pending


def unread_invitations(db, actor):
    return db.execute("""SELECT count(*) FROM personal_plan_invites
                         WHERE username=? AND response='pending' AND seen=0""", (actor,)).fetchone()[0]


def personal_plan_page(db, actor, csrf, error=''):
    hidden = f'<input type="hidden" name="csrf" value="{csrf}">'
    coworkers = db.execute('SELECT username,full_name FROM users WHERE active=1 AND username<>? ORDER BY full_name,username',
                           (actor,)).fetchall()
    invitations = ''.join(f'<label><input type="checkbox" name="invite_{escape(name)}" value="1"> {escape(full or name)}</label>'
                          for name, full in coworkers)
    picker = f'<details><summary>Mời đồng nghiệp</summary><div class="permissions personal-invite-options">{invitations}</div></details>' if invitations else ''
    cards = []
    for identity, owner, name, title, description, starts, due, progress, response in db.execute("""
        SELECT p.id,p.owner,u.full_name,p.title,p.description,p.starts,p.due,p.progress,i.response
        FROM personal_plans p JOIN users u ON u.username=p.owner
        LEFT JOIN personal_plan_invites i ON i.plan=p.id AND i.username=?
        WHERE p.owner=? OR i.response IN ('pending','accepted')
        ORDER BY CASE WHEN i.response='pending' THEN 0 ELSE 1 END,p.progress=100,p.due,p.id DESC
    """, (actor, actor)):
        controls = ''
        form = f'<form method="post" action="{PATH}">{hidden}<input type="hidden" name="plan" value="{identity}">'
        if response == 'pending':
            controls = form + '<button name="action" value="accepted">Chấp nhận</button> <button name="action" value="declined">Từ chối</button></form>'
        if owner == actor:
            people = ''.join(f'<li>{escape(full or username)} · {RESPONSES[state]}</li>' for username, full, state in db.execute(
                '''SELECT i.username,u.full_name,i.response FROM personal_plan_invites i JOIN users u USING(username)
                   WHERE i.plan=? ORDER BY u.full_name,i.username''', (identity,)))
            controls = (form + f'<label>Tiến độ (%)<input type="number" name="progress" min="0" max="100" required value="{progress}"></label>'
                        '<button name="action" value="progress">Lưu tiến độ</button></form>')
            if people:
                controls += f'<ul>{people}</ul>'
            if picker:
                controls += form + picker + '<button name="action" value="invite">Gửi lời mời</button></form>'
        linked = ''
        if not response or response == 'accepted':
            rows = ''.join(f'<li><a href="{PROCUREMENT_URL}/{request}">{escape(label)}</a> · {PROCUREMENT_STATES[state]}</li>'
                           for request, label, state in db.execute(
                               'SELECT id,title,state FROM procurement_requests WHERE plan=? AND author=? ORDER BY id DESC',
                               (identity, actor)))
            linked = (f'<p><a href="{PROCUREMENT_URL}/new?plan={identity}">+ Tạo đề xuất mua/sửa</a></p>'
                      + (f'<ul>{rows}</ul>' if rows else ''))
        cards.append(f'''<section class="panel" id="personal-plan-{identity}"><h2>{escape(title)}</h2>
<p>{escape(name or owner)} · {starts} → {due} · {progress}%{f' · {RESPONSES[response]}' if response else ''}</p>
<p class="record-text">{escape(description)}</p>{controls}{linked}</section>''')
    notice = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ''
    return f'''<header class="page-intro"><h1>Kế hoạch của tôi</h1></header>
{notice}<section class="panel"><details{' open' if error else ''}><summary>+ Tạo kế hoạch</summary>
<form method="post" action="{PATH}">{hidden}
<label>Tên kế hoạch<input name="title" required maxlength="180"></label>
<label>Nội dung<textarea name="description" maxlength="2000"></textarea></label>
<div class="profile-fields"><label>Ngày bắt đầu<input type="date" name="starts" required></label>
<label>Hạn hoàn thành<input type="date" name="due" required></label></div>{picker}
<button name="action" value="create">Lưu kế hoạch</button></form></details></section>
{''.join(cards) or '<p>Chưa có kế hoạch hoặc lời mời.</p>'}'''
