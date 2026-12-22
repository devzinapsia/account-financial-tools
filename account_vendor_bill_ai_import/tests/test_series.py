from odoo.tests import tagged
from odoo.tools import BinaryBytes

from ..models.ai_import_history import identifier_key, text_contains
from .common import AiImportCommon, pdf_bytes
from .test_fiscal import perception, valid_cuit, vat

CUSTOMER = {"label": "Cliente", "value": "11223344"}
PHONE_ACCOUNT = {"label": "Cuenta", "value": "2/1000000001"}
CLOUD_ACCOUNT = {"label": "Cuenta", "value": "2 / 1000000002"}


@tagged("post_install", "-at_install")
class TestAiImportSeries(AiImportCommon):
    """A vendor that bills two services every month, each loaded its own way."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.telco = cls.env["res.partner"].create(
            {
                "name": "Telco test SA",
                "vat": valid_cuit("3070000001"),
                "country_id": cls.env.ref("base.ar").id,
                "l10n_ar_afip_responsibility_type_id": cls.env.ref("l10n_ar.res_IVARI").id,
            }
        )
        cls.phone_account = cls.env["account.account"].create(
            {"name": "Phone and communications", "code": "599911", "account_type": "expense"}
        )
        cls.cloud_account = cls.env["account.account"].create(
            {"name": "Cloud services", "code": "599912", "account_type": "expense"}
        )
        purchase = [("company_id", "=", cls.company.id), ("type_tax_use", "=", "purchase")]
        cls.vat_27 = cls.env["account.tax"].search(purchase + [("tax_group_id.l10n_ar_vat_afip_code", "=", "6")], limit=1)
        group = cls.env.ref("account.%s_tax_group_percepcion_iibb_caba" % cls.company.id)
        cls.iibb_cloud = cls.env["account.tax"].search(purchase + [("tax_group_id", "=", group.id)], limit=1)
        cls.iibb_phone = cls.iibb_cloud.copy({"name": "IIBB CABA phone"})
        cls.vat_perception = cls.env["account.tax"].search(
            purchase + [("tax_group_id.l10n_ar_tribute_afip_code", "=", "06")], limit=1
        )
        perceptions_phone = cls.vat_perception | cls.iibb_phone
        perceptions_cloud = cls.vat_perception | cls.iibb_cloud

        cls.phone_bills = cls.env["account.move"]
        cls.cloud_bills = cls.env["account.move"]
        for month, number in ((10, 1), (11, 3)):
            cls.phone_bills |= cls._telco_bill(
                "2026-%s-01" % month,
                "0001-%08d" % number,
                [
                    ("Phone services", 400.0, cls.phone_account, cls.vat_21 | perceptions_phone),
                    ("Phone services", 600.0, cls.phone_account, cls.vat_27 | perceptions_phone),
                ],
                "Cliente: 11223344 Cuenta: 2/1000000001 Plan Control",
            )
            cls.cloud_bills |= cls._telco_bill(
                "2026-%s-12" % month,
                "0001-%08d" % (number + 1),
                [("Cloud workspace", 700.0, cls.cloud_account, cls.vat_21 | perceptions_cloud)],
                "Cliente: 11223344 Cta. 2 / 1000000002 Cloud",
            )

    @classmethod
    def _telco_bill(cls, date, number, lines, text):
        bill = cls.make_posted_bill(
            cls.telco,
            number,
            [
                {"name": name, "price_unit": amount, "account_id": account.id, "tax_ids": [(6, 0, taxes.ids)]}
                for name, amount, account, taxes in lines
            ],
            invoice_date=date,
        )
        cls.env["ir.attachment"].create(
            {"name": "bill.txt", "raw": BinaryBytes(text.encode()), "res_model": "account.move", "res_id": bill.id}
        )
        return bill

    def _run(self, tag, data):
        self.answers[tag] = data
        batch = self.make_batch([("%s.pdf" % tag, pdf_bytes(tag))])
        self.run_cron()
        return batch.file_ids

    def _no_odoo_prediction(self):
        model = type(self.env["account.move.line"])
        if hasattr(model, "_predict_specific_account"):
            self.patch(model, "_predict_specific_account", lambda *args, **kwargs: False)

    def _telco_data(self, number, date, identifiers):
        data = self.invoice_data(number=number, point_of_sale="00001", issue_date=date)
        data["issuer"].update(vat=self.telco.vat, name=self.telco.name)
        data["references"]["customer_identifiers"] = identifiers
        return data

    def _phone_data(self, number, identifiers):
        """A phone bill as printed: plan, discount and extras without VAT rate; one taxed amount per rate."""
        data = self._telco_data(number, "2026-12-01", identifiers)
        line = dict(data["lines"][0], vat_rate=None, vat_treatment="unknown")
        data["lines"] = [
            dict(line, description="Plan Control 4GB", quantity=4.0, price_unit=45780.0, subtotal=183120.0),
            dict(line, description="Discount 45% x 12 months", price_unit=-82404.0, subtotal=-82404.0),
            dict(line, description="2 GB Internet x 15 days", price_unit=3867.77, subtotal=3867.77),
        ]
        data["taxes"] = [
            vat("IVA 21.0% (Neto gravado 38825.77)", 21.0, 38825.77, 8153.41),
            vat("IVA 27.0% (Neto gravado 65758.00)", 27.0, 65758.0, 17754.66),
            perception("vat_perception", "Iva Percepción 3%", None, None, 3137.51),
            perception("gross_income_perception", "Perc. IIBB CABA RG 352/22 3,00%", "CABA", None, 3137.51),
        ]
        data["totals"] = {
            "net_taxed": 104583.77, "net_untaxed": 0.0, "net_exempt": 0.0, "taxes_total": 32183.09,
            "total": 136766.86,
        }  # fmt: skip
        return data

    def _cloud_data(self, number, date, identifiers):
        data = self._telco_data(number, date, identifiers)
        data["lines"][0].update(
            description="Workspace Business Standard", price_unit=73078.51, subtotal=73078.51, vat_rate=None,
            vat_treatment="unknown",
        )  # fmt: skip
        data["taxes"] = [
            vat("IVA 21.0% (Neto gravado 73078.51)", 21.0, 73078.51, 15346.49),
            perception("vat_perception", "Iva Percepción 3%", None, None, 2192.36),
            perception("gross_income_perception", "Perc. IIBB CABA RG 352/22 3,00%", "CABA", None, 2192.36),
        ]
        data["totals"] = {
            "net_taxed": 73078.51, "net_untaxed": 0.0, "net_exempt": 0.0, "taxes_total": 19731.21,
            "total": 92809.72,
        }  # fmt: skip
        return data

    def _group_amounts(self, move):
        return {
            group["id"]: group["tax_amount_currency"]
            for subtotal in move.tax_totals["subtotals"]
            for group in subtotal["tax_groups"]
        }

    # -- identifiers ---------------------------------------------------------------------

    def test_identifier_matching(self):
        text = identifier_key("Cuenta: 2/1000000001 Cliente: 11223344\nCta. 2 / 1000000002 Débito 0082100000000299")
        self.assertTrue(text_contains(text, identifier_key("2 / 1000000001")))
        self.assertTrue(text_contains(text, identifier_key("Cta. 2/1000000002")))
        self.assertTrue(text_contains(text, identifier_key("11223344")))
        self.assertFalse(text_contains(text, identifier_key("1122334")), "not inside a longer number")
        self.assertFalse(text_contains(text, identifier_key("00000002")), "not the end of another number")

    def test_identifiers_leave_out_cuits_and_document_numbers(self):
        data = self._telco_data("00000301", "2026-12-01", [])
        data["references"]["customer_identifiers"] = [
            CUSTOMER,
            {"label": "CUIT", "value": data["issuer"]["vat"]},
            {"label": "CAE", "value": data["document"]["auth_code"]},
            {"label": "Factura", "value": "0001-00000301"},
            {"label": "Línea", "value": "123"},
            {"label": "Plan", "value": "Control"},
            {"label": "Cliente", "value": " 11223344 "},
            "not an object",
        ]
        file = self.env["account.ai.import.file"].new({"company_id": self.company.id})
        self.assertEqual(file._customer_identifiers(data), [("Cliente", "11223344", "11223344")])

    # -- the series of a service -------------------------------------------------------------

    def test_phone_bill_learns_from_the_phone_series(self):
        self._no_odoo_prediction()
        file = self._run("phone", self._phone_data("00000301", [CUSTOMER, PHONE_ACCOUNT]))
        move = file.move_id
        lines = move.invoice_line_ids.sorted("price_subtotal")

        self.assertEqual(lines.mapped("name"), ["Phone services", "Phone services"])
        self.assertEqual(lines.mapped("price_subtotal"), [38825.77, 65758.0], "the discount is inside each taxed amount")
        self.assertEqual(lines.account_id, self.phone_account)
        self.assertEqual(lines[0].tax_ids & (self.vat_21 | self.vat_27), self.vat_21)
        self.assertEqual(lines[1].tax_ids & (self.vat_21 | self.vat_27), self.vat_27)
        for line in lines:
            self.assertIn(self.iibb_phone, line.tax_ids, "the IIBB perception of the phone series, on every line")
            self.assertIn(self.vat_perception, line.tax_ids, "the VAT perception on every line")
            self.assertNotIn(self.iibb_cloud, line.tax_ids)
        self.assertAlmostEqual(move.amount_total, 136766.86)
        amounts = self._group_amounts(move)
        self.assertAlmostEqual(amounts[self.vat_21.tax_group_id.id], 8153.41)
        self.assertAlmostEqual(amounts[self.vat_27.tax_group_id.id], 17754.66)
        self.assertAlmostEqual(amounts[self.iibb_phone.tax_group_id.id], 3137.51)
        self.assertAlmostEqual(amounts[self.vat_perception.tax_group_id.id], 3137.51)
        self.assertIn(
            "Learned from the vendor's previous bills of the same service (Cliente 11223344, Cuenta 2/1000000001); "
            "the last one is %s." % self.phone_bills[-1].display_name,
            file.warning_message,
        )
        self.assertIn("one line per VAT rate was loaded instead of the printed lines", file.warning_message)
        self.assertNotIn("No account could be learned", file.warning_message)

    def test_cloud_bill_learns_from_the_cloud_series(self):
        self._no_odoo_prediction()
        data = self._cloud_data("00000302", "2026-12-12", [CUSTOMER, {"label": "Cuenta", "value": "2/1000000002"}])
        file = self._run("cloud", data)
        line = file.move_id.invoice_line_ids

        self.assertEqual(len(line), 1, "a single VAT rate keeps the printed line")
        self.assertEqual(line.name, "Workspace Business Standard")
        self.assertEqual(line.account_id, self.cloud_account)
        self.assertIn(self.iibb_cloud, line.tax_ids)
        self.assertNotIn(self.iibb_phone, line.tax_ids)
        self.assertAlmostEqual(file.move_id.amount_total, 92809.72)
        self.assertIn("the account used on the vendor's previous bills of the same service", file.warning_message)

    def test_new_service_has_no_series(self):
        """The customer number is on every bill: alone, it does not tell which service this is."""
        self._no_odoo_prediction()
        data = self._phone_data("00000303", [CUSTOMER, {"label": "Cuenta", "value": "2/1000000009"}])
        file = self._run("new-service", data)
        lines = file.move_id.invoice_line_ids.sorted("price_subtotal")

        self.assertNotIn("same service", file.warning_message)
        self.assertEqual(lines.mapped("name"), ["Taxed amount at VAT 21%", "Taxed amount at VAT 27%"])
        self.assertAlmostEqual(file.move_id.amount_total, 136766.86)
        self.assertIn("No account could be learned", file.warning_message)

    def test_saved_answer_of_a_corrected_import_teaches_the_next_month(self):
        """Bills imported before are read from their saved AI answer, not from their PDF."""
        self._no_odoo_prediction()
        self.env["ir.attachment"].search(
            [("res_model", "=", "account.move"), ("res_id", "in", self.cloud_bills.ids)]
        ).unlink()
        identifiers = [CUSTOMER, CLOUD_ACCOUNT]
        first = self._run("cloud-dec", self._cloud_data("00000304", "2026-12-12", identifiers))
        self.assertNotIn("same service", first.warning_message, "only the phone bills are readable yet")
        first.move_id.invoice_line_ids.account_id = self.cloud_account  # the user corrects it
        first.move_id.action_post()

        second = self._run("cloud-jan", self._cloud_data("00000305", "2026-12-20", identifiers))
        self.assertEqual(second.move_id.invoice_line_ids.account_id, self.cloud_account)
        self.assertIn(
            "the last one is %s." % first.move_id.display_name, second.warning_message
        )

    def test_answer_saved_before_the_identifiers_still_works(self):
        data = self._phone_data("00000306", [])
        del data["references"]["customer_identifiers"]
        file = self._run("old-answer", data)
        self.assertTrue(file.move_id, file.error_message)
        self.assertNotIn("does not match the expected format", file.error_message or "")

    def test_lines_with_their_own_rate_are_kept(self):
        data = self._phone_data("00000307", [CUSTOMER, PHONE_ACCOUNT])
        data["lines"] = [
            dict(data["lines"][0], description="Plan", quantity=1.0, price_unit=38825.77, subtotal=38825.77, vat_rate=21.0),
            dict(data["lines"][0], description="Phone", quantity=1.0, price_unit=65758.0, subtotal=65758.0, vat_rate=27.0),
        ]
        file = self._run("own-rates", data)
        self.assertEqual(file.move_id.invoice_line_ids.mapped("name"), ["Plan", "Phone"])
        self.assertNotIn("one line per VAT rate", file.warning_message)
