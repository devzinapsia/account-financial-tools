import logging

from odoo import Command, models

_logger = logging.getLogger(__name__)

MAX_ERROR_LENGTH = 200


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _ai_import_complete_from_registry(self):
        """Complete a vendor created by the AI import with the ARCA tax registry (padrón).

        Uses ``get_data_from_padron_afip`` of l10n_ar_edi_ux and writes the values it
        returns. Any failure (no ARCA certificate, CUIT not found, no rights, network)
        leaves the vendor as created from the invoice and is reported as a short text.

        Runs inside the import's savepoints, where a commit would abort the import:
        the access token was already saved by ``_prepare_external_services``, and
        ``l10n_ar_invoice_skip_commit`` stops l10n_ar_edi from committing if it
        still has to log in to ARCA.
        """
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                values = self.with_context(l10n_ar_invoice_skip_commit=True).get_data_from_padron_afip() or {}
                vals = {}
                for name, value in values.items():
                    field = self._fields.get(name)
                    if not field or value in (None, False, "", []):
                        continue
                    if field.type in ("many2many", "one2many"):
                        vals[name] = [Command.set(value)]
                    else:
                        vals[name] = value
                if vals:
                    self.write(vals)
        except Exception as exc:  # noqa: BLE001 - the bill must still be created
            self.env.invalidate_all()
            _logger.info("AI import: ARCA registry lookup failed for partner %s: %s", self.id, exc)
            return False, self.env._("The ARCA tax registry lookup failed: %s", str(exc)[:MAX_ERROR_LENGTH])
        return bool(vals), False
