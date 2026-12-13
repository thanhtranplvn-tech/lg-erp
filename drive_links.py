"""Google file links and inline previews. ERP never downloads remote documents."""
from html import escape
import re
from typing import NamedTuple
from urllib.parse import parse_qs, urlencode, urlsplit


DOCS = 'https://docs.google.com'
DRIVE = 'https://drive.google.com'
KEY = r'[A-Za-z0-9_-]+'


class DriveLink(NamedTuple):
    label: str
    src: str
    url: str


def drive_link(link):
    if not link or re.search(r'[\s\\\x00-\x1f\x7f]', link):
        return None
    try:
        parts = urlsplit(link)
    except ValueError:
        return None
    if parts.scheme != 'https':
        return None
    host = parts.netloc.lower()
    path = parts.path.rstrip('/')
    search = parse_qs(parts.query)
    params = {}
    anchor = ''
    resource = search.get('resourcekey', [''])[0]
    if re.fullmatch(KEY, resource):
        params['resourcekey'] = resource
    if host == 'docs.google.com':
        match = re.fullmatch(rf'/presentation/(?:u/\d+/)?d/(e/)?({KEY})(?:/(?:edit|view|preview|present|pub|pubembed|embed))?', path)
        if not match:
            return None
        published, key = match.groups()
        base = f'{DOCS}/presentation/d/{published or ""}{key}'
        if published:
            params.update(start='false', loop='false')
        slide = parse_qs(parts.fragment).get('slide', search.get('slide', ['']))[0]
        if re.fullmatch(r'[a-zA-Z0-9_.-]+', slide):
            anchor = '#slide=' + slide
        label = 'Google Slides'
        src = base + ('/embed' if published else '/preview')
    elif host == 'drive.google.com':
        if re.fullmatch(rf'/drive/(?:u/\d+/)?folders/{KEY}', path):
            return DriveLink('Thư mục Google Drive', '', link)
        file = re.fullmatch(rf'/file/(?:u/\d+/)?d/({KEY})(?:/(?:view|edit|preview))?', path)
        if file:
            key = file[1]
        elif path == '/open' and re.fullmatch(KEY, search.get('id', [''])[0]):
            key = search['id'][0]
        else:
            return None
        label = 'Google Drive'
        src = f'{DRIVE}/file/d/{key}/preview'
    else:
        return None
    return DriveLink(label, src + ('?' + urlencode(params) if params else '') + anchor, link)


def presentation(link):
    item = drive_link(link)
    return item if item and item.src else None


def enable_viewers(page):
    # The CSP is built exclusively from fixed origins, never from the submitted URL.
    origins = [origin for origin in (DOCS, DRIVE) if f'<iframe class="drive-frame" src="{origin}/' in page]
    if origins:
        page += '<script defer src="/drive-viewer.js"></script>'
    return page, origins


def viewer(item, title):
    action = 'Mở thư mục Google Drive' if not item.src else 'Mở liên kết tài liệu'
    original = f'<a target="_blank" rel="noopener noreferrer" href="{escape(item.url)}">{action} ↗</a>'
    if not item.src:
        return f'<p>{original}</p>'
    return f"""<div class="drive-viewer" data-drive-viewer>
<div class="drive-toolbar"><strong>{item.label}</strong>{original}
<button type="button" data-present hidden>Toàn màn hình</button></div>
<iframe class="drive-frame" src="{escape(item.src)}" title="{escape(item.label + ' · ' + title)}"
loading="lazy" referrerpolicy="no-referrer" allowfullscreen></iframe>
<small>Nếu chưa xem được, mở liên kết tài liệu và đăng nhập tài khoản Google có quyền xem.</small></div>"""
