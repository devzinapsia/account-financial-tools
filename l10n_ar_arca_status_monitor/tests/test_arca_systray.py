from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.l10n_ar_arca_status_monitor.models.arca_service_status import PARAM_PREFIX

# Open the indicator, ask for a check, then go to the incident history.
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
    (await waitFor("the indicator", () => document.querySelector(".o_arca_status_systray .o_arca_status_pill_down"))).click();
    const panel = await waitFor("the panel", () => document.querySelector(".o_arca_status_panel"));
    if (!panel.textContent.includes("Electronic invoice (WSFE)") || !panel.querySelector(".alert-danger")) {
        throw new Error("Wrong panel: " + panel.textContent);
    }
    panel.querySelector("button").click();
    await waitFor("the check to start", () => panel.querySelector("button:disabled"));
    panel.querySelector("a").click();
    await waitFor("the history", () => document.querySelector(".o_list_view .o_data_row"));
    console.log("test successful");
})();
"""


@tagged("post_install", "-at_install")
class TestArcaSystray(HttpCase):
    def test_systray(self):
        company = self.env["res.company"].create({
            "name": "ARCA systray company",
            "country_id": self.env.ref("base.ar").id,
            "l10n_ar_afip_ws_environment": "production",
        })
        user = new_test_user(
            self.env, login="arca_systray", groups="base.group_user,account.group_account_manager",
            company_id=company.id, company_ids=[Command.set(company.ids)],
        )
        # A dark system theme makes Odoo Enterprise reload the page once.
        if "color_scheme" in user._fields:
            self.env["res.users.settings"]._find_or_create_for_user(user).color_scheme = "light"
        self.env["ir.config_parameter"].sudo().set_bool(PARAM_PREFIX + "enabled", True)
        self.env["arca.service.status"].search([]).in_use = False
        status = self.env["arca.service.status"]._get_or_create_status("wsfe", "production")
        status.in_use = True
        no_response = {"responded": False, "error": "timed out"}
        status._apply_probe_result(no_response, "cron")
        status._apply_probe_result(no_response, "cron")
        self.assertEqual(status.state, "down")
        self.browser_js("/odoo", CODE, login="arca_systray")
        self.assertTrue(self.env["arca.service.status"]._is_manual_check_pending())
