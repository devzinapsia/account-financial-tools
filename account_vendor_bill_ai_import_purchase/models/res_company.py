from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    ai_import_po_tolerance = fields.Float(
        string="Purchase order quantity tolerance (%)",
        default=5.0,
        help="How much the quantity billed may exceed the quantity still to bill on a purchase order line, "
        "in percent, for the AI vendor bill import to link the bill to that order.",
    )
