from odoo import models


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _ai_import_complete_from_registry(self):
        """Complete a vendor just created by the AI import from the tax registry (ARCA).

        Hook for bridge modules (see account_vendor_bill_ai_import_adhoc). Without
        one, nothing is looked up.

        :return: ``(completed, error)``: ``completed`` is True when the vendor was
            updated from the registry; ``error`` is a short translated text when the
            lookup failed, or False.
        """
        self.ensure_one()
        return False, False
