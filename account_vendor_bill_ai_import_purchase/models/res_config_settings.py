from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ai_import_po_tolerance = fields.Float(related="company_id.ai_import_po_tolerance", readonly=False)

    @api.constrains("ai_import_po_tolerance")
    def _check_ai_import_po_tolerance(self):
        if any(settings.ai_import_po_tolerance < 0 for settings in self):
            raise ValidationError(self.env._("The purchase order quantity tolerance cannot be negative."))
