import re
import sqlite3
import unittest

import procurement_requests as procurement
import supplier_payments as payments
from auth import initialize_auth
from supplier_payment_views import payment_detail


class ProposalPaymentTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        initialize_auth(self.db)
        procurement.initialize_procurement(self.db)
        payments.initialize_supplier_payments(self.db)
        self.db.executescript("""
            CREATE TABLE suppliers(id INTEGER PRIMARY KEY, name TEXT);
            INSERT INTO suppliers VALUES (1,'NCC A'), (2,'NCC B');
            INSERT INTO procurement_requests(id,author,department,cost_department,kind,title,reason,urgency,due,
                equipment,location,impact,state,supplier,estimate,vat)
                VALUES(3,'fin','qc','qc','purchase','Mua hàng','Thử','normal','2099-01-01',
                       '','','','approved',1,100000000,8000000);
        """)
        self.users = {}
        for actor, team, title in [('fin', 'finance-hr', 'Kế toán'), ('head', 'finance-hr', 'Trưởng phòng'),
                                   ('boss', 'management', 'CEO'), ('plan', 'planning', 'Nhân viên')]:
            user = self.users[actor] = actor, 'member', 'finance', actor, team, title
            self.db.execute("""INSERT INTO users(username,role,modules,full_name,department,position,password_hash)
                               VALUES (?,?,?,?,?,?,'test')""", user)
        self.db.commit()

    def proposal(self, actor, action, **fields):
        row = procurement.request_row(self.db, 3)
        values = dict(action=action, revision=str(row['revision']), note='Cập nhật', **fields)
        procurement.save_request(self.db, self.users[actor], 3, values, None)

    def reapprove(self, supplier='1'):
        self.proposal('plan', 'return_planning')
        self.proposal('plan', 'send_finance', supplier=supplier, estimate='100000000',
                      vat_rate='8', method='buy', approach='Đặt hàng')
        self.proposal('fin', 'send_executive')
        self.proposal('boss', 'approve')

    def scope(self, actor):
        return payments.payment_scope(self.users[actor], {'finance'})

    def page(self, actor, identity):
        return payment_detail(self.db, self.scope(actor), payments.payment_rows(self.db, identity), 'csrf')

    def basis(self, actor, identity):
        match = re.search(r'name="proposal_basis" value="([^"]+)"', self.page(actor, identity))
        return match[1] if match else ''

    def save(self, actor, identity, action, **fields):
        revision = str(payments.payment_rows(self.db, identity)['revision']) if identity else '0'
        values = dict(action=action, revision=revision, note='Đối chiếu', **fields)
        if action in ('approve', 'pay') and 'proposal_basis' not in values:
            values['proposal_basis'] = self.basis(actor, identity)
        if action == 'pay':
            values.update(paid_on='2026-01-01', payment_ref=f'UNC{identity}')
        return payments.save_payment(self.db, self.scope(actor), identity, values, None, '2026-01-01')

    def submit(self, ref, amount):
        identity = self.save('fin', None, 'submit', supplier='1', procurement='3', doc_ref=ref,
                             total='108000000', amount=str(amount), due='2099-01-01', reason='Tạm ứng')
        self.save('head', identity, 'review')
        return identity

    def test_ceiling_includes_tax_and_all_invoices_with_a_correction_path(self):
        first = self.submit('HD1', 80_000_000)
        self.save('boss', first, 'approve')
        self.save('fin', first, 'pay')
        second = self.submit('HD2', 40_000_000)
        with self.assertRaisesRegex(ValueError, '12.000.000'):
            self.save('boss', second, 'approve')
        page = self.page('boss', second)
        for amount in ('108.000.000', '80.000.000', '28.000.000', '12.000.000'):
            self.assertIn(amount, page)
        self.assertNotIn('value="approve"', page)
        self.save('boss', second, 'return')
        self.save('fin', second, 'resubmit', amount='28000000', due='2099-01-01', reason='Đợt cuối')
        self.save('head', second, 'review')
        self.save('boss', second, 'approve')
        self.assertIn('80.000.000', self.page('fin', second))
        self.save('fin', second, 'pay')
        self.assertEqual(payments.payment_rows(self.db, second)['state'], 'paid')

    def test_returned_source_blocks_payment_and_keeps_audit_unchanged(self):
        identity = self.submit('HD1', 80_000_000)
        self.save('boss', identity, 'approve')
        before = dict(payments.payment_rows(self.db, identity))
        self.proposal('plan', 'return_planning')
        with self.assertRaisesRegex(ValueError, 'duyệt'):
            self.save('fin', identity, 'pay')
        self.assertEqual(dict(payments.payment_rows(self.db, identity)), before)
        self.assertNotIn('value="pay"', self.page('fin', identity))

    def test_changed_supplier_blocks_both_steps_and_allows_void(self):
        first = self.submit('HD1', 50_000_000)
        self.save('boss', first, 'approve')
        second = self.submit('HD2', 20_000_000)
        self.reapprove('2')
        with self.assertRaisesRegex(ValueError, 'nhà cung cấp'):
            self.save('boss', second, 'approve')
        with self.assertRaisesRegex(ValueError, 'nhà cung cấp'):
            self.save('fin', first, 'pay')
        self.save('fin', first, 'void')
        self.save('head', first, 'approve_void')
        self.assertEqual(payments.payment_rows(self.db, first)['state'], 'voided')

    def test_new_source_approval_needs_new_payment_approval_even_with_same_amount(self):
        identity = self.submit('HD1', 50_000_000)
        self.save('boss', identity, 'approve')
        with self.assertRaises(ValueError):
            self.save('fin', identity, 'reopen')
        self.reapprove()
        with self.assertRaisesRegex(ValueError, 'duyệt lại'):
            self.save('fin', identity, 'pay')
        self.assertIn('value="reopen"', self.page('fin', identity))
        with self.assertRaises(PermissionError):
            self.save('boss', identity, 'reopen')
        self.save('fin', identity, 'reopen')
        self.save('boss', identity, 'approve')
        self.proposal('plan', 'start')
        self.save('fin', identity, 'pay')

    def test_original_ceiling_remains_visible_after_source_changes_and_withdrawal(self):
        identity = self.submit('HD1', 50_000_000)
        self.save('boss', identity, 'approve')
        self.save('fin', identity, 'edit', amount='45000000', due='2099-01-01', reason='Xem lại')
        with self.db:
            self.db.execute('UPDATE procurement_requests SET estimate=90000000 WHERE id=3')
        self.save('fin', identity, 'withdraw_change')
        page = self.page('fin', identity)
        self.assertIn('98.000.000', page)
        self.assertIn('Dự toán gồm VAT tại thời điểm duyệt chi', page)
        self.assertIn('108.000.000', page)
        with self.assertRaisesRegex(ValueError, 'duyệt lại'):
            self.save('fin', identity, 'pay')

    def test_server_checks_stale_forms_and_rechecks_limit_before_payment(self):
        first = self.submit('HD1', 50_000_000)
        second = self.submit('HD2', 30_000_000)
        stale = self.basis('boss', second)
        self.save('boss', first, 'approve')
        with self.assertRaisesRegex(ValueError, 'thay đổi'):
            self.save('boss', second, 'approve', proposal_basis=stale)
        self.save('boss', second, 'approve')
        stale = self.basis('fin', second)
        self.save('fin', first, 'pay')
        with self.assertRaisesRegex(ValueError, 'thay đổi'):
            self.save('fin', second, 'pay', proposal_basis=stale)
        with self.db:
            self.db.execute('UPDATE procurement_requests SET estimate=70000000 WHERE id=3')
        with self.assertRaisesRegex(ValueError, '2.000.000'):
            self.save('fin', second, 'pay')

    def test_pending_void_preserves_commitment_until_accepted(self):
        first = self.submit('HD1', 80_000_000)
        self.save('boss', first, 'approve')
        self.save('fin', first, 'void')
        second = self.submit('HD2', 40_000_000)
        with self.assertRaisesRegex(ValueError, '12.000.000'):
            self.save('boss', second, 'approve')
        self.save('head', first, 'approve_void')
        self.save('boss', second, 'approve')
        self.save('fin', second, 'pay')

    def test_edit_of_unapproved_installment_does_not_consume_limit(self):
        first = self.submit('HD1', 80_000_000)
        self.save('fin', first, 'edit', amount='28000000', due='2099-01-01', reason='Điều chỉnh')
        second = self.submit('HD2', 80_000_000)
        self.save('boss', second, 'approve')
        self.assertIn('28.000.000', self.page('head', first))
        self.save('head', first, 'approve_edit')
        self.save('boss', first, 'approve')
        self.save('fin', first, 'pay')
        self.save('fin', second, 'pay')

    def test_valid_legacy_approval_and_multiple_installments_on_one_invoice(self):
        first = self.submit('HD1', 80_000_000)
        self.save('boss', first, 'approve')
        with self.db:
            self.db.execute("UPDATE supplier_payment_audits SET after_json=json_remove(after_json,'$.approved_source')")
        self.save('fin', first, 'pay')
        second = self.save('fin', None, 'submit', obligation='1', amount='28000000',
                           due='2099-01-01', reason='Đợt cuối')
        self.save('head', second, 'review')
        self.save('boss', second, 'approve')
        self.save('fin', second, 'pay')
        self.assertEqual(payments.obligation_summary(self.db, 1), (108_000_000, 108_000_000))

    def test_newer_proposal_approval_blocks_legacy_payment(self):
        identity = self.submit('HD1', 50_000_000)
        self.save('boss', identity, 'approve')
        with self.db:
            self.db.execute("UPDATE supplier_payment_audits SET after_json=json_remove(after_json,'$.approved_source')")
            self.db.execute("UPDATE supplier_payment_events SET created='2020-01-01' WHERE action='approve'")
        self.reapprove()
        with self.assertRaisesRegex(ValueError, 'duyệt lại'):
            self.save('fin', identity, 'pay')

    def test_missing_direct_or_unapproved_source_never_allows_approval(self):
        identity = self.submit('HD1', 50_000_000)
        for changes in ("state='rejected'", "state='draft'", "state='planning'",
                        "supplier=NULL", "estimate=NULL", "route='direct'"):
            with self.subTest(changes=changes):
                with self.db:
                    self.db.execute("""UPDATE procurement_requests SET state='approved', supplier=1,
                                       estimate=100000000, route='standard' WHERE id=3""")
                    self.db.execute('UPDATE procurement_requests SET ' + changes + ' WHERE id=3')
                with self.assertRaises(ValueError):
                    self.save('boss', identity, 'approve')
                self.assertIn('value="return"', self.page('boss', identity))
                self.assertNotIn('value="approve"', self.page('boss', identity))
