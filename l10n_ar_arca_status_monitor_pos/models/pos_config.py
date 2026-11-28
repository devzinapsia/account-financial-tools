import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


class PosConfig(models.Model):
    _inherit = "pos.config"

    @api.model
    def _load_pos_data_read(self, records, config):
        """Ship the initial ARCA status with the session data, so the
        indicator shows something right away, even offline."""
        read_records = super()._load_pos_data_read(records, config)
        if not read_records:
            return read_records
        record = read_records[0]
        try:
            status_model = self.env["arca.service.status"].with_company(config.company_id)
            record["_arca_status"] = status_model.get_ui_status()
        except Exception:  # noqa: BLE001 - the POS must open no matter what
            _logger.warning("Could not load the ARCA status for the POS.", exc_info=True)
            record["_arca_status"] = {"visible": False}
        record["_arca_invoice_service"] = config.invoice_journal_id.sudo().l10n_ar_afip_ws or False
        # Adhoc's pos_ux lets a session invoice later ("invoicing
        # contingency"); mention it in the warning only when it exists.
        record["_arca_has_invoice_contingency"] = "invoice_contingency" in self.env["pos.session"]._fields
        return read_records
