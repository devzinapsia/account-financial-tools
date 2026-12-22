import logging
import time
from datetime import timedelta

import requests
from dateutil.relativedelta import relativedelta
from lxml import etree
from requests.exceptions import HTTPError, RequestException

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessError
from odoo.tools.misc import format_datetime, formatLang

_logger = logging.getLogger(__name__)

PARAM_PREFIX = "l10n_ar_arca_status_monitor."
CRON_CHECK_XMLID = "l10n_ar_arca_status_monitor.ir_cron_arca_status_check"
BUS_NOTIFICATION = "l10n_ar_arca_status_monitor/updated"
ADVISORY_LOCK_KEY = "l10n_ar_arca_status_monitor.check"
WSAA_CONTEXT_KEY = "l10n_ar_arca_status_wsaa"

# Typed defaults of every ir.config_parameter used by the monitor. "enabled"
# defaults to False when the parameter is missing because Odoo deletes a
# boolean parameter when it is unchecked in Settings; the module seeds it
# to True on install (see data/ir_config_parameter_data.xml).
PARAM_DEFAULTS = {
    "enabled": False,
    "interval": 10,
    "recovery_interval": 2,
    "timeout": 10,
    "slow_threshold": 5,
    "passive_window": 15,
    "incident_retention_months": 12,
    "outage_behavior": "warn",
    "manual_check_requested": "",
}

# Every ARCA web service the monitor knows how to check, in display order.
# "dummy" is the unauthenticated health-check operation of each SOAP
# service (verified against the homologation WSDLs). WSAA has no dummy
# operation: it is checked with a plain GET of its WSDL instead, because
# requesting real access tickets is rate limited by ARCA.
SERVICES = {
    "wsfe": {"dummy": "FEDummy", "sequence": 10},
    "wsfex": {"dummy": "FEXDummy", "sequence": 20},
    "wsbfe": {"dummy": "BFEDummy", "sequence": 30},
    "wsmtxca": {"dummy": "dummy", "sequence": 40},
    "ws_sr_constancia_inscripcion": {"dummy": "dummy", "sequence": 50},
    "wscdc": {"dummy": "ComprobanteDummy", "sequence": 60},
    "wsaa": {"dummy": False, "sequence": 70},
}
PADRON_SERVICE = "ws_sr_constancia_inscripcion"

# l10n_ar_edi hardcodes the WSAA URLs inside _l10n_ar_get_token_data()
# instead of exposing them through _l10n_ar_get_afip_ws_url(), so they are
# repeated here.
WSAA_WSDL_URLS = {
    "production": "https://wsaa.afip.gov.ar/ws/services/LoginCms?WSDL",
    "testing": "https://wsaahomo.afip.gov.ar/ws/services/LoginCms?WSDL",
}

COMPONENT_FIELDS = {
    "appserver": "app_server",
    "dbserver": "db_server",
    "authserver": "auth_server",
}

SERVICE_SELECTION = [
    ("wsfe", "Electronic invoice (WSFE)"),
    ("wsfex", "Export invoice (WSFEX)"),
    ("wsbfe", "Fiscal bond (WSBFE)"),
    ("wsmtxca", "Invoice with item detail (WSMTXCA)"),
    (PADRON_SERVICE, "Taxpayer registry (CUIT lookup)"),
    ("wscdc", "Invoice verification (WSCDC)"),
    ("wsaa", "Authentication (WSAA)"),
]
ENVIRONMENT_SELECTION = [("production", "Production"), ("testing", "Testing")]
STATE_SELECTION = [
    ("unknown", "No data"),
    ("ok", "Operational"),
    ("degraded", "Slow"),
    ("down", "Not responding"),
]
ORIGIN_SELECTION = [
    ("cron", "Scheduled check"),
    ("request", "Real request"),
    ("manual", "Manual check"),
]

# Worst state wins when several services are combined.
STATE_SEVERITY = {"ok": 0, "unknown": 1, "degraded": 2, "down": 3}

# A SOAP fault is a business answer from ARCA most of the time (expired
# certificate, ticket already issued, ...). It only counts as an
# infrastructure failure when its message says so.
INFRASTRUCTURE_FAULT_MARKERS = (
    "unavailable",
    "no disponible",
    "timeout",
    "timed out",
    "server was unable to process",
    "internal server error",
    "service unavailable",
)


def is_infrastructure_error(error):
    """Return True when ``error`` means ARCA could not be reached or did not
    answer properly (timeout, refused connection, HTTP 5xx, non-XML answer),
    as opposed to a business answer from ARCA."""
    try:
        from zeep import exceptions as zeep_exceptions
    except ImportError:  # pragma: no cover - zeep is required by l10n_ar_edi
        zeep_exceptions = None

    if isinstance(error, HTTPError):
        response = error.response
        return response is None or response.status_code >= 500
    if isinstance(error, RequestException):
        # Timeout, ConnectionError (SSL errors included), chunked/decoding
        # errors, too many redirects...
        return True
    if isinstance(error, etree.XMLSyntaxError):
        # ARCA answering an HTML maintenance page instead of SOAP.
        return True
    if zeep_exceptions:
        if isinstance(error, zeep_exceptions.TransportError):
            return not error.status_code or error.status_code >= 500
        if isinstance(error, zeep_exceptions.XMLSyntaxError):
            return True
        if isinstance(error, zeep_exceptions.Fault):
            message = (str(error.message or error) or "").lower()
            return any(marker in message for marker in INFRASTRUCTURE_FAULT_MARKERS)
    return False


def format_error(error):
    return ("%s: %s" % (type(error).__name__, error))[:2000]


def extract_components(response):
    """Find the AppServer/DbServer/AuthServer values in a dummy response,
    whatever its nesting and the case of its keys (WSFE uses ``AppServer``,
    WSMTXCA and padron use ``appserver``)."""
    found = {}

    def walk(node):
        if isinstance(node, (list, tuple)):
            for item in node:
                walk(item)
            return
        if isinstance(node, dict):
            items = node.items()
        elif hasattr(node, "__dict__"):
            items = vars(node).items()
        else:
            return
        for key, value in items:
            field_name = COMPONENT_FIELDS.get(str(key).lower())
            if field_name and (value is None or isinstance(value, (str, int))):
                found.setdefault(field_name, value if value is None else str(value))
            else:
                walk(value)

    walk(response)
    return found


class RecordingClient:
    """SOAP client of l10n_ar_edi that keeps the infrastructure errors of its
    calls. Since Odoo 20.0 l10n_ar_edi catches a failure while asking for the
    CAE and turns it into a text, so the exception never reaches us."""

    def __init__(self, client, errors):
        self._recorded_client = client
        self._recorded_errors = errors

    def __getattr__(self, name):
        return getattr(self._recorded_client, name)

    @property
    def service(self):
        return RecordingService(self._recorded_client.service, self._recorded_errors)


class RecordingService:
    def __init__(self, service, errors):
        self._recorded_service = service
        self._recorded_errors = errors

    def __getattr__(self, name):
        return self[name]

    def __getitem__(self, name):
        operation = self._recorded_service[name]

        def call(*args, **kwargs):
            try:
                return operation(*args, **kwargs)
            except Exception as error:
                if is_infrastructure_error(error):
                    self._recorded_errors.append(error)
                raise

        return call


class ArcaServiceStatus(models.Model):
    _name = "arca.service.status"
    _description = "ARCA service status"
    _order = "environment desc, sequence, id"
    _rec_name = "service"

    service = fields.Selection(
        selection=SERVICE_SELECTION,
        string="Service",
        required=True,
        readonly=True,
    )
    environment = fields.Selection(
        selection=ENVIRONMENT_SELECTION,
        string="Environment",
        required=True,
        readonly=True,
    )
    sequence = fields.Integer(readonly=True, default=100)
    in_use = fields.Boolean(
        string="In use",
        readonly=True,
        help="This service is used by at least one company in this environment, "
        "so it is checked periodically.",
    )
    state = fields.Selection(
        selection=STATE_SELECTION,
        string="Status",
        required=True,
        default="unknown",
        readonly=True,
    )
    state_reason = fields.Selection(
        selection=[
            ("ok", "Responding normally"),
            ("no_response", "No response"),
            ("components", "Component with errors"),
            ("slow", "Slow response"),
            ("request", "Failed real request"),
        ],
        string="Reason",
        readonly=True,
    )
    app_server = fields.Char(string="App server", readonly=True)
    db_server = fields.Char(string="DB server", readonly=True)
    auth_server = fields.Char(string="Auth server", readonly=True)
    last_check = fields.Datetime(string="Last check", readonly=True)
    last_ok = fields.Datetime(string="Last OK check", readonly=True)
    down_since = fields.Datetime(string="Not responding since", readonly=True)
    response_time = fields.Float(string="Response time (s)", digits=(6, 2), readonly=True)
    consecutive_failures = fields.Integer(string="Consecutive failures", readonly=True)
    passive_failure_date = fields.Datetime(
        string="Last failed real request",
        readonly=True,
        help="Last time a real request to ARCA (for example asking for an "
        "invoice CAE) failed because of a connection problem.",
    )
    last_error = fields.Text(string="Last error", readonly=True, groups="account.group_account_manager")
    last_origin = fields.Selection(
        selection=ORIGIN_SELECTION,
        string="Last update by",
        readonly=True,
    )
    incident_ids = fields.One2many("arca.service.incident", "status_id", string="Incidents", readonly=True)

    _service_environment_unique = models.Constraint(
        "UNIQUE(service, environment)",
        "There can only be one status per ARCA service and environment.",
    )

    # ------------------------------------------------------------------
    # Labels
    # ------------------------------------------------------------------

    def _selection_labels(self, field_name):
        """{value: translated label} of a selection field, in the user's
        language."""
        return dict(self._fields[field_name]._description_selection(self.env))

    def _get_pill_label(self, state):
        _ = self.env._
        return {
            "ok": _("ARCA · Operational"),
            "degraded": _("ARCA · Slow"),
            "down": _("ARCA · Not responding"),
            "unknown": _("ARCA · No data"),
        }[state]

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    @api.model
    def _get_param(self, key):
        default = PARAM_DEFAULTS[key]
        value = self.env["ir.config_parameter"].sudo().get_str(PARAM_PREFIX + key)
        if value in (None, False, ""):
            return default
        if isinstance(default, bool):
            return str(value).strip().lower() in ("1", "true", "yes")
        if isinstance(default, int):
            try:
                return int(float(value))
            except (TypeError, ValueError):
                return default
        return value

    @api.model
    def _is_enabled(self):
        return self._get_param("enabled")

    # ------------------------------------------------------------------
    # Services in use
    # ------------------------------------------------------------------

    @api.model
    def _get_arca_companies(self):
        """Companies that really talk to ARCA: Argentinean, with an
        environment and a certificate. Without a certificate l10n_ar_edi
        never contacts ARCA (testing companies validate locally)."""
        companies = self.env["res.company"].sudo().search([])
        return companies.filtered(
            lambda company: company.country_code == "AR"
            and company.l10n_ar_afip_ws_environment
            and company.l10n_ar_afip_ws_crt_id
        )

    @api.model
    def _get_services_in_use(self):
        """Return {environment: set(services)}, each service once per
        environment no matter how many companies use it."""
        result = {}
        journal_model = self.env["account.journal"].sudo()
        connection_model = self.env["l10n_ar.afipws.connection"].sudo()
        available_ws = {key for key, _label in connection_model._get_l10n_ar_afip_ws()}
        for company in self._get_arca_companies():
            environment = company.l10n_ar_afip_ws_environment
            services = result.setdefault(environment, set())
            journals = journal_model.search(
                [
                    ("company_id", "=", company.id),
                    ("type", "=", "sale"),
                    ("l10n_ar_afip_pos_system", "!=", False),
                ]
            )
            services.update(journal.l10n_ar_afip_ws for journal in journals if journal.l10n_ar_afip_ws)
            if company.l10n_ar_afip_verification_type != "not_available":
                services.add("wscdc")
            if PADRON_SERVICE in available_ws and connection_model.search_count(
                [
                    ("company_id", "=", company.id),
                    ("type", "=", environment),
                    ("l10n_ar_afip_ws", "=", PADRON_SERVICE),
                ],
                limit=1,
            ):
                services.add(PADRON_SERVICE)
        cleaned = {}
        for environment, services in result.items():
            services = {service for service in services if service in SERVICES}
            if services:
                services.add("wsaa")
                cleaned[environment] = services
        return cleaned

    @api.model
    def _get_or_create_status(self, service, environment):
        status = self.sudo().search([("service", "=", service), ("environment", "=", environment)], limit=1)
        if not status:
            status = self.sudo().create(
                {
                    "service": service,
                    "environment": environment,
                    "sequence": SERVICES[service]["sequence"],
                }
            )
        return status

    @api.model
    def _sync_status_records(self, services_in_use):
        """Create the missing status records and refresh their in_use flag."""
        for environment, services in services_in_use.items():
            for service in services:
                self._get_or_create_status(service, environment)
        statuses = self.sudo().search([])
        for status in statuses:
            in_use = status.service in services_in_use.get(status.environment, ())
            if status.in_use != in_use:
                status.in_use = in_use
        return statuses

    # ------------------------------------------------------------------
    # Active checks
    # ------------------------------------------------------------------

    @api.model
    def _cron_check(self):
        params = self.env["ir.config_parameter"].sudo()
        origin = "manual" if self._get_param("manual_check_requested") else "cron"
        params.set_str(PARAM_PREFIX + "manual_check_requested", False)
        self._run_checks(origin=origin)

    @api.model
    def _run_checks(self, origin="cron"):
        """Check every service in use. Return False when skipped."""
        if not self._is_enabled():
            return False
        # Never run two checks at the same time (cron and "Check now", or
        # two cron workers). The lock is released with the transaction.
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))", [ADVISORY_LOCK_KEY])
        if not self.env.cr.fetchone()[0]:
            _logger.info("ARCA status check skipped: another check is running.")
            return False
        statuses = self._sync_status_records(self._get_services_in_use()).filtered("in_use")
        for status in statuses:
            status._apply_probe_result(status._probe(), origin)
        self._schedule_recovery_check(statuses)
        self._notify_ui()
        return True

    def _probe(self):
        """Call the service's health check and return a result dict:
        ``{"responded": bool, "components": dict|None, "elapsed": float,
        "error": str}``. Never raises."""
        self.ensure_one()
        timeout = max(self._get_param("timeout"), 1)
        started = time.monotonic()
        try:
            if self.service == "wsaa":
                elapsed = self._probe_wsaa(timeout)
                return {"responded": True, "components": None, "elapsed": elapsed}
            components, elapsed = self._probe_dummy(timeout)
            return {"responded": True, "components": components, "elapsed": elapsed}
        except Exception as error:  # noqa: BLE001 - any failure means "no answer"
            _logger.info("ARCA %s (%s) check failed: %s", self.service, self.environment, error)
            return {
                "responded": False,
                "components": None,
                "elapsed": time.monotonic() - started,
                "error": format_error(error),
            }

    def _probe_dummy(self, timeout):
        # Imported here so the module keeps loading if l10n_ar_edi moves it.
        from odoo.addons.l10n_ar_edi.models.l10n_ar_afipws_connection import ARTransport
        from odoo.tools.zeep import Client

        wsdl = self.env["l10n_ar.afipws.connection"]._l10n_ar_get_afip_ws_url(self.service, self.environment)
        if not wsdl:
            raise ValueError("No URL is defined for %s (%s)" % (self.service, self.environment))
        # ARTransport keeps the cipher workaround l10n_ar_edi needs for ARCA.
        transport = ARTransport(timeout=timeout, operation_timeout=timeout)
        client = Client(wsdl, transport=transport, timeout=timeout, operation_timeout=timeout)
        started = time.monotonic()
        response = client.service[SERVICES[self.service]["dummy"]]()
        return extract_components(response), time.monotonic() - started

    def _probe_wsaa(self, timeout):
        from odoo.addons.l10n_ar_edi.models.l10n_ar_afipws_connection import L10nArHTTPAdapter

        session = requests.Session()
        session.mount("https://", L10nArHTTPAdapter())
        started = time.monotonic()
        response = session.get(WSAA_WSDL_URLS[self.environment], timeout=timeout)
        elapsed = time.monotonic() - started
        response.raise_for_status()
        if b"loginCms" not in response.content:
            raise ValueError("Unexpected WSAA WSDL content")
        return elapsed

    def _apply_probe_result(self, result, origin):
        self.ensure_one()
        now = fields.Datetime.now()
        vals = {"last_check": now}
        if not result["responded"]:
            failures = self.consecutive_failures + 1
            # One failed check may be a glitch: "down" needs two in a row.
            state = "down" if failures >= 2 else "degraded"
            vals.update(
                consecutive_failures=failures,
                last_error=result.get("error") or False,
                response_time=0.0,
                state_reason="no_response",
                app_server=False,
                db_server=False,
                auth_server=False,
            )
        else:
            elapsed = result.get("elapsed") or 0.0
            components = result.get("components") or {}
            vals.update(
                consecutive_failures=0,
                response_time=elapsed,
                app_server=components.get("app_server") or False,
                db_server=components.get("db_server") or False,
                auth_server=components.get("auth_server") or False,
            )
            failing = [
                name for name, value in components.items() if (value or "").strip().upper() != "OK"
            ]
            if components and len(failing) == len(COMPONENT_FIELDS):
                state, reason = "down", "components"
            elif failing:
                state, reason = "degraded", "components"
            elif elapsed > self._get_param("slow_threshold"):
                state, reason = "degraded", "slow"
            elif self._has_recent_request_failure():
                state, reason = "degraded", "request"
            else:
                state, reason = "ok", "ok"
                vals["last_ok"] = now
            vals["state_reason"] = reason
            if reason == "components":
                vals["last_error"] = "AppServer: %s, DbServer: %s, AuthServer: %s" % (
                    components.get("app_server"),
                    components.get("db_server"),
                    components.get("auth_server"),
                )
        self._set_state(state, origin, vals)

    def _has_recent_request_failure(self):
        self.ensure_one()
        if not self.passive_failure_date:
            return False
        window = timedelta(minutes=max(self._get_param("passive_window"), 0))
        return self.passive_failure_date >= fields.Datetime.now() - window

    def _set_state(self, state, origin, vals):
        self.ensure_one()
        previous = self.state
        vals = dict(vals, state=state, last_origin=origin)
        if state == "down" and previous != "down":
            vals["down_since"] = fields.Datetime.now()
        elif state != "down":
            vals["down_since"] = False
        self.sudo().write(vals)
        self._sync_incident(previous, state, origin)

    def _sync_incident(self, previous, state, origin):
        """Open an incident when leaving "ok", raise it to "down" if it gets
        worse, close it on the first fully correct check."""
        self.ensure_one()
        incident_model = self.env["arca.service.incident"].sudo()
        open_incident = incident_model.search([("status_id", "=", self.id), ("date_end", "=", False)], limit=1)
        now = fields.Datetime.now()
        if state in ("degraded", "down"):
            if not open_incident:
                incident_model.create(
                    {
                        "status_id": self.id,
                        "state_reached": state,
                        "date_start": now,
                        "origin": origin,
                    }
                )
            elif state == "down" and open_incident.state_reached != "down":
                open_incident.state_reached = "down"
        elif state == "ok" and open_incident:
            open_incident.date_end = now

    @api.model
    def _schedule_recovery_check(self, statuses):
        """While something is wrong, check again sooner than the normal
        interval, without touching the cron's own interval."""
        if not any(status.state in ("degraded", "down") for status in statuses):
            return
        cron = self.env.ref(CRON_CHECK_XMLID, raise_if_not_found=False)
        if cron:
            minutes = max(self._get_param("recovery_interval"), 1)
            cron.sudo()._trigger(at=fields.Datetime.now() + timedelta(minutes=minutes))

    @api.model
    def _notify_ui(self):
        # Every internal user is subscribed to the channel of their groups,
        # in the web client and in the POS alike; clients re-read their own
        # status (environment, permissions) on this signal.
        self.env.ref("base.group_user").sudo()._bus_send(BUS_NOTIFICATION, {})

    @api.model
    def action_check_now(self):
        if not self.env.user.has_group("account.group_account_manager"):
            raise AccessError(self.env._("Only accounting administrators can check the ARCA servers on demand."))
        params = self.env["ir.config_parameter"].sudo()
        params.set_str(PARAM_PREFIX + "manual_check_requested", fields.Datetime.to_string(fields.Datetime.now()))
        cron = self.env.ref(CRON_CHECK_XMLID).sudo()
        cron._trigger()
        self._notify_ui()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "info",
                "message": self.env._("ARCA check requested. The status will be updated in a few seconds."),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    @api.model
    def _is_manual_check_pending(self):
        requested = self._get_param("manual_check_requested")
        if not requested:
            return False
        try:
            requested = fields.Datetime.to_datetime(requested)
        except ValueError:
            return False
        return requested >= fields.Datetime.now() - timedelta(minutes=5)

    @api.model
    def _cron_cleanup_incidents(self):
        months = self._get_param("incident_retention_months")
        if months <= 0:
            return
        limit = fields.Datetime.now() - relativedelta(months=months)
        self.env["arca.service.incident"].sudo().search(
            [("date_end", "!=", False), ("date_end", "<", limit)]
        ).unlink()

    # ------------------------------------------------------------------
    # Passive detection (real requests to ARCA)
    # ------------------------------------------------------------------

    @api.model
    def _report_request_failure(self, targets, error):
        """Record that a real request to ARCA failed for an infrastructure
        reason. ``targets`` is an iterable of (service, environment).

        The caller's transaction is about to be rolled back (the invoice is
        not posted), so the status is written in its own cursor. This method
        never raises: the caller re-raises the original exception."""
        targets = {(service, environment) for service, environment in targets if service in SERVICES and environment}
        if not targets:
            return
        error_text = format_error(error)
        try:
            with self.env.registry.cursor() as cr:
                # Never wait long on a row locked by a running check.
                cr.execute("SET LOCAL lock_timeout = '3s'")
                env = api.Environment(cr, SUPERUSER_ID, {})
                status_model = env["arca.service.status"]
                if not status_model._is_enabled():
                    return
                for service, environment in targets:
                    status_model._get_or_create_status(service, environment)._apply_request_failure(error_text)
                cron = env.ref(CRON_CHECK_XMLID, raise_if_not_found=False)
                if cron:
                    # Confirm with a real check as soon as possible.
                    cron._trigger()
                status_model._notify_ui()
        except Exception:  # noqa: BLE001 - must never hide the original error
            _logger.warning("Could not record the ARCA status after a failed request.", exc_info=True)

    def _apply_request_failure(self, error_text):
        self.ensure_one()
        # A failed real request alone never means "down": only the health
        # check decides that.
        if self.state in ("degraded", "down"):
            state, reason = self.state, self.state_reason
        else:
            state, reason = "degraded", "request"
        self._set_state(
            state,
            "request",
            {
                "passive_failure_date": fields.Datetime.now(),
                "last_error": error_text,
                "state_reason": reason,
            },
        )

    @api.model
    def _report_request_success(self, targets):
        """A real request worked: forget a previous failed request so the
        next check can go back to "ok"."""
        try:
            domain = [("passive_failure_date", "!=", False)]
            statuses = self.sudo().search(domain).filtered(
                lambda status: (status.service, status.environment) in set(targets)
            )
            if not statuses:
                return
            with self.env.registry.cursor() as cr:
                cr.execute("SET LOCAL lock_timeout = '3s'")
                env = api.Environment(cr, SUPERUSER_ID, {})
                env["arca.service.status"].browse(statuses.ids).write({"passive_failure_date": False})
                cron = env.ref(CRON_CHECK_XMLID, raise_if_not_found=False)
                if cron:
                    cron._trigger()
        except Exception:  # noqa: BLE001
            _logger.warning("Could not record the ARCA status after a successful request.", exc_info=True)

    # ------------------------------------------------------------------
    # User interface
    # ------------------------------------------------------------------

    @api.model
    def _get_status_group_xmlids(self):
        return ["account.group_account_invoice", "sales_team.group_sale_salesman"]

    @api.model
    def _user_can_see_status(self):
        user = self.env.user
        return any(user.has_group(xmlid) for xmlid in self._get_status_group_xmlids())

    @api.model
    def _worst_state(self, states):
        states = list(states)
        if not states:
            return "unknown"
        return max(states, key=lambda state: STATE_SEVERITY[state])

    def _format_time(self, value):
        """Local "HH:mm", with the date in front when it is not today."""
        if not value:
            return ""
        tz = self.env.user.tz or "America/Argentina/Buenos_Aires"
        now_text = format_datetime(self.env, fields.Datetime.now(), tz=tz, dt_format="yyyy-MM-dd")
        value_text = format_datetime(self.env, value, tz=tz, dt_format="yyyy-MM-dd")
        dt_format = "HH:mm" if now_text == value_text else "dd/MM HH:mm"
        return format_datetime(self.env, value, tz=tz, dt_format=dt_format)

    def _format_seconds(self, value):
        value = value or 0.0
        # "0,0 s" would look like a bug for a fast answer.
        return formatLang(self.env, value, digits=2 if value < 1 else 1)

    def _get_detail(self):
        """Short technical-but-readable line shown under each service."""
        self.ensure_one()
        _ = self.env._
        if self.state == "unknown" or not self.last_check:
            return _("Not checked yet")
        if self.state_reason == "no_response":
            if self.consecutive_failures >= 2:
                return _("No response in %(count)s consecutive checks", count=self.consecutive_failures)
            return _("No response in the last check")
        if self.state_reason == "components":
            return "AppServer: %s · DbServer: %s · AuthServer: %s" % (
                self.app_server or "-",
                self.db_server or "-",
                self.auth_server or "-",
            )
        if self.state_reason == "slow":
            return _(
                "Response in %(seconds)s s (threshold %(threshold)s s)",
                seconds=self._format_seconds(self.response_time),
                threshold=self._get_param("slow_threshold"),
            )
        if self.state_reason == "request":
            return _(
                "A real request to ARCA failed at %(time)s",
                time=self._format_time(self.passive_failure_date),
            )
        return _("Response in %(seconds)s s", seconds=self._format_seconds(self.response_time))

    @api.model
    def _get_next_check(self):
        cron = self.env.ref(CRON_CHECK_XMLID, raise_if_not_found=False)
        if not cron:
            return False
        cron = cron.sudo()
        candidates = [cron.nextcall] if cron.active and cron.nextcall else []
        trigger = self.env["ir.cron.trigger"].sudo().search(
            [("cron_id", "=", cron.id), ("call_at", ">=", fields.Datetime.now() - timedelta(minutes=1))],
            order="call_at",
            limit=1,
        )
        if trigger:
            candidates.append(trigger.call_at)
        if not candidates:
            return False
        # A trigger already due is about to run: show "now", never a time
        # before the last check.
        return max(min(candidates), fields.Datetime.now())

    @api.model
    def get_ui_status(self):
        """Everything the systray / POS indicator needs, for the active
        company's environment, already translated and formatted."""
        _ = self.env._
        company = self.env.company
        if company.country_code != "AR" or not self._user_can_see_status():
            return {"visible": False}
        environment = company.l10n_ar_afip_ws_environment or "production"
        enabled = self._is_enabled()
        statuses = self.sudo().search([("environment", "=", environment), ("in_use", "=", True)])
        state_labels = self._selection_labels("state")
        service_labels = self._selection_labels("service")

        def effective_state(status):
            return status.state if enabled else "unknown"

        state = self._worst_state(effective_state(status) for status in statuses)
        down_since = min(
            (status.down_since for status in statuses if status.state == "down" and status.down_since),
            default=False,
        )
        if not enabled:
            message = _("The ARCA status monitor is disabled.")
        elif not statuses:
            message = _("No ARCA web service is in use in this environment.")
        elif state == "down":
            if down_since:
                message = _(
                    "ARCA servers have not been responding since %(time)s. This is not an Odoo problem. "
                    "Electronic invoices cannot be confirmed until ARCA is back to normal.",
                    time=self._format_time(down_since),
                )
            else:
                message = _(
                    "ARCA servers are not responding. This is not an Odoo problem. "
                    "Electronic invoices cannot be confirmed until ARCA is back to normal."
                )
        elif state == "degraded":
            message = _(
                "ARCA is responding, but slower than usual. Invoices can be confirmed; "
                "if one fails, try again in a few minutes."
            )
        elif state == "ok":
            message = _("All ARCA services in use are responding normally.")
        else:
            message = _("The ARCA servers have not been checked yet.")

        last_check = max((status.last_check for status in statuses if status.last_check), default=False)
        recovery = enabled and state in ("degraded", "down")
        footer = ""
        if enabled:
            if last_check:
                footer = _("Last check %(time)s", time=self._format_time(last_check))
            else:
                footer = _("Not checked yet")
            next_check = self._get_next_check()
            if next_check:
                if recovery:
                    footer += " · " + _(
                        "next %(time)s (every %(minutes)s min)",
                        time=self._format_time(next_check),
                        minutes=self._get_param("recovery_interval"),
                    )
                else:
                    footer += " · " + _("next %(time)s", time=self._format_time(next_check))

        services = []
        for status in statuses.sorted(lambda record: (record.sequence, record.id)):
            status_state = effective_state(status)
            services.append(
                {
                    "id": status.id,
                    "service": status.service,
                    "name": service_labels.get(status.service, status.service),
                    "state": status_state,
                    "state_label": state_labels[status_state],
                    "detail": status._get_detail() if enabled else "",
                }
            )
        environment_label = self._selection_labels("environment")[environment]
        return {
            "visible": True,
            "enabled": enabled,
            "can_check": enabled and self.env.user.has_group("account.group_account_manager"),
            "checking": enabled and self._is_manual_check_pending(),
            "environment": environment,
            "title": _("ARCA server status"),
            "subtitle": _("Environment: %(environment)s · Only services in use", environment=environment_label),
            "state": state,
            "label": self._get_pill_label(state),
            "message": message,
            "footer": footer,
            "services": services,
            "service_states": {item["service"]: item["state"] for item in services},
        }

    # ------------------------------------------------------------------
    # In-context alerts (invoice form, "Create invoices" wizard, POS)
    # ------------------------------------------------------------------

    @api.model
    def _get_journal_status(self, journal):
        """Return {"state", "down_since"} for the ARCA services a journal
        depends on (its own web service plus WSAA), or False when the
        journal does not talk to ARCA or the monitor is off."""
        journal = journal.sudo()
        company = journal.company_id
        service = journal.l10n_ar_afip_ws
        if not service or company.country_code != "AR" or not self._is_enabled():
            return False
        environment = company.l10n_ar_afip_ws_environment
        if not environment or (environment == "testing" and not company.l10n_ar_afip_ws_crt_id):
            return False
        statuses = self.sudo().search([("environment", "=", environment), ("service", "in", [service, "wsaa"])])
        state = self._worst_state(statuses.mapped("state"))
        if state not in ("degraded", "down"):
            return {"state": state, "down_since": False}
        down_since = min((status.down_since for status in statuses if status.down_since), default=False)
        return {"state": state, "down_since": down_since}

    @api.model
    def _get_alert_texts(self, journal_status, context):
        """Return (level, title, body) for an in-context alert, or False.
        ``context`` is "invoice" (invoice form) or "wizard" ("Create
        invoices" wizard of a sale order)."""
        _ = self.env._
        if not journal_status or journal_status["state"] not in ("degraded", "down"):
            return False
        if journal_status["state"] == "down":
            if context == "wizard":
                return (
                    "danger",
                    _("ARCA is not responding."),
                    _(
                        "You can create the invoice in draft, but it cannot be confirmed until ARCA is "
                        "back to normal. This is not an Odoo problem."
                    ),
                )
            since = journal_status.get("down_since")
            if since:
                body = _(
                    "ARCA servers have not been responding since %(time)s. This is not an Odoo problem: this "
                    "invoice cannot be confirmed until ARCA is back to normal. You can leave it in draft and "
                    "confirm it later.",
                    time=self._format_time(since),
                )
            else:
                body = _(
                    "ARCA servers are not responding. This is not an Odoo problem: this invoice cannot be "
                    "confirmed until ARCA is back to normal. You can leave it in draft and confirm it later."
                )
            return ("danger", _("ARCA is not responding (electronic invoicing)."), body)
        if context == "wizard":
            body = _(
                "When confirming the invoice, ARCA's response may take longer or fail. "
                "If it fails, try again in a few minutes."
            )
        else:
            body = _(
                "The invoice can be confirmed, but ARCA's response may take longer or fail. "
                "If it fails, try again in a few minutes."
            )
        return ("warning", _("ARCA is responding slowly."), body)
