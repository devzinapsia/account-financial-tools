from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError


class AccountMoveDescriptionEdit(models.TransientModel):
    _name = "account.move.description.edit"
    _description = "Edit line descriptions of a posted invoice"

    move_id = fields.Many2one(
        "account.move",
        string="Document",
        required=True,
        readonly=True,
        ondelete="cascade",
    )
    line_ids = fields.One2many(
        "account.move.description.edit.line",
        "wizard_id",
        string="Lines",
    )

    @staticmethod
    def _format_description(text):
        return Markup("<br/>").join((text or "").splitlines()) or Markup("<i>-</i>")

    def action_confirm(self):
        self.ensure_one()
        move = self.move_id
        move._check_line_description_editable()
        changes = []
        for wizard_line in self.line_ids:
            line = wizard_line.move_line_id
            if line.move_id != move:
                raise UserError(_("The line does not belong to this document."))
            description = (wizard_line.name or "").strip()
            if description == line._split_product_label_and_description()[1]:
                continue  # untouched line: keep its label exactly as it is
            if wizard_line.product_label:
                # The product name always stays, as in the invoice form.
                new_name = wizard_line.product_label
                if description:
                    new_name = f"{new_name}\n{description}"
            else:
                new_name = description
                if not new_name:
                    raise UserError(_("The description of a line cannot be empty."))
            if (line.name or "") == new_name:
                continue
            changes.append((line, line.name, new_name))
        if not changes:
            return {"type": "ir.actions.act_window_close"}

        for line, _old_name, new_name in changes:
            line.name = new_name
            if line.analytic_line_ids:
                line.analytic_line_ids.sudo().name = new_name

        # Same as resetting to draft: keep the PDF that was already sent as a
        # detached attachment and let the next send/download regenerate it.
        move._detach_attachments()

        items = Markup().join(
            Markup("<li>%s<br/>&#8594; %s</li>") % (
                self._format_description(old_name),
                self._format_description(new_name),
            )
            for _line, old_name, new_name in changes
        )
        move.message_post(
            body=Markup("<p>%s</p><ul>%s</ul>") % (_("Line descriptions edited:"), items),
        )
        return {"type": "ir.actions.act_window_close"}


class AccountMoveDescriptionEditLine(models.TransientModel):
    _name = "account.move.description.edit.line"
    _description = "Edit line descriptions of a posted invoice (line)"

    wizard_id = fields.Many2one(
        "account.move.description.edit",
        required=True,
        ondelete="cascade",
    )
    move_line_id = fields.Many2one(
        "account.move.line",
        string="Journal item",
        required=True,
        readonly=True,
        ondelete="cascade",
    )
    display_type = fields.Selection(related="move_line_id.display_type")
    product_id = fields.Many2one(related="move_line_id.product_id")
    quantity = fields.Float(related="move_line_id.quantity")
    currency_id = fields.Many2one(related="move_line_id.currency_id")
    price_subtotal = fields.Monetary(related="move_line_id.price_subtotal")
    product_label = fields.Char(
        string="Product name",
        readonly=True,
        help="Product name kept at the start of the line label. Only the text below it can be edited.",
    )
    name = fields.Text(string="Description")
