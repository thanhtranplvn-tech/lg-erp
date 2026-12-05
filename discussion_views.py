from datetime import datetime, timedelta, timezone
from html import escape


VIETNAM = timezone(timedelta(hours=7))
VISIBLE_COMMENTS = 2


def discussion_time(timestamp):
    moment = datetime.fromisoformat(timestamp)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(VIETNAM)
    return f'<time datetime="{moment.isoformat()}">{moment:%H:%M · %d/%m/%Y}</time>'


def discussion_panel(comments, composer='', *, title='Trao đổi', empty='Chưa có trao đổi.'):
    entries = []
    for index, (author, timestamp, note, attachments) in enumerate(comments):
        latest = index == 0
        highlight = ' discussion-latest' if latest else ''
        marker = '<span class="discussion-marker">Mới nhất</span>' if latest else ''
        files = f'<div class="discussion-attachments">{attachments}</div>' if attachments else ''
        entries.append(f'<li class="discussion-comment{highlight}"><header><strong>{escape(author)}</strong>'
                       f'{discussion_time(timestamp)}{marker}</header><p class="record-text">{escape(note)}</p>{files}</li>')
    visible = ''.join(entries[:VISIBLE_COMMENTS])
    older = entries[VISIBLE_COMMENTS:]
    history = (f'<details class="thread-toggle discussion-history"><summary>Xem {len(older)} trao đổi trước</summary>'
               f'<ol class="discussion-list">{"".join(older)}</ol></details>') if older else ''
    listing = f'<ol class="discussion-list">{visible}</ol>' if visible else f'<p class="discussion-empty">{escape(empty)}</p>'
    return (f'<section class="panel discussion-panel" id="discussion" aria-labelledby="discussion-title">'
            f'<header class="discussion-top"><h2 id="discussion-title">{escape(title)} <small>{len(entries)}</small></h2>'
            f'{composer}</header>{listing}{history}</section>')
