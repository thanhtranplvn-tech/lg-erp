from html import escape
from io import BytesIO
from pathlib import PurePath
import re
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from avatars import image_content
from records import EXTENSIONS, MAX_ATTACHMENTS, MAX_FILE, MAX_FILE_MB


def batch_upload(label='Tệp đính kèm', *, extensions=EXTENSIONS, max_files=MAX_ATTACHMENTS, max_total=None, removable=False):
    total_text = f', tổng {max_total // (1024 * 1024)} MB' if max_total is not None else ''
    batch_size = max_total if max_total is not None else max_files * MAX_FILE
    removal = ' data-attachment-removal' if removable else ''
    return (f'<div data-attachment-picker{removal} data-file-limit="{max_files}" data-size-limit="{batch_size}" data-file-size-limit="{MAX_FILE}">'
            f'<label>{escape(label)} · tối đa {max_files} tệp, {MAX_FILE_MB} MB mỗi tệp{total_text}'
            f'<input type="file" name="attachment" accept="{",".join(sorted(extensions))}" multiple></label>'
            '<ul class="attachment-selection" aria-live="polite" hidden></ul></div>')


def attachment_links(url, name):
    path = escape(url)
    return (f'<span class="attachment-links"><a href="{path}?preview=1" title="Xem trước">{escape(name)}</a> '
            f'<a class="subtle" href="{path}" download>Tải xuống</a></span>')


def inline_type(name, data):
    extension = PurePath(name).suffix.lower()
    if extension == '.pdf' and data.startswith(b'%PDF-'):
        return 'application/pdf'
    if extension in ('.jpg', '.jpeg', '.png'):
        try:
            mime, _ = image_content((name, data), 'Ảnh', max_size=MAX_FILE)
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


def excel_preview(archive):
    sheets = sorted(name for name in archive.namelist() if re.fullmatch(r'xl/worksheets/sheet[0-9]+\.xml', name))
    if not sheets:
        raise ValueError('No worksheet')
    strings = []
    if 'xl/sharedStrings.xml' in archive.namelist():
        text = read_xml(archive, 'xl/sharedStrings.xml')
        strings = [''.join(node.itertext())[:140] for node in text.findall('{*}si')[:5000]]
    rows = []
    for row in read_xml(archive, sheets[0]).findall('.//{*}sheetData/{*}row')[:50]:
        cells = [''] * 12
        for cell in row.findall('{*}c'):
            coordinate = cell.get('r', '')
            if not re.fullmatch(r'[A-L][0-9]+', coordinate):
                continue
            value = cell.findtext('{*}v', '') or cell.findtext('{*}is/{*}t', '')
            if cell.get('t') == 's':
                index = int(value) if value.isascii() and value.isdigit() and len(value) <= 7 else -1
                value = strings[index] if 0 <= index < len(strings) else ''
            cells[ord(coordinate[0]) - ord('A')] = escape(value[:140])
        rows.append(cells)
    width = max((index + 1 for cells in rows for index, value in enumerate(cells) if value), default=1)
    body = ''.join('<tr>' + ''.join(f'<td>{value}</td>' for value in cells[:width]) + '</tr>' for cells in rows)
    return ('<p>Xem tối đa 50 dòng và 12 cột đầu của một trang tính.</p>'
            f'<div class="directory-scroll"><table class="directory-table" aria-label="Dữ liệu Excel"><tbody>{body}</tbody></table></div>')


def document_preview(name, data):
    suffix = PurePath(name).suffix.lower()
    try:
        if suffix in ('.txt', '.csv'):
            encoding = 'utf-16' if data.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
            text = data.decode(encoding)
            return f'<pre class="record-text">{escape(text[:16000])}</pre>' + ('<p>Đã cắt bớt nội dung xem trước.</p>' if len(text) > 16000 else '')
        if suffix in ('.docx', '.xlsx', '.pptx'):
            with ZipFile(BytesIO(data)) as archive:
                if suffix == '.xlsx':
                    return excel_preview(archive)
                if suffix == '.pptx':
                    return powerpoint_preview(archive)
                root = read_xml(archive, 'word/document.xml')
                paragraphs = [''.join(node.text or '' for node in item.iterfind('.//{*}t'))
                              for item in root.iterfind('.//{*}p')]
                text = '\n'.join(value for value in paragraphs if value)[:16000]
                if text:
                    return f'<p>Bản trích nội dung văn bản.</p><pre class="record-text">{escape(text)}</pre>'
    except (BadZipFile, ElementTree.ParseError, KeyError, RuntimeError, ValueError, OSError, NotImplementedError):
        pass
    return '<p>Tệp này chưa có bản xem trước. Bấm Tải xuống để mở tệp.</p>'


def powerpoint_preview(archive):
    slides = sorted((int(match[1]), name) for name in archive.namelist()
                    if (match := re.fullmatch(r'ppt/slides/slide([0-9]{1,5})\.xml', name)))
    content, remaining = [], 16000
    for index, name in slides[:20]:
        if archive.getinfo(name).file_size > 512 * 1024 or remaining <= 0:
            break
        root = read_xml(archive, name)
        text = '\n'.join(node.text for node in root.iterfind('.//{*}t') if node.text)[:remaining]
        remaining -= len(text)
        if text:
            content.append(f'<li><h2>Slide {index}</h2><p class="record-text">{escape(text)}</p></li>')
    if not content:
        return '<p>Bấm Tải xuống để mở bộ slide.</p>'
    return '<p>Bản trích nội dung chữ, tối đa 20 slide. Tải xuống để xem toàn bộ bản trình chiếu.</p><ol>' + ''.join(content) + '</ol>'
