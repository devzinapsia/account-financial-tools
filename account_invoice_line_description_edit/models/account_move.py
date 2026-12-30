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
        """Split a product line into the product name and its editable description.

        Since 20.0 ``name`` only holds the description and the printed ``label``
        adds the product name in front of it. Lines created before (or migrated
        from 19.0) may still start with the product name: like ``_inverse_label``,
        that first line is removed so only the description is edited. Lines
        without product return no product name and their whole text.
        """
        self.ensure_one()
        name = self.name or ""
        if self.display_type != "product" or not self.product_id:
            return False, name
        product_label = self.with_context(lang=self.move_id._get_lang()).product_id.display_name
        first_line, _sep, rest = name.partition("\n")
        if first_line.strip() == product_label:
            name = rest
        return product_label, name.strip()
