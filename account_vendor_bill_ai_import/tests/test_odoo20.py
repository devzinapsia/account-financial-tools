from odoo.tests import tagged

from .common import AiImportCommon, pdf_bytes
from .test_fiscal import valid_cuit


@tagged("post_install", "-at_install")
class TestAiImportOdoo20(AiImportCommon):
    """What changed in Odoo 20 around this module."""

    def _run(self, tag, data):
        self.answers[tag] = data
        batch = self.make_batch([("%s.pdf" % tag, pdf_bytes(tag))])
        self.run_cron()
        return batch.file_ids

    def _data(self, number, description, **issuer):
        data = self.invoice_data(number=number)
        data["lines"][0]["description"] = description
        data["issuer"].update(issuer)
        return data

    def _account(self, name, code):
        return self.env["account.account"].create({"name": name, "code": code, "account_type": "expense"})

    # -- account prediction ----------------------------------------------------------------

    def _need_accounting_app(self):
        if not hasattr(self.env["account.move.line"], "_build_predictive_query"):
            self.skipTest("Odoo's account prediction needs the Accounting app")

    def test_account_predicted_from_the_vendor_history(self):
        self._need_accounting_app()
        freight = self._account("Transport", "599941")
        self.make_posted_bill(
            self.vendor, "0009-00000003", [{"name": "Freight to Rosario", "price_unit": 10.0, "account_id": freight.id}]
        )
        file = self._run("freight", self._data("00000901", "Freight to Cordoba"))
        self.assertEqual(file.move_id.invoice_line_ids.account_id, freight)
        self.assertIn("predicted by Odoo from previous bills", file.warning_message)

    def test_unrelated_description_is_not_predicted(self):
        """The vendor uses two accounts and the line is like none of them: a person decides."""
        self._need_accounting_app()
        self.make_posted_bill(
            self.vendor,
            "0009-00000003",
            [{"name": "Freight", "price_unit": 10.0, "account_id": self._account("Transport", "599941").id}],
        )
        self.company.ai_import_bill_state = "post"
        file = self._run("unrelated", self._data("00000902", "Zzyzx"))
        self.assertIn('No account could be learned for: "Zzyzx"', file.warning_message)
        self.assertEqual(file.move_id.state, "draft")

    def test_description_with_symbols_is_predicted(self):
        self._need_accounting_app()
        file = self._run("symbols", self._data("00000903", r"Maintenance service: (nov.) \ 50% & 'extra' | <b>"))
        self.assertEqual(file.move_id.invoice_line_ids.account_id, self.maintenance_account)

    def test_line_with_only_a_product_is_recognized(self):
        """The description of such a line is empty: the product name is in the label."""
        product = self.env["product.product"].create({"name": "Hydraulic filter", "purchase_ok": True})
        bill = self.make_posted_bill(self.vendor, "0009-00000003", [{"product_id": product.id, "price_unit": 10.0}])
        self.assertFalse(bill.invoice_line_ids.name)
        file = self._run("only_product", self._data("00000904", "Hydraulic filter"))
        self.assertEqual(file.move_id.invoice_line_ids.product_id, product)
        self.assertEqual(file.move_id.invoice_line_ids.name, "Hydraulic filter")

    # -- vendors ---------------------------------------------------------------------------

    def test_person_is_found_by_cuil(self):
        cuit = valid_cuit("2012345678")
        person = self.env["res.partner"].create(
            {
                "name": "Persona de Prueba",
                "country_id": self.env.ref("base.ar").id,
                "additional_identifiers": {"AR_CUIL": cuit},
                "l10n_ar_afip_responsibility_type_id": self.env.ref("l10n_ar.res_IVARI").id,
            }
        )
        file = self._run("cuil", self._data("00000905", "Fees", vat=cuit, name="Otro nombre impreso"))
        self.assertEqual(file.move_id.partner_id, person)

    def test_person_with_another_document_is_not_taken_by_name(self):
        self.ai_user.group_ids += self.env.ref("base.group_partner_manager")
        other = self.env["res.partner"].create(
            {
                "name": "Persona de Prueba",
                "country_id": self.env.ref("base.ar").id,
                "additional_identifiers": {"AR_CUIL": valid_cuit("2012345678")},
            }
        )
        cuit = valid_cuit("2012345679")
        file = self._run("other_cuil", self._data("00000906", "Fees", vat=cuit, name="Persona de Prueba"))
        self.assertNotEqual(file.move_id.partner_id, other)
        self.assertEqual(file.move_id.partner_id.vat, cuit)

    def test_foreign_tax_id_is_kept_as_printed(self):
        self.ai_user.group_ids += self.env.ref("base.group_partner_manager")
        data = self._data(
            "00000907", "Licences", vat=None, name="Foreign Vendor GmbH", country_code="DE",
            vat_condition="foreign", foreign_tax_id="HRB 12345",
        )
        partner = self._run("foreign", data).move_id.partner_id
        self.assertEqual((partner.name, partner.country_id.code), ("Foreign Vendor GmbH", "DE"))
        self.assertIn("12345", partner.vat or "")
        self.assertEqual(partner.l10n_ar_afip_code, "91", "foreign identification")

    def test_fiscal_position_configured_on_the_vendor_wins(self):
        positions = self.env["account.fiscal.position"].create([{"name": "Last bill"}, {"name": "Configured"}])
        self.make_posted_bill(
            self.vendor, "0009-00000003", [{"name": "Service", "price_unit": 10.0}], fiscal_position_id=positions[0].id
        )
        file = self._run("last_position", self._data("00000908", "Service"))
        self.assertEqual(file.move_id.fiscal_position_id, positions[0], "instead of the domestic one of every vendor")
        self.vendor.with_company(self.company).property_account_position_id = positions[1]
        file = self._run("own_position", self._data("00000909", "Service"))
        self.assertEqual(file.move_id.fiscal_position_id, positions[1])

    # -- access and views ------------------------------------------------------------------

    def test_access_rights(self):
        expected = {
            ("account.ai.import.batch", self.ai_user): "rc",
            ("account.ai.import.batch", self.ai_manager): "rwcu",
            ("account.ai.import.file", self.ai_user): "r",
            ("account.ai.import.file", self.ai_manager): "rwcu",
            ("account.ai.import.log", self.ai_user): "",
            ("account.ai.import.log", self.ai_manager): "ru",
            ("account.ai.import.wizard", self.ai_user): "rwcu",
        }
        for (model, user), allowed in expected.items():
            for letter, operation in zip("rwcu", ("read", "write", "create", "unlink"), strict=True):
                with self.subTest(model=model, user=user.login, operation=operation):
                    self.assertEqual(self.env[model].with_user(user).has_access(operation), letter in allowed)

    def test_every_view_loads(self):
        views = self.env["ir.model.data"].search(
            [("module", "=", "account_vendor_bill_ai_import"), ("model", "=", "ir.ui.view")]
        )
        records = self.env["ir.ui.view"].browse(views.mapped("res_id"))
        self.assertGreater(len(records), 5)
        for view in records:
            with self.subTest(view=view.name):
                main = view.inherit_id or view
                self.assertTrue(self.env[view.model].get_view(main.id, main.type)["arch"])
