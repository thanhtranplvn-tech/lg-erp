import csv
from html import escape
from io import BytesIO, StringIO
from itertools import islice
from pathlib import PurePath
import re
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from avatars import image_content
from records import EXTENSIONS, MAX_ATTACHMENTS, MAX_FILE


def batch_upload(label='Tệp đính kèm', *, extensions=EXTENSIONS, max_files=MAX_ATTACHMENTS, max_total=None,
                 removable=False, max_size=MAX_FILE, dynamic_limit=False):
    total_text = f', tổng {max_total // (1024 * 1024)} MB' if max_total is not None else ''
    batch_size = max_total if max_total is not None else max_files * max_size
    removal = ' data-attachment-removal' if removable else ''
    size_label = f'{max_size // (1024 * 1024)} MB mỗi tệp'
    if dynamic_limit:
        size_label = f'<span data-file-size-label>{size_label}</span>'
        total_text = f'<span data-total-size-label>{total_text}</span>'
    return (f'<div data-attachment-picker{removal} data-file-limit="{max_files}" data-size-limit="{batch_size}" data-file-size-limit="{max_size}">'
            f'<label>{escape(label)} · tối đa {max_files} tệp, {size_label}{total_text}'
            f'<input type="file" name="attachment" accept="{",".join(sorted(extensions))}" multiple></label>'
            '<ul class="attachment-selection" aria-live="polite" hidden></ul></div>')


def attachment_links(url, name):
    path = escape(url)
    return (f'<span class="attachment-links"><a href="{path}?preview=1" title="Xem trước">{escape(name)}</a> '
            f'<a class="subtle" href="{path}" download>Tải xuống</a></span>')


def inline_type(name, data, *, max_size=MAX_FILE):
    extension = PurePath(name).suffix.lower()
    if extension == '.pdf' and data.startswith(b'%PDF-'):
        return 'application/pdf'
    if extension in ('.jpg', '.jpeg', '.png'):
        try:
            mime, _ = image_content((name, data), 'Ảnh', max_size=max_size)
            return mime
        except ValueError:
            pass
    return ''


def read_xml(archive, name):
    if archive.getinfo(name).file_size > 2 * 1024 * 1024:
        raise ValueError('XML exceeds preview limit')
    source = archive.read(name).decode('utf-8-sig')
    if '<!DOCTYPE' in source or '<!ENTITY' in source:
        raise ValueError('Unsupported XML')
    return ElementTree.fromstring(source)


PREVIEW_ROWS = 50
PREVIEW_COLUMNS = 12
PREVIEW_CELL_LENGTH = 140
PREVIEW_TEXT_LENGTH = 16_000
EMPTY_PREVIEW = '<p class="quote-preview-empty">Chưa có nội dung xem trước. Dùng nút Tải xuống để mở tệp.</p>'


def preview_table(rows, title, *, polished):
    width = max((index + 1 for _, cells in rows for index, value in enumerate(cells) if value), default=0)
    if polished and not width:
        return EMPTY_PREVIEW
    width = width or 1
    parts = []
    for number, cells in rows:
        coordinate = f'<th scope="row">{number}</th>' if polished else ''
        values = ''.join(f'<td>{escape(cells[index]) if index < len(cells) else ""}</td>' for index in range(width))
        parts.append(f'<tr>{coordinate}{values}</tr>')
    body = ''.join(parts)
    if not polished:
        return ('<p>Xem tối đa 50 dòng và 12 cột đầu của một trang tính.</p>'
                f'<div class="directory-scroll"><table class="directory-table" aria-label="Dữ liệu Excel">'
                f'<tbody>{body}</tbody></table></div>')
    columns = ''.join(f'<th scope="col">{chr(ord("A") + index)}</th>' for index in range(width))
    return (f'<p class="quote-preview-note">Bản trích tối đa {PREVIEW_ROWS} dòng và {PREVIEW_COLUMNS} cột. '
            'Tải xuống để xem toàn bộ dữ liệu.</p>'
            f'<div class="quote-preview-grid" tabindex="0" role="region" aria-label="{title}">'
            f'<table class="quote-preview-table"><caption>{title}</caption><thead><tr>'
            f'<th scope="col">Dòng</th>{columns}</tr></thead><tbody>{body}</tbody></table></div>')


def excel_preview(archive, *, polished=False):
    sheets = sorted(name for name in archive.namelist() if re.fullmatch(r'xl/worksheets/sheet[0-9]+\.xml', name))
    if not sheets:
        raise ValueError('No worksheet')
    strings = []
    if 'xl/sharedStrings.xml' in archive.namelist():
        text = read_xml(archive, 'xl/sharedStrings.xml')
        strings = [''.join(node.itertext())[:PREVIEW_CELL_LENGTH] for node in text.findall('{*}si')[:5000]]
    rows = []
    for ordinal, row in enumerate(read_xml(archive, sheets[0]).findall('.//{*}sheetData/{*}row')[:PREVIEW_ROWS], 1):
        number = row.get('r', '')
        cells = [''] * PREVIEW_COLUMNS
        for cell in row.findall('{*}c'):
            coordinate = cell.get('r', '')
            if not re.fullmatch(r'[A-L][0-9]+', coordinate):
                continue
            value = cell.findtext('{*}v', '') or cell.findtext('{*}is/{*}t', '')
            if polished:
                number = number or coordinate[1:]
                if cell.get('t') == 'inlineStr':
                    value = ''.join(node.text or '' for node in cell.findall('{*}is//{*}t'))
            if cell.get('t') == 's':
                index = int(value) if value.isascii() and value.isdigit() and len(value) <= 7 else -1
                value = strings[index] if 0 <= index < len(strings) else ''
            cells[ord(coordinate[0]) - ord('A')] = value[:PREVIEW_CELL_LENGTH]
        rows.append((number if re.fullmatch(r'[1-9][0-9]{0,6}', number) else ordinal, cells))
    return preview_table(rows, 'Bảng dữ liệu Excel', polished=polished)


def csv_preview(text):
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=',;\t')
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(StringIO(text), dialect)
    rows = [(number, [value[:PREVIEW_CELL_LENGTH] for value in cells[:PREVIEW_COLUMNS]])
            for number, cells in enumerate(islice(reader, PREVIEW_ROWS), 1)]
    return preview_table(rows, 'Bảng dữ liệu CSV', polished=True)


def document_preview(name, data, *, polished=False):
    suffix = PurePath(name).suffix.lower()
    try:
        if suffix in ('.txt', '.csv'):
            encoding = 'utf-16' if data.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
            text = data.decode(encoding)
            if polished and suffix == '.csv':
                return csv_preview(text[:PREVIEW_TEXT_LENGTH])
            if polished and not text.strip():
                return EMPTY_PREVIEW
            style = 'quote-preview-text' if polished else 'record-text'
            note_style = ' class="quote-preview-note"' if polished else ''
            note = f'<p{note_style}>Đã cắt bớt nội dung xem trước.</p>' if len(text) > PREVIEW_TEXT_LENGTH else ''
            return f'<pre class="{style}">{escape(text[:PREVIEW_TEXT_LENGTH])}</pre>{note}'
        if suffix in ('.docx', '.xlsx', '.pptx'):
            with ZipFile(BytesIO(data)) as archive:
                if suffix == '.xlsx':
                    return excel_preview(archive, polished=polished)
                if suffix == '.pptx':
                    return powerpoint_preview(archive, polished=polished)
                root = read_xml(archive, 'word/document.xml')
                paragraphs = [''.join(node.text or '' for node in item.iterfind('.//{*}t'))
                              for item in root.iterfind('.//{*}p')]
                text = '\n'.join(value for value in paragraphs if value)[:PREVIEW_TEXT_LENGTH]
                if text:
                    if polished:
                        content = ''.join(f'<p>{escape(line)}</p>' for line in text.splitlines() if line.strip())
                        if not content:
                            return EMPTY_PREVIEW
                        return ('<p class="quote-preview-note">Bản trích nội dung chữ của tài liệu Word. '
                                'Tải xuống để xem bố cục gốc.</p>'
                                f'<article class="quote-preview-paper">{content}</article>')
                    return f'<p>Bản trích nội dung văn bản.</p><pre class="record-text">{escape(text)}</pre>'
    except (BadZipFile, csv.Error, ElementTree.ParseError, KeyError, RuntimeError, ValueError, OSError, NotImplementedError):
        pass
    if polished:
        return EMPTY_PREVIEW
    return '<p>Tệp này chưa có bản xem trước. Bấm Tải xuống để mở tệp.</p>'


def powerpoint_preview(archive, *, polished=False):
    slides = sorted((int(match[1]), name) for name in archive.namelist()
                    if (match := re.fullmatch(r'ppt/slides/slide([0-9]{1,5})\.xml', name)))
    content, remaining = [], PREVIEW_TEXT_LENGTH
    for index, name in slides[:20]:
        if archive.getinfo(name).file_size > 512 * 1024 or remaining <= 0:
            break
        root = read_xml(archive, name)
        text = '\n'.join(node.text for node in root.iterfind('.//{*}t') if node.text)[:remaining]
        remaining -= len(text)
        if text:
            content.append(f'<li><h2>Slide {index}</h2><p class="record-text">{escape(text)}</p></li>')
    if not content:
        return EMPTY_PREVIEW if polished else '<p>Bấm Tải xuống để mở bộ slide.</p>'
    if polished:
        return ('<p class="quote-preview-note">Bản trích nội dung chữ, tối đa 20 slide. '
                'Tải xuống để xem toàn bộ bản trình chiếu.</p>'
                f'<article class="quote-preview-paper"><ol>{"".join(content)}</ol></article>')
    return '<p>Bản trích nội dung chữ, tối đa 20 slide. Tải xuống để xem toàn bộ bản trình chiếu.</p><ol>' + ''.join(content) + '</ol>'
