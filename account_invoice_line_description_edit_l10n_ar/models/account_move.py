from odoo import _, api, models

# Points of sale whose web service reports each item description to ARCA:
# export invoices (WSFEX) and electronic fiscal bonds (WSBFE).
ITEM_DETAIL_POS_SYSTEMS = ("FEERCEL", "FEEWS", "FEERCELP", "BFERCEL", "BFEWS")
# Export document types (E invoice, debit note and credit note).
EXPORT_DOCUMENT_TYPE_CODES = ("19", "20", "21")


class AccountMove(models.Model):
    _inherit = "account.move"

    @api.depends("journal_id.l10n_ar_afip_pos_system", "l10n_latam_document_type_id")
    def _compute_line_description_editable(self):
        return super()._compute_line_description_editable()

    def _get_line_description_edit_error(self):
        error = super()._get_line_description_edit_error()
        if error or self.country_code != "AR":
            return error
        if (
            self.journal_id.l10n_ar_afip_pos_system in ITEM_DETAIL_POS_SYSTEMS
            or self.l10n_latam_document_type_id.code in EXPORT_DOCUMENT_TYPE_CODES
        ):
            return _(
                "The line descriptions of %s are reported to ARCA, they cannot be "
                "edited. Issue a credit note and a new document instead.",
                self.display_name,
            )
        return False
