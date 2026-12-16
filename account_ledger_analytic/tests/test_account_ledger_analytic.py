from odoo import Command
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestAccountLedgerAnalytic(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.env.user.group_ids |= cls.env.ref("analytic.group_analytic_accounting")
        Plan = cls.env["account.analytic.plan"]
        Account = cls.env["account.analytic.account"]
        cls.project_plan = Plan.create({"name": "Test projects"})
        cls.env["ir.config_parameter"].sudo().set_param("analytic.project_plan", cls.project_plan.id)
        cls.cost_plan = Plan.create({"name": "Test cost centers"})
        cls.proj_a = Account.create({"name": "Tower", "code": "125", "plan_id": cls.project_plan.id})
        cls.proj_b = Account.create({"name": "Airport", "code": "101", "plan_id": cls.project_plan.id})
        cls.cc_x = Account.create({"name": "Security", "code": "100", "plan_id": cls.cost_plan.id})
        cls.cc_y = Account.create({"name": "Technical", "code": "200", "plan_id": cls.cost_plan.id})

    def _bill(self, lines, move_type="in_invoice", post=True):
        bill = self.env["account.move"].create({
            "move_type": move_type,
            "partner_id": self.partner_a.id,
            "invoice_date": "2026-01-01",
            "invoice_line_ids": [
                Command.create({
                    "name": "Line",
                    "quantity": 1,
                    "price_unit": price,
                    "tax_ids": [Command.clear()],
                    "analytic_distribution": distribution,
                })
                for price, distribution in lines
            ],
        })
        if post:
            bill.action_post()
        return bill

    def _payable(self, move):
        return move.line_ids.filtered(lambda l: l.account_id.account_type == "liability_payable")

    def test_single_project_shows_name_only(self):
        bill = self._bill([(100, {f"{self.proj_a.id},{self.cc_x.id}": 100})])
        payable = self._payable(bill)
        self.assertEqual(payable.ledger_project_analytic, "125 Tower")
        self.assertEqual(payable.ledger_other_analytic, "100 Security")

    def test_split_shows_percentages_by_amount(self):
        """Two lines 300 / 100: the share is weighted by amount, per plan."""
        bill = self._bill([
            (300, {str(self.proj_a.id): 100, str(self.cc_x.id): 100}),
            (100, {str(self.proj_b.id): 100, str(self.cc_x.id): 50, str(self.cc_y.id): 50}),
        ])
        payable = self._payable(bill)
        self.assertEqual(payable.ledger_project_analytic, "125 Tower (75%) | 101 Airport (25%)")
        self.assertEqual(payable.ledger_other_analytic, "100 Security (88%) | 200 Technical (13%)")

    def test_only_ledger_lines_get_values(self):
        bill = self._bill([(100, {str(self.proj_a.id): 100})])
        expense = bill.invoice_line_ids
        self.assertFalse(expense.ledger_project_analytic)
        self.assertFalse(expense.ledger_other_analytic)

    def test_no_analytic(self):
        bill = self._bill([(100, False)])
        payable = self._payable(bill)
        self.assertFalse(payable.ledger_project_analytic)
        self.assertFalse(payable.ledger_other_analytic)

    def test_recomputed_when_distribution_changes_on_posted_bill(self):
        bill = self._bill([(100, {str(self.proj_a.id): 100})])
        bill.invoice_line_ids.analytic_distribution = {str(self.proj_b.id): 100}
        self.assertEqual(self._payable(bill).ledger_project_analytic, "101 Airport")

    def test_customer_invoice(self):
        invoice = self._bill([(100, {str(self.proj_b.id): 100})], move_type="out_invoice")
        receivable = invoice.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable")
        self.assertEqual(receivable.ledger_project_analytic, "101 Airport")

    def test_search_by_project_and_other_analytic(self):
        bill_a = self._bill([(100, {str(self.proj_a.id): 100, str(self.cc_x.id): 100})])
        bill_b = self._bill([(100, {str(self.proj_b.id): 100, str(self.cc_y.id): 100})])
        ledger = [("account_type", "=", "liability_payable"), ("move_id", "in", (bill_a + bill_b).ids)]
        Line = self.env["account.move.line"]
        self.assertEqual(Line.search(ledger + [("ledger_project_ids", "ilike", "Tower")]), self._payable(bill_a))
        self.assertEqual(Line.search(ledger + [("ledger_project_ids", "in", self.proj_b.ids)]), self._payable(bill_b))
        self.assertEqual(Line.search(ledger + [("ledger_other_analytic_ids", "ilike", "Technical")]), self._payable(bill_b))
        # the plan is respected: a cost center name does not match the project search
        self.assertFalse(Line.search(ledger + [("ledger_project_ids", "ilike", "Security")]))
        self.assertEqual(Line.search(ledger + [("ledger_project_ids", "not ilike", "Tower")]), self._payable(bill_b))
        self.assertEqual(Line.search(ledger + [("ledger_project_ids", "!=", False)]), self._payable(bill_a + bill_b))

    def test_relational_fields(self):
        bill = self._bill([(100, {f"{self.proj_a.id},{self.cc_x.id}": 100})])
        payable = self._payable(bill)
        self.assertEqual(payable.ledger_project_ids, self.proj_a)
        self.assertEqual(payable.ledger_other_analytic_ids, self.cc_x)
