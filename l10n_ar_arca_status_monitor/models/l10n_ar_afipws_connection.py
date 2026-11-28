import logging

from odoo import api, models

from .arca_service_status import WSAA_CONTEXT_KEY, is_infrastructure_error

_logger = logging.getLogger(__name__)


class L10nArAfipwsConnection(models.Model):
    _inherit = "l10n_ar.afipws.connection"

    @api.model
    def _l10n_ar_process_connection_error(self, error, env_type, afip_ws):
        """l10n_ar_edi funnels WSDL-loading and WSAA-login failures here,
        with the original exception, right before turning them into a
        UserError. Record infrastructure failures, then let l10n_ar_edi raise
        exactly what it always raised."""
        try:
            if is_infrastructure_error(error):
                service = "wsaa" if self.env.context.get(WSAA_CONTEXT_KEY) else afip_ws
                self.env["arca.service.status"]._report_request_failure({(service, env_type)}, error)
        except Exception:  # noqa: BLE001 - never hide the original error
            _logger.warning("Could not classify an ARCA connection error.", exc_info=True)
        return super()._l10n_ar_process_connection_error(error, env_type, afip_ws)

    def _l10n_ar_get_token_data(self, company, afip_ws):
        """Flag the WSAA login so a connection error raised inside it is
        attributed to WSAA instead of the service the ticket is for."""
        res = super(L10nArAfipwsConnection, self.with_context(**{WSAA_CONTEXT_KEY: True}))._l10n_ar_get_token_data(
            company, afip_ws
        )
        self.env["arca.service.status"]._report_request_success({("wsaa", company.l10n_ar_afip_ws_environment)})
        return res
