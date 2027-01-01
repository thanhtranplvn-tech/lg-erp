"""Internal catalogue. Import only an explicit, reviewed local batch, never during app startup."""
from collections import defaultdict
from datetime import date
from html import escape as esc
import json
import re
import unicodedata
from zipfile import ZipFile


FIELDS = ('ingredients', 'nutrition', 'uses', 'audience', 'directions', 'warning', 'shelf_life', 'storage', 'review')
LABELS = ('Thành phần', 'Dinh dưỡng', 'Công dụng', 'Đối tượng sử dụng', 'Cách dùng',
          'Lưu ý và cảnh báo', 'Thời hạn sử dụng', 'Bảo quản', 'Cần đối chiếu')
PRICES = {'sales', 'finance', 'reports'}
BASE = '/module/products'


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS own_catalogue (
            id INTEGER PRIMARY KEY, source_sha TEXT NOT NULL, issued TEXT NOT NULL, page INTEGER NOT NULL,
            kind TEXT NOT NULL, contents TEXT NOT NULL, preview BLOB NOT NULL, original BLOB NOT NULL,
            imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(source_sha,page)
        );
        CREATE TABLE IF NOT EXISTS own_catalogue_packs (
            sku_id INTEGER PRIMARY KEY REFERENCES own_skus(id),
            entry INTEGER NOT NULL REFERENCES own_catalogue(id),
            suggested INTEGER NOT NULL CHECK(suggested>0)
        );
    """)


def folded(s):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFD', s.casefold().replace('đ','d'))
                           if not unicodedata.combining(c)).split())


def load_batch(path):
    """No extraction, no input paths, no HTML. Images are local PDF renders."""
    from io import BytesIO
    from PIL import Image
    with ZipFile(path) as z:
        if len(z.namelist()) != len(set(z.namelist())) or sum(i.file_size for i in z.infolist()) > 32_000_000:
            raise ValueError('Gói trùng đường dẫn hoặc vượt dung lượng.')
        manifest = json.loads(z.read('catalogue.json'))
        sha = manifest['sha256']
        if not re.fullmatch('[0-9a-f]{64}',sha):
            raise ValueError('Thiếu mã đối chiếu tài liệu.')
        issued = date.fromisoformat(manifest['issued']).isoformat()
        records = []
        pages = set()
        for item in manifest['items']:
            page = item['page']
            if type(page) is not int or page < 1 or page in pages:
                raise ValueError('Kiểm tra số trang.')
            pages.add(page)
            images = []
            for suffix in ('thumb','page'):
                data = z.read(f'{page}-{suffix}.jpg')
                with Image.open(BytesIO(data)) as im:
                    if im.format != 'JPEG' or im.width*im.height > 9_000_000:
                        raise ValueError('Định dạng ảnh không hợp lệ.')
                    im.load()
                images.append(data)
            records.append((item,*images))
        if not records:
            raise ValueError('Không có sản phẩm.')
        return sha,issued,records


def import_batch(db, batch, *, apply=False):
    """Atomic, idempotent, never attach to preexisting stock based only on a name."""
    sha,issued,records = batch
    from products import insert_sku
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('BEGIN IMMEDIATE')
    try:
        old = {p: i for i,p in db.execute('SELECT id,page FROM own_catalogue WHERE source_sha=?',(sha,))}
        if old and set(old) != {r['page'] for r,_,_ in records}:
            raise ValueError('Lô đã nhập khác danh sách trang.')
        existing = {folded(r[0]) for r in db.execute('SELECT name FROM own_skus')}
        total = 0
        for row, thumb, image in records:
            name,kind,page = row['name'],row['kind'],row['page']
            packs = row['packs']
            if (not 0 < len(name.strip()) <= 180 or name != name.strip() or not 0 < len(kind.strip()) <= 120
                    or not packs or len({folded(p['pack']) for p in packs}) != len(packs)):
                raise ValueError(f'Kiểm tra tên và quy cách ở trang {page}.')
            for opt in packs:
                if (not 0 < len(opt['pack'].strip()) <= 120 or opt['pack'] != opt['pack'].strip()
                        or type(opt['price']) is not int or not 0 < opt['price'] < 10**10):
                    raise ValueError(f'Kiểm tra quy cách và giá đề xuất trang {page}.')
            info = {k: row.get(k,'') for k in FIELDS}
            if any(not isinstance(v,str) or len(v)>8000 for v in info.values()):
                raise ValueError(f'Kiểm tra nội dung trang {page}.')
            payload = json.dumps(info,ensure_ascii=False,sort_keys=True)
            expected = (issued,kind,payload,thumb,image)
            if old:
                current = db.execute('SELECT issued,kind,contents,preview,original FROM own_catalogue WHERE id=?',
                                     (old[page],)).fetchone()
                variants = db.execute("""SELECT s.name,s.pack,p.suggested FROM own_catalogue_packs p
                    JOIN own_skus s ON s.id=p.sku_id WHERE p.entry=? ORDER BY s.id""",(old[page],)).fetchall()
                if current != expected or variants != [(name,p['pack'],p['price']) for p in packs]:
                    raise ValueError(f'Nội dung đã thay đổi ở trang {page}. Không ghi đè.')
                continue
            if folded(name) in existing:
                raise ValueError(f'Tên sản phẩm trùng tại trang {page}. Cần đối chiếu SKU trước.')
            existing.add(folded(name))
            entry = db.execute("""INSERT INTO own_catalogue(source_sha,page,issued,kind,contents,preview,original)
                               VALUES(?,?,?,?,?,?,?)""",(sha,page,*expected)).lastrowid
            for opt in packs:
                sku = insert_sku(db, name, opt['pack'], 0, ('','',''))
                db.execute("INSERT INTO own_catalogue_packs(sku_id,entry,suggested) VALUES(?,?,?)",
                           (sku,entry,opt['price']))
                total += 1
        if apply:
            db.commit()
        return total
    finally:
        if db.in_transaction:
            db.rollback()


def picture(db, allowed, key, original):
    if 'products' not in allowed or (original and not PRICES & allowed):
        raise PermissionError
    column = 'original' if original else 'preview'
    result = db.execute(f'SELECT {column} FROM own_catalogue WHERE id=?',(key,)).fetchone()
    return result[0] if result else None


def money(value):
    return f'{value:,}'.replace(',','.') + ' đ'


def render(db, allowed, selected, query=''):
    if 'products' not in allowed:
        return ''
    can_price = bool(PRICES & allowed)
    options = defaultdict(list)
    focus = None
    for entry,sku,code,name,pack,price in db.execute("""SELECT p.entry,s.id,s.sku,s.name,s.pack,p.suggested
            FROM own_catalogue_packs p JOIN own_skus s ON s.id=p.sku_id ORDER BY s.id"""):
        options[entry].append((sku,code,name,pack,price))
        if str(sku)==str(selected):
            focus=entry
    if not options or (selected and not focus):
        return ''
    style = '<link rel="stylesheet" href="/product-catalogue.css">'
    output=[]
    for entry,issued,page,kind,details in db.execute(
            "SELECT id,issued,page,kind,contents FROM own_catalogue ORDER BY issued DESC,page"):
        if focus and focus!=entry or entry not in options:
            continue
        packs=options[entry]
        name=esc(packs[0][2])
        issued=date.fromisoformat(issued).strftime('%d/%m/%Y')
        body=json.loads(details)
        if not focus:
            terms=' '.join(' '.join(p[1:4]) for p in packs)+' '+kind+' '+body['ingredients']
            if not all(t in folded(terms) for t in folded(query).split()):
                continue
        image=f'<img src="/products/catalogue/{entry}/thumb.jpg" width="400" height="290" alt="" loading="lazy">'
        choices=''
        for sku,code,_,pack,price in packs:
            amount=f'<strong>{money(price)}</strong>' if can_price else ''
            current=' aria-current="page"' if str(sku)==str(selected) else ''
            choices+=f'<a href="{BASE}?sku={sku}"{current}><span>{esc(pack)}<small>{esc(code)}</small></span>{amount}</a>'
        badge = '<small class="lgc-note">Cần đối chiếu</small>' if body['review'] else ''
        if not focus:
            output.append(f"""<article class="lgc-card"><a href="{BASE}?sku={packs[0][0]}">{image}
<div><small>{esc(kind)}</small><h3>{name}</h3>{badge}</div></a><div class="lgc-packs">{choices}</div></article>""")
            continue
        source=f'Catalogue {issued} · Trang {page}'
        if can_price:
            source=f'<a href="/products/catalogue/{entry}/page.jpg">Xem trang gốc · {source}</a>'
        review=(f'<p class="lgc-review"><b>Cần đối chiếu</b> {esc(body["review"])}</p>' if body['review'] else '')
        fields=''.join(f'<div><dt>{title}</dt><dd>{esc(body[k])}</dd></div>'
                       for k,title in zip(FIELDS[:-1],LABELS) if body[k])
        caption='Quy cách và giá đề xuất' if can_price else 'Quy cách bán'
        return f"""{style}<section id="lg-catalogue" class="panel lgc">
<a href="{BASE}">← Danh mục sản phẩm</a>
<div class="lgc-intro">{image}<div><small>{esc(kind)}</small><h2>{name}</h2>
<p>{caption} · {issued}</p><div class="lgc-packs">{choices}</div></div></div>
{review}<p class="lgc-small">Thông tin theo catalogue nội bộ. Đối chiếu nhãn và hồ sơ công bố trước khi tư vấn.</p>
<dl>{fields}</dl><div class="lgc-nav">{source}<a href="#lg-stock">Xem tồn kho ↓</a></div></section>"""
    hint = ' · Giá đề xuất theo catalogue' if can_price else ''
    cards=''.join(output) or '<p>Chưa tìm thấy sản phẩm. Thử tên ngắn hơn hoặc bỏ lọc.</p>'
    return f"""{style}<section class="panel lgc" id="lg-catalogue">
<div class="lgc-nav"><h2>Danh mục sản phẩm</h2><a href="#lg-stock">Xem tồn kho ↓</a></div>
<p class="lgc-small">{len(output)} / {len(options)} sản phẩm · {sum(map(len,options.values()))} quy cách trong danh mục{hint}</p>
<form action="{BASE}" method="get" class="lgc-find"><input name="search" aria-label="Tìm trong danh mục" maxlength="120"
placeholder="Tìm tên, thành phần, mã SKU" value="{esc(query)}"><button>Tìm</button>{f'<a href="{BASE}">Bỏ lọc</a>' if query else ''}</form>
<div class="lgc-grid">{cards}</div></section>"""
