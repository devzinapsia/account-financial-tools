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

    # ------------------------------------------------------------------
    # Income/expense accounts
    # ------------------------------------------------------------------

    def _pl_account(self, code, name, account_type="expense"):
        return self.env["account.account"].create({
            "code": code,
            "name": name,
            "account_type": account_type,
        })

    def _bill_accounts(self, lines, move_type="in_invoice", tax=False):
        bill = self.env["account.move"].create({
            "move_type": move_type,
            "partner_id": self.partner_a.id,
            "invoice_date": "2026-01-01",
            "invoice_line_ids": [
                Command.create({
                    "name": "Line",
                    "quantity": 1,
                    "price_unit": price,
                    "account_id": account.id,
                    "tax_ids": [Command.set(tax.ids)] if tax else [Command.clear()],
                })
                for price, account in lines
            ],
        })
        bill.action_post()
        return bill

    def test_pl_accounts_largest_first_without_taxes(self):
        fuel = self._pl_account("511010", "Fuel")
        tolls = self._pl_account("511020", "Tolls")
        bill = self._bill_accounts(
            [(100, tolls), (300, fuel), (50, tolls)],
            tax=self.company_data["default_tax_purchase"],
        )
        payable = self._payable(bill)
        self.assertEqual(payable.ledger_pl_accounts, "511010 Fuel | 511020 Tolls")
        self.assertEqual(payable.ledger_pl_account_ids, fuel + tolls)
        self.assertFalse(bill.invoice_line_ids.mapped("ledger_pl_accounts")[0])

    def test_pl_accounts_ignore_balance_sheet_lines(self):
        fuel = self._pl_account("511010", "Fuel")
        card = self._pl_account("211012", "Credit card", account_type="liability_current")
        bill = self._bill_accounts([(100, fuel), (200, card)])
        self.assertEqual(self._payable(bill).ledger_pl_accounts, "511010 Fuel")
        only_card = self._bill_accounts([(200, card)])
        self.assertFalse(self._payable(only_card).ledger_pl_accounts)

    def test_pl_accounts_customer_invoice_and_recompute(self):
        services = self._pl_account("411020", "Services", account_type="income")
        other = self._pl_account("411030", "Other sales", account_type="income")
        invoice = self._bill_accounts([(100, services)], move_type="out_invoice")
        receivable = invoice.line_ids.filtered(
            lambda l: l.account_id.account_type == "asset_receivable")
        self.assertEqual(receivable.ledger_pl_accounts, "411020 Services")
        invoice.button_draft()
        invoice.invoice_line_ids.account_id = other
        self.assertEqual(receivable.ledger_pl_accounts, "411030 Other sales")

    def test_search_by_pl_account(self):
        fuel = self._pl_account("511010", "Fuel")
        tolls = self._pl_account("511020", "Tolls")
        card = self._pl_account("211012", "Fuel card", account_type="liability_current")
        bill_a = self._bill_accounts([(100, fuel)])
        bill_b = self._bill_accounts([(100, tolls), (100, card)])
        ledger = [("account_type", "=", "liability_payable"), ("move_id", "in", (bill_a + bill_b).ids)]
        Line = self.env["account.move.line"]
        self.assertEqual(Line.search(ledger + [("ledger_pl_account_ids", "ilike", "Fuel")]), self._payable(bill_a))
        self.assertEqual(Line.search(ledger + [("ledger_pl_account_ids", "ilike", "51102")]), self._payable(bill_b))
        self.assertEqual(Line.search(ledger + [("ledger_pl_account_ids", "in", tolls.ids)]), self._payable(bill_b))
        self.assertEqual(Line.search(ledger + [("ledger_pl_account_ids", "not ilike", "Fuel")]), self._payable(bill_b))
