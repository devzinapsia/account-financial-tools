from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from ..ai_import_core import checks
from ..models.ai_import_taxes import province_suffix
from ..models.ai_import_vendor import normalize_company_name
from .common import AiImportCommon, pdf_bytes


def valid_cuit(prefix):
    """A CUIT with a valid check digit from its first 10 digits."""
    for last in range(10):
        candidate = "%s%s" % (prefix, last)
        if checks.is_valid_cuit(candidate):
            return candidate
    raise ValueError(prefix)


def vat(label, rate, base, amount):
    return {
        "tax_kind": "vat", "label": label, "jurisdiction": None, "base": base, "rate": rate,
        "amount": amount, "included_in_line_prices": False,
    }  # fmt: skip


def perception(kind, label, jurisdiction, base, amount):
    return {
        "tax_kind": kind, "label": label, "jurisdiction": jurisdiction, "base": base, "rate": None,
        "amount": amount, "included_in_line_prices": False,
    }  # fmt: skip


@tagged("post_install", "-at_install")
class TestAiImportFiscal(AiImportCommon):
    def _run(self, tag, data):
        self.answers[tag] = data
        batch = self.make_batch([("%s.pdf" % tag, pdf_bytes(tag))])
        self.run_cron()
        return batch.file_ids

    def _group_amounts(self, move):
        return {
            group["id"]: group["tax_amount_currency"]
            for subtotal in move.tax_totals["subtotals"]
            for group in subtotal["tax_groups"]
        }

    def _company_group(self, name):
        return self.env.ref("account.%s_tax_group_%s" % (self.company.id, name))

    def _allow_contact_creation(self):
        self.ai_user.group_ids += self.env.ref("base.group_partner_manager")

    def _review_messages(self, move):
        return " ".join(str(m.body) for m in move.message_ids if "Check before confirming" in str(m.body))

    # -- pure helpers -------------------------------------------------------------------

    def test_name_and_province_normalization(self):
        self.assertEqual(normalize_company_name("Acme S.A."), normalize_company_name("ACME SA"))
        self.assertEqual(normalize_company_name("Metalúrgica Sur S.R.L."), "metalurgica sur")
        self.assertNotEqual(normalize_company_name("Acme Norte SA"), normalize_company_name("Acme SA"))
        self.assertEqual(province_suffix("Ciudad Autónoma de Buenos Aires"), "caba")
        self.assertEqual(province_suffix("Pcia. de Buenos Aires"), "ba")
        self.assertEqual(province_suffix("ARBA"), "ba")
        self.assertEqual(province_suffix("901"), "caba")
        self.assertEqual(province_suffix("Percep.IIBB CF RG 155/2010"), "caba")
        self.assertEqual(province_suffix("C.A.B.A."), "caba")
        self.assertIsNone(province_suffix("Percepción IVA RG 2408"), "no province in the label")
        self.assertEqual(province_suffix("Santa Fe"), "sf")
        self.assertIsNone(province_suffix("Atlantis"))

    # -- taxes --------------------------------------------------------------------------

    def test_vat_and_perceptions_match_the_invoice(self):
        data = self.invoice_data(number="00000101")
        base_line = data["lines"][0]
        data["lines"] = [
            dict(base_line, description="Service", price_unit=1000.0, subtotal=1000.0, vat_rate=21.0),
            dict(base_line, description="Books", price_unit=500.0, subtotal=500.0, vat_rate=10.5),
        ]
        data["taxes"] = [
            vat("IVA 21%", 21.0, 1000.0, 210.40),  # rounded differently on the invoice: within the tolerance
            vat("IVA 10,5%", 10.5, 500.0, 52.5),
            perception("gross_income_perception", "Percepción IIBB", "Ciudad Autónoma de Buenos Aires", 1500.0, 45.0),
            perception("vat_perception", "Percepción IVA", None, 1500.0, 30.0),
        ]
        data["totals"]["total"] = 1837.9
        file = self._run("full", data)
        move = file.move_id

        self.assertEqual(file.state, "done", file.warning_message)
        self.assertAlmostEqual(move.amount_total, 1837.9)
        amounts = self._group_amounts(move)
        self.assertAlmostEqual(amounts[self._company_group("iva_21").id], 210.40)
        self.assertAlmostEqual(amounts[self._company_group("iva_105").id], 52.5)
        self.assertAlmostEqual(amounts[self._company_group("percepcion_iibb_caba").id], 45.0)
        self.assertAlmostEqual(amounts[self._company_group("percepcion_iva").id], 30.0)
        for line in move.invoice_line_ids:
            self.assertEqual(len(line.tax_ids.filtered(lambda t: t.tax_group_id.l10n_ar_vat_afip_code)), 1)

    def test_perceptions_of_each_province_on_its_own_base(self):
        """Telephone bill: the gross income base is split between provinces; "CF" is the city of Buenos Aires."""
        data = self.invoice_data(number="00000103")
        line = data["lines"][0]
        data["lines"] = [
            dict(line, description="Control Empresas 6 GB F", quantity=5.0, price_unit=44370.0, subtotal=221850.0,
                 vat_rate=27.0),
            # The bonus is a row of its own, not a discount column: a negative line.
            dict(line, description="Bonificacion Plan Control 50% x 6M", quantity=1.0, price_unit=-110925.0,
                 subtotal=-110925.0, vat_rate=27.0),
        ]
        data["taxes"] = [
            perception("gross_income_perception", "Percep.IIBB CF RG 155/2010", None, 88740.0, 2662.20),
            perception("gross_income_perception", "Percepción Ingresos Brutos Rio Negro", None, 22185.0, 1109.25),
            vat("IVA 27,00%", 27.0, 110925.0, 29949.75),
            perception("vat_perception", "Percepción I.V.A.", None, 110925.0, 3327.75),
        ]
        data["totals"].update(net_taxed=110925.0, taxes_total=37048.95, total=147973.95)
        file = self._run("two_provinces", data)
        move = file.move_id

        amounts = self._group_amounts(move)
        self.assertAlmostEqual(amounts[self._company_group("percepcion_iibb_caba").id], 2662.20)
        self.assertAlmostEqual(amounts[self._company_group("percepcion_iibb_rn").id], 1109.25)
        self.assertAlmostEqual(amounts[self._company_group("percepcion_iva").id], 3327.75)
        self.assertAlmostEqual(move.amount_total, 147973.95)
        self.assertEqual(move.invoice_line_ids.mapped("discount"), [0.0, 0.0])
        self.assertEqual(move.invoice_line_ids.mapped("price_subtotal"), [221850.0, -110925.0])
        self.assertNotIn("Tax not loaded", file.warning_message or "")

    def test_tax_that_cannot_be_loaded_is_explained(self):
        data = self.invoice_data(number="00000102")
        data["taxes"].append(perception("gross_income_perception", "Percepción IIBB", "Atlantis", 1000.0, 30.0))
        data["totals"]["total"] = 1240.0
        file = self._run("atlantis", data)
        self.assertEqual(file.state, "warning")
        self.assertIn(
            "Tax not loaded: Percepción IIBB (Atlantis), amount 30.0, base 1000.0. "
            "Load it in the tax summary at the bottom of the bill.",
            file.warning_message,
        )
        self.assertIn("differs from the invoice total", file.warning_message)
        self.assertIn("Requires review", self._review_messages(file.move_id))

    def test_vat_far_from_the_invoice_requires_review(self):
        data = self.invoice_data(number="00000103")
        data["taxes"][0]["amount"] = 250.0
        data["totals"]["total"] = 1250.0
        file = self._run("vat_off", data)
        self.assertEqual(file.state, "warning")
        self.assertIn("the bill computes 210.0 and the invoice shows 250.0", file.warning_message)
        self.assertAlmostEqual(file.move_id.amount_total, 1210.0, msg="out of tolerance: never forced")

    def test_c_invoice_uses_vat_not_applicable(self):
        cuit = valid_cuit("2033333333")
        vendor = self.env["res.partner"].create(
            {
                "name": "Monotributista Test",
                "vat": cuit,
                "l10n_latam_identification_type_id": self.env.ref("l10n_ar.it_cuit").id,
                "l10n_ar_afip_responsibility_type_id": self.env.ref("l10n_ar.res_RM").id,
            }
        )
        data = self.invoice_data(doc_type_code="11", letter="C", number="00000104")
        data["issuer"].update(vat=cuit, name="Monotributista Test", vat_condition="monotributo")
        data["lines"][0].update(vat_rate=None, vat_treatment="unknown")
        data["taxes"] = []
        data["totals"].update(net_taxed=0.0, taxes_total=0.0, total=1000.0)
        file = self._run("fc", data)
        move = file.move_id
        self.assertEqual(move.partner_id, vendor)
        self.assertEqual(move.l10n_latam_document_type_id.code, "11")
        self.assertEqual(move.invoice_line_ids.tax_ids.tax_group_id.l10n_ar_vat_afip_code, "0")
        self.assertAlmostEqual(move.amount_total, 1000.0)
        review = self.review_items(file)
        self.assertEqual(len(review), 1, file.warning_message)
        self.assertIn("No account could be learned", review[0], "a vendor without history: only its account")

    def test_foreign_currency_uses_the_invoice_rate(self):
        usd = self.env.ref("base.USD")
        usd.active = True
        file = self._run("usd", self.invoice_data(number="00000105", currency="USD", exchange_rate=1000.0))
        move = file.move_id
        self.assertEqual(move.currency_id, usd)
        self.assertAlmostEqual(move.invoice_currency_rate, 0.001)
        self.assertAlmostEqual(abs(move.amount_total_signed), 1210000.0)
        self.assertIn("Exchange rate taken from the invoice: 1000.0", file.warning_message)

    # -- vendor -------------------------------------------------------------------------

    def test_vendor_found_by_name_when_the_cuit_is_unreadable(self):
        data = self.invoice_data(number="00000201")
        data["issuer"].update(vat="3071429569", name="Adhoc S.A.")  # one digit missing
        file = self._run("by_name", data)
        self.assertEqual(file.move_id.partner_id, self.vendor)
        self.assertIn("was found by its name", file.warning_message)
        self.assertEqual(file.state, "warning")

    def test_ambiguous_name_leaves_the_vendor_empty(self):
        partners = self.env["res.partner"]
        partners.create({"name": "Distribuidora Norte SRL"})
        partners.create({"name": "DISTRIBUIDORA NORTE S.R.L."})
        data = self.invoice_data(number="00000202")
        data["issuer"].update(vat=None, name="Distribuidora Norte S.R.L.")
        file = self._run("ambiguous", data)
        self.assertFalse(file.move_id.partner_id)
        self.assertIn("Several contacts match the vendor name", file.warning_message)

    def test_new_vendor_is_created_from_the_invoice(self):
        self._allow_contact_creation()
        cuit = valid_cuit("3070000001")
        data = self.invoice_data(number="00000203")
        data["issuer"].update(vat=cuit, name="Nuevo Proveedor SA", address="Av. Siempre Viva 742")
        file = self._run("new_vendor", data)
        partner = file.move_id.partner_id
        self.assertEqual(partner.vat, cuit)
        self.assertEqual(partner.l10n_latam_identification_type_id, self.env.ref("l10n_ar.it_cuit"))
        self.assertEqual(partner.l10n_ar_afip_responsibility_type_id, self.env.ref("l10n_ar.res_IVARI"))
        self.assertEqual(partner.street, "Av. Siempre Viva 742")
        self.assertEqual(partner.create_uid, self.ai_user)
        self.assertEqual(file.move_id.l10n_latam_document_type_id.code, "1")
        self.assertTrue(partner.message_ids.filtered(lambda m: "Created by the AI vendor bill import" in str(m.body)))
        self.assertIn("created with the data printed on the invoice", file.warning_message)
        self.assertEqual(file.state, "warning", "a vendor not checked against ARCA requires review")

        # The next invoice of that vendor finds it by CUIT.
        again = self._run("new_vendor_again", dict(data, document=dict(data["document"], number="00000204")))
        self.assertEqual(again.move_id.partner_id, partner)
        self.assertEqual(self.env["res.partner"].search_count([("vat", "=", cuit)]), 1)

    def test_new_vendor_completed_from_the_registry_is_information_only(self):
        self._allow_contact_creation()
        self.patch(type(self.env["res.partner"]), "_ai_import_complete_from_registry", lambda partner: (True, False))
        data = self.invoice_data(number="00000205")
        data["issuer"].update(vat=valid_cuit("3070000002"), name="Registrado SA")
        file = self._run("registry", data)
        self.assertIn("completed with the ARCA tax registry", file.warning_message)
        review = self.review_items(file)
        self.assertEqual(len(review), 1, file.warning_message)
        self.assertIn("No account could be learned", review[0], "the vendor itself is information only")

    def test_vendor_with_another_cuit_is_not_taken_by_name(self):
        self._allow_contact_creation()
        it_cuit = self.env.ref("l10n_ar.it_cuit")
        other = self.env["res.partner"].create(
            {"name": "Metalurgica Sur SA", "vat": valid_cuit("3070000003"), "l10n_latam_identification_type_id": it_cuit.id}
        )
        new_cuit = valid_cuit("3070000004")
        data = self.invoice_data(number="00000206")
        data["issuer"].update(vat=new_cuit, name="Metalúrgica Sur S.A.")
        file = self._run("other_cuit", data)
        self.assertNotEqual(file.move_id.partner_id, other)
        self.assertEqual(file.move_id.partner_id.vat, new_cuit)

    def test_new_vendor_survives_a_failed_bill(self):
        self._allow_contact_creation()
        cuit = valid_cuit("3070000005")

        def fail(file, data, builder):
            raise UserError("boom")

        self.patch(type(self.env["account.ai.import.file"]), "_create_move", fail)
        data = self.invoice_data(number="00000207")
        data["issuer"].update(vat=cuit, name="Sobreviviente SA")
        with mute_logger("odoo.addons.account_vendor_bill_ai_import.models.ai_import_file"):
            file = self._run("bill_fails", data)
        self.assertEqual(file.state, "error")
        self.assertFalse(file.move_id)
        self.assertEqual(self.env["res.partner"].search_count([("vat", "=", cuit)]), 1)

    # -- confirmation -------------------------------------------------------------------

    def test_draft_mode_never_confirms(self):
        file = self._run("draft_mode", self.invoice_data(number="00000301"))
        self.assertEqual(file.state, "done")
        self.assertEqual(file.move_id.state, "draft")

    def test_confirm_mode_confirms_only_bills_without_review(self):
        self.company.ai_import_bill_state = "post"
        clean = self.invoice_data(number="00000302")
        other_company = self.invoice_data(number="00000303")
        other_company["receiver"]["vat"] = valid_cuit("3070000006")
        self.answers.update(clean=clean, other=other_company)
        batch = self.make_batch([("clean.pdf", pdf_bytes("clean")), ("other.pdf", pdf_bytes("other"))])
        self.run_cron()
        clean_file, other_file = batch.file_ids.sorted("id")
        self.assertEqual(clean_file.move_id.state, "posted")
        self.assertEqual(other_file.move_id.state, "draft")
        self.assertIn("receiver CUIT", other_file.warning_message)
        self.assertTrue(
            other_file.move_id.message_ids.filtered(lambda m: "Not confirmed automatically" in str(m.body))
        )
        summary = batch.message_ids.filtered(lambda m: "AI import finished" in str(m.body))
        self.assertIn("Posted", str(summary.body))

    def test_failed_confirmation_leaves_the_bill_in_draft(self):
        self.company.ai_import_bill_state = "post"

        def fail(moves):
            raise UserError("The period is locked.")

        self.patch(type(self.env["account.move"]), "action_post", fail)
        file = self._run("post_fails", self.invoice_data(number="00000304"))
        self.assertEqual(file.move_id.state, "draft")
        self.assertEqual(file.state, "warning")
        self.assertIn("Could not be confirmed: The period is locked.", file.warning_message)
        self.assertTrue(file.move_id.message_ids.filtered(lambda m: "Could not be confirmed" in str(m.body)))
