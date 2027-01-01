import re
import sqlite3
import unittest

from assistant_products import product_answer
from crm import search_text
from product_catalogue import import_batch
from products import add_sku, initialize_products


def words(question):
    return ' ' + ' '.join(re.findall(r'[a-z0-9]+', search_text(question))) + ' '


class AssistantProductsTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        initialize_products(self.db)
        # The legacy stock item is not part of the reviewed catalogue. SKU and entry IDs differ.
        add_sku(self.db, dict(name='Nội bộ', pack='Thùng', target='1'))
        rows = []
        for page, name in enumerate(('MẪU ĐỎ', 'TEST\nGrain-Blend', 'Mẫu Đỏ Plus Grain', 'MIXTEST'), 1):
            packs = [dict(pack='Hộp 10', price=123456)]
            if page == 1:
                packs.append(dict(pack='Hộp 20', price=234567))
            item = dict(page=page, name=name, kind='Thử nghiệm', packs=packs,
                        uses='Nội dung công dụng', directions='Nội dung cách dùng')
            rows.append((item, b'preview', b'original'))
        import_batch(self.db, ('a' * 64, '2026-01-01', rows), apply=True)
        self.db.execute('PRAGMA query_only=ON')

    def test_products_access_required_before_any_query(self):
        for allowed in (set(), {'assistant'}, {'sales', 'finance', 'reports'}):
            for prompt in ('Sản phẩm Life Gift', 'Giá mẫu đỏ', 'LG-000002'):
                self.assertIsNone(product_answer(None, allowed, words(prompt)))

    def test_exact_name_prefers_matching_product_and_both_pack_prices(self):
        for role in ('sales', 'finance', 'reports'):
            result, = product_answer(self.db, {'products', role}, words('Giá mẫu đỏ?'))
            self.assertIn('MẪU ĐỎ · LG-000002 · Hộp 10 · Giá đề xuất 123.456 đ', result['text'])
            self.assertIn('MẪU ĐỎ · LG-000003 · Hộp 20 · Giá đề xuất 234.567 đ', result['text'])
            self.assertNotIn('Plus', result['text'])
            self.assertEqual([link['url'] for link in result['links']],
                             ['/module/products?sku=2', '/module/products?sku=3', '/module/products'])

    def test_sku_lookup_is_exact_and_links_only_the_requested_pack(self):
        for prompt in ('LG-000003', 'Tra cứu SKU lg000003', 'LG-000003 giá bao nhiêu?'):
            result, = product_answer(self.db, {'products', 'sales'}, words(prompt))
            self.assertIn('LG-000003 · Hộp 20 · Giá đề xuất 234.567 đ', result['text'])
            self.assertNotIn('LG-000002', str(result))
            self.assertEqual(result['links'][0]['url'], '/module/products?sku=3')

    def test_short_name_and_word_sequence_resolve_only_unique_products(self):
        for question, name in [('Giá MIXTEST', 'MIXTEST'), ('Grain Blend', 'TEST Grain-Blend')]:
            with self.subTest(question=question):
                result, = product_answer(self.db, {'products'}, words(question))
                self.assertIn(name, result['text'])

    def test_product_only_access_excludes_prices_source_pages_and_health_content(self):
        for prompt in ('Giá mẫu đỏ', 'LG-000003', 'Grain Blend', 'Sản phẩm Life Gift'):
            result, = product_answer(self.db, {'products', 'warehouse', 'qa'}, words(prompt))
            self.assertIn('LG-', result['text'])
            for private in ('123.456', '234.567', '123456', '234567', 'Giá', 'Nội dung', '.jpg'):
                self.assertNotIn(private, str(result))
            for link in result['links']:
                self.assertRegex(link['url'], r'^/module/products(?:\?sku=\d+)?$')

    def test_browse_samples_distinct_entries_and_links_to_catalogue(self):
        result, = product_answer(self.db, {'products'}, words('Sản phẩm Life Gift'))
        self.assertIn('MẪU ĐỎ', result['text'])
        self.assertIn('TEST Grain-Blend', result['text'])
        self.assertIn('Mẫu Đỏ Plus', result['text'])
        self.assertNotIn('MIXTEST', result['text'])
        self.assertEqual(result['text'].count('LG-'), 3)
        self.assertEqual(result['links'][-1]['url'], '/module/products')

    def test_unrelated_ambiguous_partial_and_unreviewed_items_fall_through(self):
        for prompt in ('Báo giá', 'Tìm chứng nhận GMP', 'Catalogue', 'Giá', 'Nội bộ', 'LG-000001',
                       'LG-00002', 'LG-0000022', '000002', 'LG-0000023x', 'Grain Blen',
                       'Cách dùng Mẫu đỏ', 'Mẫu', 'Grain', 'Giá abcxyz'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(product_answer(self.db, {'products', 'reports'}, words(prompt)))
