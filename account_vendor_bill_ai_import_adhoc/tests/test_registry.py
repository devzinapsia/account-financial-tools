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

    def test_registry_lookup_does_not_commit(self):
        """A new ARCA token makes l10n_ar_edi commit, unless the lookup tells it not to."""

        def padron(partner):
            if not partner.env.context.get("l10n_ar_invoice_skip_commit"):
                partner.env.cr.commit()  # what l10n_ar_edi does after logging in to ARCA again
            return {"name": "PROVEEDOR CON TOKEN NUEVO SA"}

        self.patch(type(self.env["res.partner"]), "get_data_from_padron_afip", padron)
        file = self._import_new_vendor("padron_token", valid_cuit("3070000014"), "Proveedor Token")
        self.assertEqual(file.move_id.partner_id.name, "PROVEEDOR CON TOKEN NUEVO SA")
        self.assertNotIn("lookup failed", file.warning_message)

    def _record_arca_logins(self, error=None):
        logins = []

        def get_connection(company, service):
            logins.append((service, bool(company.env.context.get("l10n_ar_invoice_skip_commit"))))
            if error:
                raise error
            return company.env["l10n_ar.afipws.connection"]

        self.patch(type(self.env["res.company"]), "_l10n_ar_get_connection", get_connection)
        self.patch(type(self.env["res.partner"]), "get_data_from_padron_afip", lambda partner: {})
        return logins

    def test_arca_login_for_a_new_vendor_happens_before_the_import(self):
        """The token is renewed (and committed by l10n_ar_edi) before the import's savepoints."""
        logins = self._record_arca_logins()
        file = self._import_new_vendor("login_new", valid_cuit("3070000015"), "Login Nuevo SA")
        self.assertTrue(file.move_id)
        self.assertEqual(logins, [("ws_sr_constancia_inscripcion", False)])

    def test_no_arca_login_for_a_known_vendor(self):
        logins = self._record_arca_logins()
        cuit = valid_cuit("3070000016")
        self._import_new_vendor("login_first", cuit, "Login Conocido SA")
        logins.clear()
        self._import_new_vendor("login_second", cuit, "Login Conocido SA")
        self.assertEqual(logins, [])

    def test_arca_login_for_the_required_verification(self):
        self.company.write({"ai_import_bill_state": "post", "l10n_ar_afip_verification_type": "required"})
        logins = self._record_arca_logins()
        cuit = valid_cuit("3070000016")
        self._import_new_vendor("verify_first", cuit, "Verifica SA")
        logins.clear()
        self._import_new_vendor("verify_second", cuit, "Verifica SA")
        self.assertEqual(logins[0], ("wscdc", False), "renewed before the import, without the skip")
        self.assertNotIn(("ws_sr_constancia_inscripcion", False), logins, "the vendor is known")

    def test_failed_arca_login_does_not_stop_the_import(self):
        self._record_arca_logins(error=UserError("The ARCA certificate is expired"))
        file = self._import_new_vendor("login_ko", valid_cuit("3070000017"), "Login Fallido SA")
        self.assertTrue(file.move_id)
        self.assertEqual(file.move_id.partner_id.name, "Login Fallido SA")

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
