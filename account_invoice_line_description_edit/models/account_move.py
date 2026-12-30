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
        line_commands = []
        for line in self.invoice_line_ids.sorted(lambda line: (line.sequence, line.id)):
            product_label, description = line._split_product_label_and_description()
            line_commands.append(Command.create({
                "move_line_id": line.id,
                "product_label": product_label,
                "name": description,
            }))
        wizard = self.env["account.move.description.edit"].create({
            "move_id": self.id,
            "line_ids": line_commands,
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Edit descriptions"),
            "res_model": "account.move.description.edit",
            "res_id": wizard.id,
            "view_mode": "form",
            "target": "new",
        }


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _split_product_label_and_description(self):
        """Split the label of a product line into the product name and the extra text.

        Odoo stores the label of a product line as "<product name>\n<extra text>"
        and its invoice form only lets the user edit the extra text, adding the
        product name back when saving. Do the same: return the product name to
        keep and the text to edit. Lines without product return no product name.
        """
        self.ensure_one()
        name = self.name or ""
        if self.display_type != "product" or not self.product_id:
            return False, name
        candidates = {
            self.product_id.display_name,
            self.product_id.with_context(lang=self.move_id.partner_id.lang).display_name,
        }
        product_label = self.product_id.display_name
        for candidate in sorted(filter(None, candidates), key=len, reverse=True):
            if candidate in name:
                product_label = candidate
                name = name.replace(candidate, "", 1)
                break
        return product_label, name.strip()
