from .common import DefaultAccountCommon

class TestDefaultAccount(DefaultAccountCommon):
    
    def test_default_account_and_taxes_no_product(self):
        """ Verificar que carga Cuenta e Impuestos del Partner sin producto """
        # Arrange
        self.partner.property_account_income = self.partner_account
        self.partner.default_income_tax_ids = [(6, 0, [self.test_tax.id])]

        # Act
        invoice = self._create_invoice(self.env.user, self.partner)
        line = invoice.invoice_line_ids[0]

        # Assert
        self.assertEqual(line.account_id, self.partner_account)
        self.assertIn(self.test_tax, line.tax_ids)

    def test_posting_keeps_partner_account(self):
        """ Publicar una factura con otra cuenta no cambia la del partner """
        self.partner.property_account_income = self.partner_account
        invoice = self._create_invoice(self.env.user, self.partner)
        invoice.invoice_line_ids[0].account_id = self.other_account
        invoice.action_post()
        self.assertEqual(self.partner.property_account_income, self.partner_account)

    def test_views_load(self):
        """The partner and account forms include the fields of the module."""
        partner_arch = self.env["res.partner"].get_view(self.env.ref("base.view_partner_form").id, "form")["arch"]
        self.assertIn('name="property_account_expense"', partner_arch)
        account_arch = self.env["account.account"].get_view(self.env.ref("account.view_account_form").id, "form")["arch"]
        self.assertIn('name="expense_partner_names"', account_arch)
