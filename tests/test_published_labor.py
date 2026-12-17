import json
import unittest
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from auth import add_user, fingerprint, login
from crm import add_customer
import test_quality_lots

from quotation_tariff import published_profile, PUBLISHED_BOOK
from quotation_costing import product_quote


class PublishedLaborTests(unittest.TestCase):
    def test_capsule_range_and_planning_options_keep_business_quantity_and_cost(self):
        import quotation_costing as cost
        import quotation_margins as margins
        request = dict(values=dict(kind='capsule', pill_mg='800'), piece_unit='viên', unit='hộp',
                       name='Viên nang', specification='60 viên', pack_size=60, quantities=[5000],
                       package_size=1, package_unit='lọ', net_per_sale='', mold='')
        profile = published_profile(request)
        self.assertIsNotNone(profile)
        self.assertIsNone(published_profile(request | dict(values=dict(kind='capsule', pill_mg='801'))))
        row = dict(intake_line='1', vat='8', profile=str(profile), components=[], quantity_options=[
            dict(quantity='5000'), dict(quantity='10000', khvt=True, labor_rate='130', labor_reason='Lô lớn')])
        def estimate():
            return cost.calculate_estimate(dict(products=[row], quote_mode='fee'), PUBLISHED_BOOK, {},
                                           dict(products=[request]), ('Khách', ''), final=True)
        original = estimate()
        one, two = original['products'][0]['tiers']
        self.assertEqual((one['rate'], two['rate'], two['reference_rate']), (200, 130, 140))
        self.assertEqual((one['labor_cost'], two['labor_cost']), (43200000, 56160000))
        self.assertTrue(two['khvt'])
        rates = margins.percentages(original)
        revised = margins.reprice(original, rates | {'omit_10000_1': True})
        self.assertNotIn('10.000 hộp', cost.sale_summary(revised))
        self.assertIn('10.000 hộp', cost.sale_summary(original))
        row['quantity_options'].pop(0)
        with self.assertRaisesRegex(ValueError, 'khớp'):
            estimate()

    def test_powder_published_price_and_exclusions(self):
        request = dict(values=dict(kind="powder", package="sachet", net="10"), piece_unit="gói",
                       package_unit="gói", net_per_sale="0.2", net_unit="kg", package_size=20, mold="")
        row = dict(name="Gói bột", specification="20 gói/hộp", unit="hộp", pack_size="20",
                   vat="8", quantities="5000", components=[], profile=str(published_profile(request)),
                   labor_margin="28", quote_mode="fee", mold_fee="1000")
        result = product_quote(row, PUBLISHED_BOOK["profiles"], {}, request)
        tier = result["tiers"][0]
        self.assertEqual((540, 10800, 58320000), (tier["rate"], tier["before_vat"], tier["total"]))
        self.assertEqual(result["labor_margin"], "0")

    def test_full_quote_charges_tooling_once_and_honors_zero_material_markup(self):
        material = {'1': dict(code='BB1', name='Hộp', unit='hộp', kind='packaging', price=1000)}
        row = dict(name='Bột', specification='20 gói/hộp', unit='hộp', pack_size='20',
                   quantities='5000', vat='8', profile='4', packaging_markup='20', labor_margin='28',
                   components=[dict(material='1', group='secondary', quantity='1', basis='pack', markup_override='0')],
                   quote_mode='full', additional_fees=[dict(kind='cylinder', state='separate', amount='540000')])
        product = product_quote(row, PUBLISHED_BOOK['profiles'], material)
        tier = product['tiers'][0]
        self.assertEqual(11800, tier['before_vat'])
        self.assertEqual(64260000, tier['total'])
        row['additional_fees'][0]['state'] = 'allocate'
        allocated = product_quote(row, PUBLISHED_BOOK['profiles'], material)['tiers'][0]
        self.assertEqual((11900, tier['total']), (allocated['before_vat'], allocated['total']))
        row.update(quantities='6000')
        with self.assertRaisesRegex(ValueError, 'mốc niêm yết'):
            product_quote(row, PUBLISHED_BOOK['profiles'], material)
        row.update(tier_rule='floor')
        self.assertEqual(540, product_quote(row, PUBLISHED_BOOK['profiles'], material)['tiers'][0]['rate'])

    def test_liquid_requires_confirmed_mass_and_tablet_coating_is_distinct(self):
        water = dict(values=dict(kind='water', net='25', package='sachet'))
        self.assertIsNone(published_profile(water))
        self.assertEqual(1, published_profile(water, '25'))
        pill = dict(values=dict(kind='tablet', coating='film', pill_mg='750', package='piece'))
        self.assertEqual(14, published_profile(pill))

    def test_water_sachet_confirmed_grams_and_price_breaks(self):
        water = dict(values=dict(kind='water', net='8', package='sachet'), piece_unit='gói',
                     package_unit='gói', net_per_sale='0.12', net_unit='lít', package_size=15, mold='')
        self.assertIsNone(published_profile(water))  # 8 ml does not establish the weight.
        for grams in ('2', '8', '8,5', '10', '20'):
            self.assertEqual(0, published_profile(water, grams))
        for grams in ('1,99', '20.01', '24', '25.1'):
            self.assertIsNone(published_profile(water, grams))
        self.assertEqual(1, published_profile(water, '25'))
        profiles = PUBLISHED_BOOK['profiles']
        row = dict(name='Gói nước', specification='15 gói/hộp', unit='hộp', pack_size='15',
                   vat='8', quantities='20000', components=[], profile='0', quote_mode='fee', water_grams='8gr')
        result = product_quote(row, profiles, {}, water)
        self.assertEqual(result['labor_pack'], '2–20 g/gói')
        tier = result['tiers'][0]
        self.assertEqual((300000, 470, 7050), (tier['breakpoint'], tier['rate'], tier['before_vat']))
        for grams in ('', '8 ml', '1.99', '25'):
            with self.assertRaises(ValueError):
                product_quote(row | dict(water_grams=grams), profiles, {}, water)
        row.update(water_grams='8', quantities='5000')
        for rule in ('', 'floor'):
            with self.assertRaisesRegex(ValueError, r'75\.000 gói.*100\.000 gói.*riêng'):
                product_quote(row | dict(tier_rule=rule), profiles, {}, water)
        row.update(manual_labor='710', labor_note='Đơn giá thử cho lô nhỏ')
        tier = product_quote(row, profiles, {}, water)['tiers'][0]
        self.assertEqual((None, 710, 10650), (tier['breakpoint'], tier['rate'], tier['before_vat']))

    def test_missing_strength_is_not_interpolated(self):
        self.assertIsNone(published_profile(dict(values=dict(kind="granules", net="3", package="sachet"))))

    def test_fee_letter_to_full_quote_keeps_signed_version(self):
        fixture = test_quality_lots.QualityLotTest()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name, team, position, permissions in (
            ('planner', 'planning', 'KHVT', 'purchasing,tasks'),
            ('reviewer', 'finance-hr', 'Kế toán', 'finance,tasks,quote_finance_review'),
            ('director', 'management', 'Tổng giám đốc', 'reports,tasks,quote_final_approval'),
        ):
            add_user(fixture.db, name, 'test-password-only', profile=(name, team, position), modules=permissions)
            fixture.tokens[name] = login(fixture.db, name, 'test-password-only')
        send = fixture.request
        customer = add_customer(fixture.db, dict(name='Khách thử biểu phí', phone='0901234567'), actor='sales')
        product = dict(name='Bột thử', kind='powder', net='10', package='sachet', sale='box', per_box='20', lot='5000')
        path, _ = send('sales', '/quotations/new', customer_id=str(customer), due='2099-01-01',
                       quotation_products=json.dumps([product]), intake_quote_mode='fee', intake_letter_language='en')
        send('planner', path, action='receive', revision='0')
        fields = dict(calculation=json.dumps(dict(book='lg-20261211', quote_mode='fee', products=[dict(
            intake_line='1', profile='4', vat='8', components=[], review_moq=True)])),
            revision='1', finance_reviewer='reviewer')
        _, page = send('planner', path + '/costing', action='preview', **fields)
        self.assertIn('58.320.000', page)
        self.assertIn('id="cost-language"', page)
        calculation = json.loads(fields['calculation'])
        calculation['products'][0]['additional_fees'] = [dict(kind='testing', state='separate', amount='500.000')]
        fields['calculation'] = json.dumps(calculation)
        _, page = send('planner', path + '/costing', action='preview', **fields)
        self.assertIn('Kiểm nghiệm · Báo riêng · 500.000 đ gồm VAT', page)
        self.assertIn('58.820.000', page)
        token = fixture.tokens['planner']
        request = Request(f'http://127.0.0.1:{fixture.server.server_port}{path}/costing',
                          data=urlencode(dict(fields, action='preview_pdf', csrf=fingerprint(token))).encode(),
                          headers={'Cookie': 'erp_session=' + token})
        with urlopen(request, timeout=10) as result:
            self.assertTrue(result.read().startswith(b'%PDF-'))
        digest = page.split('name="estimate_digest" value="')[1].split('"')[0]
        send('planner', path + '/costing', action='submit', estimate_digest=digest, **fields)
        send('reviewer', path, action='finance_approve', revision='2', signer='director')
        send('director', path, action='approve_final', revision='3')
        approved = fixture.db.execute('SELECT data FROM quotation_signatures WHERE version=1').fetchone()[0]
        snapshot = json.loads(fixture.db.execute('SELECT snapshot FROM quotation_cost_estimates WHERE version=1').fetchone()[0])
        self.assertEqual(snapshot['letter_language'], 'en')
        tier = snapshot['products'][0]['tiers'][0]
        self.assertEqual(tier['total'], 58820000)
        self.assertEqual(tier['additional_fees'][0]['amount'], 500000)
        send('sales', path, action='expand_fee', revision='4', expected=403)
        send('planner', path, action='expand_fee', revision='4')
        send('planner', path, action='receive', revision='5')
        _, page = send('planner', path + '/costing')
        self.assertIn('name="cost_scope" value="full" checked', page)
        self.assertNotIn('name="cost_scope" value="fee" checked', page)
        self.assertEqual(approved, fixture.db.execute('SELECT data FROM quotation_signatures WHERE version=1').fetchone()[0])
        self.assertEqual((2, 'pricing'), fixture.db.execute('SELECT version,state FROM quotations').fetchone())
