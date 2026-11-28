from odoo import api, fields, models


class SaleAdvancePaymentInv(models.TransientModel):
    _inherit = "sale.advance.payment.inv"

    l10n_ar_arca_status_alert = fields.Selection(
        selection=[("warning", "Warning"), ("danger", "Danger")],
        string="ARCA status alert",
        compute="_compute_l10n_ar_arca_status_alert",
    )
    l10n_ar_arca_status_title = fields.Char(
        string="ARCA status alert title",
        compute="_compute_l10n_ar_arca_status_alert",
    )
    l10n_ar_arca_status_message = fields.Char(
        string="ARCA status alert message",
        compute="_compute_l10n_ar_arca_status_alert",
    )

    def _l10n_ar_arca_status_get_journal(self, order):
        """The journal the invoice of ``order`` will be created in: the
        order's own one, else the first sales journal (what sale does)."""
        if order.journal_id:
            return order.journal_id
        return self.env["account.journal"].search(
            [*self.env["account.journal"]._check_company_domain(order.company_id), ("type", "=", "sale")],
            limit=1,
        )

    @api.depends("sale_order_ids")
    def _compute_l10n_ar_arca_status_alert(self):
        status_model = self.env["arca.service.status"]
        for wizard in self:
            journals = self.env["account.journal"]
            for order in wizard.sale_order_ids:
                journals |= wizard._l10n_ar_arca_status_get_journal(order)
            journal_statuses = [status_model._get_journal_status(journal) for journal in journals]
            journal_statuses = [status for status in journal_statuses if status]
            texts = False
            if journal_statuses:
                worst = max(
                    journal_statuses,
                    key=lambda status: {"ok": 0, "unknown": 1, "degraded": 2, "down": 3}[status["state"]],
                )
                texts = status_model._get_alert_texts(worst, "wizard")
            wizard.l10n_ar_arca_status_alert = texts and texts[0]
            wizard.l10n_ar_arca_status_title = texts and texts[1]
            wizard.l10n_ar_arca_status_message = texts and texts[2]
