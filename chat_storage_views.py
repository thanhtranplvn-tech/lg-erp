from html import escape

import chat_storage
from community_chat import CHAT_URL
from community_chat_views import local_time
from home_chrome import home_icon


def size(value):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024 or unit == 'GB':
            return f'{value:.1f} {unit}'.replace('.0 ', ' ').replace('.', ',')
        value /= 1024


def storage_page(db, csrf):
    count, total, eligible, amount, pending = chat_storage.totals(db)
    on = chat_storage.enabled(db)
    action = ('<button name="action" value="disable">Tắt tự dọn và hủy lịch chờ</button>' if on else
              '<label class="chat-accept"><input type="checkbox" required name="confirm" value="yes">'
              'Tôi đồng ý xóa tệp chat đủ điều kiện trong toàn công ty, gồm cả tệp cũ.</label>'
              '<button name="action" value="enable">Bật tự dọn tệp chat</button>')
    return f"""<a href="{CHAT_URL}" class="back-link">← Tin nhắn</a>
<h1>Dung lượng chat</h1><section class="panel chat-library">
<div class="chat-metrics"><div>Tệp toàn công ty<strong>{size(total)}</strong>{count} tệp</div>
<div>Đủ {chat_storage.DAYS} ngày, đã đọc và chưa lưu<strong>{size(amount)}</strong>{eligible} tệp</div>
<div>Đang chờ dọn<strong>{pending} tệp</strong>Cảnh báo trước ít nhất 24 giờ</div></div>
<h2>Tự dọn sau {chat_storage.DAYS} ngày <span class="{'active' if on else ''}">{'Đang bật' if on else 'Đang tắt'}</span></h2>
<p>Chỉ dọn ảnh và tệp trong chat riêng và chat nhóm. Giữ nguyên tin nhắn, liên kết và mọi tệp trong Công việc.</p>
<p>Tệp được giữ khi có người lưu tin hoặc còn người nhận chưa đọc. Khi đủ điều kiện, ERP hiện hạn trên tệp
trước khi dọn. Sau khi dọn, tệp không thể khôi phục từ chat.</p>
<form method="post" action="{chat_storage.STORAGE}"><input type="hidden" name="csrf" value="{csrf}">{action}</form>
<small>Dung lượng đã dọn được dùng lại trong cơ sở dữ liệu. Kích thước trên ổ đĩa có thể chưa giảm ngay.</small></section>"""


def saved_page(db, username, before):
    messages = db.execute("""SELECT p.id,p.thread,p.body,p.filename,p.sent_at,coalesce(nullif(u.full_name,''),u.username),
                           p.content IS NULL, t.title FROM community_saved_messages s
                           JOIN community_messages p ON p.id=s.message JOIN users u ON u.username=p.author
                           JOIN community_threads t ON t.id=p.thread
                           JOIN community_thread_members m ON m.thread=p.thread AND m.username=s.username
                           WHERE s.username=? AND p.id>m.visible_after AND p.recalled=0
                           AND (p.author<>s.username OR p.author_hidden=0) AND (? IS NULL OR s.message<?)
                           ORDER BY s.message DESC LIMIT 31""", (username, before, before)).fetchall()
    cards = []
    for message, thread, body, filename, sent, author, expired, title in messages[:30]:
        url = f'{CHAT_URL}/{thread}'
        text = escape(body or ('' if filename else 'Liên kết công việc'))
        file = ''
        if filename:
            file = (f'<small>{escape(filename)} · Tệp đã hết hạn</small>' if expired else
                    f'<a href="{url}/file/{message}" download>{home_icon("paperclip")}{escape(filename)}</a>')
        cards.append(f"""<article><strong>{escape(author)}</strong> · {escape(title or "Chat riêng")}
<small>{local_time(sent):%H:%M · %d/%m/%Y}</small><p>{text}</p>{file}
<a href="{url}?before={message+1}#tin-{message}">Mở tin nhắn →</a></article>""")
    more = f'<a href="{chat_storage.SAVED}?before={messages[29][0]}">Xem thêm</a>' if len(messages) > 30 else ''
    return f"""<a href="{CHAT_URL}" class="back-link">← Tin nhắn</a><h1>Tin đã lưu</h1>
<section class="panel chat-library"><p>Chỉ bạn thấy danh sách này. Tệp đính kèm được giữ khi tin còn được lưu.
Người gửi vẫn có thể thu hồi tin.</p>{''.join(cards) or '<p>Chọn “Lưu tin quan trọng” trong menu tin nhắn để xem lại tại đây.</p>'}{more}</section>"""


def archive_page(db, username, department, thread, message, csrf):
    row = db.execute("""SELECT p.filename FROM community_messages p JOIN community_thread_members m
                       ON m.thread=p.thread AND m.username=? WHERE p.thread=? AND p.id=? AND p.id>m.visible_after
                       AND p.recalled=0 AND (p.author<>m.username OR p.author_hidden=0)
                       AND p.filename IS NOT NULL AND p.content IS NOT NULL""", (username, thread, message)).fetchone()
    if not row:
        raise LookupError
    tasks = chat_storage.archive_choices(db, username, department)
    options = ''.join(f'<option value="{key}">#{key} · {escape(title)}</option>' for key, title in tasks)
    url = f'{CHAT_URL}/{thread}'
    form = f"""<form method="post" action="{url}/archive/{message}">
<input type="hidden" name="csrf" value="{csrf}">
<label>Công việc đang mở<select name="task" required><option value="">Chọn công việc…</option>{options}</select></label>
<p>Người có quyền xem công việc sẽ đọc được bản sao, kể cả khi tin gốc bị thu hồi hoặc tệp chat hết hạn.
Nội dung trao đổi riêng được giữ trong chat.</p>
<button>Lưu bản sao vào công việc</button></form>""" if tasks else '<p>Chưa có công việc đang mở mà bạn được phép cập nhật.</p>'
    return f"""<a href="{url}" class="back-link">← Trở lại trò chuyện</a><h1>Lưu vào công việc</h1>
<section class="panel chat-library"><h2>{home_icon('file')} {escape(row[0])}</h2>{form}</section>"""
