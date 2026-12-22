import concurrent.futures
import json
import logging
import time
from datetime import timedelta

from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.addons.base.models.ir_cron import MIN_TIME_PER_JOB
from odoo.exceptions import UserError
from odoo.tools import config as odoo_config

from ..ai_import_core import checks, providers, schema
from .ai_import_batch import ACTIVE_STATES, CRON_XMLID
from .res_company import PROVIDER_SELECTION

_logger = logging.getLogger(__name__)

PARAM_PREFIX = "account_vendor_bill_ai_import."
# Defaults of the technical parameters (ir.config_parameter, prefix above).
DEFAULT_PARAMS = {
    "cron_time_budget": 300,  # seconds of work per scheduled run before yielding
    "request_timeout": 180,  # seconds per HTTP call
    "max_attempts": 4,  # attempts per file on rate limits / transient errors
    "stale_minutes": 20,  # a claimed file older than this is considered interrupted
    "apply_seconds": 10,  # time reserved per file to build its bill (registry lookup, confirmation)
    "direct_max_files": 3,  # uploads up to this many files are read right away, not queued (0: never)
}
MAX_STALE_RECLAIMS = 2
RETRY_MAX_DELAY = 60  # longest wait between two attempts of one call
MIN_REQUEST_TIMEOUT = 30
RETRY_BASE_WAIT = 30  # seconds before retrying a file in a later run, times the attempts so far
LOW_CONFIDENCE = 0.7
# Severity of a warning on an imported bill: REVIEW blocks the automatic confirmation.
REVIEW = "review"
INFO = "info"
MAX_REFERENCES = 10
MAX_REFERENCE_LENGTH = 60
MAX_ERROR_LENGTH = 300
PAUSE_ERROR_KINDS = (providers.QUOTA, providers.AUTH)
LOG_RESULTS = [
    ("success", "Success"),
    ("invalid_schema", "Invalid answer"),
    (providers.RATE_LIMIT, "Rate limit"),
    (providers.TRANSIENT, "Temporary error"),
    (providers.TIMEOUT, "Timeout"),
    (providers.QUOTA, "Quota or credit exhausted"),
    (providers.AUTH, "Invalid API key"),
    (providers.BAD_REQUEST, "Rejected request"),
    (providers.REFUSAL, "Refused by the model"),
    (providers.TRUNCATED, "Truncated answer"),
    (providers.INVALID_OUTPUT, "Unreadable answer"),
    ("unexpected", "Unexpected error"),
]


def _call_provider(
    provider, api_key, model, data, mime_type, filename, timeout, max_attempts, max_delay, notes_language=None
):
    """Worker-thread body: network only, never touches the database or the ORM."""
    start = time.monotonic()
    try:
        adapter = providers.make_provider(
            provider,
            api_key,
            model,
            timeout=timeout,
            max_attempts=max_attempts,
            max_delay=max_delay,
            notes_language=notes_language,
        )
        return adapter.extract(data, mime_type, filename), None, time.monotonic() - start
    except providers.ProviderError as error:
        return None, error, time.monotonic() - start
    except Exception as exc:  # noqa: BLE001 - reported on the file, the cron must go on
        error = providers.ProviderError("unexpected", providers.sanitize(exc, [api_key]))
        return None, error, time.monotonic() - start


def line_description(line):
    """Description of a bill line; a line with only a product has its name apart, in the label."""
    return line.name or line.label or ""


class AccountAiImportFile(models.Model):
    _name = "account.ai.import.file"
    _description = "AI vendor bill import file"
    _order = "batch_id desc, id"

    name = fields.Char(string="File name", required=True, readonly=True)
    batch_id = fields.Many2one(
        "account.ai.import.batch", required=True, readonly=True, index=True, ondelete="cascade"
    )
    company_id = fields.Many2one(related="batch_id.company_id", store=True, index=True)
    user_id = fields.Many2one(related="batch_id.user_id", store=True, index=True, string="Requested by")
    attachment_id = fields.Many2one("ir.attachment", string="Original file", readonly=True)
    sha256 = fields.Char(string="SHA-256", readonly=True, index=True)
    sha1 = fields.Char(string="SHA-1", readonly=True, index=True)
    mime_type = fields.Char(string="File type", readonly=True)
    file_size = fields.Integer(string="Size (bytes)", readonly=True)
    page_count = fields.Integer(string="Pages", readonly=True)
    state = fields.Selection(
        [
            ("pending", "Pending"),
            ("processing", "Processing"),
            ("done", "Done"),
            ("warning", "Done with warnings"),
            ("error", "Error"),
            ("not_invoice", "Not an invoice"),
            ("not_processable", "Not processable"),
            ("duplicate", "Already existed"),
        ],
        default="pending",
        required=True,
        readonly=True,
        index=True,
    )
    move_id = fields.Many2one(
        "account.move",
        string="Vendor bill",
        readonly=True,
        index="btree_not_null",
        help="Bill created from this file or, for duplicates, the existing bill.",
    )
    partner_id = fields.Many2one(related="move_id.partner_id", store=True, index=True, string="Vendor")
    move_state = fields.Selection(related="move_id.state", store=True, string="Bill status")
    auto_posted = fields.Boolean(
        string="Confirmed automatically", readonly=True, help="The import confirmed the bill: nothing required review."
    )
    review_count = fields.Integer(
        string="Items to review", readonly=True, help="Warnings of the \"requires review\" severity on the bill."
    )
    reason = fields.Text(readonly=True, help="Why the file is a duplicate, not an invoice or not processable.")
    error_message = fields.Char(string="Error", readonly=True)
    warning_message = fields.Text(string="Warnings", readonly=True)
    provider = fields.Selection(PROVIDER_SELECTION, string="AI provider", readonly=True)
    model = fields.Char(string="AI model", readonly=True)
    input_tokens = fields.Integer(string="Input tokens", readonly=True)
    output_tokens = fields.Integer(string="Output tokens", readonly=True)
    duration = fields.Float(string="Duration (s)", readonly=True, digits=(16, 1), aggregator="avg")
    attempts = fields.Integer(string="Attempts", readonly=True)
    raw_json = fields.Text(string="AI answer (JSON)", readonly=True)
    processing_start = fields.Datetime(string="Processing start", readonly=True)
    retry_at = fields.Datetime(
        string="Retry after", readonly=True, help="After a temporary AI error, the file waits until this time."
    )
    stale_count = fields.Integer(string="Interrupted runs", readonly=True)

    # -- parameters ------------------------------------------------------------

    @api.model
    def _ai_import_params(self):
        get_str = self.env["ir.config_parameter"].sudo().get_str
        params = {}
        for key, default in DEFAULT_PARAMS.items():
            try:
                params[key] = max(int(get_str(PARAM_PREFIX + key) or default), 0 if key == "direct_max_files" else 1)
            except (TypeError, ValueError):
                params[key] = default
        return params

    # -- cron ------------------------------------------------------------------

    @api.model
    def _server_time_limit(self):
        """Hard real-time limit in seconds (0 = none), as the server applies it.

        For a cron job by default; for a web request with ``ai_import_direct``
        in the context (direct import of a small upload).
        """
        limit = -1 if self.env.context.get("ai_import_direct") else odoo_config.get("limit_time_real_cron", -1)
        if limit is None or limit < 0:
            limit = odoo_config.get("limit_time_real") or 0
        return max(limit or 0, 0)

    @api.model
    def _call_limits(self, params, wave_size=1):
        """Timeout, attempts and longest retry wait per AI call, and the last moment to start calls.

        Returns ``(timeout, attempts, max_delay, deadline)``. ``deadline`` is the
        job time (seconds since it started) after which no new wave of calls
        starts. Without a server limit it is the configured time budget; with
        one, each call is shortened to fit in 60% of the limit and the last
        wave (its calls, then building ``wave_size`` bills) must start early
        enough to end before 90% of it. Attempts that
        don't fit in one call happen in later runs (see ``_apply_call``).
        """
        timeout, attempts, max_delay = params["request_timeout"], params["max_attempts"], RETRY_MAX_DELAY

        def worst(timeout, attempts):
            return timeout * attempts + max_delay * (attempts - 1)

        deadline = params["cron_time_budget"]
        hard_limit = self._server_time_limit()
        if hard_limit:
            max_call = hard_limit * 0.6
            while attempts > 1 and worst(timeout, attempts) > max_call:
                attempts -= 1
            timeout = max(min(timeout, int(max_call)), MIN_REQUEST_TIMEOUT)
            deadline = min(
                deadline, hard_limit * 0.9 - worst(timeout, attempts) - wave_size * params["apply_seconds"]
            )
        return timeout, attempts, max_delay, deadline

    @api.model
    def _monotonic(self):
        return time.monotonic()

    @api.model
    def _cron_process(self):
        """Process pending files: claim, call the AI in parallel threads, write per file.

        One round per call; the cron framework calls again while files remain.
        A wave of parallel calls only starts before the deadline of
        ``_call_limits`` (so it ends before the server's hard limit for cron
        jobs); otherwise the job yields and is rescheduled at once, and the
        unstarted files go back to pending.
        System processing: it runs with sudo, but each vendor bill is created
        as the user who requested the batch (see ``_env_as_creator``).
        """
        self = self.sudo()  # noqa: PLW0642
        cron_model = self.env["ir.cron"]
        params = self._ai_import_params()
        timeout, attempts, max_delay, deadline = self._call_limits(params)
        job_start = self.env.context.get("cron_end_time", self._monotonic() + MIN_TIME_PER_JOB) - MIN_TIME_PER_JOB

        def time_left():
            return deadline - (self._monotonic() - job_start)

        batch_model = self.env["account.ai.import.batch"]
        self._reclaim_stale_files(params)
        batch_model.search([("state", "in", ACTIVE_STATES)])._check_finished()
        now = fields.Datetime.now()
        pending_domain = [
            ("state", "=", "pending"),
            ("batch_id.state", "in", ACTIVE_STATES),
            "|",
            ("retry_at", "=", False),
            ("retry_at", "<=", now),
        ]
        pending = self.search(pending_domain, order="batch_id, id")
        if not pending:
            self._schedule_waiting_retries()
            cron_model._commit_progress(remaining=0)
            return
        if time_left() <= 0:
            cron_model._commit_progress(remaining=len(pending))
            return

        company = pending[0].company_id
        wave_size = max(company.ai_import_concurrency, 1)
        timeout, attempts, max_delay, deadline = self._call_limits(params, wave_size)
        limit = max(company.ai_import_files_per_cron, 1)
        candidates = pending.filtered(lambda f: f.company_id == company)
        claimed = candidates[: limit * 2].try_lock_for_update(limit=limit)
        if not claimed:
            cron_model._commit_progress(remaining=len(pending))
            return
        claimed.write({"state": "processing", "processing_start": now})
        for batch in claimed.batch_id.filtered(lambda b: b.state == "queued"):
            batch.write({"state": "processing", "date_start": batch.date_start or now})
        cron_model._commit_progress(remaining=len(pending))

        jobs = claimed._prepare_jobs(params, on_done=lambda: cron_model._commit_progress(1))
        with concurrent.futures.ThreadPoolExecutor(max_workers=wave_size) as pool:
            for start in range(0, len(jobs), wave_size):
                if start and time_left() <= 0:
                    # Not enough time for another wave: release the rest for the next run.
                    self.browse([file.id for file, _config, _data in jobs[start:]]).write(
                        {"state": "pending", "processing_start": False}
                    )
                    break
                self._run_wave(
                    pool, jobs[start : start + wave_size], (timeout, attempts, max_delay),
                    on_done=lambda: cron_model._commit_progress(1),
                )

        batch_model.search([("state", "in", ACTIVE_STATES)])._check_finished()
        remaining = self.search_count(pending_domain)
        if not remaining:
            self._schedule_waiting_retries()
        cron_model._commit_progress(remaining=remaining)

    def _prepare_jobs(self, params, on_done=None):
        """Settle the files already imported (same file) and return the AI calls to make.

        Returns a list of ``(file, provider config, file content)``.
        """
        jobs = []
        for file in self:
            file = file.with_context(lang=file.user_id.lang)
            try:
                duplicate = file._find_duplicate_by_hash()
                if duplicate:
                    file._mark_duplicate(duplicate, file.env._("The same file was already imported or attached."))
                else:
                    config = dict(file._provider_config(), max_attempts=params["max_attempts"])
                    jobs.append((file, config, bytes(file.attachment_id.raw or b"")))
                    continue
            except UserError as error:
                file._set_error(str(error))
            if on_done:
                on_done()
        return jobs

    @api.model
    def _run_wave(self, pool, wave, limits, on_done=None):
        """Call the AI for a wave of jobs in parallel threads and apply each answer."""
        timeout, attempts, max_delay = limits
        futures = {
            pool.submit(
                _call_provider,
                config["provider"],
                config["key"],
                config["model"],
                data,
                file.mime_type,
                file.name,
                timeout,
                attempts,
                max_delay,
                config.get("notes_language"),
            ): (file, config)
            for file, config, data in wave
        }
        for future in concurrent.futures.as_completed(futures):
            file, config = futures[future]
            result, error, duration = future.result()
            file._apply_call(config, result, error, duration)
            if on_done:
                on_done()

    def _process_now(self):
        """Read these files right away, in the current request (small uploads, see ``direct_max_files``).

        Same steps as the scheduled action, without its commits: the calls run
        in parallel and must fit in the request time limit, so each call gets
        the timeout and attempts that fit in it. A file that hits a temporary
        error stays pending and the scheduled action retries it later.
        """
        self = self.sudo()  # noqa: PLW0642
        params = self._ai_import_params()
        timeout, attempts, max_delay, _deadline = self.with_context(ai_import_direct=True)._call_limits(
            params, len(self)
        )
        now = fields.Datetime.now()
        self.write({"state": "processing", "processing_start": now})
        self.batch_id.write({"state": "processing", "date_start": now})
        jobs = self._prepare_jobs(params)
        if jobs:
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
                self._run_wave(pool, jobs, (timeout, attempts, max_delay))
        self.batch_id._check_finished()
        if any(file.state == "pending" for file in self):
            self.batch_id._trigger_processing()

    @api.model
    def _schedule_waiting_retries(self):
        """Wake the cron up when the first file waiting after a temporary error is due."""
        waiting = self.search(
            [("state", "=", "pending"), ("batch_id.state", "in", ACTIVE_STATES), ("retry_at", "!=", False)],
            order="retry_at",
            limit=1,
        )
        cron = self.env.ref(CRON_XMLID, raise_if_not_found=False)
        if waiting and cron:
            cron._trigger(at=waiting.retry_at)

    @api.model
    def _reclaim_stale_files(self, params):
        """Files left in "processing" by an interrupted run go back to pending (a few times)."""
        limit = fields.Datetime.now() - timedelta(minutes=params["stale_minutes"])
        stale = self.search([("state", "=", "processing"), ("processing_start", "<", limit)])
        for file in stale:
            file = file.with_context(lang=file.user_id.lang)
            if file.stale_count >= MAX_STALE_RECLAIMS:
                file._set_error(file.env._("Processing was interrupted several times."))
            else:
                file.write({"state": "pending", "processing_start": False, "stale_count": file.stale_count + 1})

    def _provider_config(self):
        """Provider, model and key for this file's company (key read with sudo, never stored)."""
        self.ensure_one()
        company = self.company_id
        provider = company.ai_import_provider
        if not provider:
            raise UserError(self.env._("No AI provider is configured for %s.", company.name))
        key = company._ai_import_get_key()
        if not key:
            raise UserError(company._ai_import_key_error())
        return {
            "provider": provider,
            "model": company._ai_import_model(),
            "key": key,
            "notes_language": self._notes_language(),
        }

    def _notes_language(self):
        """Name of the language the AI writes its notes in: the one of the user who imports the file."""
        self.ensure_one()
        code = self.user_id.lang or self.company_id.partner_id.lang
        return self.env["res.lang"]._lang_get(code).name if code else False

    def _set_error(self, message):
        self.write(
            {
                "state": "error",
                "error_message": (message or "")[:MAX_ERROR_LENGTH],
                "processing_start": False,
            }
        )

    def _apply_call(self, config, result, error, duration):
        """Store the outcome of one AI call (main thread). Never raises."""
        self.ensure_one()
        log_vals = {
            "company_id": self.company_id.id,
            "user_id": self.user_id.id,
            "file_id": self.id,
            "provider": config["provider"],
            "model": config["model"],
            "duration": duration,
        }
        if error:
            message = providers.sanitize(str(error), [config["key"]])
            self.env["account.ai.import.log"].sudo().create(dict(log_vals, result=error.kind, error=message))
            total_attempts = self.attempts + error.attempts
            if error.kind in PAUSE_ERROR_KINDS:
                self.write({"state": "pending", "processing_start": False})
                self.batch_id._pause_for_provider_error(message)
            elif error.retryable and total_attempts < config.get("max_attempts", 1):
                # Temporary problem: try again in a later run, waiting longer each time.
                wait = max(error.retry_after or 0, RETRY_BASE_WAIT * total_attempts)
                self.write(
                    {
                        "state": "pending",
                        "processing_start": False,
                        "attempts": total_attempts,
                        "error_message": message[:MAX_ERROR_LENGTH],
                        "retry_at": fields.Datetime.now() + timedelta(seconds=wait),
                    }
                )
            else:
                self.write({"attempts": total_attempts, "duration": duration, "retry_at": False})
                self._set_error(message)
            return
        self.write(
            {
                "provider": config["provider"],
                "model": config["model"],
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "duration": duration,
                "attempts": self.attempts + result.attempts,
                "retry_at": False,
                "error_message": False,
                "raw_json": json.dumps(result.data, ensure_ascii=False, indent=1),
            }
        )
        schema_errors = schema.validate(schema.upgrade(result.data))
        self.env["account.ai.import.log"].sudo().create(
            dict(
                log_vals,
                result="invalid_schema" if schema_errors else "success",
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                error="; ".join(schema_errors)[:MAX_ERROR_LENGTH] if schema_errors else False,
            )
        )
        self._process_data_safely(result.data)

    def _process_data_safely(self, data):
        """Turn the extracted data into a bill; any failure leaves the file in error.

        Two steps, each in its own savepoint: first the vendor (found or created)
        and the checks that need no bill, then the bill. A vendor created in the
        first step stays when the bill fails, so a reprocess finds it instead of
        creating it again. Confirmation, when enabled, is the very last change.
        """
        self._prepare_external_services(data)
        try:
            with self.env.cr.savepoint():
                builder = self._prepare_bill(data)
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the batch
            self.env.invalidate_all()
            _logger.exception("AI import: file %s could not be prepared", self.id)
            self._set_error(self.env._("The vendor bill could not be created: %s", exc))
            return
        if not builder:
            return
        try:
            with self.env.cr.savepoint():
                move, warnings = self._build_bill(data, builder)
        except Exception as exc:  # noqa: BLE001
            self.env.invalidate_all()
            _logger.exception("AI import: file %s could not be turned into a vendor bill", self.id)
            self._set_error(self.env._("The vendor bill could not be created: %s", exc))
            return
        self._post_if_allowed(move, warnings)

    def _prepare_external_services(self, data):
        """Hook for bridge modules, run before the savepoints that turn the data into a bill.

        A service that commits the transaction (e.g. l10n_ar_edi when it saves a new
        ARCA access token) must be called here: a commit inside those savepoints
        ends them and aborts the rest of the import. Does nothing here.
        """

    # -- from data to vendor bill --------------------------------------------------

    def _prepare_bill(self, data):
        """Checks before the bill, and the vendor. Returns the builder, or None when the file is finished."""
        self.ensure_one()
        schema_errors = schema.validate(schema.upgrade(data))
        if schema_errors:
            self._set_error(
                self.env._("The AI answer does not match the expected format: %s", "; ".join(schema_errors[:5]))
            )
            return None
        if not data["is_invoice"]:
            self.write(
                {
                    "state": "not_invoice",
                    "reason": data.get("not_invoice_reason") or self.env._("The file is not an invoice."),
                    "processing_start": False,
                }
            )
            return None
        if not data["processable"]:
            self.write(
                {
                    "state": "not_processable",
                    "reason": self._not_processable_reason(data),
                    "processing_start": False,
                }
            )
            return None
        builder = self._invoice_values(data)
        duplicate = self._find_duplicate_by_number(builder)
        if duplicate:
            self._mark_duplicate(
                duplicate, self.env._("A vendor bill with the same vendor, type and number already exists.")
            )
            return None
        return builder

    def _build_bill(self, data, builder):
        self._apply_reference_series(data, builder)
        move = self._create_move(data, builder)
        other_plan = self._other_taxes_plan(data, builder, builder["warnings"])
        builder["warnings"] += self._load_tax_amounts(move, data, builder, other_plan)
        warnings = self._sorted_warnings(builder["warnings"] + self._post_creation_warnings(data, builder, move))
        self._post_move_messages(move, warnings)
        review = [text for severity, text in warnings if severity == REVIEW]
        self.write(
            {
                "state": "warning" if review else "done",
                "move_id": move.id,
                "review_count": len(review),
                "auto_posted": False,
                "warning_message": self._warnings_text(warnings),
                "error_message": False,
                "processing_start": False,
            }
        )
        return move, warnings

    @api.model
    def _sorted_warnings(self, warnings):
        """Review items first, then information; each text once."""
        result, seen = [], set()
        for severity in (REVIEW, INFO):
            for item_severity, text in warnings:
                if item_severity == severity and text not in seen:
                    seen.add(text)
                    result.append((severity, text))
        return result

    def _warnings_text(self, warnings):
        parts = []
        for severity, title in ((REVIEW, self.env._("Requires review:")), (INFO, self.env._("For your information:"))):
            texts = [text for item_severity, text in warnings if item_severity == severity]
            if texts:
                parts.append("\n".join([title] + ["- %s" % text for text in texts]))
        return "\n".join(parts) or False

    def _not_processable_reason(self, data):
        labels = {
            "multiple_documents": self.env._(
                "The file contains several invoices. Split it and upload each invoice as its own file."
            ),
            "illegible": self.env._("The document is not legible."),
            "incomplete": self.env._("The document is incomplete."),
        }
        reason = labels.get(data.get("not_processable_reason"), self.env._("The document cannot be processed."))
        detail = data.get("not_processable_detail")
        return "%s %s" % (reason, detail) if detail else reason

    def _env_as_creator(self):
        batch = self.batch_id
        context = dict(self.env.context, allowed_company_ids=[batch.company_id.id], lang=batch.user_id.lang)
        return self.env(user=batch.user_id, context=context, su=False)

    def _invoice_values(self, data):
        """Vendor, document type and number, and the warnings found so far."""
        env = self._env_as_creator()
        document = data["document"]
        warnings = []
        move_type = "in_refund" if document["internal_type"] == "credit_note" else "in_invoice"
        if document["internal_type"] in ("receipt", "other", "unknown"):
            warnings.append(
                (REVIEW, self.env._("The document type could not be identified as an invoice or credit note; check it."))
            )

        partner = self._resolve_vendor(data, warnings)
        history_lines = self._vendor_history_lines(env, partner, until=document.get("issue_date"))

        number = None
        if document.get("point_of_sale") and document.get("number"):
            number = "%s-%s" % (document["point_of_sale"], document["number"])
        elif document.get("number"):
            number = document["number"]

        doc_type = env["l10n_latam.document.type"]
        if document.get("doc_type_code"):
            doc_type = doc_type.search(
                [("code", "=", document["doc_type_code"]), ("country_id.code", "=", "AR")], limit=1
            )
        elif number and document["internal_type"] in ("invoice", "credit_note"):
            # No code printed (e.g. a foreign invoice): the type the vendor's bills were loaded with.
            doc_type, sure = self._history_document_type(
                document, move_type, {"env": env, "history_lines": history_lines}
            )
            if doc_type:
                text = (
                    self.env._("Document type %s taken from the vendor's previous bills.", doc_type.display_name)
                    if sure
                    else self.env._(
                        "Document type %s: the one most used on the vendor's previous bills; check it.",
                        doc_type.display_name,
                    )
                )
                warnings.append((INFO if sure else REVIEW, text))
        formatted_number = None
        if doc_type and number:
            try:
                formatted_number = doc_type._format_document_number(number)
            except UserError:
                warnings.append(
                    (REVIEW, self.env._("The document number %s has an unexpected format; load it manually.", number))
                )
        builder = {
            "env": env,
            "move_type": move_type,
            "partner": partner,
            "doc_type": doc_type,
            "number": number,
            "formatted_number": formatted_number,
            "warnings": warnings,
            "history_lines": history_lines,
            "tax_history": history_lines.tax_ids,
            "preferred_taxes": self._configured_taxes(env, partner),
        }
        builder["journal"] = self._bill_journal(builder)
        if builder["journal"] != self.batch_id.journal_id:
            warnings.append(
                (
                    INFO,
                    self.env._(
                        "Journal %(journal)s: the vendor's default purchase journal (the import chose %(chosen)s).",
                        journal=builder["journal"].display_name,
                        chosen=self.batch_id.journal_id.display_name,
                    ),
                )
            )
        return builder

    def _find_duplicate_by_number(self, builder):
        partner, doc_type, number = builder["partner"], builder["doc_type"], builder["formatted_number"]
        if not partner:
            return False
        domain = [
            ("company_id", "=", self.company_id.id),
            ("move_type", "=", builder["move_type"]),
            ("commercial_partner_id", "=", partner.commercial_partner_id.id),
            ("state", "!=", "cancel"),
        ]
        if doc_type and number:
            domain += [
                ("l10n_latam_document_type_id", "=", doc_type.id),
                ("name", "=", "%s %s" % (doc_type.doc_code_prefix, number)),
            ]
        elif builder["number"]:
            domain += [("ref", "=", builder["number"])]
        else:
            return False
        return self.env["account.move"].sudo().search(domain, limit=1)

    def _find_duplicate_by_hash(self):
        """An existing bill for the same file: an earlier import or a bill with this file attached."""
        self.ensure_one()
        return self._find_duplicate_move(self.company_id, self.sha256, self.sha1, exclude_file_id=self.id)

    @api.model
    def _find_duplicate_move(self, company, sha256, sha1, exclude_file_id=None):
        if sha256:
            previous = self.sudo().search(
                [
                    ("id", "!=", exclude_file_id or 0),
                    ("company_id", "=", company.id),
                    ("sha256", "=", sha256),
                    ("move_id", "!=", False),
                    ("move_id.state", "!=", "cancel"),
                ],
                limit=1,
            )
            if previous:
                return previous.move_id
        if not sha1:
            return self.env["account.move"]
        attachments = self.env["ir.attachment"].sudo().search(
            [("res_model", "=", "account.move"), ("checksum", "=", sha1), ("res_id", "!=", False)]
        )
        moves = self.env["account.move"].sudo().browse(attachments.mapped("res_id")).exists()
        return moves.filtered(
            lambda m: m.company_id == company and m.is_purchase_document(include_receipts=True) and m.state != "cancel"
        )[:1]

    def _mark_duplicate(self, move, reason):
        self.write(
            {
                "state": "duplicate",
                "move_id": move.id,
                "reason": "%s %s" % (reason, move.display_name),
                "processing_start": False,
            }
        )

    def _create_move(self, data, builder):
        env = builder["env"]
        document = data["document"]
        warnings = builder["warnings"]
        company_currency = self.company_id.currency_id
        currency = env["res.currency"].search([("name", "=", document.get("currency") or "ARS")], limit=1)
        if not currency.active:
            if currency or document.get("currency"):
                warnings.append(
                    (
                        REVIEW,
                        self.env._(
                            "Currency %s is not active; the bill was created in the company currency.",
                            document.get("currency"),
                        ),
                    )
                )
            currency = company_currency

        vals = {
            "move_type": builder["move_type"],
            "journal_id": builder["journal"].id,
            "partner_id": builder["partner"].id,
            "invoice_date": document.get("issue_date"),
            "date": document.get("issue_date"),
            "currency_id": currency.id,
            "ai_import_file_id": self.id,
            "invoice_line_ids": self._line_commands(data, builder),
        }
        vals.update(builder.get("move_extra_vals") or {})
        vals.update(self._history_header_values(data, builder))
        rate = document.get("exchange_rate")
        if currency != company_currency and rate and rate > 0:
            # invoice_currency_rate is document currency per company currency unit.
            vals["invoice_currency_rate"] = 1 / rate
        if document.get("due_date"):
            vals.update(invoice_payment_term_id=False, invoice_date_due=document["due_date"])
        auth_type, auth_code = document.get("auth_type"), (document.get("auth_code") or "").strip()
        if auth_type in ("CAE", "CAEA", "CAI") and auth_code:
            vals.update(l10n_ar_afip_auth_mode=auth_type, l10n_ar_afip_auth_code=auth_code[:24])
            if document.get("auth_due_date"):
                vals["l10n_ar_afip_auth_code_due"] = document["auth_due_date"]
        if document.get("service_start") and document.get("service_end"):
            vals.update(
                l10n_ar_afip_service_start=document["service_start"],
                l10n_ar_afip_service_end=document["service_end"],
            )
        move = env["account.move"].with_context(default_move_type=builder["move_type"]).create(vals)

        if currency != company_currency:
            if rate and rate > 0:
                warnings.append((INFO, self.env._("Exchange rate taken from the invoice: %s.", rate)))
            else:
                warnings.append(
                    (
                        REVIEW,
                        self.env._(
                            "The invoice shows no exchange rate; the Odoo rate of the invoice date was used (%s).",
                            round(1 / move.invoice_currency_rate, 4) if move.invoice_currency_rate else "-",
                        ),
                    )
                )

        doc_type, number = builder["doc_type"], builder["formatted_number"]
        if move.l10n_latam_use_documents and doc_type and number:
            if doc_type in move.l10n_latam_available_document_type_ids:
                move.write({"l10n_latam_document_type_id": doc_type.id, "l10n_latam_document_number": number})
            else:
                move.ref = builder["number"]
                partner = builder["partner"]
                if partner and not partner.commercial_partner_id.l10n_ar_afip_responsibility_type_id:
                    text = self.env._(
                        "The vendor %(vendor)s has no AFIP responsibility type, so no document type is available; "
                        "set it on the vendor, then the document type and number (number %(number)s).",
                        vendor=partner.display_name,
                        number=builder["number"],
                    )
                else:
                    text = self.env._(
                        "Document type %(type)s is not available for this vendor and journal; "
                        "set the document type and number manually (number %(number)s).",
                        type=doc_type.display_name,
                        number=builder["number"],
                    )
                warnings.append((REVIEW, text))
        elif builder["number"]:
            move.ref = builder["number"]
            if move.l10n_latam_use_documents:
                warnings.append(
                    (
                        REVIEW,
                        self.env._(
                            "The document type could not be determined; set it manually (number %s).",
                            builder["number"],
                        ),
                    )
                )
        return move

    @api.model
    def _line_amount(self, line, use_subtotal=False):
        """Amount of an extracted line: the printed subtotal, or quantity times price less the discount."""
        if line.get("price_unit") is None or (use_subtotal and line.get("subtotal") is not None):
            return line.get("subtotal") or 0.0
        discount = line.get("discount_percent") or 0.0
        return (line.get("quantity") or 1.0) * line["price_unit"] * (1 - discount / 100)

    @api.model
    def _line_differs(self, line):
        """Whether quantity times price (less the discount) is not the printed subtotal."""
        if line.get("price_unit") is None or line.get("subtotal") is None:
            return False
        return round(self._line_amount(line), 2) != round(line["subtotal"], 2)

    def _use_printed_subtotals(self, data):
        """Whether the printed line subtotals, not quantity times price, add up to the invoice totals.

        A line can print a unit price with taxes (fuel tickets) or round its
        subtotal differently from its price. The subtotals win only when their
        sum is the invoice's net (or the total less the taxes outside VAT) and is
        closer to it than quantity times price.
        """
        lines = data["lines"]
        total = (data.get("totals") or {}).get("total")
        if total is None or not any(self._line_differs(line) for line in lines):
            return False
        on_top = [item for item in data["taxes"] if item.get("amount") and not item.get("included_in_line_prices")]
        net = total - sum(item["amount"] for item in on_top)
        gross = total - sum(item["amount"] for item in on_top if item.get("tax_kind") != "vat")

        def distance(amount):
            return min(abs(amount - net), abs(amount - gross))

        by_subtotal = distance(sum(self._line_amount(line, use_subtotal=True) for line in lines))
        by_price = distance(sum(self._line_amount(line) for line in lines))
        return by_subtotal <= self.company_id.ai_import_total_tolerance and by_subtotal < by_price

    def _add_vat_to_lines(self, data, values, warnings):
        """On a document type that takes no VAT, the VAT printed apart from the lines becomes part of them.

        Only when the lines plus that VAT (and the other taxes on top) are the
        invoice total: the VAT cannot be credited, so it is part of the cost,
        as it is on a bill loaded by hand.
        """
        total = (data.get("totals") or {}).get("total")
        on_top = [item for item in data["taxes"] if item.get("amount") and not item.get("included_in_line_prices")]
        vat = sum(item["amount"] for item in on_top if item.get("tax_kind") == "vat")
        others = sum(item["amount"] for item in on_top if item.get("tax_kind") != "vat")
        lines_total = sum(v["quantity"] * v["price_unit"] * (1 - v["discount"] / 100) for v in values)
        if not vat or total is None or not lines_total:
            return
        if abs(lines_total + vat + others - total) > self.company_id.ai_import_total_tolerance:
            return
        factor = (lines_total + vat) / lines_total
        for vals in values:
            vals["price_unit"] *= factor
        warnings.append(
            (
                INFO,
                self.env._(
                    "The document type takes no VAT: the VAT printed on the invoice (%s) was added to the line "
                    "amounts.",
                    vat,
                ),
            )
        )

    def _line_values(self, data, builder):
        """One dict of values per invoice line (name, quantity, price, VAT).

        ``builder["line_info"]`` keeps, per line, the extracted line and its
        closest line on the vendor's previous bills.
        """
        warnings = builder["warnings"]
        builder["line_info"] = [
            {"line": line, "history_match": self._history_match(line.get("description"), builder)[0]}
            for line in data["lines"]
        ]
        vat_taxes = self._line_vat_taxes(data, builder, warnings)
        not_applicable_only = self._vat_not_applicable_only(data, builder)
        use_subtotals = self._use_printed_subtotals(data)
        price_digits = self.env["decimal.precision"].precision_get("Product Price")
        values, from_subtotal = [], []
        for line, vat_tax in zip(data["lines"], vat_taxes, strict=True):
            quantity = line.get("quantity") or 1.0
            price_unit = line.get("price_unit")
            discount = line.get("discount_percent") or 0.0
            subtotal = line.get("subtotal")
            if subtotal is not None and (price_unit is None or (use_subtotals and self._line_differs(line))):
                if price_unit is not None:
                    from_subtotal.append(line.get("description") or "-")
                price_unit, discount = subtotal / quantity, 0.0
                if round(round(price_unit, price_digits) * quantity, 2) != round(subtotal, 2):
                    # The price would be rounded off the printed subtotal: one unit at the subtotal.
                    quantity, price_unit = 1.0, subtotal
            if price_unit is None:
                warnings.append(
                    (REVIEW, self.env._("Line \"%s\" has no amount; complete it.", line.get("description") or ""))
                )
            elif (
                line.get("prices_include_vat")
                and not not_applicable_only
                and vat_tax.amount_type == "percent"
                and vat_tax.amount
            ):
                # VAT will be added on top: load the price without it.
                price_unit = price_unit / (1 + vat_tax.amount / 100)
            values.append(
                {
                    "name": line.get("description") or self.env._("Line without description"),
                    "quantity": quantity,
                    "price_unit": price_unit or 0.0,
                    "discount": discount,
                    "tax_ids": [Command.set(vat_tax.ids)],
                }
            )
        if from_subtotal:
            warnings.append(
                (
                    INFO,
                    self.env._(
                        "Quantity times unit price does not give the printed subtotal of: %s. The printed subtotal "
                        "was loaded, as it adds up to the invoice totals.",
                        ", ".join('"%s"' % name for name in from_subtotal[:5]),
                    ),
                )
            )
        if not_applicable_only:
            self._add_vat_to_lines(data, values, warnings)
        if not values:
            total = (data.get("totals") or {}).get("total") or 0.0
            warnings.append(
                (REVIEW, self.env._("No lines could be read; one line with the invoice total was added."))
            )
            name = self.env._("Invoice total")
            values.append({"name": name, "quantity": 1.0, "price_unit": total, "tax_ids": [Command.clear()]})
            builder["line_info"] = [
                {"line": {"description": name}, "history_match": self._history_match(name, builder)[0]}
            ]
        return values

    def _post_creation_warnings(self, data, builder, move):
        warnings = []
        tolerance = self.company_id.ai_import_total_tolerance
        not_applicable_only = self._vat_not_applicable_only(data, builder)
        for tax in data["taxes"]:
            if tax.get("tax_kind") == "vat" and tax.get("amount") and tax.get("included_in_line_prices"):
                text = self.env._(
                    "%(label)s of %(amount)s is included in the line prices and was not split out.",
                    label=tax.get("label") or tax.get("tax_kind"),
                    amount=tax["amount"],
                )
                warnings.append((INFO if not_applicable_only else REVIEW, text))
        invoice_total = (data.get("totals") or {}).get("total")
        if invoice_total is not None and abs(move.amount_total - invoice_total) > tolerance:
            warnings.append(
                (
                    REVIEW,
                    self.env._(
                        "The bill total (%(bill)s) differs from the invoice total (%(invoice)s).",
                        bill=move.amount_total,
                        invoice=invoice_total,
                    ),
                )
            )
        company_cuit = checks.normalize_cuit(self.company_id.vat)
        messages = {
            "issuer_cuit": self.env._("The vendor CUIT is missing or its check digit is invalid."),
            "receiver_cuit": self.env._(
                "The receiver CUIT on the invoice is not the company CUIT; check the invoice is addressed to this company."
            ),
            "totals": self.env._("On the invoice itself, lines plus taxes do not add up to the total."),
            "issue_date": self.env._("The invoice date is missing or in the future."),
            "document_number": self.env._("The point of sale or number has an unexpected format."),
            "auth_code": self.env._("The authorization code (CAE / CAEA) does not have 14 digits."),
        }
        for check in checks.run_checks(data, tolerance=tolerance, company_cuit=company_cuit):
            if check["ok"] is False and check["check"] in messages:
                warnings.append((REVIEW, "%s (%s)" % (messages[check["check"]], check["detail"])))
        low = sorted(name for name, value in (data.get("confidence") or {}).items() if value < LOW_CONFIDENCE)
        if low:
            warnings.append(
                (REVIEW, self.env._("Low AI confidence in: %s. Check them against the original.", ", ".join(low)))
            )
        for note in data.get("warnings") or []:
            warnings.append((INFO, self.env._("Note from the AI: %s", note)))
        warnings += self._reference_warnings(data, move)
        return warnings

    @api.model
    def _clean_references(self, values):
        """Printed references as short unique strings (they come from the document: untrusted)."""
        cleaned = []
        for value in values or []:
            text = " ".join(str(value or "").split())[:MAX_REFERENCE_LENGTH]
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned[:MAX_REFERENCES]

    def _reference_warnings(self, data, move):
        """References to other documents. Purchase orders are handled by ``_match_purchase_order``."""
        references = data.get("references") or {}
        others = self._clean_references(references.get("other_refs"))
        warnings = []
        if move.move_type == "in_refund":
            warnings.append(
                (
                    INFO,
                    self.env._(
                        "Credit note: it is not linked to the original invoice; link it by hand if needed "
                        "(references on the document: %s).",
                        ", ".join(others) or self.env._("none"),
                    ),
                )
            )
        elif others:
            warnings.append((INFO, self.env._("Other references on the document: %s.", ", ".join(others))))
        return warnings

    def _post_move_messages(self, move, warnings):
        """First chatter message (origin + original file), then the warnings by severity."""
        attachment = self.attachment_id.sudo().copy({"res_model": "account.move", "res_id": move.id})
        body = Markup("<p>%s</p><ul><li>%s %s</li><li>%s %s</li><li>%s %s / %s</li></ul>") % (
            self.env._("Created by the AI vendor bill import."),
            self.env._("Batch:"),
            self.batch_id._get_html_link(),
            self.env._("File:"),
            self.name,
            self.env._("AI:"),
            dict(PROVIDER_SELECTION).get(self.provider, self.provider or ""),
            self.model or "",
        )
        move.message_post(body=body, attachment_ids=attachment.ids, subtype_xmlid="mail.mt_note")
        if not warnings:
            return
        body = Markup("<p>%s</p>") % self.env._("Check before confirming:")
        for severity, title in ((REVIEW, self.env._("Requires review:")), (INFO, self.env._("For your information:"))):
            texts = [text for item_severity, text in warnings if item_severity == severity]
            if texts:
                items = Markup("").join(Markup("<li>%s</li>") % text for text in texts)
                body += Markup("<p><strong>%s</strong></p><ul>%s</ul>") % (title, items)
        move.message_post(body=body, subtype_xmlid="mail.mt_note")

    def _post_if_allowed(self, move, warnings):
        """Confirm the bill when the company asks for it and nothing requires review.

        Runs last, in its own savepoint: if confirming fails, the bill stays in
        draft and the reason is posted on it.
        """
        if self.company_id.ai_import_bill_state != "post" or move.state != "draft":
            return
        review = [text for severity, text in warnings if severity == REVIEW]
        if review:
            move.message_post(
                body=self.env._("Not confirmed automatically: %s items require review.", len(review)),
                subtype_xmlid="mail.mt_note",
            )
            return
        try:
            with self.env.cr.savepoint():
                # l10n_ar_edi commits after asking ARCA, which would end this savepoint; the
                # access token it may need was already saved by _prepare_external_services.
                move.with_context(l10n_ar_invoice_skip_commit=True).action_post()
            self.auto_posted = True
        except Exception as exc:  # noqa: BLE001 - any failure leaves the bill in draft
            self.env.invalidate_all()
            _logger.info("AI import: bill %s could not be confirmed: %s", move.id, exc)
            reason = str(exc)[:MAX_ERROR_LENGTH]
            move.message_post(
                body=self.env._("Could not be confirmed automatically; it stays in draft: %s", reason),
                subtype_xmlid="mail.mt_note",
            )
            self.write(
                {
                    "state": "warning",
                    "review_count": self.review_count + 1,
                    "warning_message": "\n".join(
                        filter(None, [self.warning_message, self.env._("Could not be confirmed: %s", reason)])
                    ),
                }
            )

    # -- buttons -----------------------------------------------------------------

    def action_reprocess_saved_answer(self):
        """Build the bill again from the stored AI answer, without a new AI call."""
        self.check_access("read")
        for file in self.sudo():
            if file.move_id or not file.raw_json or file.state != "error":
                raise UserError(
                    self.env._("Only files in error with a saved AI answer and no vendor bill can be reprocessed.")
                )
            try:
                data = json.loads(file.raw_json)
            except ValueError:
                raise UserError(self.env._("The saved AI answer is not valid JSON.")) from None
            file._process_data_safely(data)
        return True

    def action_open_move(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "res_id": self.move_id.id,
            "view_mode": "form",
        }
