from unittest import mock

from odoo import Command
from odoo.tests import tagged

from ..models.ai_import_history import similarity
from .common import AiImportCommon, pdf_bytes
from .test_fiscal import valid_cuit


@tagged("post_install", "-at_install")
class TestAiImportHistory(AiImportCommon):
    def _run(self, tag, data):
        self.answers[tag] = data
        batch = self.make_batch([("%s.pdf" % tag, pdf_bytes(tag))])
        self.run_cron()
        return batch.file_ids

    def _data(self, number, description="Maintenance service", **line):
        data = self.invoice_data(number=number)
        data["lines"][0].update(description=description, **line)
        return data

    def _new_vendor(self, prefix, name):
        return self.env["res.partner"].create(
            {
                "name": name,
                "vat": valid_cuit(prefix),
                "l10n_latam_identification_type_id": self.env.ref("l10n_ar.it_cuit").id,
                "l10n_ar_afip_responsibility_type_id": self.env.ref("l10n_ar.res_IVARI").id,
            }
        )

    def _data_for(self, vendor, number, description):
        data = self._data(number, description)
        data["issuer"].update(vat=vendor.vat, name=vendor.name)
        return data

    def test_similarity(self):
        self.assertEqual(similarity("servicio mes 11 2026", "servicio mes 11 2026"), 1.0)
        self.assertGreaterEqual(similarity("servicio mes 11 2026", "servicio mes 10 2026"), 0.5)
        self.assertLess(similarity("repuestos varios", "servicio de mantenimiento"), 0.5)

    # -- accounts -----------------------------------------------------------------------

    def _no_odoo_prediction(self):
        model = type(self.env["account.move.line"])
        if hasattr(model, "_predict_specific_account"):
            self.patch(model, "_predict_specific_account", lambda *args, **kwargs: False)

    def test_account_from_an_identical_previous_line(self):
        self._no_odoo_prediction()
        file = self._run("same", self._data("00000201"))
        line = file.move_id.invoice_line_ids
        self.assertEqual(line.account_id, self.maintenance_account)
        self.assertEqual(file.state, "done", file.warning_message)
        self.assertIn('taken from a similar line on a previous bill ("Maintenance service")', file.warning_message)
        self.assertEqual(line.tax_ids, self.vat_21, "the VAT read from the invoice is kept")

    def test_account_from_a_similar_previous_line(self):
        self._no_odoo_prediction()
        file = self._run("similar", self._data("00000202", "Maintenance service november"))
        self.assertEqual(file.move_id.invoice_line_ids.account_id, self.maintenance_account)

    def test_account_from_the_vendor_single_account(self):
        self._no_odoo_prediction()
        file = self._run("single", self._data("00000203", "Spare parts"))
        self.assertEqual(file.move_id.invoice_line_ids.account_id, self.maintenance_account)
        self.assertIn("the only account used on the vendor's previous bills", file.warning_message)

    def test_odoo_prediction_comes_first(self):
        predicted = self.env["account.account"].create(
            {"name": "Predicted expenses", "code": "599902", "account_type": "expense"}
        )
        model = type(self.env["account.move.line"])
        with mock.patch.object(model, "_predict_specific_account", create=True, return_value=predicted.id):
            file = self._run("predicted", self._data("00000204"))
        self.assertEqual(file.move_id.invoice_line_ids.account_id, predicted)
        self.assertIn("predicted by Odoo", file.warning_message)

    def test_no_history_uses_the_journal_account_and_requires_review(self):
        self._no_odoo_prediction()
        vendor = self._new_vendor("3055555555", "Sin Historial SA")
        file = self._run("nohistory", self._data_for(vendor, "00000205", "Maintenance service"))
        self.assertEqual(file.state, "warning")
        self.assertIn('No account could be learned for: "Maintenance service"', file.warning_message)
        self.assertEqual(file.move_id.invoice_line_ids.account_id, self.journal.default_account_id)

    def test_prediction_without_history_requires_review(self):
        if not hasattr(type(self.env["account.move.line"]), "_predict_specific_account"):
            self.skipTest("Odoo's account prediction needs the Accounting app")
        courier = self.env["account.account"].create(
            {"name": "Courier deliveries", "code": "599903", "account_type": "expense"}
        )
        vendor = self._new_vendor("3099999999", "Mensajeria SA")
        file = self._run("names", self._data_for(vendor, "00000213", "Courier deliveries"))
        self.assertEqual(file.move_id.invoice_line_ids.account_id, courier)
        self.assertIn(
            "suggested by Odoo from the account names, because the vendor has no previous bills",
            "\n".join(self.review_items(file)),
        )

    # -- products -----------------------------------------------------------------------

    def test_product_by_vendor_code(self):
        product = self.env["product.product"].create(
            {
                "name": "Hydraulic filter",
                "purchase_ok": True,
                "seller_ids": [Command.create({"partner_id": self.vendor.id, "product_code": "HF-10"})],
            }
        )
        file = self._run("code", self._data("00000206", "Filtro hidráulico", vendor_code="HF-10"))
        line = file.move_id.invoice_line_ids
        self.assertEqual(line.product_id, product)
        self.assertEqual(line.name, "Filtro hidráulico")
        self.assertAlmostEqual(line.price_unit, 1000.0)
        self.assertEqual(line.tax_ids, self.vat_21)
        self.assertIn("identified by the vendor's product code", file.warning_message)

    def test_product_by_identical_previous_line(self):
        product = self.env["product.product"].create({"name": "Oil 20W50", "purchase_ok": True})
        self.make_posted_bill(
            self.vendor, "0009-00000003", [{"name": "Aceite 20W50 x 4L", "price_unit": 80.0, "product_id": product.id}]
        )
        file = self._run("prodhist", self._data("00000207", "ACEITE 20w50 x 4l"))
        self.assertEqual(file.move_id.invoice_line_ids.product_id, product)
        self.assertIn("identified by an identical line on a previous bill", file.warning_message)

    def test_unknown_product_is_never_created(self):
        count = self.env["product.product"].search_count([])
        file = self._run("noproduct", self._data("00000208", "Something never bought", vendor_code="ZZ-404"))
        self.assertFalse(file.move_id.invoice_line_ids.product_id)
        self.assertEqual(self.env["product.product"].search_count([]), count)

    # -- header -------------------------------------------------------------------------

    def test_payment_term_and_fiscal_position_from_the_last_bill(self):
        vendor = self._new_vendor("3066666666", "Con Historial SA")
        term = self.env.ref("account.account_payment_term_30days")
        position = self.env["account.fiscal.position"].create({"name": "Vendor position", "auto_apply": False})
        self.make_posted_bill(
            vendor,
            "0009-00000004",
            [{"name": "Maintenance service", "price_unit": 100.0, "account_id": self.maintenance_account.id}],
            invoice_payment_term_id=term.id,
            fiscal_position_id=position.id,
        )
        file = self._run("header", self._data_for(vendor, "00000209", "Maintenance service"))
        move = file.move_id
        self.assertEqual(move.invoice_payment_term_id, term)
        self.assertEqual(move.fiscal_position_id, position)
        self.assertIn("Payment term %s taken from the vendor's last bill." % term.display_name, file.warning_message)
        self.assertIn("Fiscal position Vendor position taken from the vendor's last bill.", file.warning_message)

    # -- analytics ------------------------------------------------------------------------

    def test_analytic_is_taken_for_information(self):
        self.company.ai_import_bill_state = "post"
        plan = self.env["account.analytic.plan"].create({"name": "Cost centers"})
        plant = self.env["account.analytic.account"].create({"name": "Plant", "plan_id": plan.id})
        vendor = self._new_vendor("3077777777", "Analitica SA")
        self.make_posted_bill(
            vendor,
            "0009-00000005",
            [
                {
                    "name": "Electricity",
                    "price_unit": 100.0,
                    "account_id": self.maintenance_account.id,
                    "analytic_distribution": {str(plant.id): 100},
                }
            ],
        )
        file = self._run("analytic", self._data_for(vendor, "00000210", "Electricity"))
        move = file.move_id
        self.assertEqual(move.invoice_line_ids.analytic_distribution, {str(plant.id): 100})
        self.assertIn(
            'Analytic Plant for line "Electricity": as on most of the vendor\'s previous bills.', file.warning_message
        )
        self.assertEqual(self.review_items(file), [])
        self.assertEqual(move.state, "posted", "the analytic of the previous bills does not hold the bill")

    def test_automatic_confirmation_does_not_commit(self):
        """l10n_ar_edi commits after asking ARCA, unless told not to: that would end the import's savepoint."""
        self.company.ai_import_bill_state = "post"
        vendor = self._new_vendor("3077777778", "Confirma SA")
        self.make_posted_bill(
            vendor,
            "0009-00000006",
            [{"name": "Electricity", "price_unit": 100.0, "account_id": self.maintenance_account.id}],
        )
        move_model = type(self.env["account.move"])
        original_post = move_model._post

        def post(moves, soft=True):
            if not moves.env.context.get("l10n_ar_invoice_skip_commit"):
                moves.env.cr.commit()  # what l10n_ar_edi does after asking ARCA
            return original_post(moves, soft=soft)

        self.patch(move_model, "_post", post)
        file = self._run("post-no-commit", self._data_for(vendor, "00000218", "Electricity"))
        self.assertEqual(file.move_id.state, "posted", file.warning_message)
        self.assertTrue(file.auto_posted)

    def test_analytic_requires_review_when_the_company_asks_for_it(self):
        self.company.write({"ai_import_bill_state": "post", "ai_import_review_analytic": True})
        plan = self.env["account.analytic.plan"].create({"name": "Reviewed centers"})
        office = self.env["account.analytic.account"].create({"name": "Office", "plan_id": plan.id})
        vendor = self._new_vendor("3077777778", "Revisada SA")
        self.make_posted_bill(
            vendor,
            "0009-00000010",
            [{"name": "Water", "price_unit": 100.0, "account_id": self.maintenance_account.id,
              "analytic_distribution": {str(office.id): 100}}],
        )  # fmt: skip
        file = self._run("analytic-review", self._data_for(vendor, "00000217", "Water"))
        self.assertEqual(file.move_id.invoice_line_ids.analytic_distribution, {str(office.id): 100})
        self.assertIn(
            'Analytic Office for line "Water": as on most of the vendor\'s previous bills.', self.review_items(file)
        )
        self.assertEqual(file.move_id.state, "draft")

    def test_archived_analytic_is_not_suggested(self):
        plan = self.env["account.analytic.plan"].create({"name": "Old centers"})
        old = self.env["account.analytic.account"].create({"name": "Closed plant", "plan_id": plan.id})
        vendor = self._new_vendor("3088888888", "Archivada SA")
        self.make_posted_bill(
            vendor,
            "0009-00000006",
            [{"name": "Gas", "price_unit": 100.0, "account_id": self.maintenance_account.id,
              "analytic_distribution": {str(old.id): 100}}],
        )  # fmt: skip
        old.active = False
        file = self._run("archived", self._data_for(vendor, "00000211", "Gas"))
        self.assertFalse(file.move_id.invoice_line_ids.analytic_distribution)

    def test_vehicle_is_suggested_when_fleet_is_installed(self):
        if "vehicle_id" not in self.env["account.move.line"]._fields:
            self.skipTest("account_fleet is not installed")
        self.env.user.group_ids += self.env.ref("fleet.fleet_group_manager")  # posting creates vehicle services
        self.ai_user.group_ids += self.env.ref("fleet.fleet_group_user")
        brand = self.env["fleet.vehicle.model.brand"].sudo().create({"name": "Test brand"})
        model = self.env["fleet.vehicle.model"].sudo().create({"name": "Test model", "brand_id": brand.id})
        truck = self.env["fleet.vehicle"].sudo().create({"model_id": model.id, "license_plate": "AB123CD"})
        old_car = self.env["fleet.vehicle"].sudo().create({"model_id": model.id, "license_plate": "ZZ999ZZ"})
        vendor = self._new_vendor("3011111112", "Gomeria SA")
        for number, name, vehicle in (("0009-00000007", "Tyre change", truck), ("0009-00000008", "Oil change", old_car)):
            self.make_posted_bill(
                vendor, number,
                [{"name": name, "price_unit": 100.0, "account_id": self.maintenance_account.id, "vehicle_id": vehicle.id}],
            )  # fmt: skip
        old_car.active = False
        file = self._run("vehicle", self._data_for(vendor, "00000214", "Tyre change"))
        self.assertEqual(file.move_id.invoice_line_ids.vehicle_id, truck)
        self.assertIn("AB123CD", "\n".join(self.review_items(file)))
        other = self._run("oldcar", self._data_for(vendor, "00000215", "Oil change"))
        self.assertFalse(other.move_id.invoice_line_ids.vehicle_id, "archived vehicles are not suggested")

    def test_vehicle_the_user_cannot_see_is_not_suggested(self):
        if "vehicle_id" not in self.env["account.move.line"]._fields:
            self.skipTest("account_fleet is not installed")
        self.ai_user.group_ids -= self.env.ref("fleet.fleet_group_user") | self.env.ref("fleet.fleet_group_manager")
        self.env.user.group_ids += self.env.ref("fleet.fleet_group_manager")
        brand = self.env["fleet.vehicle.model.brand"].sudo().create({"name": "Hidden brand"})
        model = self.env["fleet.vehicle.model"].sudo().create({"name": "Hidden model", "brand_id": brand.id})
        van = self.env["fleet.vehicle"].sudo().create({"model_id": model.id, "license_plate": "CC111CC"})
        vendor = self._new_vendor("3012121212", "Lavadero SA")
        self.make_posted_bill(
            vendor, "0009-00000009",
            [{"name": "Car wash", "price_unit": 100.0, "account_id": self.maintenance_account.id, "vehicle_id": van.id}],
        )  # fmt: skip
        file = self._run("hiddenvan", self._data_for(vendor, "00000216", "Car wash"))
        self.assertTrue(file.move_id, file.error_message)
        self.assertFalse(file.move_id.invoice_line_ids.vehicle_id)

    # -- VAT --------------------------------------------------------------------------------

    def test_vat_from_history_when_the_rate_is_unreadable(self):
        data = self._data("00000212", vat_rate=None, vat_treatment="unknown")
        data["taxes"] = []
        data["totals"].update(taxes_total=0.0, total=1000.0)
        file = self._run("vathist", data)
        self.assertEqual(file.move_id.invoice_line_ids.tax_ids, self.vat_21)
        self.assertIn("The VAT of a similar line on a previous bill was used", file.warning_message)
        self.assertEqual(file.state, "warning")
