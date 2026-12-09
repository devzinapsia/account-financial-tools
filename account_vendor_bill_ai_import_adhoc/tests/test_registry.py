from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account_vendor_bill_ai_import.tests.common import AiImportCommon, pdf_bytes
from odoo.addons.account_vendor_bill_ai_import.tests.test_fiscal import valid_cuit


@tagged("post_install", "-at_install")
class TestAiImportRegistry(AiImportCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ai_user.group_ids += cls.env.ref("base.group_partner_manager")

    def _import_new_vendor(self, tag, cuit, name):
        data = self.invoice_data(number="0000%04d" % (len(self.answers) + 1))
        data["issuer"].update(vat=cuit, name=name, vat_condition="responsable_inscripto")
        self.answers[tag] = data
        batch = self.make_batch([("%s.pdf" % tag, pdf_bytes(tag))])
        self.run_cron()
        return batch.file_ids

    def test_new_vendor_is_completed_from_the_registry(self):
        calls = []

        def padron(partner):
            calls.append((partner.vat, partner.env.uid))
            return {
                "name": "PROVEEDOR REGISTRADO SA",
                "street": "Calle Real 123",
                "city": "Ciudad Autónoma de Buenos Aires",
                "zip": "",
                "l10n_ar_afip_responsibility_type_id": self.env.ref("l10n_ar.res_IVARI").id,
            }

        self.patch(type(self.env["res.partner"]), "get_data_from_padron_afip", padron)
        cuit = valid_cuit("3070000011")
        file = self._import_new_vendor("padron_ok", cuit, "Proveedor Registrado")
        partner = file.move_id.partner_id
        self.assertEqual(calls, [(cuit, self.ai_user.id)], "the registry is queried as the batch user")
        self.assertEqual(partner.name, "PROVEEDOR REGISTRADO SA")
        self.assertEqual(partner.street, "Calle Real 123")
        self.assertIn("completed with the ARCA tax registry", file.warning_message)
        review = self.review_items(file)
        self.assertEqual(len(review), 1, file.warning_message)
        self.assertIn("No account could be learned", review[0], "the vendor itself is information only")

    def test_registry_failure_keeps_the_vendor_from_the_invoice(self):
        def padron(partner):
            raise UserError("Please configure an ARCA Certificate in order to continue")

        self.patch(type(self.env["res.partner"]), "get_data_from_padron_afip", padron)
        cuit = valid_cuit("3070000012")
        file = self._import_new_vendor("padron_ko", cuit, "Sin Padron SA")
        partner = file.move_id.partner_id
        self.assertEqual(partner.name, "Sin Padron SA")
        self.assertEqual(partner.vat, cuit)
        self.assertIn("The ARCA tax registry lookup failed: Please configure an ARCA Certificate", file.warning_message)
        self.assertEqual(file.state, "warning")
