from datetime import timedelta
from unittest.mock import Mock, patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

SESSION_GET = "odoo.addons.currency_rate_bna.models.res_company.requests.Session.get"
BNA_PAGE = """
<html><body>
  <div id="billetes"><table><tr><td>Dolar U.S.A</td><td>1,00</td><td>2,00</td></tr></table></div>
  <div id="divisas"><table>
    <tr><th>Moneda</th><th>Compra</th><th>Venta</th></tr>
    <tr><td>Dolar U.S.A</td><td>1240,00</td><td>1250,00</td></tr>
    <tr><td>Euro</td><td>1400,00</td><td>1450,00</td></tr>
  </table></div>
</body></html>
"""


@tagged("post_install", "-at_install")
class TestCurrencyRateBna(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ars = cls.env.ref("base.ARS")
        cls.usd = cls.env.ref("base.USD")
        (cls.ars | cls.usd).active = True
        cls.company = cls.env["res.company"].create({
            "name": "BNA company",
            "country_id": cls.env.ref("base.ar").id,
            "currency_id": cls.ars.id,
        })
        cls.company.currency_provider = "bna"

    def _update(self, status_code=200, page=BNA_PAGE):
        response = Mock(status_code=status_code, text=page, content=page.encode())
        with patch(SESSION_GET, return_value=response):
            return self.company.update_currency_rates()

    def test_rate_applies_today(self):
        """The selling rate of the "Divisas" table is the one used today."""
        self._update()
        today = fields.Date.today()
        self.assertAlmostEqual(
            self.usd._convert(1.0, self.ars, self.company, today), 1250.0, places=2)
        rate = self.env["res.currency.rate"].search([
            ("currency_id", "=", self.usd.id), ("company_id", "=", self.company.id)])
        self.assertEqual(rate.name, today - timedelta(days=1))

    def test_update_twice_keeps_one_rate(self):
        self._update()
        self._update(page=BNA_PAGE.replace("1250,00", "1300,00"))
        rate = self.env["res.currency.rate"].search([
            ("currency_id", "=", self.usd.id), ("company_id", "=", self.company.id)])
        self.assertEqual(len(rate), 1)
        self.assertAlmostEqual(1.0 / rate.rate, 1300.0, places=2)

    def test_bna_error_creates_no_rate(self):
        for values in ({"status_code": 403}, {"page": "<html></html>"}):
            with self.subTest(**values), mute_logger("odoo.addons.currency_rate_bna.models.res_company"):
                with self.assertRaises(UserError):
                    self._update(**values)
        self.assertFalse(self.env["res.currency.rate"].search([
            ("currency_id", "=", self.usd.id), ("company_id", "=", self.company.id)]))

    @mute_logger("odoo.addons.currency_rate_bna.models.res_company")
    def test_provider_replaced_by_arca_is_restored(self):
        """ADHOC's l10n_ar_currency_update sets its own provider on every
        Argentine company: BNA is restored before the update."""
        providers = dict(self.company._fields["currency_provider"]._description_selection(self.env))
        if "arca" not in providers:
            self.skipTest("l10n_ar_currency_update is not installed")
        self.company.currency_provider = "arca"
        self._update()
        self.assertEqual(self.company.currency_provider, "bna")
