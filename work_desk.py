from datetime import date, timedelta

import training
from meetings import MEETING_URL, meeting_rows


def initialize_work_desk(db):
    db.execute("""CREATE TABLE IF NOT EXISTS work_desk_preferences (
        username TEXT PRIMARY KEY REFERENCES users(username),
        avatar TEXT NOT NULL CHECK(avatar IN ('man','woman'))
    )""")
    db.execute("""
        CREATE TABLE IF NOT EXISTS work_desk_pins (
            username TEXT NOT NULL REFERENCES users(username),
            target TEXT NOT NULL,
            PRIMARY KEY(username,target)
        )
    """)


def avatar_for(db, actor):
    row = db.execute('SELECT avatar FROM work_desk_preferences WHERE username=?', (actor,)).fetchone()
    return row[0] if row else 'man'


def set_avatar(db, actor, avatar):
    if avatar not in ('man', 'woman'):
        raise ValueError('Chọn một nhân vật trên bàn làm việc.')
    with db:
        db.execute("""INSERT INTO work_desk_preferences(username,avatar) VALUES(?,?)
                      ON CONFLICT(username) DO UPDATE SET avatar=excluded.avatar""", (actor, avatar))


def pins(db, actor):
    return tuple(target for target, in db.execute(
        'SELECT target FROM work_desk_pins WHERE username=? ORDER BY rowid DESC', (actor,)
    ))


def change_pin(db, actor, target, entries, *, pin):
    if pin and not any(target == entry[0] for entry in entries):
        raise PermissionError
    with db:
        if pin:
            db.execute('INSERT OR IGNORE INTO work_desk_pins VALUES (?,?)', (actor, target))
        else:
            db.execute('DELETE FROM work_desk_pins WHERE username=? AND target=?', (actor, target))


def plans(db, actor, recent=None):
    return db.execute("""
        SELECT p.id,p.title,p.due,p.owner,
               coalesce(nullif(u.full_name,''),u.username),p.progress
        FROM personal_plans p JOIN users u ON u.username=p.owner
        WHERE p.status='active' AND (p.owner=? OR EXISTS(
            SELECT 1 FROM personal_plan_invites i WHERE i.plan=p.id AND i.username=? AND i.response='accepted'
        ))
        ORDER BY (p.id IS NOT ?),p.due,p.id DESC LIMIT 5
    """, (actor, actor, recent)).fetchall()


def agenda(db, user, now):
    until = (date.fromisoformat(now[:10]) + timedelta(days=6)).isoformat()
    items = [
        (row['start'], f'{MEETING_URL}/{row["id"]}', row['title'],
         'Họp nội bộ' if not row['customer'] else 'Họp khách hàng', row['location'])
        for row in meeting_rows(db, user[0])
        if row['state'] == 'scheduled' and row['my_response'] != 'decline'
        and row['end'] > now and row['start'][:10] <= until
    ]
    items.extend(
        (row['start'], f'{training.URL}/{row["id"]}', row['title'], 'Đào tạo', row['location'])
        for row in training.training_rows(db, training.scope_for(user), calendar=True)
        if row['start'][:10] <= until
    )
    return sorted(items, key=lambda item: (item[0], item[2].casefold()))[:5]
