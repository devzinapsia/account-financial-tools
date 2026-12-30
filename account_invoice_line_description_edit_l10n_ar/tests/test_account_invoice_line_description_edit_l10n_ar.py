from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_ar.tests.common import TestArCommon


@tagged("post_install_l10n", "post_install", "-at_install")
class TestAccountInvoiceLineDescriptionEditL10nAr(TestArCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.journal = cls._create_journal("preprinted")

    def test_domestic_invoice_editable(self):
        invoice = self._create_invoice_ar(partner_id=self.res_partner_adhoc, journal_id=self.journal.id)
        self._post(invoice)
        self.assertTrue(invoice.line_description_editable)
        action = invoice.action_open_line_description_edit()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        wizard.line_ids[:1].name = "Edited OC 123"
        wizard.action_confirm()
        line = invoice.invoice_line_ids[:1]
        self.assertEqual(line.label, f"{line.product_id.display_name}\nEdited OC 123")
        self.assertEqual(line.name, "Edited OC 123")

    def test_export_invoice_not_editable(self):
        invoice = self._create_invoice_ar(
            partner_id=self.res_partner_barcelona_food,
            journal_id=self.sale_expo_journal_ri.id,
        )
        self._post(invoice)
        self.assertEqual(invoice.l10n_latam_document_type_id.code, "19")
        self.assertFalse(invoice.line_description_editable)
        with self.assertRaises(UserError):
            invoice.action_open_line_description_edit()
