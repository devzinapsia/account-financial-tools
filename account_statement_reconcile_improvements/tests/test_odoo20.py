from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import tagged
from odoo.tools import BinaryBytes


@tagged("post_install", "-at_install")
class TestOdoo20(AccountTestInvoicingCommon):
    """What changed in Odoo 20 around this module."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bank_journal = cls.company_data['default_journal_bank']

    def _statement_line(self, partner, date, amount=100.0):
        return self.env['account.bank.statement'].create({
            'name': 'Test statement',
            'journal_id': self.bank_journal.id,
            'line_ids': [(0, 0, {
                'date': date, 'payment_ref': 'Unrelated bank label', 'partner_id': partner.id,
                'amount': amount, 'journal_id': self.bank_journal.id,
            })],
        }).line_ids

    def test_contact_with_the_company_cuit_as_cuil_never_matched(self):
        """Odoo 20 keeps the CUIL of a person out of the VAT: it can also carry the CUIT of the company."""
        cuit = '20123456786'
        if 'AR_CUIL' not in self.env['res.partner']._get_all_additional_identifiers_metadata():
            self.skipTest("l10n_ar is not installed")
        self.env.company.partner_id.vat = cuit
        self.env['res.partner'].create({
            'name': 'Someone at the company',
            'country_id': self.env.ref('base.ar').id,
            'additional_identifiers': {'AR_CUIL': cuit},
        })
        self.assertFalse(self.env['res.partner']._find_unique_partner_by_cuit(cuit))

    def test_person_is_found_by_cuil(self):
        """The CUIL is stored apart from the VAT."""
        cuil = '20123456786'
        if 'AR_CUIL' not in self.env['res.partner']._get_all_additional_identifiers_metadata():
            self.skipTest("The CUIL needs the Argentine localization")
        person = self.env['res.partner'].create({
            'name': 'Person', 'country_id': self.env.ref('base.ar').id,
            'additional_identifiers': {'AR_CUIL': cuil},
        })
        self.assertFalse(person.vat)
        self.assertEqual(self.env['res.partner']._find_unique_partner_by_cuit(cuil), person)

    def test_matching_rule_respects_outstanding_only_setting(self):
        """Matching rules, new in Odoo 20, use the same searches."""
        self.env['account.reconcile.model'].create({
            'name': 'Matching rule', 'rule_type': 'matching_rule', 'trigger': 'auto_reconcile',
            'company_id': self.env.company.id,
        })
        invoice = self._create_invoice_one_line(partner_id=self.partner_a.id, price_unit=100.0, post=True)
        for outstanding_only in (True, False):
            with self.subTest(outstanding_only=outstanding_only):
                self.env.company.bank_statement_auto_reconcile_outstanding_only = outstanding_only
                line = self._statement_line(self.partner_a, invoice.invoice_date)
                line._try_auto_reconcile_statement_lines()
                self.assertEqual(line.is_reconciled, not outstanding_only)

    def test_reconcile_model_leaves_lines_without_contact_to_review(self):
        self.env['account.reconcile.model'].create({
            'name': 'Bank fees', 'trigger': 'auto_reconcile', 'match_label': 'contains',
            'match_label_param': 'Unrelated', 'company_id': self.env.company.id,
            'line_ids': [(0, 0, {'account_id': self.company_data['default_account_expense'].id})],
        })
        without_contact = self._statement_line(self.env['res.partner'], '2026-01-05', -10.0)
        with_contact = self._statement_line(self.partner_a, '2026-01-06', -11.0)
        (without_contact | with_contact)._try_auto_reconcile_statement_lines()
        self.assertTrue(without_contact.is_reconciled)
        self.assertTrue(with_contact.is_reconciled)
        self.assertEqual(without_contact.move_id.review_state, 'todo')
        self.assertNotEqual(with_contact.move_id.review_state, 'todo')

    def test_rows_longer_than_the_header_are_imported(self):
        wizard = self.env['base_import.import'].with_context(default_journal_id=self.bank_journal.id).create({
            'res_model': 'account.bank.statement.line',
            'file': BinaryBytes(b"Fecha,Importe\n2026-01-01,100.0,\n2026-01-02,50.0,\n"),
            'file_name': 'trailing.csv',
            'file_type': 'text/csv',
        })
        result = wizard.execute_import(
            fields=['date', 'amount'], columns=['fecha', 'importe'],
            options={'has_headers': True, 'bank_stmt_import': True, 'quoting': '"', 'separator': ',', 'encoding': 'utf-8'},
        )
        lines = self.env['account.bank.statement.line'].browse(result['ids'])
        self.assertEqual(sorted(lines.mapped('amount')), [50.0, 100.0])

    def test_views_load(self):
        for model, view_type in (
            ('account.bank.statement', 'form'), ('account.bank.statement', 'list'),
            ('account.bank.statement.line', 'kanban'), ('account.bank.statement.unlink.wizard', 'form'),
            ('res.config.settings', 'form'),
        ):
            with self.subTest(model=model, view_type=view_type):
                self.assertTrue(self.env[model].get_view(view_type=view_type)['arch'])
