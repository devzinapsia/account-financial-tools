from odoo.exceptions import ValidationError
from odoo.tests import new_test_user, tagged
from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestAccountMoveClassification(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))

        cls.classification_a = cls.env["account.move.classification"].create(
            {"name": "Internal", "color": 1}
        )
        cls.classification_b = cls.env["account.move.classification"].create(
            {"name": "External", "color": 3}
        )

    def test_views_load(self):
        """The views of the module and the ones it extends load."""
        for view_type in ("list", "form", "search"):
            with self.subTest(view_type=view_type):
                self.assertTrue(self.env["account.move.classification"].get_view(view_type=view_type)["arch"])
        for xmlid, view_type in (
            ("view_move_form", "form"), ("view_invoice_tree", "list"),
            ("view_account_move_filter", "search"), ("view_account_invoice_filter", "search"),
        ):
            with self.subTest(view=xmlid):
                arch = self.env["account.move"].get_view(self.env.ref(f"account.{xmlid}").id, view_type)["arch"]
                self.assertIn('name="classification_id"', arch)

    def test_access_rights(self):
        """Billing users read, accounting managers edit, only in their companies."""
        other = self.env["account.move.classification"].sudo().create({
            "name": "Other company", "company_id": self.env["res.company"].sudo().create({"name": "Other"}).id})
        shared = self.env["account.move.classification"].create({"name": "Shared", "company_id": False})
        for login, group, operations in (
            ("amc_billing", "account.group_account_invoice", {"read"}),
            ("amc_manager", "account.group_account_manager", {"read", "write", "create", "unlink"}),
        ):
            user = new_test_user(self.env, login=login, groups=group, company_id=self.env.company.id,
                                 company_ids=[(6, 0, self.env.company.ids)])
            for operation in ("read", "write", "unlink"):
                with self.subTest(group=group, operation=operation):
                    self.assertEqual(shared.with_user(user).has_access(operation), operation in operations)
                    self.assertFalse(other.with_user(user).has_access(operation))
            self.assertEqual(shared.with_user(user).browse().has_access("create"), "create" in operations)

    def _make_out_invoice(self):
        return self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner_a.id,
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "Test line",
                            "quantity": 1,
                            "price_unit": 100,
                        },
                    )
                ],
            }
        )

    def _make_in_invoice(self):
        return self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.partner_a.id,
                "invoice_date": "2026-01-01",
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "Test line",
                            "quantity": 1,
                            "price_unit": 50,
                        },
                    )
                ],
            }
        )

    def test_assign_classification_to_out_invoice(self):
        """Classification can be assigned to a customer invoice."""
        invoice = self._make_out_invoice()
        invoice.classification_id = self.classification_a
        self.assertEqual(invoice.classification_id, self.classification_a)

    def test_assign_classification_to_in_invoice(self):
        """Classification can be assigned to a vendor bill."""
        bill = self._make_in_invoice()
        bill.classification_id = self.classification_b
        self.assertEqual(bill.classification_id, self.classification_b)

    def test_classification_not_required(self):
        """Classification field is optional — invoice saves fine without it."""
        invoice = self._make_out_invoice()
        self.assertFalse(invoice.classification_id)
        # Should not raise
        invoice.action_post()

    def test_unique_name_per_company(self):
        """Two classifications with the same name in the same company should fail."""
        with self.assertRaises(ValidationError):
            self.env["account.move.classification"].create(
                {"name": "Internal", "color": 5}
            )

    def test_unique_name_different_companies(self):
        """Same name is allowed if it belongs to different companies."""
        company2 = self.env["res.company"].create({"name": "Company B"})
        # Should not raise
        self.env["account.move.classification"].create(
            {"name": "Internal", "color": 2, "company_id": company2.id}
        )

    def test_search_by_classification_id(self):
        """account.move records can be searched by classification_id."""
        invoice = self._make_out_invoice()
        invoice.classification_id = self.classification_a

        result = self.env["account.move"].search(
            [("classification_id", "=", self.classification_a.id)]
        )
        self.assertIn(invoice, result)

        result_none = self.env["account.move"].search(
            [("classification_id", "=", self.classification_b.id)]
        )
        self.assertNotIn(invoice, result_none)
