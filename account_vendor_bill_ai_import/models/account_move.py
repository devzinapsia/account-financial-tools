from odoo import fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    ai_import_file_id = fields.Many2one(
        "account.ai.import.file",
        string="AI import file",
        readonly=True,
        copy=False,
        index="btree_not_null",
        help="File of the AI import batch this vendor bill was created from.",
    )
