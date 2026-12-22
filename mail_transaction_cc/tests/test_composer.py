from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingHttpCommon
from odoo.addons.mail.tests.common import MockEmail
from odoo.tests import new_test_user, tagged

# Send a message from the chatter: the copies of the rule are proposed, a
# "@user" mention becomes an email, and the message is sent.
CODE = """
(async () => {
    const waitFor = async (what, find) => {
        for (let i = 0; i < 100; i++) {
            const found = find();
            if (found) { return found; }
            await new Promise((resolve) => setTimeout(resolve, 100));
        }
        throw new Error("Timeout waiting for " + what);
    };
    const type = (input, value) => {
        input.focus();
        input.value = value;
        input.dispatchEvent(new InputEvent("input", { bubbles: true }));
    };
    (await waitFor("the button", () => document.querySelector(".o-mail-Chatter-sendMessage:not([disabled])"))).click();
    await waitFor("the Cc of the rule", () => {
        const input = document.querySelector(".o-mail-TransactionCc input");
        return input && input.value === "all@test.example.com";
    });
    if ([...document.querySelectorAll(".o-mail-Composer button")].some((el) => el.textContent.trim() === "Cc")) {
        throw new Error("Odoo's own Cc button must be hidden");
    }
    const bcc = document.querySelector(".o-mail-TransactionBcc input");
    type(bcc, "@mtcc_hidden");
    bcc.dispatchEvent(new Event("change", { bubbles: true }));
    bcc.blur();
    await waitFor("the mention", () =>
        document.querySelector(".o-mail-TransactionBcc input").value.includes("hidden@test.example.com"));
    type(document.querySelector("textarea.o-mail-Composer-input"), "Hello from the chatter");
    (await waitFor("the send button", () => document.querySelector(".o-mail-Composer-send:not([disabled])"))).click();
    await waitFor("the message", () =>
        [...document.querySelectorAll(".o-mail-Message-body")].some((el) => el.textContent.includes("Hello from the chatter")));
    console.log("test successful");
})();
"""


@tagged("post_install", "-at_install")
class TestTransactionCcComposer(AccountTestInvoicingHttpCommon, MockEmail):

    def test_send_message_with_copies(self):
        company = self.env.company
        user = new_test_user(
            self.env, login="mtcc_sender", groups="base.group_user,account.group_account_invoice",
            company_id=company.id, company_ids=[Command.set(company.ids)])
        new_test_user(self.env, login="mtcc_hidden", email="hidden@test.example.com", groups="base.group_user")
        # A dark system theme makes Odoo Enterprise reload the page once.
        if "color_scheme" in user._fields:
            self.env["res.users.settings"]._find_or_create_for_user(user).color_scheme = "light"
        customer = self.env["res.partner"].create({"name": "Customer", "email": "customer@test.example.com"})
        invoice = self.init_invoice("out_invoice", partner=customer, amounts=[100], post=True)
        self.env["mail.transaction.cc.rule"].create({
            "name": "Test rule", "company_id": company.id, "scope": "all", "cc_emails": "all@test.example.com",
            "type_id": self.env.ref("mail_transaction_cc.type_customer_invoice").id,
        })
        with self.mock_mail_gateway():
            self.browser_js(
                f"/odoo/action-account.action_move_out_invoice_type/{invoice.id}", CODE, login="mtcc_sender")
        message = invoice.message_ids.filtered(lambda m: "Hello from the chatter" in (m.body or ""))
        self.assertEqual(len(message), 1)
        self.assertIn(customer, message.partner_ids)
        sent = [mail for mail in self.emails if "customer@test.example.com" in mail["smtp_to_list"]]
        self.assertEqual(len(sent), 1)
        self.assertIn("all@test.example.com", sent[0]["msg_cc"])
        self.assertIn("hidden@test.example.com", sent[0]["smtp_to_list"])
        self.assertNotIn("hidden@test.example.com", sent[0]["msg_cc"])
