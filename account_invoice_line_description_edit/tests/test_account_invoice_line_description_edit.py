import base64

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestAccountInvoiceLineDescriptionEdit(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref("analytic.group_analytic_accounting")
        plan = cls.env["account.analytic.plan"].create({"name": "Test plan"})
        cls.analytic = cls.env["account.analytic.account"].create({"name": "Tower", "plan_id": plan.id})

    def _invoice(self, move_type="out_invoice", post=True):
        move = self.env["account.move"].create({
            "move_type": move_type,
            "partner_id": self.partner_a.id,
            "invoice_date": "2026-01-10",
            "invoice_line_ids": [
                Command.create({"display_type": "line_section", "name": "Section A"}),
                Command.create({
                    "product_id": self.product_a.id,
                    "name": "Camera bullet",
                    "quantity": 2,
                    "price_unit": 100,
                    "analytic_distribution": {str(self.analytic.id): 100},
                }),
                Command.create({
                    "product_id": self.product_b.id,
                    "name": "Camera fisheye",
                    "quantity": 1,
                    "price_unit": 50,
                }),
                Command.create({"display_type": "line_note", "name": "A note"}),
            ],
        })
        if post:
            move.action_post()
        return move

    def _wizard(self, move):
        action = move.action_open_line_description_edit()
        return self.env[action["res_model"]].browse(action["res_id"])

    def _set_name(self, wizard, old_name, new_name):
        wizard.line_ids.filtered(lambda line: line.move_line_id.name == old_name).name = new_name

    def test_edit_description_only(self):
        invoice = self._invoice()
        amounts = (invoice.amount_untaxed, invoice.amount_tax, invoice.amount_total)
        balances = invoice.line_ids.sorted("id").mapped("balance")
        wizard = self._wizard(invoice)
        self.assertEqual(len(wizard.line_ids), 4, "Sections, notes and product lines are offered")
        self._set_name(wizard, "Camera fisheye", "Camera fisheye\nOC 4700040839 / ID 21753")
        wizard.action_confirm()

        line = invoice.invoice_line_ids.filtered(lambda line: line.product_id == self.product_b)
        self.assertEqual(line.name, "Camera fisheye\nOC 4700040839 / ID 21753")
        self.assertEqual(invoice.state, "posted")
        self.assertEqual((invoice.amount_untaxed, invoice.amount_tax, invoice.amount_total), amounts)
        self.assertEqual(invoice.line_ids.sorted("id").mapped("balance"), balances)
        other = invoice.invoice_line_ids.filtered(lambda line: line.product_id == self.product_a)
        self.assertEqual(other.name, "Camera bullet", "Unchanged lines are not touched")
        body = invoice.message_ids[:1].body
        self.assertIn("Camera fisheye", body)
        self.assertIn("OC 4700040839", body)

    def test_edit_section_and_note(self):
        invoice = self._invoice()
        wizard = self._wizard(invoice)
        self._set_name(wizard, "Section A", "Section B")
        self._set_name(wizard, "A note", "Another note")
        wizard.action_confirm()
        self.assertIn("Section B", invoice.invoice_line_ids.mapped("name"))
        self.assertIn("Another note", invoice.invoice_line_ids.mapped("name"))

    def test_no_change_no_message(self):
        invoice = self._invoice()
        message_count = len(invoice.message_ids)
        self._wizard(invoice).action_confirm()
        self.assertEqual(len(invoice.message_ids), message_count)

    def test_analytic_lines_follow(self):
        invoice = self._invoice()
        line = invoice.invoice_line_ids.filtered(lambda line: line.product_id == self.product_a)
        self.assertTrue(line.analytic_line_ids)
        wizard = self._wizard(invoice)
        self._set_name(wizard, "Camera bullet", "Camera bullet OC 123")
        wizard.action_confirm()
        self.assertEqual(set(line.analytic_line_ids.mapped("name")), {"Camera bullet OC 123"})

    def test_pdf_is_detached(self):
        invoice = self._invoice()
        invoice.invoice_pdf_report_file = base64.b64encode(b"%PDF-1.4 old")
        invoice.invalidate_recordset(["invoice_pdf_report_id"])
        old_pdf = invoice.invoice_pdf_report_id
        self.assertTrue(old_pdf)
        wizard = self._wizard(invoice)
        self._set_name(wizard, "Camera bullet", "Camera bullet OC 123")
        wizard.action_confirm()
        invoice.invalidate_recordset(["invoice_pdf_report_id", "invoice_pdf_report_file"])
        self.assertFalse(invoice.invoice_pdf_report_id, "Next send/download regenerates the PDF")
        self.assertTrue(old_pdf.exists(), "The PDF already sent is kept")
        self.assertFalse(old_pdf.res_field)

    def test_allowed_with_lock_date(self):
        invoice = self._invoice()
        invoice.company_id.fiscalyear_lock_date = fields.Date.from_string("2026-01-31")
        wizard = self._wizard(invoice)
        self._set_name(wizard, "Camera bullet", "Camera bullet OC 123")
        wizard.action_confirm()
        self.assertIn("Camera bullet OC 123", invoice.invoice_line_ids.mapped("name"))

    def test_credit_note(self):
        refund = self._invoice(move_type="out_refund")
        wizard = self._wizard(refund)
        self._set_name(wizard, "Camera bullet", "Returned camera")
        wizard.action_confirm()
        self.assertIn("Returned camera", refund.invoice_line_ids.mapped("name"))

    def test_empty_description_rejected(self):
        invoice = self._invoice()
        wizard = self._wizard(invoice)
        self._set_name(wizard, "Camera bullet", "  ")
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
        self._set_name(wizard, "Camera bullet", "Camera bullet OC 123")
        with self.assertRaises(UserError):
            wizard.action_confirm()
