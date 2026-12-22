from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import tagged
from odoo.tools import BinaryBytes
from odoo.tools.misc import format_date


@tagged("post_install", "-at_install")
class TestDuplicateLineDetection(AccountTestInvoicingCommon):
    """3.4: importing a file that overlaps with an already-imported statement
    must not crash, and must report the skipped duplicate rows.

    Regression test for two real bugs found by hand-testing in production:
    1. The duplicate count was stashed on `self` inside _parse_import_data,
       but account_bank_statement_import_csv's execute_import() calls
       super() on self.with_context(...), a *different* recordset than the
       one execute_import() itself runs on - crashed server-side with
       AttributeError instead of just being silently wrong.
    2. Once fixed server-side, the notice was added to res['messages'] -
       base_import's own blocking-error channel, where every entry is
       expected to carry a 'rows': {'from', 'to'} pair - which crashed the
       JS client instead (_groupErrorsByField reading `.rows.to` off an
       entry with no `rows`).
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bank_journal = cls.company_data['default_journal_bank']
        # An existing line that the test import below will collide with:
        # same date, no partner, same amount.
        cls.env['account.bank.statement'].create({
            'name': 'Existing Statement',
            'journal_id': cls.bank_journal.id,
            'line_ids': [(0, 0, {
                'date': '2026-01-05',
                'payment_ref': 'Already imported',
                'amount': 100.0,
                'journal_id': cls.bank_journal.id,
            })],
        })

    def _create_wizard(self, csv_content):
        return self.env['base_import.import'].with_context(
            default_journal_id=self.bank_journal.id,
        ).create({
            'res_model': 'account.bank.statement.line',
            'file': BinaryBytes(csv_content.encode()),
            'file_name': 'test_import.csv',
            'file_type': 'text/csv',
        })

    def test_dryrun_import_with_a_duplicate_row_does_not_crash(self):
        csv_content = "Fecha,Importe\n2026-01-05,100.0\n2026-01-06,250.0\n"
        wizard = self._create_wizard(csv_content)
        options = {
            'has_headers': True,
            'bank_stmt_import': True,
            'quoting': '"',
            'separator': ',',
            'encoding': 'utf-8',
        }
        result = wizard.execute_import(
            fields=['date', 'amount'],
            columns=['Fecha', 'Importe'],
            options=options,
            dryrun=True,
        )

        # Must not be reported through res['messages']: that channel is
        # base_import's own blocking-error pipeline and expects every entry
        # to carry a 'rows': {'from', 'to'} pair - putting a plain notice
        # there is what crashed the JS client (_groupErrorsByField reading
        # `.rows.to` off an entry that has no `rows`).
        messages = result.get('messages') or []
        self.assertFalse(
            any(m.get('type') == 'error' for m in messages),
            f"Unexpected error(s) in dryrun import result: {messages}",
        )
        for message in messages:
            self.assertIn('rows', message, f"message dict missing 'rows', would crash the JS client: {message}")

        # The duplicate-skip notice must instead go out via the
        # 'bank_stmt_duplicate_warning' key on the result dict, picked up
        # client-side by static/src/js/base_import_duplicate_warning.js and
        # shown in base_import's own reliable, synchronous in-page message
        # area - not a bus notification (tried first, but unreliable: the
        # bus is asynchronous/cross-session, so the message could show up
        # late and got replayed on tab refocus instead of showing once,
        # right after this call). It's deliberately kept short (just the
        # count), not an itemized per-row list: a real case with 42
        # duplicate rows made that unreadable - full per-row detail is
        # instead posted to the resulting statement's chatter on the real
        # import.
        self.assertIn('duplicate', result.get('bank_stmt_duplicate_warning', '').lower())

    def test_force_duplicate_lines_option_skips_the_check_entirely(self):
        """The only way to import rows that look like duplicates on purpose
        (a real, deliberate re-import) is options['bank_stmt_force_duplicate_lines']
        - exposed in the UI as a checkbox in the import screen's sidepanel
        (static/src/xml/force_duplicate_lines_option.xml, only shown for bank
        statement imports). Regression test for the server-side bypass this
        checkbox relies on.
        """
        csv_content = "Fecha,Importe\n2026-01-05,100.0\n"
        wizard = self._create_wizard(csv_content)
        result = wizard.execute_import(
            fields=['date', 'amount'],
            columns=['Fecha', 'Importe'],
            options={
                'has_headers': True,
                'bank_stmt_import': True,
                'bank_stmt_force_duplicate_lines': True,
                'quoting': '"',
                'separator': ',',
                'encoding': 'utf-8',
            },
            dryrun=True,
        )
        self.assertTrue(result.get('ids'), "The duplicate row should have been imported anyway")
        self.assertNotIn('bank_stmt_duplicate_warning', result)

    def test_duplicate_is_caught_even_when_partner_is_not_self_resolved(self):
        """Regression test for the real bug reported after deploy: an
        existing line whose partner was set some other way (a plain
        'partner_id' mapping, or a statement imported before this module
        existed at all) was never flagged as a duplicate, because the
        dedup check only trusted a partner value it resolved itself and
        otherwise assumed partner_id=False - silently missing real
        duplicates instead of catching them. It must now fall back to
        matching on date+amount alone when partner isn't self-resolved.
        """
        self.env['account.bank.statement'].create({
            'name': 'Existing Statement With Partner',
            'journal_id': self.bank_journal.id,
            'line_ids': [(0, 0, {
                'date': '2026-02-10',
                'payment_ref': 'Already imported, with partner',
                'partner_id': self.partner_a.id,
                'amount': 500.0,
                'journal_id': self.bank_journal.id,
            })],
        })
        csv_content = "Fecha,Importe\n2026-02-10,500.0\n"
        wizard = self._create_wizard(csv_content)
        result = wizard.execute_import(
            fields=['date', 'amount'],
            columns=['Fecha', 'Importe'],
            options={
                'has_headers': True,
                'bank_stmt_import': True,
                'quoting': '"',
                'separator': ',',
                'encoding': 'utf-8',
            },
            dryrun=True,
        )
        self.assertFalse(result.get('ids'), "The duplicate row should have been skipped, not imported")

    def test_duplicate_is_caught_when_cuit_extraction_fails_for_that_row(self):
        """Regression test for a real bug reported after deploy: with the
        CUIT column mapped, a row whose legend has no extractable CUIT
        resolves to partner_id=False for *that row* - but the existing line
        it duplicates might have a real partner (from an older import, or a
        different row where extraction did work). Requiring
        partner_id=False on the existing line missed exactly that case: a
        genuine duplicate got imported as a new row instead of being
        skipped.
        """
        self.env['account.bank.statement'].create({
            'name': 'Existing Statement With Partner, No CUIT On Reimport',
            'journal_id': self.bank_journal.id,
            'line_ids': [(0, 0, {
                'date': '2026-03-01',
                'payment_ref': 'Deb. Autom. De Serv. OSDE',
                'partner_id': self.partner_a.id,
                'amount': 100.0,
                'journal_id': self.bank_journal.id,
            })],
        })
        # "OSDE" has no CUIT in it - extraction fails for this row, leaving
        # its resolved partner_id at False, even though the CUIT column is
        # mapped for the import as a whole.
        csv_content = "Fecha,Etiqueta,Importe,Leyenda\n2026-03-01,Deb. Autom. De Serv. OSDE,100.0,OSDE\n"
        wizard = self._create_wizard(csv_content)
        result = wizard.execute_import(
            fields=['date', 'payment_ref', 'amount', 'x_ar_partner_identification'],
            columns=['Fecha', 'Etiqueta', 'Importe', 'Leyenda'],
            options={
                'has_headers': True,
                'bank_stmt_import': True,
                'quoting': '"',
                'separator': ',',
                'encoding': 'utf-8',
            },
            dryrun=True,
        )
        self.assertFalse(result.get('ids'), "The duplicate row should have been skipped, not imported")

    def test_real_import_with_only_duplicate_rows_leaves_no_empty_statement(self):
        """account_bank_statement_import_csv unconditionally creates a new
        account.bank.statement after import, even with an empty line_ids -
        e.g. when every row was filtered out as a probable duplicate. A
        real (non-dryrun) import where every row is a duplicate must not
        leave that useless, zero-line statement behind.
        """
        statement_count_before = self.env['account.bank.statement'].search_count([
            ('journal_id', '=', self.bank_journal.id),
        ])
        csv_content = "Fecha,Importe\n2026-01-05,100.0\n"
        wizard = self._create_wizard(csv_content)
        result = wizard.execute_import(
            fields=['date', 'amount'],
            columns=['Fecha', 'Importe'],
            options={
                'has_headers': True,
                'bank_stmt_import': True,
                'quoting': '"',
                'separator': ',',
                'encoding': 'utf-8',
            },
            dryrun=False,
        )
        self.assertFalse(result.get('ids'), "The duplicate row should have been skipped, not imported")
        statement_count_after = self.env['account.bank.statement'].search_count([
            ('journal_id', '=', self.bank_journal.id),
        ])
        self.assertEqual(
            statement_count_before, statement_count_after,
            "No new (empty) statement should remain when every row was a probable duplicate",
        )
        # Without this, clicking "Importar" directly (skipping "Probar") on
        # an all-duplicates file looked like it silently did nothing.
        self.assertIn(
            'nothing was imported', result.get('bank_stmt_duplicate_warning', '').lower(),
        )

    def test_column_mapping_is_saved_even_when_every_row_is_a_duplicate(self):
        """Regression test for the real bug reported after deploy: a real
        (non-dryrun) import used to only save the per-journal column
        mapping profile in the "at least one row imported" branch - so
        re-importing a file that fully overlaps with data already in the
        journal (all rows probable duplicates, a common thing to do while
        testing, or while re-importing the same statement) silently
        skipped saving the profile entirely. An explicit "leave this
        column unmapped" choice was then never remembered, and the
        native suggestion for it kept reappearing on every subsequent
        import, forever - the profile must be saved regardless of
        whether any row actually ended up imported.
        """
        csv_content = "Fecha,Importe\n2026-01-05,100.0\n"
        wizard = self._create_wizard(csv_content)
        result = wizard.execute_import(
            fields=['date', 'amount'],
            columns=['Fecha', 'Importe'],
            options={
                'has_headers': True,
                'bank_stmt_import': True,
                'quoting': '"',
                'separator': ',',
                'encoding': 'utf-8',
            },
            dryrun=False,
        )
        self.assertFalse(result.get('ids'), "The duplicate row should have been skipped, not imported")
        self.assertEqual(
            self.bank_journal.bank_statement_import_profile,
            {
                'mapping': {'fecha': 'date', 'importe': 'amount'},
                'options': {'quoting': '"', 'encoding': 'utf-8', 'separator': ','},
            },
            "The column mapping must be saved even though every row was a probable duplicate",
        )

    def test_real_import_with_mixed_rows_posts_rejected_rows_to_chatter(self):
        """When a real (non-dryrun) import produces at least one imported
        line, any rejected probable-duplicate rows must be listed on the
        resulting statement's chatter (date, amount, description, contact)
        - not just the transient toast, which the user might miss and which
        only fires on "Probar" anyway.
        """
        csv_content = "Fecha,Etiqueta,Importe\n2026-01-05,Duplicate row,100.0\n2026-01-06,New row,250.0\n"
        wizard = self._create_wizard(csv_content)
        result = wizard.execute_import(
            fields=['date', 'payment_ref', 'amount'],
            columns=['Fecha', 'Etiqueta', 'Importe'],
            options={
                'has_headers': True,
                'bank_stmt_import': True,
                'quoting': '"',
                'separator': ',',
                'encoding': 'utf-8',
            },
            dryrun=False,
        )
        self.assertEqual(len(result.get('ids') or []), 1, "Only the new row should have been imported")

        imported_line = self.env['account.bank.statement.line'].browse(result['ids'])
        statement = imported_line.statement_id
        messages = statement.message_ids
        self.assertTrue(messages, "Expected a chatter message on the resulting statement")
        table_message = next((m for m in messages if 'were not imported' in (m.body or '')), None)
        self.assertIsNotNone(table_message, f"Expected a chatter message listing the rejected row, got: {[m.body for m in messages]}")
        self.assertIn('100.0', table_message.body)
        # The rejected *incoming* row's own description ("Duplicate row")
        # must show, not the pre-existing line's ("Already imported") -
        # they're two different records with the same date/amount.
        self.assertIn('Duplicate row', table_message.body)
        self.assertNotIn('Already imported', table_message.body)
        # Regression test: "".join() on the per-row Markup chunks silently
        # degraded the result back to a plain str, which then got
        # HTML-escaped all over again by the outer Markup(...).format() -
        # the <tr><td> tags showed up as literal escaped text in the
        # chatter instead of an actual rendered table.
        formatted_date = format_date(self.env, '2026-01-05', lang_code=self.env.user.lang)
        self.assertIn(f'<tr><td>{formatted_date}</td>', table_message.body)
        self.assertNotIn('&lt;tr&gt;', table_message.body)
        # Regression test: the date was shown as the raw ISO string
        # ('YYYY-MM-DD') instead of the user's own locale format (the one
        # used everywhere else in the UI, e.g. the reconciliation widget).
        self.assertNotIn('<tr><td>2026-01-05</td>', table_message.body)

        # A mixed import (some rows imported, some skipped as duplicates)
        # otherwise looked fully successful in the native toast, with no
        # hint that anything was skipped unless the user checked the
        # chatter. Deliberately doesn't repeat the imported count: base_import's
        # own native toast already reports that, and stacking a second toast
        # with the same number just looked like a duplicate notification.
        self.assertIn(
            '1 row(s) were ignored as probable duplicates',
            result.get('bank_stmt_duplicate_warning', ''),
        )

    def test_chatter_table_is_capped_at_50_rows_with_a_count_note_for_the_rest(self):
        """A real import with a large number of duplicate rows must not post
        an equally huge table to the chatter - cap it and note the rest.
        """
        row_count = 55
        self.env['account.bank.statement'].create({
            'name': 'Existing Statement For Cap Test',
            'journal_id': self.bank_journal.id,
            'line_ids': [(0, 0, {
                'date': '2026-03-01',
                'payment_ref': f'Duplicate {i}',
                'amount': 100.0 + i,
                'journal_id': self.bank_journal.id,
            }) for i in range(row_count)],
        })
        csv_lines = [f"2026-03-01,Duplicate {i},{100.0 + i}" for i in range(row_count)]
        csv_lines.append("2026-03-02,New row,999.0")
        csv_content = "Fecha,Etiqueta,Importe\n" + "\n".join(csv_lines) + "\n"
        wizard = self._create_wizard(csv_content)
        result = wizard.execute_import(
            fields=['date', 'payment_ref', 'amount'],
            columns=['Fecha', 'Etiqueta', 'Importe'],
            options={
                'has_headers': True,
                'bank_stmt_import': True,
                'quoting': '"',
                'separator': ',',
                'encoding': 'utf-8',
            },
            dryrun=False,
        )
        self.assertEqual(len(result.get('ids') or []), 1, "Only the new row should have been imported")

        imported_line = self.env['account.bank.statement.line'].browse(result['ids'])
        statement = imported_line.statement_id
        table_message = next((m for m in statement.message_ids if 'were not imported' in (m.body or '')), None)
        self.assertIsNotNone(table_message, "Expected a chatter message listing the rejected rows")
        self.assertEqual(
            table_message.body.count('<tr><td>'), 50,
            "The table must be capped at 50 rows even when there are more duplicates",
        )
        self.assertIn(f'And {row_count - 50} more row(s)...', table_message.body)
