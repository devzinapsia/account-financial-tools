from odoo import models


class AccountAiImportFile(models.Model):
    _inherit = "account.ai.import.file"

    def _vendor_defaults_partners(self, partner):
        """The bill's vendor, then its company, read in the batch company."""
        company = self.company_id
        partners = [partner.with_company(company)]
        if partner.commercial_partner_id != partner:
            partners.append(partner.commercial_partner_id.with_company(company))
        return partners

    def _configured_account(self, builder):
        account = super()._configured_account(builder)
        partner = builder["partner"]
        if account or not partner:
            return account
        for vendor in self._vendor_defaults_partners(partner):
            default = vendor.property_account_expense
            if default and default.active and self.company_id in default.company_ids:
                return default
        return account

    def _configured_taxes(self, env, partner):
        taxes = super()._configured_taxes(env, partner)
        if not partner:
            return taxes
        companies = self.company_id.parent_ids
        for vendor in self._vendor_defaults_partners(partner):
            defaults = vendor.default_expense_tax_ids.filtered(
                lambda tax: tax.active and tax.type_tax_use == "purchase" and tax.company_id in companies
            )
            if defaults:
                return taxes | defaults
        return taxes

    def _bill_journal(self, builder):
        journal = super()._bill_journal(builder)
        partner = builder["partner"]
        if not partner:
            return journal
        for vendor in self._vendor_defaults_partners(partner):
            default = vendor.property_purchase_journal_id
            if default and default.active and default.type == "purchase" and default.company_id == self.company_id:
                return default
        return journal
