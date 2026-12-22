from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingHttpCommon
from odoo.tests import new_test_user, tagged

WAIT = """
const waitFor = async (what, find) => {
    for (let i = 0; i < 100; i++) {
        const found = find();
        if (found) { return found; }
        await new Promise((resolve) => setTimeout(resolve, 100));
    }
    throw new Error("Timeout waiting for " + what);
};
"""
# The badge has the name and color of the classification; removing it brings
# back the selector.
FORM = """
(async () => {
    %s
    const field = ".o_field_widget[name=classification_id]";
    const badge = await waitFor("the badge", () => document.querySelector(field + " .o_tag"));
    if (badge.textContent.trim() !== "Internal" || !badge.classList.contains("o_tag_color_4")) {
        throw new Error("Wrong badge: " + badge.outerHTML);
    }
    document.querySelector(field + " .o_delete").click();
    await waitFor("the selector", () => document.querySelector(field + " input"));
    document.querySelector(".o_form_button_cancel").click();
    await waitFor("the discarded change", () => document.querySelector(field + " .o_tag"));
    console.log("test successful");
})();
""" % WAIT
LIST = """
(async () => {
    %s
    const badge = await waitFor("the badge", () =>
        document.querySelector(".o_data_row [name=classification_id] .o_tag"));
    if (badge.textContent.trim() !== "Internal") {
        throw new Error("Wrong badge: " + badge.outerHTML);
    }
    console.log("test successful");
})();
""" % WAIT


@tagged("post_install", "-at_install")
class TestClassificationBadge(AccountTestInvoicingHttpCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_billing = new_test_user(
            cls.env, login="classification_user", groups="base.group_user,account.group_account_invoice",
            company_id=cls.env.company.id, company_ids=[Command.set(cls.env.company.ids)])
        cls.invoice = cls.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": cls.partner_a.id,
            "classification_id": cls.env["account.move.classification"].create({"name": "Internal", "color": 4}).id,
            "invoice_line_ids": [Command.create({"name": "Line", "quantity": 1, "price_unit": 100})],
        })
        # A dark system theme makes Odoo Enterprise reload the page once.
        if "color_scheme" in cls.user_billing._fields:
            cls.env["res.users.settings"]._find_or_create_for_user(cls.user_billing).color_scheme = "light"

    def test_form_badge(self):
        self.browser_js(
            f"/odoo/action-account.action_move_out_invoice_type/{self.invoice.id}", FORM, login="classification_user")

    def test_list_badge(self):
        self.browser_js("/odoo/action-account.action_move_out_invoice_type", LIST, login="classification_user")
