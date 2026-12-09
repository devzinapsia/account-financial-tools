from odoo import Command
from odoo.tests import tagged

from odoo.addons.account_vendor_bill_ai_import.tests.common import AiImportCommon, pdf_bytes
from odoo.addons.account_vendor_bill_ai_import.tests.test_fiscal import perception


@tagged("post_install", "-at_install")
class TestAiImportPartnerDefaults(AiImportCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor_account = cls.env["account.account"].create(
            {"name": "Vendor default expenses", "code": "599911", "account_type": "expense"}
        )

    def _run(self, tag, data):
        self.answers[tag] = data
        batch = self.make_batch([("%s.pdf" % tag, pdf_bytes(tag))])
        self.run_cron()
        return batch.file_ids

    def _purchase_tax(self, group):
        return self.env["account.tax"].search(
            [
                ("company_id", "=", self.company.id),
                ("type_tax_use", "=", "purchase"),
                ("tax_group_id", "=", self.env.ref("account.%s_tax_group_%s" % (self.company.id, group)).id),
            ],
            limit=1,
        )

    def test_default_expense_account_comes_before_the_history(self):
        self.vendor.with_company(self.company).property_account_expense = self.vendor_account
        file = self._run("account", self.invoice_data(number="00000401"))
        self.assertEqual(file.move_id.invoice_line_ids.account_id, self.vendor_account)
        self.assertIn(
            'Account %s for line "Maintenance service": the vendor\'s default expense account.'
            % self.vendor_account.display_name,
            file.warning_message,
        )
        self.assertEqual(file.state, "done", file.warning_message)

    def test_default_vat_when_the_rate_cannot_be_read(self):
        vat_105 = self._purchase_tax("iva_105")
        self.vendor.default_expense_tax_ids = [Command.set(vat_105.ids)]
        data = self.invoice_data(number="00000402")
        data["lines"][0].update(vat_rate=None, vat_treatment="unknown")
        data["taxes"] = []
        data["totals"].update(taxes_total=0.0, total=1000.0)
        file = self._run("vat", data)
        self.assertEqual(file.move_id.invoice_line_ids.tax_ids, vat_105, "the vendor's default beats its history")
        self.assertIn("The vendor's default VAT %s was used." % vat_105.display_name, file.warning_message)

    def test_default_perception_is_preferred_among_candidates(self):
        caba = self._purchase_tax("percepcion_iibb_caba")
        other = caba.copy({"name": "%s (vendor)" % caba.name})
        self.vendor.default_expense_tax_ids = [Command.set(other.ids)]
        data = self.invoice_data(number="00000403")
        data["taxes"].append(perception("gross_income_perception", "Percepción IIBB", "CABA", 1000.0, 30.0))
        data["totals"]["total"] = 1240.0
        file = self._run("perception", data)
        self.assertIn(other, file.move_id.invoice_line_ids.tax_ids)
        self.assertNotIn(caba, file.move_id.invoice_line_ids.tax_ids)
        self.assertAlmostEqual(file.move_id.amount_total, 1240.0)

    def test_default_purchase_journal_replaces_the_chosen_one(self):
        journal = self.journal.copy({"name": "Vendor purchases", "code": "VPUR"})
        self.vendor.with_company(self.company).property_purchase_journal_id = journal
        file = self._run("journal", self.invoice_data(number="00000404"))
        self.assertEqual(file.move_id.journal_id, journal)
        self.assertIn(
            "Journal %s: the vendor's default purchase journal (the import chose %s)."
            % (journal.display_name, self.journal.display_name),
            file.warning_message,
        )

    def test_journal_of_another_type_is_ignored(self):
        sales = self.company_data["default_journal_sale"]
        self.vendor.with_company(self.company).property_purchase_journal_id = sales
        file = self._run("salesjournal", self.invoice_data(number="00000405"))
        self.assertEqual(file.move_id.journal_id, self.journal)
