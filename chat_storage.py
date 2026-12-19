"""Chat-only retention. Task attachments are independent copies in workplace_event_files."""
import attachment_store
import logging
import re
import sqlite3
import threading
from contextlib import closing

from auth import is_ceo
from community_chat import CHAT_URL, chat_file
from workplace import can_comment, insert_task_comment, task_list

STORAGE = CHAT_URL + '/storage'
SAVED = CHAT_URL + '/saved'
ARCHIVE = re.compile(CHAT_URL + r'/([1-9][0-9]{0,17})/archive/([1-9][0-9]{0,17})')
DAYS = 30
# All current recipients who could see this message must have read through it.
UNPROTECTED = """p.filename IS NOT NULL AND p.content IS NOT NULL AND p.recalled=0
    AND NOT EXISTS (SELECT 1 FROM community_saved_messages s WHERE s.message=p.id)
    AND NOT EXISTS (SELECT 1 FROM community_thread_members m WHERE m.thread=p.thread
                    AND m.username<>p.author AND max(m.visible_after,m.last_read)<p.id)"""


def manages_storage(user):
    return user[1] == 'admin' or is_ceo(user)


def enabled(db):
    row = db.execute('SELECT enabled FROM community_file_policy ORDER BY id DESC LIMIT 1').fetchone()
    return bool(row and row[0])


def configure(db, actor, fields):
    action = fields.get('action')
    if action not in ('enable', 'disable') or (action == 'enable' and fields.get('confirm') != 'yes'):
        raise ValueError('Vui lòng xác nhận phạm vi dọn tệp chat.')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if enabled(db) == (action == 'enable'):
            return
        db.execute('INSERT INTO community_file_policy(enabled,actor) VALUES (?,?)', (action == 'enable', actor))
        if action == 'disable':
            db.execute("""UPDATE community_threads SET revision=revision+1 WHERE id IN
                        (SELECT thread FROM community_messages p JOIN community_file_pending d ON p.id=d.message)""")
            db.execute('DELETE FROM community_file_pending')


def totals(db):
    size = ("CASE WHEN typeof(content)='integer' THEN (SELECT original_size FROM attachment_objects WHERE id=p.content) "
            "ELSE length(content) END" if attachment_store.enabled(db) else "length(content)")
    return db.execute(f"""SELECT count(*),coalesce(sum({size}),0),
             count(*) FILTER (WHERE sent_at<=datetime('now','-{DAYS} days') AND {UNPROTECTED}),
             coalesce(sum({size}) FILTER (WHERE sent_at<=datetime('now','-{DAYS} days') AND {UNPROTECTED}),0),
             (SELECT count(*) FROM community_file_pending)
          FROM community_messages p WHERE filename IS NOT NULL AND content IS NOT NULL""").fetchone()


def sweep(db):
    """Queue a 24h warning after day 29. Recheck protection under the write lock before removing bytes."""
    if not enabled(db):
        return False
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not enabled(db):
            return False
        due = db.execute(f"""SELECT p.id,p.thread FROM community_file_pending d
                            JOIN community_messages p ON p.id=d.message
                            WHERE d.expires<=CURRENT_TIMESTAMP AND p.sent_at<=datetime('now','-{DAYS} days')
                            AND {UNPROTECTED} ORDER BY d.expires LIMIT 2""").fetchall()
        for message, _ in due:
            db.execute('UPDATE community_messages SET content=NULL WHERE id=?', (message,))
            db.execute('DELETE FROM community_file_pending WHERE message=?', (message,))
        queued = []
        if len(due) < 2:
            queued = db.execute(f"""SELECT p.id,p.thread FROM community_messages p
                                 WHERE p.sent_at<=datetime('now','-{DAYS - 1} days') AND {UNPROTECTED}
                                 AND NOT EXISTS (SELECT 1 FROM community_file_pending WHERE message=p.id)
                                 ORDER BY p.sent_at LIMIT 200""").fetchall()
            db.executemany("INSERT INTO community_file_pending VALUES (?,datetime('now','+1 day'))",
                           [(message,) for message, _ in queued])
        db.executemany('UPDATE community_threads SET revision=revision+1 WHERE id=?',
                       {(thread,) for _, thread in due + queued})
    return len(due) == 2 or len(queued) == 200


def start_worker(database):
    def worker():
        delay = 60
        while not stop.wait(delay):
            try:
                with closing(sqlite3.connect(database, timeout=1)) as db:
                    delay = 5 if sweep(db) else 3600
            except sqlite3.Error:
                logging.exception('Chat file maintenance failed')
                delay = 300

    stop = threading.Event()
    threading.Thread(target=worker, name='chat-files', daemon=True).start()
    return stop


def archive_choices(db, username, department, task_id=None):
    # Exclude workflows that have their own dedicated access and submission routes.
    tasks = task_list(db, department, task_id, actor=username)
    if not tasks:
        return []
    context = {identity: (creator, role) for identity, creator, role in db.execute("""
        SELECT t.id,coalesce((SELECT actor FROM workplace_events WHERE task_id=t.id AND action='create'
                              ORDER BY id LIMIT 1),''),coalesce(p.role,'')
        FROM workplace_tasks t LEFT JOIN workplace_task_participants p ON p.task_id=t.id AND p.username=?
        WHERE (? IS NULL OR t.id=?) AND t.status IN ('waiting','working')
        AND NOT EXISTS (SELECT 1 FROM quotations WHERE id=t.id)
        AND NOT EXISTS (SELECT 1 FROM production_coordination WHERE task_id=t.id)""",
        (username, task_id, task_id))}
    return [(task[0], task[1]) for task in tasks if task[0] in context
            and can_comment(task, username, department, context[task[0]][0], role=context[task[0]][1])]


def archive(db, username, department, thread, message, fields):
    raw = fields.get('task', '')
    if not re.fullmatch(r'[1-9][0-9]{0,17}', raw):
        raise ValueError('Chọn công việc nhận tài liệu.')
    task = int(raw)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if not archive_choices(db, username, department, task):
            raise PermissionError
        file = chat_file(db, thread, message, username)
        if not file:
            raise LookupError
        if db.execute('INSERT OR IGNORE INTO community_task_copies VALUES (?,?)', (message, task)).rowcount:
            insert_task_comment(db, task, username, department, dict(note='Đã lưu tài liệu từ tin nhắn.'),
                                attachments=[file])
    return task
