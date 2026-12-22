import json
from unittest.mock import patch

from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingHttpCommon
from odoo.tests import new_test_user, tagged
from odoo.tools import BinaryBytes, mute_logger

HELPERS = """
const waitFor = async (what, find) => {
    for (let i = 0; i < 100; i++) {
        const found = find();
        if (found) { return found; }
        await new Promise((resolve) => setTimeout(resolve, 100));
    }
    throw new Error("Timeout waiting for " + what + ". On screen: " + document.body.innerText.slice(0, 1500));
};
const byText = (selector, text) =>
    [...document.querySelectorAll(selector)].find((el) => el.textContent.trim() === text);
const services = () => odoo.__WOWL_DEBUG__.root.env.services;
"""

RECONCILE = """
(async () => {
    %s
    await waitFor("the statement line", () => document.querySelector("div[name='bank_statement_line']"));
    (await waitFor("the cog menu", () => document.querySelector(".o_cp_action_menus button"))).click();
    (await waitFor("the menu entry", () => byText(".o-dropdown-item", "Reconcile by date and amount"))).click();
    await waitFor("the notification", () =>
        [...document.querySelectorAll(".o_notification")].some((el) => el.textContent.includes("Line(s) reconciled automatically: 1")));
    // The screen refreshes by itself: the line reconciled without contact is left to review.
    await waitFor("the refreshed line", () => byText("div[name='bank_statement_line'] button", "Review"));
    const openMenu = async () => {
        const line = await waitFor("the pending line", () =>
            [...document.querySelectorAll("div[name='bank_statement_line']")].find((el) => el.querySelector(".set-partner-btn")));
        line.querySelector(".activity-container button").click();
    };
    // A main button or an entry of the menu, depending on what there is to match.
    if (!document.querySelector(".reconcile-btn")) { await openMenu(); }
    (await waitFor("Reconcile", () =>
        document.querySelector(".reconcile-btn") || byText(".o-dropdown-item", "Reconcile"))).click();
    await waitFor("the journal filter", () =>
        [...document.querySelectorAll(".modal .o_facet_value")].some((el) => el.textContent.includes("Bank")));
    document.querySelector(".modal .btn-close").click();
    await waitFor("the dialog to close", () => !document.querySelector(".modal"));
    await openMenu();
    (await waitFor("Create Bill", () => byText(".o-dropdown-item", "Create Bill"))).click();
    await waitFor("the bill", () => document.querySelector(".o_form_view [name='invoice_date']"));
    console.log("test successful");
})();
"""

IMPORT = """
(async () => {
    %s
    await waitFor("the web client", () => document.querySelector(".o_action_manager > *"));
    services().action.doAction(%s);
    const label = await waitFor("the duplicates option", () =>
        byText(".o_import_data_sidepanel label", "Import even if rows look like duplicates"));
    const checkbox = label.closest(".o-checkbox").querySelector("input");
    if (checkbox.checked) { throw new Error("The option must start unchecked"); }
    (await waitFor("the test button", () => byText(".o_control_panel button", "Test"))).click();
    await waitFor("the duplicates warning", () =>
        [...document.querySelectorAll(".o_notification")].some((el) => el.textContent.includes("1 row(s) will not be imported")));
    checkbox.click();
    await waitFor("the option to be checked", () => checkbox.checked);
    (await waitFor("the import button", () => byText(".o_control_panel button", "Import"))).click();
    await waitFor("the imported lines", () => document.querySelector("div[name='bank_statement_line']"));
    console.log("test successful");
})();
"""

DELETE = """
(async () => {
    %s
    (await waitFor("the checkbox", () => document.querySelector(".o_data_row .o_list_record_selector input"))).click();
    (await waitFor("the actions", () =>
        [...document.querySelectorAll(".o_cp_action_menus button")].find((el) => el.textContent.includes("Actions")))).click();
    (await waitFor("Delete", () => byText(".o-dropdown-item", "Delete"))).click();
    (await waitFor("the confirmation", () => byText(".modal button", "Delete"))).click();
    (await waitFor("the warning", () => byText(".modal button", "Continue"))).click();
    const confirm = await waitFor("the wizard", () => byText(".modal button", "Delete anyway"));
    // The wizard reloads the page once the statement is deleted.
    window.addEventListener("beforeunload", () => console.log("test successful"));
    confirm.click();
})();
"""


@tagged("post_install", "-at_install")
class TestScreens(AccountTestInvoicingHttpCommon):
    """The changes this module makes to Odoo's own screens."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bank_journal = cls.company_data['default_journal_bank']
        cls.env.company.bank_statement_auto_reconcile_outstanding_only = False
        cls.accountant = new_test_user(
            cls.env, login='bank_accountant', groups='base.group_user,account.group_account_user,account.group_account_manager',
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])
        # A dark system theme makes Odoo Enterprise reload the page once.
        if 'color_scheme' in cls.accountant._fields:
            cls.env['res.users.settings']._find_or_create_for_user(cls.accountant).color_scheme = 'light'

    def _statement(self, *lines):
        return self.env['account.bank.statement'].create({
            'name': 'Screen statement',
            'journal_id': self.bank_journal.id,
            'line_ids': [Command.create({
                'date': date, 'payment_ref': 'Line %s' % amount, 'amount': amount, 'journal_id': self.bank_journal.id,
            }) for date, amount in lines],
        })

    def _invoice(self, amount, date):
        return self._create_invoice_one_line(
            partner_id=self.partner_a.id, price_unit=amount, invoice_date=date, date=date, tax_ids=[], post=True)

    def test_reconciliation_screen(self):
        self._invoice(100.0, '2026-01-01')
        self._statement(('2026-01-01', 100.0), ('2026-01-02', -70.0))
        self.browser_js(
            '/odoo/%s/action-account_accountant.action_bank_statement_line_transactions_kanban' % self.bank_journal.id,
            RECONCILE % HELPERS, login='bank_accountant')
        bill = self.env['account.move'].search([('move_type', '=', 'in_invoice')], order='id desc', limit=1)
        self.assertEqual(str(bill.invoice_date), '2026-01-02')

    def test_import_screen(self):
        self._statement(('2026-01-01', 100.0))
        attachment = self.env['ir.attachment'].with_user(self.accountant).create({
            'name': 'statement.csv', 'mimetype': 'text/csv',
            'raw': BinaryBytes(b"Date,Amount,Label\n2026-01-01,100.0,One\n2026-01-02,50.0,Two\n"),
        })
        action = self.bank_journal.with_user(self.accountant)._import_bank_statement(attachment)
        self.browser_js('/odoo', IMPORT % (HELPERS, json.dumps(action)), login='bank_accountant')
        lines = self.env['account.bank.statement.line'].search([('journal_id', '=', self.bank_journal.id)])
        self.assertEqual(sorted(lines.mapped('amount')), [50.0, 100.0, 100.0])

    def test_delete_reconciled_statement(self):
        self._delete_reconciled_statement()

    def test_delete_reconciled_statement_from_account_tree_list(self):
        """A statement list customized to use the list of journal entries
        must not check the sequence of unrelated entries."""
        self.env.ref('account.view_bank_statement_tree').arch_db = self.env.ref(
            'account.view_bank_statement_tree').arch_db.replace('<list ', '<list js_class="account_tree" ', 1)
        with patch.object(type(self.env['account.move']), 'check_move_sequence_chain') as check:
            self._delete_reconciled_statement()
        check.assert_not_called()

    def _delete_reconciled_statement(self):
        invoice = self._invoice(100.0, '2026-01-01')
        statement = self._statement(('2026-01-01', 100.0))
        receivable = invoice.line_ids.filtered(lambda line: line.account_type == 'asset_receivable')
        statement.line_ids.set_line_bank_statement_line(receivable.ids)
        self.assertTrue(receivable.reconciled)
        # Odoo logs as an error the warning that opens the wizard
        with mute_logger('odoo.http'):
            self.browser_js('/odoo/action-account.action_bank_statement_tree', DELETE % HELPERS, login='bank_accountant')
        self.assertFalse(statement.exists())
        self.assertFalse(receivable.reconciled)
