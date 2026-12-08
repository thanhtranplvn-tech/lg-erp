import json
import unittest

import quote_intake
import quotation_products


class ManufacturingIntakeTest(unittest.TestCase):
    def test_preset_identifies_form_and_package_without_choosing_service(self):
        preset = quotation_products.PRESETS['jelly']
        self.assertEqual((preset['kind'], preset['package']), ('jelly', 'sachet'))
        self.assertNotIn('scope', preset)
        item = dict(preset, name='Thạch mẫu', lot='1000', sale='pack', net='17,5')
        for scope in quotation_products.SCOPES:
            with self.subTest(scope=scope):
                model = quotation_products.convert(item | {'scope': scope})
                self.assertEqual(model['values']['scope'], scope)
        with self.assertRaisesRegex(ValueError, 'phạm vi gia công'):
            quotation_products.convert(item | {'scope': ''})

    def test_one_sku_can_store_direct_and_nested_packaging_with_different_quantities(self):
        raw = dict(name='Viên mẫu', kind='tablet', package='bottle', sale='pack', shape='Oval', coating='film',
                   scope='full', per_pack='30', pill_mg='487,25', lot='1000')
        variant = dict(raw, sale='box', per_box='2', lot='2000', variant='Hộp hai lọ',
                       outer_packaging='Thùng carton', outer_quantity='24')
        intake = quote_intake.read({'quotation_products': json.dumps([raw, variant])})
        direct, boxed = intake['products']
        self.assertEqual((direct['unit'], direct['pack_size'], direct['quantities']), ('lọ', 30, [1000]))
        self.assertEqual((boxed['unit'], boxed['pack_size'], boxed['quantities']), ('hộp', 60, [2000]))
        self.assertEqual(boxed['values']['variant'], 'Hộp hai lọ')
        self.assertIn('487.25 mg/viên', boxed['specification'])
        self.assertIn('Thùng carton 24 hộp', boxed['specification'])
        self.assertEqual((boxed['net_per_sale'], boxed['net_unit']), ('0.029235', 'kg'))
        stored = json.loads(quote_intake.fields_for_revision(intake)['quotation_products'])
        self.assertEqual(stored[1]['outer_quantity'], '24')
        with self.assertRaisesRegex(ValueError, 'bao bì ngoài'):
            quotation_products.convert(dict(variant, outer_packaging=''))

    def test_draft_retains_incomplete_inputs_and_defers_product_validation_until_send(self):
        rows = [{'name': 'Chờ quy cách', 'scope': '', 'lot': 'đợi khách',
                 'material_requests': [{'label': '', 'requirement': 'Chờ quy cách tem'}]}]
        fields = {'intake_request_type': '', 'intake_required_delivery': '',
                  'quotation_products': json.dumps(rows), 'action': 'save_draft'}
        draft = quote_intake.draft_payload(fields)
        self.assertEqual(json.loads(draft['quotation_products']), rows)
        self.assertNotIn('action', draft)
        with self.assertRaisesRegex(ValueError, 'Sản phẩm 1'):
            quote_intake.read(draft)
        with self.assertRaises(ValueError):
            quote_intake.draft_payload({'quotation_products': '[{},"invalid"]'})

    def test_draft_keeps_explicit_editor_mode_across_reload(self):
        self.assertEqual(quote_intake.draft_payload({'intake_mode': 'legacy'}), {'intake_mode': 'legacy'})
        self.assertEqual(quote_intake.draft_payload({'intake_mode': 'structured'}), {'intake_mode': 'structured'})
        self.assertEqual(quote_intake.draft_payload({'intake_mode': 'unexpected'}), {})

    def test_blister_box_uses_count_of_blisters_and_accepts_legacy_count_of_pills(self):
        item = dict(name='Viên ép vỉ', kind='tablet', package='blister', sale='box', shape='Oval',
                    coating='film', scope='full', per_pack='10', lot='1000')
        for counts in ({'blisters_box': '6'}, {'tablets_box': '60'}, {'blisters_box': '6', 'tablets_box': '60'}):
            with self.subTest(counts=counts):
                model = quotation_products.convert(item | counts)
                self.assertEqual((model['package_size'], model['pack_size']), (6, 60))
                self.assertEqual((model['values']['blisters_box'], model['values']['tablets_box']), ('6', '60'))
        with self.assertRaisesRegex(ValueError, 'viên/hộp'):
            quotation_products.convert(item | {'blisters_box': '6', 'tablets_box': '70'})
