import re
from io import BytesIO
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


NAMESPACE = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
RELATIONSHIP = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
MAX_XML_BYTES = 4 * 1024 * 1024


def read_xml(archive, path):
    info = archive.getinfo(path)
    if info.file_size > MAX_XML_BYTES:
        raise ValueError('Dữ liệu bảng giá vượt giới hạn cho phép.')
    with archive.open(info) as stream:
        data = stream.read(MAX_XML_BYTES + 1)
    if len(data) > MAX_XML_BYTES or b'<!' in data or b'\x00' in data:
        raise ValueError('XML của bảng giá không hợp lệ.')
    return ElementTree.fromstring(data)


def row_values(element, shared, ns):
    result = {}
    for cell in element.findall(ns + 'c'):
        reference = re.fullmatch(r'([A-Z]{1,3})[1-9][0-9]{0,6}', cell.get('r', ''))
        if not reference:
            continue
        value = cell.findtext(ns + 'v', '')
        kind = cell.get('t')
        if kind == 's':
            if not re.fullmatch(r'[0-9]{1,6}', value) or int(value) >= len(shared):
                raise ValueError('Không đọc được ô chữ trong bảng giá.')
            value = shared[int(value)]
        elif kind == 'inlineStr':
            value = ''.join(node.text or '' for node in cell.iter(ns + 't'))
        result[reference[1]] = value.strip()
    return result


def positive_integer(value, label, ceiling):
    if not re.fullmatch(r'[1-9][0-9]{0,10}', value) or int(value) > ceiling:
        raise ValueError(f'{label} phải là số nguyên dương trong phạm vi cho phép.')
    return int(value)


def read_rates(data, sheet):
    ns = NAMESPACE
    try:
        with ZipFile(BytesIO(data)) as archive:
            workbook = read_xml(archive, 'xl/workbook.xml')
            link = next((item.get(RELATIONSHIP) for item in workbook.iter(ns + 'sheet') if item.get('name') == sheet), None)
            if not link:
                raise ValueError('Không tìm thấy tab đã chọn trong file Excel.')
            relationships = read_xml(archive, 'xl/_rels/workbook.xml.rels')
            target = next((item.get('Target', '') for item in relationships if item.get('Id') == link), '')
            path = target[1:] if target.startswith('/') else 'xl/' + target
            if not re.fullmatch(r'xl/worksheets/sheet[0-9]{1,4}\.xml', path):
                raise ValueError('Vị trí tab trong file Excel không hợp lệ.')
            shared = []
            if 'xl/sharedStrings.xml' in archive.namelist():
                shared = [''.join(node.text or '' for node in entry.iter(ns + 't'))
                          for entry in read_xml(archive, 'xl/sharedStrings.xml')]
            rows = read_xml(archive, path).findall(f'{ns}sheetData/{ns}row')
    except (KeyError, BadZipFile, OSError, RuntimeError, ElementTree.ParseError) as error:
        raise ValueError('Không đọc được file XLSX bảng chi phí gia công.') from error

    profiles = {}
    columns = []
    for element in rows:
        row = row_values(element, shared, ns)
        header = next((key for key, value in row.items() if value.casefold() == 'dạng sản phẩm'), '')
        if header:
            form_column = header
            pack_column = next((key for key, value in row.items() if value.casefold() == 'quy cách'), '')
            columns = [(column, positive_integer(value, 'Mốc sản lượng', 1_000_000_000))
                       for column, value in row.items() if value and (len(column), column) > (len(pack_column), pack_column)]
            if not pack_column or not columns or len(columns) > 24 or len({quantity for _, quantity in columns}) != len(columns):
                raise ValueError('Kiểm tra cột Quy cách và các mốc sản lượng trên bảng giá.')
            form = ''
            continue
        if not columns or not row.get(pack_column):
            continue
        form = row.get(form_column) or form
        pack = row[pack_column]
        if not form or len(form) > 120 or len(pack) > 100:
            raise ValueError('Mỗi quy cách phải có dạng sản phẩm trong bảng giá.')
        tiers = [[quantity, positive_integer(row.get(column, ''), 'Chi phí gia công', 9_999_999_999)]
                 for column, quantity in sorted(columns, key=lambda pair: pair[1])]
        key = (form.casefold(), pack.casefold())
        if key in profiles and profiles[key]['tiers'] != tiers:
            raise ValueError(f'Tab có hai mức chi phí cho {form} · {pack}. Chọn tab có một bộ mức giá.')
        profiles[key] = dict(form=form, pack=pack, tiers=tiers)
    if not 1 <= len(profiles) <= 80:
        raise ValueError('Tab phải có bảng Dạng sản phẩm, Quy cách và các mốc sản lượng.')
    return list(profiles.values())
