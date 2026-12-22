from odoo import api, fields, models

from .arca_service_status import RecordingClient, is_infrastructure_error


class AccountMove(models.Model):
    _inherit = "account.move"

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

    @api.depends("journal_id", "move_type", "state")
    def _compute_l10n_ar_arca_status_alert(self):
        status_model = self.env["arca.service.status"]
        journal_statuses = {}
        for move in self:
            texts = False
            journal = move.journal_id
            if move.state == "draft" and move.move_type in ("out_invoice", "out_refund") and journal.l10n_ar_afip_ws:
                if journal.id not in journal_statuses:
                    journal_statuses[journal.id] = status_model._get_journal_status(journal)
                texts = status_model._get_alert_texts(journal_statuses[journal.id], "invoice")
            move.l10n_ar_arca_status_alert = texts and texts[0]
            move.l10n_ar_arca_status_title = texts and texts[1]
            move.l10n_ar_arca_status_message = texts and texts[2]

    def _l10n_ar_arca_status_targets(self):
        """(service, environment) pairs this batch of moves talks to ARCA
        with when posted."""
        targets = set()
        for move in self:
            journal = move.journal_id
            company = move.company_id
            environment = company.l10n_ar_afip_ws_environment
            if not (move.is_invoice() and journal.l10n_ar_afip_ws and company.country_code == "AR" and environment):
                continue
            if environment == "testing" and not company.sudo().l10n_ar_afip_ws_crt_id:
                # l10n_ar_edi validates locally, ARCA is never contacted.
                continue
            targets.add((journal.l10n_ar_afip_ws, environment))
        return targets

    def _post(self, soft=True):
        """Passive detection: a connection failure while l10n_ar_edi talks to
        ARCA reaches us as a raw requests/zeep exception, or as the cause of
        a UserError (last number). Record it and re-raise it untouched.
        Business rejections from ARCA are ignored. The failures while asking
        for the CAE are recorded in _l10n_ar_do_afip_ws_request_cae."""
        targets = self._l10n_ar_arca_status_targets()
        if not targets:
            return super()._post(soft=soft)
        try:
            posted = super()._post(soft=soft)
        except Exception as error:
            cause = error if is_infrastructure_error(error) else error.__cause__
            if cause and is_infrastructure_error(cause):
                self.env["arca.service.status"]._report_request_failure(targets, cause)
            raise
        self.env["arca.service.status"]._report_request_success(targets)
        return posted

    def _l10n_ar_do_afip_ws_request_cae(self, client, auth, transport):
        errors = []
        # Read before the call: l10n_ar_edi may roll back the invoice itself.
        targets = self._l10n_ar_arca_status_targets()
        try:
            return super()._l10n_ar_do_afip_ws_request_cae(RecordingClient(client, errors), auth, transport)
        finally:
            if errors:
                self.env["arca.service.status"]._report_request_failure(targets, errors[0])
