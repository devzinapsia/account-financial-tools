from datetime import timedelta
from unittest.mock import patch

import requests
from zeep.exceptions import Fault

from odoo import SUPERUSER_ID, api, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.l10n_ar_arca_status_monitor.models.arca_service_status import (
    ADVISORY_LOCK_KEY,
    CRON_CHECK_XMLID,
    PARAM_PREFIX,
    extract_components,
    is_infrastructure_error,
)

OK = {
    "responded": True,
    "components": {"app_server": "OK", "db_server": "OK", "auth_server": "OK"},
    "elapsed": 0.5,
}
SLOW = dict(OK, elapsed=7.0)
NO_RESPONSE = {"responded": False, "components": None, "elapsed": 10.0, "error": "ReadTimeout: timed out"}
ONE_COMPONENT_ERROR = dict(OK, components={"app_server": "OK", "db_server": "ERROR", "auth_server": "OK"})
ALL_COMPONENTS_ERROR = dict(OK, components={"app_server": "ERR", "db_server": "ERR", "auth_server": "ERR"})


@tagged("post_install", "-at_install")
class TestArcaStatusMonitor(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Status = cls.env["arca.service.status"]
        cls.StatusClass = type(cls.Status)
        params = cls.env["ir.config_parameter"].sudo()
        params.set_bool(PARAM_PREFIX + "enabled", True)
        params.set_int(PARAM_PREFIX + "slow_threshold", 5)
        params.set_int(PARAM_PREFIX + "recovery_interval", 2)
        params.set_int(PARAM_PREFIX + "passive_window", 15)
        # Start every test from a clean state for the services it uses.
        cls.Status.search([("environment", "=", "production")]).unlink()
        cls.ar_company = cls.env["res.company"].create(
            {
                "name": "ARCA monitor test company",
                "country_id": cls.env.ref("base.ar").id,
                "l10n_ar_afip_ws_environment": "production",
            }
        )
        cls.admin = cls.env.ref("base.user_admin")
        cls.admin.company_ids |= cls.ar_company

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _run(self, results=None, in_use=None, origin="cron"):
        """Run a check with mocked SOAP answers: ``results`` maps a service
        to the result its probe returns (OK by default)."""
        results = results or {}
        in_use = in_use or {"production": {"wsfe", "wsaa"}}
        probed = []

        def fake_probe(status):
            probed.append(status.service)
            return results.get(status.service, OK)

        with (
            patch.object(self.StatusClass, "_get_services_in_use", return_value=in_use),
            patch.object(self.StatusClass, "_probe", autospec=True, side_effect=fake_probe),
        ):
            self.assertTrue(self.Status._run_checks(origin=origin))
        return probed

    def _status(self, service="wsfe", environment="production"):
        return self.Status.search([("service", "=", service), ("environment", "=", environment)])

    def _open_incidents(self, status):
        return status.incident_ids.filtered(lambda incident: not incident.date_end)

    # ------------------------------------------------------------------
    # State transitions
    # ------------------------------------------------------------------

    def test_transitions_ok_degraded_down_ok(self):
        self._run({"wsfe": OK})
        status = self._status()
        self.assertEqual(status.state, "ok")
        self.assertFalse(status.incident_ids, "No incident while everything is fine.")
        self.assertTrue(status.last_ok)

        self._run({"wsfe": SLOW})
        self.assertEqual(status.state, "degraded")
        self.assertEqual(status.state_reason, "slow")
        incident = self._open_incidents(status)
        self.assertEqual(len(incident), 1)
        self.assertEqual(incident.state_reached, "degraded")
        self.assertEqual(incident.origin, "cron")

        self._run({"wsfe": NO_RESPONSE})
        self.assertEqual(status.state, "degraded", "One failed check is not enough to be down.")
        self.assertEqual(status.consecutive_failures, 1)
        self.assertFalse(status.down_since)

        self._run({"wsfe": NO_RESPONSE})
        self.assertEqual(status.state, "down", "Two failed checks in a row mean down.")
        self.assertEqual(status.consecutive_failures, 2)
        self.assertTrue(status.down_since)
        self.assertEqual(self._open_incidents(status), incident, "The same incident goes on.")
        self.assertEqual(incident.state_reached, "down")

        self._run({"wsfe": OK})
        self.assertEqual(status.state, "ok", "The first fully correct check is enough to recover.")
        self.assertEqual(status.consecutive_failures, 0)
        self.assertFalse(status.down_since)
        self.assertTrue(incident.date_end, "The incident is closed when the service recovers.")
        self.assertGreaterEqual(incident.duration, 0.0)

    def test_down_requires_consecutive_failures(self):
        self._run({"wsfe": NO_RESPONSE})
        self._run({"wsfe": OK})
        self._run({"wsfe": NO_RESPONSE})
        status = self._status()
        self.assertEqual(status.state, "degraded", "A success in between resets the failure count.")
        self.assertEqual(status.consecutive_failures, 1)

    def test_components(self):
        self._run({"wsfe": ONE_COMPONENT_ERROR})
        status = self._status()
        self.assertEqual(status.state, "degraded")
        self.assertEqual(status.state_reason, "components")
        self.assertEqual(status.db_server, "ERROR")

        self._run({"wsfe": ALL_COMPONENTS_ERROR})
        self.assertEqual(status.state, "down", "All three components failing means down right away.")

    def test_recovery_check_is_scheduled(self):
        cron = self.env.ref(CRON_CHECK_XMLID)
        interval_before = (cron.interval_number, cron.interval_type)
        triggers_before = self.env["ir.cron.trigger"].search([("cron_id", "=", cron.id)])
        self._run({"wsfe": NO_RESPONSE})
        new_triggers = self.env["ir.cron.trigger"].search([("cron_id", "=", cron.id)]) - triggers_before
        self.assertTrue(new_triggers, "A recovery check is scheduled while something is wrong.")
        self.assertGreater(max(new_triggers.mapped("call_at")), fields.Datetime.now() + timedelta(minutes=1))
        self.assertEqual((cron.interval_number, cron.interval_type), interval_before)

        triggers_before = self.env["ir.cron.trigger"].search([("cron_id", "=", cron.id)])
        self._run({"wsfe": OK})
        new_triggers = self.env["ir.cron.trigger"].search([("cron_id", "=", cron.id)]) - triggers_before
        self.assertFalse(new_triggers, "Back to the normal pace once everything is ok.")

    def test_only_services_in_use_are_checked(self):
        self._run(in_use={"production": {"wsfe", "wsfex", "wsaa"}})
        self.assertTrue(self._status("wsfex").in_use)
        probed = self._run(in_use={"production": {"wsfe", "wsaa"}})
        self.assertCountEqual(probed, ["wsfe", "wsaa"])
        self.assertFalse(self._status("wsfex").in_use)

    def test_services_in_use_from_journals(self):
        company_2 = self.env["res.company"].create(
            {
                "name": "ARCA monitor test company 2",
                "country_id": self.env.ref("base.ar").id,
                "l10n_ar_afip_ws_environment": "production",
            }
        )
        journal_model = self.env["account.journal"]
        for company, code, pos_system, active in (
            (self.ar_company, "TFE1", "RAW_MAW", True),
            (company_2, "TFE2", "RAW_MAW", True),
            (company_2, "TFX2", "FEEWS", False),
        ):
            journal = journal_model.create(
                {
                    "name": "ARCA monitor %s" % code,
                    "code": code,
                    "type": "sale",
                    "company_id": company.id,
                    "l10n_latam_use_documents": True,
                    "l10n_ar_afip_pos_number": 1,
                    "l10n_ar_afip_pos_system": pos_system,
                }
            )
            journal.active = active
        companies = self.ar_company | company_2
        with patch.object(self.StatusClass, "_get_arca_companies", return_value=companies):
            in_use = self.Status._get_services_in_use()
        self.assertEqual(
            in_use,
            {"production": {"wsfe", "wsaa"}},
            "WSFE once for both companies, WSAA with it, no WSFEX (its journal is archived).",
        )

        statuses = self.Status._sync_status_records(in_use)
        self.assertEqual(len(statuses.filtered(lambda status: status.service == "wsfe" and status.in_use)), 1)

    def test_disabled_monitor(self):
        self.env["ir.config_parameter"].sudo().set_bool(PARAM_PREFIX + "enabled", False)
        with patch.object(self.StatusClass, "_probe", autospec=True, side_effect=AssertionError):
            self.assertFalse(self.Status._run_checks())
        status = self.Status.with_user(self.admin).with_company(self.ar_company).get_ui_status()
        self.assertEqual(status["state"], "unknown")

    # ------------------------------------------------------------------
    # Passive detection
    # ------------------------------------------------------------------

    def test_passive_connection_error_changes_state(self):
        self._run({"wsfe": OK})
        error = requests.exceptions.ConnectTimeout("Connection to ARCA timed out")
        connection = self.env["l10n_ar.afipws.connection"]
        # registry.cursor() must reuse the test cursor here.
        with self.enter_registry_test_mode():
            try:
                connection._l10n_ar_process_connection_error(error, "production", "wsfe")
                self.fail("l10n_ar_edi must still raise its UserError")
            except UserError as user_error:
                # l10n_ar_edi's own message, built from the original error.
                self.assertIn(repr(error), str(user_error))
        status = self._status()
        self.assertEqual(status.state, "degraded")
        self.assertEqual(status.state_reason, "request")
        self.assertEqual(status.last_origin, "request")
        self.assertTrue(status.passive_failure_date)
        self.assertEqual(self._open_incidents(status).origin, "request")

        # A healthy dummy right after keeps it degraded during the window...
        self._run({"wsfe": OK})
        self.assertEqual(status.state, "degraded")
        # ... and once the window is over, the first correct check recovers.
        status.passive_failure_date = fields.Datetime.now() - timedelta(minutes=20)
        self._run({"wsfe": OK})
        self.assertEqual(status.state, "ok")

    def test_passive_error_during_wsaa_login_marks_wsaa(self):
        self._run()
        error = requests.exceptions.ConnectionError("Connection refused")
        connection = self.env["l10n_ar.afipws.connection"].with_context(l10n_ar_arca_status_wsaa=True)
        with self.enter_registry_test_mode():
            try:
                connection._l10n_ar_process_connection_error(error, "production", "wsfe")
                self.fail("l10n_ar_edi must still raise its UserError")
            except UserError:
                pass
        self.assertEqual(self._status("wsaa").state, "degraded")
        self.assertEqual(self._status("wsfe").state, "ok")

    def test_business_error_does_not_change_state(self):
        self._run({"wsfe": OK})
        connection = self.env["l10n_ar.afipws.connection"]
        for error in (
            Fault("ns1:cms.cert.expired: Certificado expirado"),
            Fault("El CEE ya posee un TA valido para el acceso al WSN solicitado"),
            Exception("Computador no autorizado a acceder al servicio"),
        ):
            with self.enter_registry_test_mode():
                try:
                    connection._l10n_ar_process_connection_error(error, "production", "wsfe")
                    self.fail("l10n_ar_edi must still raise its UserError")
                except UserError:
                    pass
            self.assertEqual(self._status().state, "ok", "%r is a business answer, not an outage." % error)

    def test_post_connection_error_is_recorded_and_reraised(self):
        self._run({"wsfe": OK})
        error = requests.exceptions.ConnectionError("Connection reset by peer")
        moves = self.env["account.move"]
        with (
            patch.object(type(moves), "_l10n_ar_arca_status_targets", return_value={("wsfe", "production")}),
            patch(
                "odoo.addons.l10n_ar_edi.models.account_move.AccountMove._post",
                autospec=True,
                side_effect=error,
            ),
            self.enter_registry_test_mode(),
        ):
            try:
                moves._post()
                self.fail("The original exception must reach the user")
            except requests.exceptions.ConnectionError as raised:
                self.assertIs(raised, error, "The original exception is re-raised untouched.")
        self.assertEqual(self._status().state, "degraded")

    def test_post_business_rejection_is_ignored(self):
        self._run({"wsfe": OK})
        rejection = UserError("We couldn't validate the document in ARCA. Code 10016")
        moves = self.env["account.move"]
        with (
            patch.object(type(moves), "_l10n_ar_arca_status_targets", return_value={("wsfe", "production")}),
            patch(
                "odoo.addons.l10n_ar_edi.models.account_move.AccountMove._post",
                autospec=True,
                side_effect=rejection,
            ),
            self.enter_registry_test_mode(),
        ):
            try:
                moves._post()
                self.fail("The rejection must reach the user")
            except UserError as raised:
                self.assertIs(raised, rejection)
        self.assertEqual(self._status().state, "ok")

    def test_status_survives_invoice_rollback(self):
        """The status is written in its own committed cursor, so it is kept
        although the invoice transaction is rolled back. This test uses a
        real second cursor on purpose (and cleans up what it commits).

        It only uses a (service, environment) pair with no status yet in the
        database, so it never touches real data, and the other tests (which
        work on production WSFE/WSAA) never see the row it commits."""
        with self.registry.cursor() as cr:
            cr.execute("SELECT service, environment FROM arca_service_status")
            existing = set(cr.fetchall())
            cr.execute("SELECT COALESCE(MAX(id), 0) FROM ir_cron_trigger")
            last_trigger_id = cr.fetchone()[0]
        free = [
            (service, "testing")
            for service in ("wsbfe", "wscdc", "wsmtxca", "ws_sr_constancia_inscripcion", "wsfex")
            if (service, "testing") not in existing
        ]
        if not free:
            self.skipTest("Every candidate status already exists in this database")
        target = free[0]
        marker = PARAM_PREFIX + "test_rollback_marker"
        cron = self.env.ref(CRON_CHECK_XMLID)
        try:
            try:
                with self.env.cr.savepoint():
                    # Something the invoice transaction wrote...
                    self.env["ir.config_parameter"].sudo().set_str(marker, "1")
                    self.Status._report_request_failure({target}, requests.exceptions.ReadTimeout("timed out"))
                    raise UserError("simulated invoice failure")
            except UserError:
                pass
            self.assertFalse(
                self.env["ir.config_parameter"].sudo().get_str(marker),
                "The invoice transaction was rolled back.",
            )
            with self.registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                status = env["arca.service.status"].search(
                    [("service", "=", target[0]), ("environment", "=", target[1])]
                )
                self.assertEqual(status.state, "degraded", "The status change was committed anyway.")
                self.assertEqual(status.last_origin, "request")
        finally:
            with self.registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                env["arca.service.status"].search(
                    [("service", "=", target[0]), ("environment", "=", target[1])]
                ).unlink()
                # Only the trigger this test created.
                env["ir.cron.trigger"].search([("cron_id", "=", cron.id), ("id", ">", last_trigger_id)]).unlink()

    # ------------------------------------------------------------------
    # User interface
    # ------------------------------------------------------------------

    def test_ui_status(self):
        self._run({"wsfe": NO_RESPONSE})
        self._run({"wsfe": NO_RESPONSE})
        status = self.Status.with_user(self.admin).with_company(self.ar_company).get_ui_status()
        self.assertTrue(status["visible"])
        self.assertEqual(status["state"], "down")
        self.assertEqual(status["service_states"], {"wsfe": "down", "wsaa": "ok"})
        self.assertIn("not an Odoo problem", status["message"])
        self.assertEqual(status["label"], "ARCA · Not responding")
        self.assertTrue(status["can_check"], "Accounting administrators can check on demand.")

        self._run({"wsfe": OK})
        status = self.Status.with_user(self.admin).with_company(self.ar_company).get_ui_status()
        self.assertEqual(status["state"], "ok")

    def test_alert_texts(self):
        down = self.Status._get_alert_texts({"state": "down", "down_since": fields.Datetime.now()}, "invoice")
        self.assertEqual(down[0], "danger")
        self.assertIn("can leave it in draft", down[2])
        wizard_down = self.Status._get_alert_texts({"state": "down", "down_since": False}, "wizard")
        self.assertIn("create the invoice in draft", wizard_down[2])
        self.assertEqual(self.Status._get_alert_texts({"state": "degraded"}, "invoice")[0], "warning")
        self.assertFalse(self.Status._get_alert_texts({"state": "ok"}, "invoice"))

    def test_settings_are_stored(self):
        settings = self.env["res.config.settings"].create({})
        self.assertEqual(settings.l10n_ar_arca_status_interval, 10, "Default when nothing is stored.")
        settings.write({"l10n_ar_arca_status_interval": 7, "l10n_ar_arca_status_timeout": 4})
        settings.set_values()
        self.assertEqual(self.Status._get_param("timeout"), 4)
        self.assertEqual(self.env.ref(CRON_CHECK_XMLID).interval_number, 7)
        settings.l10n_ar_arca_status_enabled = False
        settings.set_values()
        self.assertFalse(self.Status._is_enabled())
        self.assertFalse(self.env.ref(CRON_CHECK_XMLID).active)

    def test_check_now_marks_the_next_check_as_manual(self):
        self.Status.with_user(self.admin).action_check_now()
        self.assertTrue(self.Status._is_manual_check_pending())
        with patch.object(self.StatusClass, "_run_checks", autospec=True) as run_checks:
            self.Status._cron_check()
        self.assertEqual(run_checks.call_args.kwargs["origin"], "manual")
        self.assertFalse(self.Status._is_manual_check_pending())

    def test_views_and_access(self):
        for model in ("arca.service.status", "arca.service.incident"):
            for view_type in ("list", "form", "search"):
                with self.subTest(model=model, view_type=view_type):
                    self.assertTrue(self.env[model].get_view(view_type=view_type)["arch"])
        for model, xmlid in (
            ("account.move", "account.view_move_form"),
            ("sale.advance.payment.inv", "sale.view_sale_advance_payment_inv"),
        ):
            with self.subTest(model=model):
                self.assertIn(
                    "l10n_ar_arca_status_alert", self.env[model].get_view(self.env.ref(xmlid).id, "form")["arch"]
                )
        for groups, can_read, can_write in (
            ("base.group_user", False, False),
            ("account.group_account_invoice", True, False),
            ("sales_team.group_sale_salesman", True, False),
            ("account.group_account_manager", True, True),
        ):
            user = new_test_user(self.env, login="arca_" + groups, groups=groups)
            for model in ("arca.service.status", "arca.service.incident"):
                with self.subTest(groups=groups, model=model):
                    self.assertEqual(self.env[model].with_user(user).has_access("read"), can_read)
                    self.assertEqual(self.env[model].with_user(user).has_access("write"), can_write)

    # ------------------------------------------------------------------
    # Pure helpers
    # ------------------------------------------------------------------

    def test_infrastructure_error_classification(self):
        response_503 = requests.Response()
        response_503.status_code = 503
        response_400 = requests.Response()
        response_400.status_code = 400
        self.assertTrue(is_infrastructure_error(requests.exceptions.ReadTimeout()))
        self.assertTrue(is_infrastructure_error(requests.exceptions.ConnectionError()))
        self.assertTrue(is_infrastructure_error(requests.exceptions.HTTPError(response=response_503)))
        self.assertFalse(is_infrastructure_error(requests.exceptions.HTTPError(response=response_400)))
        self.assertTrue(is_infrastructure_error(Fault("Service Unavailable")))
        self.assertFalse(is_infrastructure_error(Fault("ns1:cms.cert.expired: Certificado expirado")))
        self.assertFalse(is_infrastructure_error(UserError("Rejected by ARCA")))

    def test_extract_components(self):
        self.assertEqual(
            extract_components({"AppServer": "OK", "DbServer": "OK", "AuthServer": "OK"}),
            {"app_server": "OK", "db_server": "OK", "auth_server": "OK"},
        )
        # WSMTXCA / padron: lower case and nested.
        self.assertEqual(
            extract_components({"return": {"appserver": "OK", "dbserver": "ERR", "authserver": "OK"}}),
            {"app_server": "OK", "db_server": "ERR", "auth_server": "OK"},
        )


@tagged("post_install", "-at_install")
class TestArcaStatusLock(TransactionCase):
    """Own class (own transaction): the advisory transaction lock taken by
    the checks of other tests is held until their class transaction ends."""

    def test_concurrent_checks_are_skipped(self):
        status_model = self.env["arca.service.status"]
        self.env["ir.config_parameter"].sudo().set_bool(PARAM_PREFIX + "enabled", True)
        with self.registry.cursor() as other_cr:
            other_cr.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))", [ADVISORY_LOCK_KEY])
            self.assertTrue(other_cr.fetchone()[0], "The other 'worker' holds the lock.")
            with patch.object(type(status_model), "_probe", autospec=True, side_effect=AssertionError):
                self.assertFalse(status_model._run_checks(), "A second check must not run in parallel.")
