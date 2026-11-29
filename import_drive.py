"""Load a reviewed, private Drive export into the ERP database."""

import argparse
import json
import sqlite3
import unicodedata
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from dashboard import MODULES
from records import PHASES, STATES


def normalized(value):
    return ' '.join(unicodedata.normalize('NFC', value).casefold().split())


def source_url(value):
    url = urlsplit(value)
    if url.scheme != 'https' or url.netloc != 'docs.google.com' or not url.path.startswith('/spreadsheets/d/'):
        raise ValueError('Nguồn phải là đường dẫn Google Sheets HTTPS.')
    return value


def import_data(db, data):
    if not isinstance(data, dict):
        raise ValueError('Tệp phải có danh sách CRM và roadmap.')
    for key, required in (
        ('crm', ('key', 'name', 'contact', 'company', 'product', 'channel', 'status', 'note', 'request', 'url')),
        ('roadmap', ('module', 'code', 'title', 'description', 'stage', 'status', 'project', 'url')),
    ):
        rows = data.get(key)
        if not isinstance(rows, list) or len(rows) > 2000:
            raise ValueError(f'Danh sách {key} không hợp lệ hoặc vượt 2.000 dòng.')
        if any(not isinstance(row, dict) or any(not isinstance(row.get(field), str) or len(row[field]) > 16000 for field in required) for row in rows):
            raise ValueError(f'Danh sách {key} thiếu trường hoặc có dữ liệu không hợp lệ.')
    totals = dict(customers=0, sources=0, roadmap=0, duplicates=0, conflicts=0)
    with db:
        db.execute('BEGIN IMMEDIATE')
        names = defaultdict(set)
        for identity, name in db.execute('SELECT id, name FROM customers'):
            names[normalized(name)].add(identity)
        for row in data['crm']:
            key = row['key']
            if not key.strip() or not row['name'].strip():
                raise ValueError('Mỗi dòng CRM cần mã nguồn và tên khách hàng.')
            if db.execute('SELECT 1 FROM crm_source_rows WHERE source_key = ?', (key,)).fetchone():
                totals['duplicates'] += 1
                continue
            candidates = names[normalized(row['name'])] | names[normalized(row['contact'])]
            if len(candidates) > 1:
                totals['conflicts'] += 1
                continue
            if candidates:
                identity = next(iter(candidates))
            else:
                identity = db.execute('INSERT INTO customers (name) VALUES (?)', (row['name'],)).lastrowid
                names[normalized(row['name'])].add(identity)
                totals['customers'] += 1
            db.execute("""
                INSERT INTO crm_source_rows
                (source_key, customer_id, contact, company, product, channel, status, note, request, source_url)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (key, identity, row['contact'], row['company'], row['product'], row['channel'],
                  row['status'], row['note'], row['request'], source_url(row['url'])))
            totals['sources'] += 1
        for row in data['roadmap']:
            if row['module'] not in MODULES or row['module'] in ('hr', 'crm') or row['stage'] not in PHASES or row['status'] not in STATES:
                raise ValueError('Phân hệ, giai đoạn hoặc trạng thái roadmap không hợp lệ.')
            inserted = db.execute("""
                INSERT INTO work_records (module, code, title, description, stage, status, kind, project, source_url)
                VALUES (?, ?, ?, ?, ?, ?, 'historical', ?, ?)
                ON CONFLICT(module, code) DO NOTHING
            """, (row['module'], row['code'], row['title'], row['description'], row['stage'],
                  row['status'], row['project'], source_url(row['url'])))
            totals['roadmap'] += inserted.rowcount
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--db', type=Path, default=Path('/opt/life-gift-erp/shared/life-gift.sqlite3'))
    args = parser.parse_args()
    payload = json.loads(args.source.read_text(encoding='utf-8-sig'))
    with closing(sqlite3.connect(args.db.resolve().as_uri() + '?mode=rw', uri=True)) as connection:
        connection.execute('PRAGMA foreign_keys = ON')
        counts = import_data(connection, payload)
    print(f"Khách mới: {counts['customers']} | Dòng nguồn CRM: {counts['sources']} | Mốc roadmap: {counts['roadmap']}")
    print(f"Dòng CRM đã nhập trước: {counts['duplicates']} | Cần đối chiếu trùng tên: {counts['conflicts']}")
