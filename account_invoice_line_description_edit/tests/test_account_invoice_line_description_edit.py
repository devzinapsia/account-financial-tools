from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import BinaryBytes

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestAccountInvoiceLineDescriptionEdit(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref("analytic.group_analytic_accounting")
        plan = cls.env["account.analytic.plan"].create({"name": "Test plan"})
        cls.analytic = cls.env["account.analytic.account"].create({"name": "Tower", "plan_id": plan.id})
        cls.label_a = cls.product_a.display_name
        cls.label_b = cls.product_b.display_name

    def _invoice(self, move_type="out_invoice", post=True):
        move = self.env["account.move"].create({
            "move_type": move_type,
            "partner_id": self.partner_a.id,
            "invoice_date": "2026-01-10",
            "invoice_line_ids": [
                Command.create({"display_type": "line_section", "name": "Section A"}),
                Command.create({
                    "product_id": self.product_a.id,
                    "name": f"{self.label_a}\nCamera bullet",
                    "quantity": 2,
                    "price_unit": 100,
                    "analytic_distribution": {str(self.analytic.id): 100},
                }),
                Command.create({
                    # Label typed by hand, without the product name.
                    "product_id": self.product_b.id,
                    "name": "Camera fisheye",
                    "quantity": 1,
                    "price_unit": 50,
                }),
                Command.create({"name": "Free text line", "quantity": 1, "price_unit": 10}),
                Command.create({"display_type": "line_note", "name": "A note"}),
            ],
        })
        if post:
            move.action_post()
        return move

    def _wizard(self, move):
        action = move.action_open_line_description_edit()
        return self.env[action["res_model"]].browse(action["res_id"])

    def _wline(self, wizard, product=None, name=None):
        if product:
            return wizard.line_ids.filtered(lambda line: line.move_line_id.product_id == product)
        return wizard.line_ids.filtered(lambda line: line.name == name)

    def _line(self, invoice, product):
        return invoice.invoice_line_ids.filtered(lambda line: line.product_id == product)

    def test_wizard_shows_only_extra_text(self):
        invoice = self._invoice()
        wizard = self._wizard(invoice)
        self.assertEqual(len(wizard.line_ids), 5, "Sections, notes and all invoice lines are offered")
        wline = self._wline(wizard, self.product_a)
        self.assertEqual(wline.product_label, self.label_a)
        self.assertEqual(wline.name, "Camera bullet", "The product name is not part of the editable text")
        self.assertFalse(self._wline(wizard, name="Free text line").product_label)

    def test_edit_keeps_product_name(self):
        invoice = self._invoice()
        amounts = (invoice.amount_untaxed, invoice.amount_tax, invoice.amount_total)
        balances = invoice.line_ids.sorted("id").mapped("balance")
        wizard = self._wizard(invoice)
        self._wline(wizard, self.product_a).name = "Camera bullet\nOC 4700040839 / ID 21753"
        wizard.action_confirm()

        line = self._line(invoice, self.product_a)
        self.assertEqual(line.name, "Camera bullet\nOC 4700040839 / ID 21753", "Since 20.0 the name only holds the description")
        self.assertEqual(line.label, f"{self.label_a}\nCamera bullet\nOC 4700040839 / ID 21753")
        self.assertEqual(invoice.state, "posted")
        self.assertEqual((invoice.amount_untaxed, invoice.amount_tax, invoice.amount_total), amounts)
        self.assertEqual(invoice.line_ids.sorted("id").mapped("balance"), balances)
        self.assertEqual(self._line(invoice, self.product_b).name, "Camera fisheye", "Untouched lines are not touched")
        body = invoice.message_ids[:1].body
        self.assertIn("OC 4700040839", body)

    def test_replace_all_text_keeps_product_name(self):
        invoice = self._invoice()
        wizard = self._wizard(invoice)
        self._wline(wizard, self.product_a).name = "Something else"
        self._wline(wizard, self.product_b).name = "Fisheye OC 9"
        wizard.action_confirm()
        self.assertEqual(self._line(invoice, self.product_a).label, f"{self.label_a}\nSomething else")
        self.assertEqual(self._line(invoice, self.product_b).label, f"{self.label_b}\nFisheye OC 9",
                         "The printed label always shows the product name")

    def test_clear_extra_text_leaves_product_name(self):
        invoice = self._invoice()
        wizard = self._wizard(invoice)
        self._wline(wizard, self.product_a).name = False
        wizard.action_confirm()
        self.assertEqual(self._line(invoice, self.product_a).label, self.label_a)

    def test_edit_free_text_section_and_note(self):
        invoice = self._invoice()
        wizard = self._wizard(invoice)
        self._wline(wizard, name="Section A").name = "Section B"
        self._wline(wizard, name="A note").name = "Another note"
        self._wline(wizard, name="Free text line").name = "Completely new text"
        wizard.action_confirm()
        names = invoice.invoice_line_ids.mapped("name")
        self.assertIn("Section B", names)
        self.assertIn("Another note", names)
        self.assertIn("Completely new text", names)

    def test_no_change_no_message(self):
        invoice = self._invoice()
        names = invoice.invoice_line_ids.mapped("name")
        message_count = len(invoice.message_ids)
        self._wizard(invoice).action_confirm()
        self.assertEqual(len(invoice.message_ids), message_count)
        self.assertEqual(invoice.invoice_line_ids.mapped("name"), names)

    def test_analytic_lines_follow(self):
        invoice = self._invoice()
        line = self._line(invoice, self.product_a)
        self.assertTrue(line.analytic_line_ids)
        wizard = self._wizard(invoice)
        self._wline(wizard, self.product_a).name = "Camera bullet OC 123"
        wizard.action_confirm()
        self.assertEqual(set(line.analytic_line_ids.mapped("name")), {"Camera bullet OC 123"})

    def test_pdf_is_detached(self):
        invoice = self._invoice()
        invoice.invoice_pdf_report_file = BinaryBytes(b"%PDF-1.4 old")
        invoice.invalidate_recordset(["invoice_pdf_report_id"])
        old_pdf = invoice.invoice_pdf_report_id
        self.assertTrue(old_pdf)
        wizard = self._wizard(invoice)
        self._wline(wizard, self.product_a).name = "Camera bullet OC 123"
        wizard.action_confirm()
        invoice.invalidate_recordset(["invoice_pdf_report_id", "invoice_pdf_report_file"])
        self.assertFalse(invoice.invoice_pdf_report_id, "Next send/download regenerates the PDF")
        self.assertTrue(old_pdf.exists(), "The PDF already sent is kept")
        self.assertFalse(old_pdf.res_field)

    def test_allowed_with_lock_date(self):
        invoice = self._invoice()
        invoice.company_id.fiscalyear_lock_date = fields.Date.from_string("2026-01-31")
        wizard = self._wizard(invoice)
        self._wline(wizard, self.product_a).name = "Camera bullet OC 123"
        wizard.action_confirm()
        self.assertEqual(self._line(invoice, self.product_a).label, f"{self.label_a}\nCamera bullet OC 123")

    def test_credit_note(self):
        refund = self._invoice(move_type="out_refund")
        wizard = self._wizard(refund)
        self._wline(wizard, self.product_a).name = "Returned camera"
        wizard.action_confirm()
        self.assertEqual(self._line(refund, self.product_a).label, f"{self.label_a}\nReturned camera")

    def test_empty_free_text_rejected(self):
        invoice = self._invoice()
        wizard = self._wizard(invoice)
        self._wline(wizard, name="Free text line").name = "  "
        with self.assertRaises(UserError):
            wizard.action_confirm()

    def test_not_allowed(self):
        with self.assertRaises(UserError):
            self._invoice(post=False).action_open_line_description_edit()
        with self.assertRaises(UserError):
            self._invoice(move_type="in_invoice").action_open_line_description_edit()
        invoice = self._invoice()
        invoice.inalterable_hash = "dummy"
        with self.assertRaises(UserError):
            invoice.action_open_line_description_edit()

    def test_reset_to_draft_after_open(self):
        invoice = self._invoice()
        wizard = self._wizard(invoice)
        invoice.button_draft()
        self._wline(wizard, self.product_a).name = "Camera bullet OC 123"
        with self.assertRaises(UserError):
            wizard.action_confirm()
