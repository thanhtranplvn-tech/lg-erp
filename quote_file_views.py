from html import escape
from pathlib import PurePath

from file_views import document_preview


FILE_KIND = {
    'request': 'Tài liệu yêu cầu',
    'result': 'Kết quả báo giá',
    'approval': 'Thư báo giá trình duyệt',
    'finance-draft': 'Dự thảo KHVT – Kho gửi KT–NS',
    'signed': 'Thư báo giá đã duyệt',
}
FILE_FORMAT = {
    '.pdf': 'PDF', '.xlsx': 'Excel', '.docx': 'Word', '.pptx': 'PowerPoint',
    '.jpg': 'JPG', '.jpeg': 'JPEG', '.png': 'PNG', '.csv': 'CSV', '.txt': 'Văn bản',
}


def file_size(size):
    if size >= 1024 * 1024:
        return f'{size / (1024 * 1024):.1f}'.replace('.', ',') + ' MB'
    if size >= 1024:
        return f'{size / 1024:.1f}'.replace('.', ',') + ' KB'
    return f'{size} byte'


def preview_page(identity, version, kind, path, name, data, mime):
    return attachment_viewer(path, name, data, mime, code=f'BG-{int(identity):06d}',
                             file_kind=FILE_KIND[kind], version=version,
                             back=f'/quotations/{int(identity)}', back_label='Quay lại báo giá')


def attachment_viewer(path, name, data, mime, *, code, file_kind, version, back, back_label, document_title=None):
    code = escape(code)
    file_kind = escape(file_kind)
    file_format = FILE_FORMAT.get(PurePath(name).suffix.lower(), 'Tệp đính kèm')
    filename = escape(name)
    heading = escape(document_title) if document_title else filename
    path = escape(path)
    inline_path = f'{path}?preview=inline'
    open_link, script = '', ''
    if mime == 'application/pdf':
        open_link = (f'<a class="quote-viewer-button" href="{inline_path}" target="_blank" rel="noopener">'
                     'Mở PDF <span aria-hidden="true">↗</span></a>')
        script = '<script defer src="/quote-file-preview.js"></script>'
        content = f'''<div class="quote-viewer-pdf" data-quote-pdf data-pdf-source="{inline_path}">
<p class="quote-preview-note" role="status" data-pdf-status>Dùng nút Mở PDF để mở tệp trong tab mới.</p>
<iframe data-pdf-frame title="Xem trước {filename}" hidden></iframe></div>'''
    elif mime and mime.startswith('image/'):
        content = (f'<figure class="quote-viewer-image"><img src="{inline_path}" '
                   f'alt="Ảnh đính kèm {filename}" decoding="async"></figure>')
    else:
        content = document_preview(name, data, polished=True)
    return f'''<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{heading} · {code} · Life Gift ERP</title>
<link rel="icon" href="/life-gift-icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/style.css"><link rel="stylesheet" href="/quote-file-preview.css">{script}</head>
<body class="quote-viewer">
<a class="quote-viewer-skip" href="#main-content">Đến nội dung tài liệu</a>
<header class="quote-viewer-top">
  <div class="quote-viewer-wrap quote-viewer-nav">
    <span class="quote-viewer-brand"><img src="/life-gift-icon.svg" alt="" width="34" height="34">Life Gift ERP</span>
    <a class="quote-viewer-back" href="{escape(back)}"><span aria-hidden="true">←</span> {escape(back_label)}</a>
  </div>
</header>
<main class="quote-viewer-wrap" id="main-content" tabindex="-1">
  <header class="quote-viewer-heading">
    <div class="quote-viewer-file">
      <p class="quote-viewer-context"><span>{file_kind}</span><span>{code}</span><span>Phiên bản {int(version)}</span></p>
      <h1>{heading}</h1>
      <p class="quote-viewer-meta">{file_format} · {file_size(len(data))}</p>
    </div>
    <div class="quote-viewer-actions">{open_link}
      <a class="quote-viewer-button quote-viewer-primary" href="{path}" download>Tải xuống <span aria-hidden="true">↓</span></a>
    </div>
  </header>
  <section class="quote-viewer-document" aria-label="Nội dung xem trước">{content}</section>
</main></body></html>'''
