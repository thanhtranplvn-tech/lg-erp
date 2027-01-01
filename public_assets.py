"""Only immutable public UI assets belong here. Private uploads always use send_content."""
import gzip
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Asset:
    content_type: str
    data: bytes
    compressed: bytes | None
    version: str


ASSETS = {}
# Limit substitutions to asset attributes, never user-facing links or form values.
HTML_ASSET = re.compile(r'(<(?:script|img|link)\b[^<>]*?\s(?:src|href)=["\'])(/[\w.-]+)(?=["\'])')
CSS_ASSET = re.compile(r'(url\(["\']?)(/[\w.-]+)(?=["\']?\))')


def versioned(content, pattern=HTML_ASSET):
    def replace(match):
        asset = ASSETS.get(match[2])
        return match[0] + '?v=' + asset.version if asset else match[0]
    return pattern.sub(replace, content)


def register(content_type, filenames):
    for name in filenames.split():
        path = Path(__file__).with_name(name)
        data = path.read_bytes()
        if content_type == 'text/css':
            data = versioned(data.decode('utf-8'), CSS_ASSET).encode('utf-8')
        mime = content_type
        compressed = None
        if mime.startswith('text/'):
            mime += '; charset=utf-8'
            compressed = gzip.compress(data, compresslevel=6, mtime=0)
        version = hashlib.sha256(data).hexdigest()[:24]
        ASSETS['/' + name] = Asset(mime, data, compressed, version)


# Fingerprint images before CSS so a new background also invalidates the stylesheet.
register('image/jpeg', 'desk-studio.jpg life-gift-logo.jpg life-gift-lab.jpg')
register('image/svg+xml', 'life-gift-icon.svg desk-team.svg')
register('text/css', 'style.css workspace.css home.css home-chrome.css ui.css workflow.css desk-polish.css quote-file-preview.css factory.css sales-rewards.css sales-followup.css web-leads.css product-catalogue.css daily-brief.css ceo-brief.css work-updates.css')
register('text/javascript', """
    daily-brief.js priority-alerts.js
    quote-file-preview.js workplace-assignment.js notifications.js profile-images.js desk-revenue.js statement-pdf.mjs
    member-permissions.js leave-schedule.js community-compose.js community-chat.js procurement-totals.js
    attachment-picker.js erp-dates.js catalog-search.js quotation-costing.js sales-rewards.js
    quotation-intake.js quotation-margins.js research-products.js legal-library.js document-submission.js
    manufacturing-forms.js ui.js training-audience.js drive-viewer.js assistant.js production-tracking.js design-requests.js
""")


# Vendored Mozilla PDF.js (pdfjs-dist 6.5.438, Apache-2.0). Only requested on PDF selection.
for filename in ('pdf.min.mjs', 'pdf.worker.min.mjs'):
    packed = (Path(__file__).parent / 'vendor' / 'pdfjs-6.5.438' / (filename + '.gz')).read_bytes()
    ASSETS['/' + filename] = Asset('text/javascript', gzip.decompress(packed), packed,
                                   hashlib.sha256(packed).hexdigest()[:24])


def accepts_gzip(value):
    for item in value.lower().split(','):
        encoding, _, params = item.strip().partition(';')
        if encoding.strip() == 'gzip':
            if not params:
                return True
            try:
                return 0 < float(params.strip().removeprefix('q=')) <= 1
            except ValueError:
                return False
    return False


def serve(handler, url):
    asset = ASSETS[url.path]
    permanent = url.query == 'v=' + asset.version
    compressed = asset.compressed is not None and accepts_gzip(handler.headers.get('Accept-Encoding', ''))
    body = asset.compressed if compressed else asset.data
    tag = '"' + asset.version + ('-gz' if compressed else '') + '"'
    validators = handler.headers.get('If-None-Match', '').split(',')
    unchanged = any(item.strip().removeprefix('W/') in (tag, '*') for item in validators)
    handler.send_response(304 if unchanged else 200)
    handler.send_header('Cache-Control', 'public, max-age=31536000, immutable' if permanent else 'public, no-cache')
    handler.send_header('ETag', tag)
    if asset.compressed is not None:
        handler.send_header('Vary', 'Accept-Encoding')
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.send_header('Content-Security-Policy', "default-src 'none'; base-uri 'none'; frame-ancestors 'none'")
    if not unchanged:
        handler.send_header('Content-Type', asset.content_type)
        handler.send_header('Content-Length', str(len(body)))
        if compressed:
            handler.send_header('Content-Encoding', 'gzip')
    handler.end_headers()
    if not unchanged:
        handler.wfile.write(body)
