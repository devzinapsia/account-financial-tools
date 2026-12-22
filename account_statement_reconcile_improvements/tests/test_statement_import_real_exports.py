from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.account_statement_reconcile_improvements.wizard.base_import_import import (
    _infer_column_float_separators,
)
from odoo.tests import tagged
from odoo.tools import BinaryBytes

_CSV_OPTIONS = {
    'has_headers': True,
    'bank_stmt_import': True,
    'quoting': '"',
    'separator': ',',
    'encoding': 'utf-8',
}


@tagged("post_install", "-at_install")
class TestStatementImportRealExports(AccountTestInvoicingCommon):
    """Cases found importing real Argentine bank exports: duplicate rows
    that slipped through when the partner differed, Santander Río's footer
    row and text-only ".xls", and decimal commas read as thousands."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bank_journal = cls.company_data['default_journal_bank']
        # Synthetic CUITs (valid check digit), never a real company's.
        cls.partner_a.vat = '20123456786'
        cls.partner_b.vat = '20111111112'

    def _wizard(self, content, file_name='test_import.csv', file_type='text/csv'):
        return self.env['base_import.import'].with_context(
            default_journal_id=self.bank_journal.id,
        ).create({
            'res_model': 'account.bank.statement.line',
            'file': BinaryBytes(content if isinstance(content, bytes) else content.encode()),
            'file_name': file_name,
            'file_type': file_type,
        })

    def _existing_line(self, date, amount, partner=False, ref='Already imported'):
        self.env['account.bank.statement'].create({
            'name': 'Existing %s %s' % (date, amount),
            'journal_id': self.bank_journal.id,
            'line_ids': [(0, 0, {
                'date': date,
                'payment_ref': ref,
                'partner_id': partner and partner.id,
                'amount': amount,
                'journal_id': self.bank_journal.id,
            })],
        })

    def _imported_lines(self, result):
        return self.env['account.bank.statement.line'].browse(result.get('ids') or [])

    # ------------------------------------------------------------------
    # Duplicate rows
    # ------------------------------------------------------------------
    def test_duplicate_caught_when_cuit_resolves_another_partner_than_the_existing_line(self):
        """Real case: re-importing a month already loaded let 15 of 285
        rows through, because each row resolved a contact from its CUIT and
        the existing line had none, or a different one set while
        reconciling - the partner used to be a hard condition."""
        self._existing_line('2026-06-18', -1000.0, partner=self.partner_b)
        self._existing_line('2026-06-19', -2500.0)
        result = self._wizard(
            "Fecha,Importe,Leyenda\n"
            "2026-06-18,-1000.0,CUIT 20123456786\n"
            "2026-06-19,-2500.0,CUIT 20123456786\n"
        ).execute_import(
            ['date', 'amount', 'x_ar_partner_identification'],
            ['Fecha', 'Importe', 'Leyenda'], dict(_CSV_OPTIONS), dryrun=True,
        )
        self.assertFalse(result.get('ids'), "Both rows already exist for this journal and must be skipped")

    def test_each_existing_line_accounts_for_one_row_only(self):
        """Two identical fees on the same day against a single one already
        imported: one of them is new."""
        self._existing_line('2026-07-14', -210.0, ref='Iva')
        result = self._wizard(
            "Fecha,Importe\n2026-07-14,-210.0\n2026-07-14,-210.0\n"
        ).execute_import(['date', 'amount'], ['Fecha', 'Importe'], dict(_CSV_OPTIONS), dryrun=True)
        self.assertEqual(len(result.get('ids') or []), 1)

    def test_same_partner_line_is_preferred_as_the_match(self):
        self._existing_line('2026-07-20', 300.0, partner=self.partner_b)
        self._existing_line('2026-07-20', 300.0, partner=self.partner_a)
        wizard = self._wizard("Fecha,Importe,Leyenda\n2026-07-20,300.0,CUIT 20123456786\n")
        options = dict(_CSV_OPTIONS)
        wizard.execute_import(
            ['date', 'amount', 'x_ar_partner_identification'],
            ['Fecha', 'Importe', 'Leyenda'], options, dryrun=True,
        )
        details = options.get('_bank_stmt_duplicate_lines_detail') or []
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]['existing_line'].partner_id, self.partner_a)

    def test_cents_are_compared_on_a_journal_in_company_currency(self):
        """A journal in company currency has no currency_id of its own: the
        amounts used to be rounded to 0 decimals, so 100.40 matched 100.00."""
        self.assertFalse(self.bank_journal.currency_id)
        self._existing_line('2026-08-01', 100.0)
        result = self._wizard(
            "Fecha,Importe\n2026-08-01,100.4\n"
        ).execute_import(['date', 'amount'], ['Fecha', 'Importe'], dict(_CSV_OPTIONS), dryrun=True)
        self.assertEqual(len(result.get('ids') or []), 1)

    # ------------------------------------------------------------------
    # Santander Río export
    # ------------------------------------------------------------------
    def _santander_text_export(self):
        lines = [
            '', '', 'Últimos Movimientos', '', 'Cuenta corriente en Pesos Nro. 000-000000/0', '',
            'Fecha\tSuc. Origen\tDesc. Sucursal\tCod. Operativo\tReferencia\tConcepto\tImporte\tSaldo',
            '27/11/2026\t0295\tSucursal\t4633\t000001309\tImpuesto ley 25.413 debito 0,6%\t(640,67)\t108.249,07',
            '27/11/2026\t0295\tSucursal\t2960\t000001301\tComision por servicio de cuenta\t(69.000,00)\t108.889,74',
            '11/11/2026\t0000\tCasa Central\t2393\t03253987\tPagos ctas propias interbanking in\t200.000,00\t177.889,74',
            '', '03/12/2026 08:53:57',
        ]
        return '\r\n'.join(lines).encode('cp1252')

    def test_santander_text_xls_is_read_with_footer_dropped(self):
        wizard = self._wizard(self._santander_text_export(), 'santander 11-26.xls', 'application/vnd.ms-excel')
        _length, rows = wizard._read_file(dict(_CSV_OPTIONS, separator='', encoding=''))
        self.assertEqual(rows[0][0], 'Fecha')
        self.assertEqual(len(rows), 4, "Header + 3 movements: title lines and the download timestamp are dropped")
        self.assertEqual(rows[1][6], '(640,67)')

    def test_santander_text_xls_imports_with_signed_decimal_amounts(self):
        wizard = self._wizard(self._santander_text_export(), 'santander 11-26.xls', 'application/vnd.ms-excel')
        options = dict(_CSV_OPTIONS, separator='', encoding='', date_format='%d/%m/%Y')
        headers = ['fecha', 'suc. origen', 'desc. sucursal', 'cod. operativo', 'referencia', 'concepto', 'importe', 'saldo']
        result = wizard.execute_import(
            ['date', False, False, False, 'ref', 'payment_ref', 'amount', 'balance'],
            headers, options, dryrun=False,
        )
        self.assertFalse([m for m in result.get('messages', []) if m.get('type') == 'error'], result.get('messages'))
        lines = self._imported_lines(result)
        self.assertEqual(sorted(lines.mapped('amount')), [-69000.0, -640.67, 200000.0])
        statement = lines.statement_id
        self.assertEqual(statement.balance_end_real, 108249.07)
        self.assertAlmostEqual(statement.balance_start, -22110.26, places=2)
        self.assertTrue(statement.is_complete)

    def test_xlsx_footer_timestamp_row_no_longer_breaks_the_date_order_check(self):
        csv_content = (
            "Fecha,Concepto,Importe,Saldo\n"
            "2026-08-31,Pagos ctas propias,150000.0,128975.13\n"
            "2026-08-28,Comision,-69000.0,-21024.87\n"
            "2026-09-07 14:33:08,,,\n"
        )
        result = self._wizard(csv_content).execute_import(
            ['date', 'payment_ref', 'amount', 'balance'],
            ['Fecha', 'Concepto', 'Importe', 'Saldo'], dict(_CSV_OPTIONS), dryrun=True,
        )
        self.assertFalse([m for m in result.get('messages', []) if m.get('type') == 'error'], result.get('messages'))
        self.assertEqual(len(result.get('ids') or []), 2)

    # ------------------------------------------------------------------
    # Amount format
    # ------------------------------------------------------------------
    def test_column_separator_inference(self):
        self.assertEqual(_infer_column_float_separators(['$ -1,42', '$ -30.026,71']), ('.', ','))
        self.assertEqual(_infer_column_float_separators(['$ -1,42', '$ -6,62']), ('.', ','))
        self.assertEqual(_infer_column_float_separators(['(640,67)']), ('.', ','))
        self.assertEqual(_infer_column_float_separators(['1,234.56']), (',', '.'))
        self.assertEqual(_infer_column_float_separators(['736022.38', '0']), (',', '.'))
        self.assertIsNone(_infer_column_float_separators(['1.000', '2.500']))
        self.assertIsNone(_infer_column_float_separators(['1,5', '2.5']))

    def test_bna_style_amounts_with_only_decimal_commas(self):
        """Banco Nación: '$ -1,42' with the import screen's default options
        (comma for thousands) used to become -142."""
        # base_import only accepts the symbol of an active currency
        self.env.ref('base.ARS').active = True
        csv_content = 'Fecha;Concepto;Monto\n11/11/2026;GRAVAMEN LEY 25413 S/DEB;$ -6,62\n11/11/2026;I.V.A. BASE;$ -14,49\n'
        result = self._wizard(csv_content).execute_import(
            ['date', 'payment_ref', 'amount'], ['Fecha', 'Concepto', 'Monto'],
            dict(_CSV_OPTIONS, separator=';', date_format='%d/%m/%Y',
                 float_thousand_separator=',', float_decimal_separator='.'),
            dryrun=False,
        )
        self.assertFalse([m for m in result.get('messages', []) if m.get('type') == 'error'], result.get('messages'))
        self.assertEqual(sorted(self._imported_lines(result).mapped('amount')), [-14.49, -6.62])
