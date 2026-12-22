from unittest import mock

from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import ConnectTimeout, ReadTimeout
from zeep.exceptions import Fault

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.l10n_ar_arca_status_monitor.models.arca_service_status import PARAM_PREFIX
from odoo.addons.l10n_ar_edi.tests.common import TestArEdiCommon


@tagged("post_install", "post_install_l10n", "-at_install")
class TestArcaRequestFailure(TestArEdiCommon):
    """Post an invoice through l10n_ar_edi with a mocked ARCA: a lost
    connection while asking for the CAE changes the status."""

    @classmethod
    @TestArEdiCommon.setup_afip_ws("wsfe")
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.res_partner_adhoc
        cls.journal = cls._create_journal("wsfe")
        cls.env["ir.config_parameter"].sudo().set_bool(PARAM_PREFIX + "enabled", True)
        cls.company_ri.l10n_ar_afip_ws_crt_id = cls.ar_certificate_1
        cls.env["arca.service.status"].search([]).unlink()

    def _post_with_error(self, error):
        client = mock.MagicMock()
        client.service["FECAESolicitar"].side_effect = error
        transport = mock.MagicMock(xml_request="<request/>", xml_response=None)
        connection = mock.MagicMock()
        connection._get_client.return_value = (client, {}, transport)
        registry = self.env.registry
        self.patch(registry["res.company"], "_l10n_ar_get_connection", lambda company, afip_ws: connection)
        self.patch(registry["account.move"], "wsfe_get_cae_request", lambda move, client: {
            "FeCabReq": {"CantReg": 1, "PtoVta": 1, "CbteTipo": 1},
            "FeDetReq": [{"FECAEDetRequest": {"CbteDesde": 5, "CbteFch": "20261201", "ImpTotal": "121.00"}}],
        })
        self.patch(
            registry["account.journal"], "_l10n_ar_get_arca_last_number",
            lambda journal, client, auth, document_type: (4, []),
        )
        self.patch(
            registry["account.journal"], "_l10n_ar_consult_arca_document",
            lambda journal, client, auth, document_type, number: (None, []),
        )
        invoice = self._create_invoice_ar(journal_id=self.journal)
        message = ""
        with self.enter_registry_test_mode(), mute_logger("odoo.addons.l10n_ar_edi.models.account_move"):
            try:
                invoice.with_context(l10n_ar_invoice_skip_commit=True).action_post()
            except UserError as user_error:
                message = str(user_error)
        self.assertTrue(message, "l10n_ar_edi still tells the user what happened.")
        return self.env["arca.service.status"].search([("service", "=", "wsfe"), ("environment", "=", "testing")])

    def test_lost_answer(self):
        status = self._post_with_error(ReadTimeout("Read timed out"))
        self.assertEqual((status.state, status.state_reason), ("degraded", "request"))
        self.assertIn("Read timed out", status.last_error)

    def test_no_connection(self):
        for error in (ConnectTimeout("Connect timed out"), RequestsConnectionError("Connection refused")):
            with self.subTest(error=error):
                self.env["arca.service.status"].search([]).unlink()
                self.assertEqual(self._post_with_error(error).state_reason, "request")

    def test_business_fault(self):
        self.assertFalse(self._post_with_error(Fault("CUIT not authorized")), "ARCA answered: it is not an outage.")

    def test_last_number_error(self):
        """The failure while reading the last number is the cause of the
        UserError of l10n_ar_edi."""
        error = UserError("We could not get the last number")
        error.__cause__ = ReadTimeout("Read timed out")
        moves = self.env["account.move"]
        with (
            mock.patch.object(type(moves), "_l10n_ar_arca_status_targets", return_value={("wsfe", "testing")}),
            mock.patch(
                "odoo.addons.l10n_ar_edi.models.account_move.AccountMove._post", autospec=True, side_effect=error
            ),
            self.enter_registry_test_mode(),
        ):
            try:
                moves._post()
                self.fail("The error must reach the user")
            except UserError as raised:
                self.assertIs(raised, error)
        self.assertEqual(self.env["arca.service.status"].search([("service", "=", "wsfe")]).state, "degraded")
