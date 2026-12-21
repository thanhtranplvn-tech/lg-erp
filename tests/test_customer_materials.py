import sqlite3
import unittest
from decimal import Decimal

import customer_materials as stock
import quotation_costing as costing
from quotation_margins import frozen_amounts
from test_quote_manufacturing_cost import MATERIALS, product, line


class CustomerMaterialsTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE customers(id INTEGER PRIMARY KEY,name TEXT);
            INSERT INTO customers VALUES(1,'Khách A'),(2,'Khách B');
            CREATE TABLE purchase_materials(id INTEGER PRIMARY KEY, name TEXT, unit TEXT,kind TEXT,pack TEXT);
            INSERT INTO purchase_materials VALUES(1,'NL A','kg','material','A'),(2,'Hộp','hộp','packaging','B');
            CREATE TABLE customer_pos(id INTEGER PRIMARY KEY,customer_id INTEGER,number TEXT);
            INSERT INTO customer_pos VALUES(3,1,'SO-3'),(4,1,'SO-4');
            CREATE TABLE customer_po_lines(id INTEGER PRIMARY KEY,po_id INTEGER,product TEXT);
            CREATE TABLE material_lots(id INTEGER PRIMARY KEY,material_id INTEGER,lot TEXT,expiry TEXT,quantity TEXT);
            CREATE TABLE quality_stock_tags(material_lot_id INTEGER,owner_id INTEGER,artwork TEXT);
            CREATE TABLE quality_lots(id INTEGER PRIMARY KEY,material_lot_id INTEGER,status TEXT,material_opening_quantity TEXT,order_id INTEGER);
            CREATE TABLE quality_material_use(material_id INTEGER,quantity TEXT,lot_id INTEGER);
            CREATE TABLE manufacturing_orders(id INTEGER PRIMARY KEY,line_id INTEGER);
            INSERT INTO customer_po_lines VALUES(7,3,'SP A'),(8,4,'SP A');
        """)
        stock.initialize(self.db)
        self.fields = dict(action='receive',customer='1',material='1',quantity='5',price='100000',
                           batch='L01',spec='Quy cách A',reference='PT-1',confirmed='1')
        self.lot = stock.record(self.db,'kho',self.fields)

    def quote(self, moq='0', quantity='20', **kwargs):
        items = {'1':dict(MATERIALS['1'],price=150000,paid_lots=stock.choices(self.db,1).get('1',[]))}
        component = line(moq=moq,paid_lots=[str(self.lot)]) | kwargs
        p = product([component],material_markup='40',quantity_options=[dict(quantity=quantity,material_moq='stored')])
        return costing.product_quote(p,[],items)

    def test_only_new_quantity_billed_even_when_supplier_price_changed(self):
        tier = self.quote()['tiers'][0]
        used = tier['lines'][0]
        self.assertEqual((used['used'],used['paid_used'],used['company_used'],used['purchase']),('20','5','15','15'))
        self.assertEqual(used['cost'],2250000)
        self.assertEqual(used['paid_value'],500000)
        self.assertEqual(self.quote(quantity='3')['tiers'][0]['lines'][0]['purchase'],'0')
        self.assertEqual(stock.choices(self.db,1)['1'][0]['available'],'5')
        self.assertFalse(stock.choices(self.db,2))

    def test_new_surplus_at_cost_excluded_from_margin_even_on_repricing(self):
        p = self.quote('25')
        tier = p['tiers'][0]
        self.assertEqual(tier['lines'][0]['balance'],'10')
        self.assertEqual(tier['balance_fee'],1650000)
        self.assertEqual(tier['total'],tier['after_vat']*20 + 1650000)
        profit = costing.tier_profit(p,tier)
        self.assertEqual(profit['revenue'],tier['before_vat']*20)
        self.assertEqual(profit['cost'],tier['cost'])
        self.assertEqual(frozen_amounts(p | dict(material_markup='60'),tier,Decimal(2000))['balance_fee'],1650000)

    def test_economic_order_by_tier_and_fully_prepaid(self):
        p = self.quote(tier_purchases={'20':'30'},tier_prices={'20':'120000'})
        tier = p['tiers'][0]
        self.assertEqual(tier['lines'][0]['purchase'],'30')
        self.assertEqual(tier['balance_fee'],1980000)
        with self.assertRaises(ValueError):
            self.quote(tier_purchases={'20':'10'})
        with self.assertRaises(ValueError):
            self.quote(tier_purchases={'20':'27'},order_multiple='5')
        catalog = {'1':dict(MATERIALS['1'],price=None,paid_lots=stock.choices(self.db,1)['1'])}
        req = product([line(paid_lots=['1'])],quantities='5')
        self.assertEqual(costing.product_quote(req,[],catalog)['tiers'][0]['lines'][0]['cost'],0)
        with self.assertRaises(ValueError):
            costing.product_quote(req | dict(quantities='6'),[],catalog)

    def test_reserve_once_and_confirm_issue(self):
        tier = self.quote('25')['tiers'][0]
        with self.db:
            stock.reserve(self.db,1,7,tier,'sales')
        self.assertFalse(stock.choices(self.db,1))
        with self.assertRaises(ValueError), self.db:
            stock.reserve(self.db,1,8,tier,'sales')
        self.assertEqual(self.db.execute('SELECT count(*) FROM customer_material_incoming').fetchone()[0],1)
        fields = dict(action='issue',reservation='1',reference='X01',confirmed='1')
        with self.assertRaisesRegex(ValueError,'Chưa khớp'):
            stock.record(self.db,'kho',fields)
        self.db.executescript("""INSERT INTO material_lots VALUES(10,1,'L01','2099-01-01','5');
            INSERT INTO quality_lots VALUES(20,10,'released',NULL,NULL);
            INSERT INTO quality_stock_tags VALUES(10,1,'');""")
        stock.record(self.db,'kho',fields)
        with self.assertRaises(ValueError):
            stock.record(self.db,'kho',fields)
        self.assertFalse(stock.choices(self.db,1))
        receipt = self.fields | dict(incoming='1',batch='L02',quantity='10',price='150000',reference='PT-2')
        stock.record(self.db,'kho',receipt)
        self.assertEqual(stock.choices(self.db,1)['1'][0]['available'],'10')
        with self.assertRaises(ValueError):
            stock.record(self.db,'kho',receipt | dict(reference='PT-3'))

    def test_planned_use_rechecked_at_reservation(self):
        with self.db:
            self.db.execute("UPDATE customer_material_lots SET expires='2099-03-15'")
        tier = self.quote()['tiers'][0]
        tier['use_on'] = '2099-03-15'
        stock.check_snapshot(self.db, 1, [{'tiers':[tier]}])
        tier['use_on'] = '2099-03-20'
        with self.assertRaisesRegex(ValueError, 'L01 hết hạn trước'), self.db:
            stock.reserve(self.db, 1, 7, tier, 'sales')
        self.assertEqual(stock.choices(self.db,1)['1'][0]['available'], '5')

    def test_validation_and_hold(self):
        for change in [dict(confirmed=''),dict(material='2',quantity='0.5'),dict(quantity='0'),dict(expires='2010-01-01'),{}]:
            with self.assertRaises(ValueError):
                stock.record(self.db,'kho',self.fields | change)
        with self.assertRaises(ValueError):
            self.quote(paid_lots=['999'])
        with self.assertRaises(ValueError):
            self.quote(paid_lots=['1','1'])
        tier = self.quote()['tiers'][0]
        stock.record(self.db,'kho',dict(action='hold',lot='1',reference='Kiểm tra lại'))
        self.assertFalse(stock.choices(self.db,1))
        with self.assertRaises(ValueError), self.db:
            stock.reserve(self.db,1,7,tier,'sales')

    def test_no_reuse_across_products_but_allow_alternative_tiers(self):
        p = self.quote()
        p['tiers'] *= 2
        stock.check_snapshot(self.db,1,[p])
        with self.assertRaises(ValueError):
            stock.check_snapshot(self.db,1,[p,p])
        with self.assertRaises(ValueError):
            stock.check_snapshot(self.db,2,[p])
        with self.assertRaises(ValueError):
            self.quote(paid_lots=[])
        self.assertEqual(self.quote(paid_lots=[],paid_skip='Khác mẫu')['tiers'][0]['lines'][0]['purchase'],'20')

    def test_release_returns_only_held_amount_and_events_are_idempotent(self):
        with self.db:
            stock.reserve(self.db,1,7,self.quote(quantity='3')['tiers'][0],'sales')
        self.assertEqual(stock.choices(self.db,1)['1'][0]['available'],'2')
        stock.record(self.db,'kho',dict(action='release',reservation='1',reference='Đơn hủy'))
        with self.assertRaises(ValueError):
            stock.record(self.db,'kho',dict(action='issue',reservation='1',reference='X01',confirmed='1'))
        self.assertEqual(stock.choices(self.db,1)['1'][0]['available'],'5')

    def test_pdf_has_prepaid_disclosure_without_cost_or_lot_reference(self):
        from test_quote_manufacturing_pdf import render_with_text
        _, pages = render_with_text(dict(customer='ABC',address='',products=[self.quote('25')],
                                         quote_mode='full',letter_language='vi-en',terms=''))
        text = ' '.join(pages)
        self.assertIn('Lưu kho cho khách',text)
        self.assertIn('Prepaid customer stock',text)
        self.assertNotIn('PT-1',text)

    def test_stock_claim_blocks_other_order_and_counts_physical_allocation_once(self):
        tier = self.quote(quantity='3')['tiers'][0]
        with self.db:
            stock.reserve(self.db,1,7,tier,'sales')
        self.db.executescript("""
            INSERT INTO material_lots VALUES(10,1,'L01','2099-01-01','5');
            INSERT INTO quality_lots VALUES(20,10,'released',NULL,NULL),(21,NULL,'testing',NULL,1);
            INSERT INTO quality_stock_tags VALUES(10,1,'');
            INSERT INTO manufacturing_orders VALUES(1,7),(2,8);
        """)
        raw = dict(id=20,owner_id=1,material_id=1,code='L01')
        with self.assertRaisesRegex(ValueError,'đơn hàng khác'):
            stock.check_allocation(self.db,raw,2,Decimal(2))
        stock.check_allocation(self.db,raw,1,Decimal(2))
        self.db.execute("INSERT INTO quality_material_use VALUES(20,'3',21)")
        self.assertEqual(stock.choices(self.db,1)['1'][0]['available'],'2')
        self.db.commit()
        stock.record(self.db,'kho',dict(action='issue',reservation='1',reference='X01',confirmed='1'))
        self.assertEqual(stock.choices(self.db,1)['1'][0]['available'],'2')

    def test_matching_warehouse_lot_requires_release_and_ownership(self):
        self.db.executescript("""
            INSERT INTO material_lots VALUES(10,1,'L01','2099-01-01','5');
            INSERT INTO quality_lots VALUES(20,10,'pending',NULL,NULL);
            INSERT INTO quality_stock_tags VALUES(10,2,'V1');
        """)
        self.assertFalse(stock.choices(self.db,1))
        self.db.execute("UPDATE quality_lots SET status='released'")
        self.assertFalse(stock.choices(self.db,1))
        self.db.execute("UPDATE quality_stock_tags SET owner_id=1")
        self.assertEqual(stock.choices(self.db,1)['1'][0]['available'],'5')
        self.db.execute("INSERT INTO quality_material_use VALUES(20,'3',NULL)")
        self.assertEqual(stock.choices(self.db,1)['1'][0]['available'],'2')
        self.db.execute("UPDATE material_lots SET expiry='2020-01-01'")
        self.assertFalse(stock.choices(self.db,1))


class StockWorkflowTest(unittest.TestCase):
    def test_quote_to_so_to_warehouse(self):
        from test_quote_manufacturing_workflow import QuoteManufacturingWorkflowTest
        import re
        import json
        case = QuoteManufacturingWorkflowTest()
        self.addCleanup(case.doCleanups)
        case.setUp()
        visit, db, customer = case.visit, case.fixture.db, case.customer
        material = case.fixture.material.rsplit('/',1)[-1]
        receipt = dict(action='receive',customer=customer,material=material,batch='LG-1',spec='Mẫu',expires='2099-01-01',
                       reference='PT-01',quantity='5',price='100000',confirmed='1')
        visit('sales',stock.URL,expected=403)
        visit('planner',stock.URL,expected=403,**receipt)
        self.assertIn('Khả dụng 5',visit('warehouse',stock.URL,**receipt)[1])
        visit('warehouse',stock.URL,expected=422,**receipt)
        req = dict(name='Cốm',kind='granules',package='sachet',sale='box',scope='full',net='2',per_box='10',lot='1000')
        path,_ = visit('sales','/quotations/new',customer_id=customer,due='2099-06-01',quotation_products=json.dumps([req]))
        visit('planner',path,action='receive',revision='0')
        catalog = json.loads(visit('planner',path+'/costing?catalog=1')[1])
        lots = catalog[material]['paid_lots']
        self.assertEqual(lots[0]['available'],'5')
        mix = dict(material=material,basis='net',quantity='1',paid_lots=[lots[0]['id']],moq='25',
                   supplier_estimate=True,estimate_price='150000',estimate_supplier='NCC')
        item = dict(profile='manual',manual_labor='100',labor_note='Mẫu',intake_line='1',vat='8',
                    components=[mix],quantity_options=[dict(quantity='1000',material_moq='stored')])
        late = json.dumps(dict(products=[item | dict(use_on='2099-03-01')]))
        error = visit('planner', path+'/costing', action='preview', revision='1', calculation=late, expected=422)[1]
        self.assertIn('LG-1 hết hạn trước', error)
        item['use_on'] = '2099-01-01'
        fields = dict(revision='1',finance_reviewer='finance',calculation=json.dumps(dict(products=[item])))
        preview = visit('planner',path+'/costing',action='preview',**fields)[1]
        self.assertIn('Chỉ tính tiền 15',preview)
        digest = re.search('name="estimate_digest" value="([a-f0-9]{64})"',preview)[1]
        visit('planner',path+'/costing',action='submit',estimate_digest=digest,**fields)
        visit('finance',path,action='finance_approve',revision='2',signer='director')
        visit('director',path,action='approve_final',revision='3',note='Duyệt')
        visit('sales',path,action='sent',revision='4')
        self.assertEqual(stock.choices(db,customer)[material][0]['available'],'5')
        so = dict(action='create',quote_id=path.rsplit('/',1)[1],quote_version='1',customer_id=customer,
                  customer_accepted='1',delivery='2099-07-04',quantity='1000')
        visit('sales','/records/customer-pos/new',**so)
        visit('sales','/records/customer-pos/new',expected=422,**so)
        self.assertEqual(db.execute('SELECT count(*) FROM customer_pos').fetchone()[0],1)
        self.assertFalse(stock.choices(db,customer))
        self.assertIn('Đang giữ 5',visit('warehouse',stock.URL)[1])
        visit('warehouse',stock.URL,action='issue',reservation='1',reference='PX',confirmed='1',expected=422)
        _, result = visit('warehouse',case.fixture.material,action='receive',lot='LG-1',quantity='5',
                          manufactured='2025-01-01',expiry='2099-01-01',owner_id=customer)
        qc = re.search(r'href="(/records/quality-lots/\d+)">LG-1',result)[1]
        case.fixture.action('qc-staff',qc,'test',0,code='QC-LG-1',standard='TCCS',result='pass',conclusion='Đạt')
        case.fixture.action('qa-lead',qc,'review',1)
        case.fixture.action('qc-lead',qc,'release',2)
        visit('warehouse',stock.URL,action='issue',reservation='1',reference='PX',confirmed='1')
        visit('warehouse',stock.URL,**(receipt | dict(incoming='1',quantity='10',price='150000',reference='PT-2',batch='LG-2')))
        self.assertEqual(stock.choices(db,customer)[material][0]['available'],'10')
