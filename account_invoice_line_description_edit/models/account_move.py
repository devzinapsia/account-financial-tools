from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    line_description_editable = fields.Boolean(
        compute="_compute_line_description_editable",
        help="Technical field: whether the line descriptions of this posted document can be edited.",
    )

    @api.depends("state", "move_type", "inalterable_hash", "journal_id")
    def _compute_line_description_editable(self):
        for move in self:
            move.line_description_editable = not move._get_line_description_edit_error()

    def _get_line_description_edit_error(self):
        """Return why the line descriptions of this move cannot be edited, or False.

        Extend it to exclude more documents, for example those whose line
        descriptions are reported to a tax authority.
        """
        self.ensure_one()
        if self.state != "posted" or not self.is_sale_document(include_receipts=True):
            return _("Descriptions can only be edited on posted customer invoices and credit notes.")
        if self.inalterable_hash:
            return _("%s is protected by a hash, its descriptions cannot be edited.", self.name)
        return False

    def _check_line_description_editable(self):
        for move in self:
            error = move._get_line_description_edit_error()
            if error:
                raise UserError(error)

    def action_open_line_description_edit(self):
        self.ensure_one()
        self._check_line_description_editable()
        wizard = self.env["account.move.description.edit"].create({
            "move_id": self.id,
            "line_ids": [
                Command.create({"move_line_id": line.id, "name": line.name})
                for line in self.invoice_line_ids.sorted(lambda line: (line.sequence, line.id))
            ],
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Edit descriptions"),
            "res_model": "account.move.description.edit",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }
