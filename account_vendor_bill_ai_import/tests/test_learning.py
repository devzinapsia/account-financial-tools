from odoo.tests import tagged

from .common import AiImportCommon, pdf_bytes
from .test_fiscal import valid_cuit, vat


@tagged("post_install", "-at_install")
class TestAiImportLearning(AiImportCommon):
    """What the previous bills teach, as of the invoice date; line amounts as the invoice adds them up."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        purchase = [("company_id", "=", cls.company.id), ("type_tax_use", "=", "purchase")]
        cls.vat_not_applicable = cls.env["account.tax"].search(
            purchase + [("tax_group_id.l10n_ar_vat_afip_code", "=", "0")], limit=1
        )
        # Foreign invoices print no ARCA code: the company loads them with a document type of its own.
        cls.foreign_type = cls.env["l10n_latam.document.type"].create(
            {
                "name": "Foreign invoices",
                "doc_code_prefix": "FX-I",
                "l10n_ar_letter": "I",
                "internal_type": "invoice",
                "purchase_aliquots": "zero",
                "country_id": cls.env.ref("base.ar").id,
            }
        )
        cls.foreign_vendor = cls.env["res.partner"].create(
            {
                "name": "Cloud Tools Inc",
                "country_id": cls.env.ref("base.us").id,
                "l10n_ar_afip_responsibility_type_id": cls.env.ref("l10n_ar.res_EXT_Prov").id,
            }
        )
        cls.software_account = cls.env["account.account"].create(
            {"name": "Software licences", "code": "599931", "account_type": "expense"}
        )
        cls.foreign_bill = cls.make_posted_bill(
            cls.foreign_vendor,
            "INV-0001",
            [
                {
                    "name": "Pro plan",
                    "price_unit": 20.0,
                    "account_id": cls.software_account.id,
                    "tax_ids": [(6, 0, cls.vat_not_applicable.ids)],
                }
            ],
            l10n_latam_document_type_id=cls.foreign_type.id,
        )
        cls.plan = cls.env["account.analytic.plan"].create({"name": "People"})
        cls.analytic = cls.env["account.analytic.account"].create({"name": "Manager", "plan_id": cls.plan.id})

    def _run(self, tag, data):
        self.answers[tag] = data
        batch = self.make_batch([("%s.pdf" % tag, pdf_bytes(tag))])
        self.run_cron()
        return batch.file_ids

    def _no_odoo_prediction(self):
        model = type(self.env["account.move.line"])
        if hasattr(model, "_predict_specific_account"):
            self.patch(model, "_predict_specific_account", lambda *args, **kwargs: False)

    def _new_vendor(self, prefix, name):
        return self.env["res.partner"].create(
            {
                "name": name,
                "vat": valid_cuit(prefix),
                "l10n_latam_identification_type_id": self.env.ref("l10n_ar.it_cuit").id,
                "l10n_ar_afip_responsibility_type_id": self.env.ref("l10n_ar.res_IVARI").id,
            }
        )

    def _foreign_data(self, number, line, taxes, total):
        data = self.invoice_data(
            doc_type_code=None, doc_type_name="Invoice", letter="none", point_of_sale=None, number=number,
            auth_type="none", auth_code=None, auth_due_date=None,
        )  # fmt: skip
        data["issuer"].update(
            vat=None, name=self.foreign_vendor.name, vat_condition="foreign", country_code="US", foreign_tax_id=None
        )
        data["lines"][0].update(description="Pro plan", **line)
        data["taxes"] = taxes
        data["totals"] = {"net_taxed": None, "net_untaxed": None, "net_exempt": None, "taxes_total": None, "total": total}
        return data

    def _line_data(self, number, quantity, price_unit, subtotal, vat_amount, total):
        data = self.invoice_data(number=number)
        data["lines"][0].update(description="Fuel", quantity=quantity, price_unit=price_unit, subtotal=subtotal)
        data["taxes"] = [vat("IVA 21%", 21.0, subtotal, vat_amount)]
        data["totals"] = {
            "net_taxed": subtotal, "net_untaxed": 0.0, "net_exempt": 0.0, "taxes_total": vat_amount, "total": total,
        }  # fmt: skip
        return data

    # -- history as of the invoice date ----------------------------------------------------------

    def test_bills_after_the_invoice_date_are_not_learned_from(self):
        self._no_odoo_prediction()
        later_account = self.env["account.account"].create(
            {"name": "Later expenses", "code": "599932", "account_type": "expense"}
        )
        self.make_posted_bill(
            self.vendor,
            "0009-00000031",
            [{"name": "Maintenance service", "price_unit": 500.0, "account_id": later_account.id}],
            invoice_date="2026-12-01",
        )
        data = self.invoice_data(number="00000301", issue_date="2026-11-15")
        file = self._run("before", data)
        self.assertEqual(file.move_id.invoice_line_ids.account_id, self.maintenance_account)

        data = self.invoice_data(number="00000302", issue_date="2026-12-05")
        file = self._run("after", data)
        self.assertEqual(file.move_id.invoice_line_ids.account_id, later_account)

    def test_analytic_that_most_bills_had(self):
        """One bill posted without its analytic does not change what the others teach."""
        vendor = self._new_vendor("3071111111", "Phones SA")
        for number, date, distribution in (
            ("0001-00000001", "2026-07-01", {str(self.analytic.id): 100}),
            ("0001-00000002", "2026-08-01", {str(self.analytic.id): 100}),
            ("0001-00000003", "2026-09-01", {str(self.analytic.id): 100}),
            ("0001-00000004", "2026-10-01", False),
        ):
            self.make_posted_bill(
                vendor,
                number,
                [{"name": "Phone services", "price_unit": 100.0, "account_id": self.maintenance_account.id,
                  "analytic_distribution": distribution}],
                invoice_date=date,
            )  # fmt: skip
        data = self.invoice_data(number="00000303")
        data["issuer"].update(vat=vendor.vat, name=vendor.name)
        data["lines"][0]["description"] = "Phone services"
        file = self._run("analytic-majority", data)
        self.assertEqual(file.move_id.invoice_line_ids.analytic_distribution, {str(self.analytic.id): 100})
        self.assertNotIn("analytic", "\n".join(self.review_items(file)).lower())

    def test_no_analytic_when_most_bills_had_none(self):
        vendor = self._new_vendor("3072222222", "Cloud SA")
        for number, date, distribution in (
            ("0001-00000001", "2026-08-01", False),
            ("0001-00000002", "2026-09-01", False),
            ("0001-00000003", "2026-10-01", {str(self.analytic.id): 100}),
        ):
            self.make_posted_bill(
                vendor,
                number,
                [{"name": "Cloud workspace", "price_unit": 100.0, "account_id": self.maintenance_account.id,
                  "analytic_distribution": distribution}],
                invoice_date=date,
            )  # fmt: skip
        data = self.invoice_data(number="00000304")
        data["issuer"].update(vat=vendor.vat, name=vendor.name)
        data["lines"][0]["description"] = "Cloud workspace"
        file = self._run("analytic-none", data)
        self.assertFalse(file.move_id.invoice_line_ids.analytic_distribution)
        self.assertNotIn("analytic", file.warning_message.lower())

    # -- document type of the previous bills ----------------------------------------------------

    def test_foreign_invoice_takes_the_document_type_of_previous_bills(self):
        data = self._foreign_data("INV-0002", dict(vat_rate=None, vat_treatment="not_applicable", price_unit=20.0,
                                                  subtotal=20.0), [], 20.0)  # fmt: skip
        file = self._run("foreign", data)
        move = file.move_id
        self.assertEqual(move.l10n_latam_document_type_id, self.foreign_type)
        self.assertEqual(move.l10n_latam_document_number, "INV-0002")
        self.assertEqual(move.invoice_line_ids.tax_ids, self.vat_not_applicable)
        self.assertIn(
            "Document type %s taken from the vendor's previous bills." % self.foreign_type.display_name,
            file.warning_message,
        )
        self.assertNotIn("could not be determined", file.warning_message)
        self.assertNotIn("VAT rate could not be read", file.warning_message)

    def test_vat_on_a_document_type_without_vat_goes_into_the_lines(self):
        data = self._foreign_data(
            "INV-0003", dict(vat_rate=21.0, vat_treatment="taxed", price_unit=28700.0, subtotal=28700.0),
            [vat("VAT 21%", 21.0, 28700.0, 6027.0)], 34727.0,
        )  # fmt: skip
        file = self._run("foreign-vat", data)
        move = file.move_id
        self.assertEqual(move.l10n_latam_document_type_id, self.foreign_type)
        self.assertEqual(move.invoice_line_ids.tax_ids, self.vat_not_applicable)
        self.assertAlmostEqual(move.invoice_line_ids.price_subtotal, 34727.0)
        self.assertAlmostEqual(move.amount_total, 34727.0)
        self.assertIn("the VAT printed on the invoice (6027.0) was added to the line amounts", file.warning_message)

    def test_document_type_code_on_the_invoice_comes_first(self):
        data = self.invoice_data(number="00000305")
        file = self._run("own-type", data)
        self.assertEqual(file.move_id.l10n_latam_document_type_id, self.env.ref("l10n_ar.dc_a_f"))
        self.assertNotIn("taken from the vendor's previous bills.", file.warning_message or "")

    # -- line amounts -----------------------------------------------------------------------------

    def test_printed_subtotal_wins_when_it_adds_up(self):
        """A fuel ticket prints the unit price with taxes and the net subtotal."""
        data = self._line_data("00000306", 7.41, 2429.0, 12676.03, 2661.97, 15338.0)
        file = self._run("fuel", data)
        line = file.move_id.invoice_line_ids
        self.assertAlmostEqual(line.price_subtotal, 12676.03)
        self.assertEqual(line.quantity, 1.0, "the price cannot be rounded to give the subtotal: one unit")
        self.assertAlmostEqual(file.move_id.amount_total, 15338.0)
        self.assertIn('Quantity times unit price does not give the printed subtotal of: "Fuel"', file.warning_message)

    def test_printed_subtotal_rounded_differently(self):
        data = self._line_data("00000307", 15.0, 8167.11, 122506.61, 25726.39, 148233.0)
        file = self._run("rounded", data)
        self.assertAlmostEqual(file.move_id.invoice_line_ids.price_subtotal, 122506.61)
        self.assertAlmostEqual(file.move_id.amount_total, 148233.0)

    def test_printed_subtotal_kept_with_its_quantity_when_the_price_allows(self):
        data = self._line_data("00000308", 4.0, 300.0, 1000.0, 210.0, 1210.0)
        file = self._run("quantity", data)
        line = file.move_id.invoice_line_ids
        self.assertEqual(line.quantity, 4.0)
        self.assertAlmostEqual(line.price_unit, 250.0)
        self.assertAlmostEqual(line.price_subtotal, 1000.0)

    def test_subtotal_that_does_not_add_up_is_ignored(self):
        data = self._line_data("00000309", 2.0, 500.0, 900.0, 210.0, 1210.0)
        data["taxes"][0]["base"] = 1000.0
        data["totals"]["net_taxed"] = 1000.0
        file = self._run("misread", data)
        line = file.move_id.invoice_line_ids
        self.assertEqual(line.quantity, 2.0)
        self.assertAlmostEqual(line.price_subtotal, 1000.0)
        self.assertNotIn("printed subtotal", file.warning_message or "")
