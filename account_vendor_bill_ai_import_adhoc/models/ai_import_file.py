import logging

from odoo import models

from odoo.addons.account_vendor_bill_ai_import.ai_import_core import checks

_logger = logging.getLogger(__name__)

PADRON_SERVICE = "ws_sr_constancia_inscripcion"
VERIFICATION_SERVICE = "wscdc"


class AccountAiImportFile(models.Model):
    _inherit = "account.ai.import.file"

    def _prepare_external_services(self, data):
        """Log in to ARCA, if needed, before the import's savepoints.

        When its access token has expired, l10n_ar_edi logs in again and commits,
        because ARCA gives no new token until that one expires: losing it to a
        rollback would leave the service unusable for hours. A commit inside the
        import's savepoints would end them, so the token is renewed here, for the
        services the import may use: the tax registry when the vendor is new, and
        the verification of the bill when the company requires it to confirm it.
        A failed login is only logged: the lookup or the confirmation reports it.
        """
        super()._prepare_external_services(data)
        company = self.company_id.sudo()
        services = []
        issuer = data.get("issuer") if isinstance(data, dict) else None
        cuit = checks.normalize_cuit((issuer or {}).get("vat")) if isinstance(issuer, dict) else None
        if checks.is_valid_cuit(cuit) and not self._vendors_by_cuit(self._env_as_creator(), cuit):
            services.append(PADRON_SERVICE)
        if company.ai_import_bill_state == "post" and company.l10n_ar_afip_verification_type == "required":
            services.append(VERIFICATION_SERVICE)
        for service in services:
            try:
                company._l10n_ar_get_connection(service)
            except Exception as exc:  # noqa: BLE001 - the import goes on without the token
                _logger.info("AI import: ARCA login for %s failed for company %s: %s", service, company.id, exc)
