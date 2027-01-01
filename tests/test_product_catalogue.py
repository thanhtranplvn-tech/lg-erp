"""Exercise catalogue imports and private product pages on disposable fixtures only."""
from contextlib import closing
from html import escape
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from zipfile import ZipFile

from PIL import Image

import app
from auth import fingerprint
import product_catalogue as catalogue
import product_views
import products


def sample():
    return dict(page=6, name='Mẫu <A> & B', kind='Loại "thử"', ingredients='Đậu đỏ\n<em>10 mg</em>',
                warning='<script>alert("x")</script>', review='Kiểm tra <nhãn>',
                packs=[dict(pack='Hộp <15>', price=123456), dict(pack='Hộp 30', price=234567)])


def archive(*items, image_format='JPEG'):
    stream = BytesIO()
    with ZipFile(stream, 'w') as z:
        manifest = dict(sha256='a' * 64, issued='2026-12-30', items=items)
        z.writestr('catalogue.json', json.dumps(manifest, ensure_ascii=False))
        for page in {item['page'] for item in items}:
            for suffix, color in [('thumb', 'green'), ('page', 'white')]:
                image = BytesIO()
                Image.new('RGB', (8, 8), color).save(image, image_format)
                z.writestr(f'{page}-{suffix}.jpg', image.getvalue())
    stream.seek(0)
    return stream


class ProductCatalogueTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys=ON')
        products.initialize_products(self.db)
        self.sku = products.add_sku(self.db, dict(name='Sản phẩm cũ', pack='Hộp', target='12', ra_ref='RA-1'))
        self.batch = catalogue.load_batch(archive(sample()))

    def assert_unchanged(self, before):
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(list(self.db.iterdump()), before)

    def test_loader_rejects_duplicate_source_page_and_non_jpeg(self):
        for bad in (archive(sample(), sample()), archive(sample(), image_format='PNG')):
            with self.assertRaises(ValueError):
                catalogue.load_batch(bad)

    def test_dry_run_then_apply_and_reimport_preserve_existing_stock_and_reservations(self):
        lot = products.add_lot(self.db, dict(sku_id=str(self.sku), lot='L1', quantity='7',
                               manufactured='2024-01-01', expiry='2099-01-01'), 'warehouse')
        products.confirm_lot(self.db, lot, 'pass', 'qc')
        products.confirm_lot(self.db, lot, 'release', 'qa')
        products.reserve_order(self.db, dict(sku_id=str(self.sku), customer='Test', channel='Test',
                                            quantity='2', price='99000'), 'sales')
        before = list(self.db.iterdump())
        self.assertEqual(catalogue.import_batch(self.db, self.batch), 2)
        self.assert_unchanged(before)
        self.assertEqual(catalogue.import_batch(self.db, self.batch, apply=True), 2)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(), [])
        stock = products.stock(self.db)
        self.assertEqual(stock[0][4:8], (7, 2, 5, 7))
        self.assertEqual([row[4:] for row in stock[1:]], [(0,) * 6] * 2)
        self.assertEqual(self.db.execute('SELECT quantity,price,status FROM own_orders').fetchall(),
                         [(2, 99000, 'reserved')])
        self.assertEqual(self.db.execute('SELECT ra_ref FROM own_skus WHERE id=?', (self.sku,)).fetchone(), ('RA-1',))
        imported = list(self.db.iterdump())
        products.initialize_products(self.db)
        self.assertEqual(catalogue.import_batch(self.db, self.batch, apply=True), 0)
        self.assert_unchanged(imported)

    def test_bad_second_page_rolls_back_entire_batch_including_first_page(self):
        before = list(self.db.iterdump())
        for bad in (dict(name='SAN   PHAM CU'), dict(name='mau <a> & b'), dict(uses=123),
                    dict(packs=[dict(pack='Hộp', price=0)]), dict(packs=[dict(pack='Hộp', price=True)]),
                    dict(packs=[dict(pack='Hộp', price=1), dict(pack='HOP', price=2)])):
            with self.subTest(bad=bad):
                second = sample() | dict(page=7, name='Khác') | bad
                batch = catalogue.load_batch(archive(sample(), second))
                with self.assertRaises(ValueError):
                    catalogue.import_batch(self.db, batch, apply=True)
                self.assert_unchanged(before)

    def test_existing_source_never_overwrites_price_content_images_or_page_set(self):
        catalogue.import_batch(self.db, self.batch, apply=True)
        before = list(self.db.iterdump())
        sha, issued, [(row, thumb, page)] = self.batch
        changes = sample()
        changes['packs'][1]['price'] += 1
        for changed in (changes, row | dict(warning='Đổi'), row | dict(page=8)):
            with self.assertRaises(ValueError):
                catalogue.import_batch(self.db, catalogue.load_batch(archive(changed)), apply=True)
            self.assert_unchanged(before)
        with self.assertRaises(ValueError):
            catalogue.import_batch(self.db, (sha, issued, [(row, page, thumb)]), apply=True)
        self.assert_unchanged(before)

    def test_search_groups_both_packs_and_escapes_input_in_list_and_detail(self):
        allowed = {'products', 'sales'}
        self.assertNotIn('lg-catalogue', product_views.product_page(self.db, '', allowed, ''))
        catalogue.import_batch(self.db, self.batch, apply=True)
        listing = product_views.product_page(self.db, '', allowed, '', search='dau do')
        self.assertEqual(listing.count('class="lgc-card"'), 1)
        self.assertIn('1 / 1 sản phẩm · 2 quy cách', listing)
        self.assertIn('id="lg-stock"', listing)
        self.assertIn('Sản phẩm cũ', listing)
        self.assertEqual(catalogue.render(self.db, allowed, self.sku), '')
        query = '"><script>oops</script>'
        no_match = product_views.product_page(self.db, '', allowed, '', search=query)
        self.assertNotIn('class="lgc-card"', no_match)
        self.assertIn(escape(query), no_match)
        self.assertNotIn(query, no_match)
        for sku, in self.db.execute('SELECT sku_id FROM own_catalogue_packs'):
            detail = catalogue.render(self.db, allowed, str(sku))
            self.assertIn(f'href="/module/products?sku={sku}" aria-current="page"', detail)
            for html in (listing, detail):
                self.assertIn('/products/catalogue/1/thumb.jpg', html)
                for value in ('123.456 đ', '234.567 đ', 'Hộp 30', 'Hộp &lt;15&gt;', 'Mẫu &lt;A&gt; &amp; B',
                              'Loại &quot;thử&quot;'):
                    self.assertIn(value, html)
            for key in ('ingredients', 'warning', 'review'):
                self.assertIn(escape(sample()[key]), detail)
                self.assertNotIn(sample()[key], detail)

    def test_original_and_prices_require_products_plus_an_authorized_module(self):
        catalogue.import_batch(self.db, self.batch, apply=True)
        _, thumb, page = self.batch[2][0]
        self.assertNotEqual(thumb, page)
        for role in ('sales', 'finance', 'reports'):
            with self.subTest(role=role):
                self.assertEqual(catalogue.render(self.db, {role}, None), '')
                for original in (False, True):
                    with self.assertRaises(PermissionError):
                        catalogue.picture(self.db, {role}, 1, original)
                allowed = {'products', role}
                self.assertEqual(catalogue.picture(self.db, allowed, 1, True), page)
                self.assertIn('123.456 đ', catalogue.render(self.db, allowed, None))
                self.assertIn('/products/catalogue/1/page.jpg', catalogue.render(self.db, allowed, 2))
        for allowed in ({'products'}, {'products', 'qa', 'delivery', 'warehouse'}):
            self.assertEqual(catalogue.picture(self.db, allowed, 1, False), thumb)
            with self.assertRaises(PermissionError):
                catalogue.picture(self.db, allowed, 1, True)
            for selected in (None, 2):
                html = catalogue.render(self.db, allowed, selected)
                self.assertIn('thumb.jpg', html)
                for private in ('page.jpg', '123.456', '234.567', '123456', '234567'):
                    self.assertNotIn(private, html)


class ProductCatalogueHttpTest(unittest.TestCase):
    def test_module_and_direct_jpegs_require_a_current_authorized_session(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server = app.create_server(Path(folder.name) / 'catalogue.sqlite3', 0)
        self.addCleanup(server.server_close)
        batch = catalogue.load_batch(archive(sample()))
        _, thumb, original = batch[2][0]
        with closing(sqlite3.connect(server.database)) as db:
            catalogue.import_batch(db, batch, apply=True)
            with db:
                for user, modules in [('other', 'sales'), ('qa', 'products,qa'), ('seller', 'products,sales')]:
                    uid = db.execute("""INSERT INTO users(username,password_hash,role,modules)
                                        VALUES(?,'','member',?)""", (user, modules)).lastrowid
                    db.execute('INSERT INTO sessions VALUES (?,?,4102444800)', (fingerprint(user), uid))
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .05})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

        def get(user, path, status=200):
            headers = {'Cookie': 'erp_session=' + user} if user else {}
            with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=5)) as client:
                client.request('GET', path, headers=headers)
                with client.getresponse() as response:
                    body = response.read()
                    self.assertEqual(response.status, status, (user, path))
                    if status == 303:
                        self.assertEqual(response.getheader('Location'), '/login')
                    if status == 200:
                        self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                        if path.endswith('.jpg'):
                            self.assertEqual(response.headers.get_content_type(), 'image/jpeg')
                            self.assertEqual(response.getheader('X-Content-Type-Options'), 'nosniff')
                        else:
                            return body.decode()
                    return body

        detail = '/module/products?sku=2'
        thumbnail = '/products/catalogue/1/thumb.jpg'
        page = '/products/catalogue/1/page.jpg'
        for path in ('/module/products', detail, thumbnail, page):
            get('', path, 303)
            get('other', path, 403)
        self.assertIn('class="lgc-card"', get('qa', '/module/products?search=dau+do'))
        self.assertNotIn('class="lgc-card"', get('qa', '/module/products?search=unrelated'))
        qa = get('qa', detail)
        self.assertIn(thumbnail, qa)
        self.assertIn('Đậu đỏ', qa)
        self.assertNotIn(page, qa)
        self.assertNotIn('234.567', qa)
        self.assertEqual(get('qa', thumbnail), thumb)
        get('qa', page, 403)
        seller = get('seller', detail)
        self.assertIn('234.567 đ', seller)
        self.assertIn(page, seller)
        self.assertEqual(get('seller', page), original)
        get('seller', '/products/catalogue/999/page.jpg', 404)
        with closing(sqlite3.connect(server.database)) as db, db:
            db.execute("UPDATE users SET modules='products' WHERE username='seller'")
        get('seller', page, 403)
        self.assertEqual(get('seller', thumbnail), thumb)
