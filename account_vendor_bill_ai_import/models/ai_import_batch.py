from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import BinaryBytes

from .res_company import PROVIDER_SELECTION

CRON_XMLID = "account_vendor_bill_ai_import.ir_cron_ai_import_process"
ACTIVE_STATES = ("queued", "processing")
FINISHED_FILE_STATES = ("done", "warning", "not_invoice", "not_processable", "duplicate")


class AccountAiImportBatch(models.Model):
    _name = "account.ai.import.batch"
    _description = "AI vendor bill import batch"
    _inherit = ["mail.thread"]
    _order = "id desc"
    # Importers only read their batches (no write access): they can still
    # comment, and the buttons check access and then write with sudo.
    _mail_post_access = "read"

    name = fields.Char(required=True, readonly=True, copy=False, default="/")
    company_id = fields.Many2one(
        "res.company", required=True, readonly=True, index=True, default=lambda self: self.env.company
    )
    user_id = fields.Many2one(
        "res.users",
        string="Requested by",
        required=True,
        readonly=True,
        index=True,
        default=lambda self: self.env.user,
        help="The vendor bills are created as this user, in the batch company.",
    )
    journal_id = fields.Many2one(
        "account.journal",
        string="Purchase journal",
        required=True,
        readonly=True,
        check_company=True,
        domain="[('type', '=', 'purchase')]",
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("queued", "Queued"),
            ("processing", "Processing"),
            ("paused", "Paused"),
            ("done", "Done"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
        readonly=True,
        tracking=True,
        index=True,
    )
    provider = fields.Selection(PROVIDER_SELECTION, string="AI provider", readonly=True)
    model = fields.Char(string="AI model", readonly=True)
    file_ids = fields.One2many("account.ai.import.file", "batch_id", string="Files", readonly=True)
    skipped_files = fields.Text(
        string="Ignored files",
        readonly=True, help="Files of the upload that were not added to the batch, with the reason."
    )
    estimated_pages = fields.Integer(string="Estimated pages", readonly=True)
    date_start = fields.Datetime(string="Started", readonly=True)
    date_end = fields.Datetime(string="Finished", readonly=True)

    file_count = fields.Integer(string="Number of files", compute="_compute_counts")
    pending_count = fields.Integer(string="Pending", compute="_compute_counts")
    finished_count = fields.Integer(string="Processed", compute="_compute_counts")
    error_count = fields.Integer(string="Errors", compute="_compute_counts")
    move_count = fields.Integer(string="Vendor bills", compute="_compute_counts")
    progress = fields.Float(string="Progress", compute="_compute_counts")

    @api.depends("file_ids.state", "file_ids.move_id")
    def _compute_counts(self):
        for batch in self:
            files = batch.file_ids
            batch.file_count = len(files)
            batch.pending_count = len(files.filtered(lambda f: f.state in ("pending", "processing")))
            batch.finished_count = len(files.filtered(lambda f: f.state in FINISHED_FILE_STATES))
            batch.error_count = len(files.filtered(lambda f: f.state == "error"))
            batch.move_count = len(files.move_id)
            batch.progress = 100.0 * (len(files) - batch.pending_count) / len(files) if files else 0.0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "/") == "/":
                vals["name"] = self.env["ir.sequence"].next_by_code("account.ai.import.batch") or "/"
        return super().create(vals_list)

    def _add_files(self, entries):
        """Create the batch files (and their attachments) from scanned upload entries.

        Importers have no create access on files: the content comes from the
        wizard's own scan, so files and attachments are created with sudo.
        """
        self.ensure_one()
        self.check_access("read")
        file_model = self.env["account.ai.import.file"].sudo()
        for entry in entries:
            vals = {
                "batch_id": self.id,
                "name": entry["name"],
                "mime_type": entry["mime_type"],
                "file_size": entry["file_size"],
                "page_count": entry.get("page_count") or 0,
                "sha256": entry["sha256"],
                "sha1": entry["sha1"],
            }
            if entry["status"] == "duplicate":
                vals.update(
                    state="duplicate",
                    move_id=entry["move_id"],
                    reason=self.env._("The same file was already imported or attached. %s", entry["reason"]),
                )
            file = file_model.create(vals)
            attachment = self.env["ir.attachment"].sudo().create(
                {
                    "name": entry["name"],
                    "raw": BinaryBytes(entry["content"]),
                    "mimetype": entry["mime_type"],
                    "res_model": file_model._name,
                    "res_id": file.id,
                }
            )
            file.attachment_id = attachment
        return True

    # -- buttons ---------------------------------------------------------------

    def _checked_sudo(self):
        """Check the user may see these batches (own-batch rule), then allow the button's writes."""
        self.check_access("read")
        return self.sudo()

    def _trigger_processing(self):
        cron = self.env.ref(CRON_XMLID, raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    def action_queue(self):
        self = self._checked_sudo()  # noqa: PLW0642
        for batch in self:
            if batch.state != "draft":
                raise UserError(self.env._("Only draft batches can be started."))
            batch.state = "queued"
        self._trigger_processing()

    def _direct_result_action(self):
        """After a direct import: a notification with the result, then the bill (one file) or the batch."""
        self.ensure_one()
        files = self.file_ids
        created = files.filtered(lambda f: f.state in ("done", "warning"))
        existing = files.filtered(lambda f: f.state == "duplicate")
        pending = files.filtered(lambda f: f.state in ("pending", "processing"))
        failed = files - created - existing - pending
        parts = []
        if created:
            parts.append(self.env._("Vendor bills created: %s", len(created)))
        if existing:
            parts.append(
                self.env._("Already existed: %s", ", ".join(existing.mapped(lambda f: f.move_id.sudo().display_name)))
            )
        if pending:
            parts.append(self.env._("To retry in the background: %s", len(pending)))
        if failed:
            parts.append(self.env._("Not imported (see the batch): %s", len(failed)))
        if len(files) == 1 and files.move_id and not pending:
            target = files.move_id._get_records_action(context={})
        else:
            target = self.env["ir.actions.act_window"]._for_xml_id(
                "account_vendor_bill_ai_import.action_ai_import_batch"
            )
            target.update(res_id=self.id, view_mode="form", views=[(False, "form")])
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": self.env._("AI import"),
                "message": ". ".join(parts) + ".",
                "type": "success" if created and not (failed or existing or pending) else "warning",
                "sticky": bool(failed or existing),
                "next": target,
            },
        }

    def action_pause(self):
        self = self._checked_sudo()  # noqa: PLW0642
        if any(batch.state not in ACTIVE_STATES for batch in self):
            raise UserError(self.env._("Only queued or processing batches can be paused."))
        self.state = "paused"
        for batch in self:
            batch.message_post(body=self.env._("Batch paused by %s.", self.env.user.name))

    def action_resume(self):
        self = self._checked_sudo()  # noqa: PLW0642
        if any(batch.state != "paused" for batch in self):
            raise UserError(self.env._("Only paused batches can be resumed."))
        self.state = "queued"
        for batch in self:
            batch.message_post(body=self.env._("Batch resumed by %s.", self.env.user.name))
        self._trigger_processing()

    def action_cancel(self):
        self = self._checked_sudo()  # noqa: PLW0642
        if any(batch.state in ("done", "cancelled") for batch in self):
            raise UserError(self.env._("Finished or cancelled batches cannot be cancelled."))
        self.state = "cancelled"
        for batch in self:
            batch.message_post(
                body=self.env._(
                    "Batch cancelled by %(user)s. %(count)s files were not processed.",
                    user=self.env.user.name,
                    count=batch.pending_count,
                )
            )

    def action_retry_failed(self):
        self = self._checked_sudo()  # noqa: PLW0642
        for batch in self:
            failed = batch.file_ids.filtered(lambda f: f.state == "error")
            if not failed:
                raise UserError(self.env._("Batch %s has no files with errors.", batch.name))
            if batch.state == "cancelled":
                raise UserError(self.env._("Cancelled batches cannot be retried."))
            failed.write({"state": "pending", "error_message": False, "stale_count": 0, "attempts": 0, "retry_at": False})
            batch.write({"state": "queued", "date_end": False})
            batch.message_post(
                body=self.env._("%(count)s files with errors were queued again by %(user)s.",
                                count=len(failed), user=self.env.user.name)
            )
        self._trigger_processing()

    def action_open_moves(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("account.action_move_in_invoice_type")
        action.update(domain=[("id", "in", self.file_ids.move_id.ids)], context={"create": False})
        return action

    # -- end of batch ------------------------------------------------------------

    def _check_finished(self):
        """Close the active batches that have no pending file and post their summary."""
        for batch in self.filtered(lambda b: b.state in ACTIVE_STATES):
            if any(f.state in ("pending", "processing") for f in batch.file_ids):
                continue
            batch.write({"state": "done", "date_end": fields.Datetime.now()})
            batch.with_context(lang=batch.user_id.lang)._post_summary()

    def _pause_for_provider_error(self, message):
        """Quota or key problems affect every file: pause instead of failing them all."""
        for batch in self.filtered(lambda b: b.state in ACTIVE_STATES):
            batch = batch.with_context(lang=batch.user_id.lang)
            batch.state = "paused"
            batch.message_post(
                body=batch.env._(
                    "Batch paused: the AI provider rejected the call (%s). Check the API key and the "
                    "account credit in the settings, then resume the batch.",
                    message,
                ),
                partner_ids=batch.user_id.partner_id.ids,
                subtype_xmlid="mail.mt_note",
            )

    def _post_summary(self):
        self.ensure_one()
        state_labels = dict(self.env["account.ai.import.file"]._fields["state"]._description_selection(self.env))
        move_states = dict(self.env["account.move"]._fields["state"]._description_selection(self.env))
        items = Markup()
        for file in self.file_ids.sorted("id"):
            move = file.move_id.sudo()
            parts = [Markup("<strong>%s</strong>") % state_labels.get(file.state, file.state)]
            if move:
                parts.append(Markup("%s (%s)") % (move._get_html_link(), move_states.get(move.state, move.state)))
            detail = file.error_message or file.reason
            if detail:
                parts.append(detail)
            items += Markup("<li>%s<br/>%s</li>") % (file.name, Markup(" · ").join(parts))
        counts = {}
        for file in self.file_ids:
            counts[file.state] = counts.get(file.state, 0) + 1
        totals = ", ".join("%s: %s" % (state_labels.get(state, state), count) for state, count in sorted(counts.items()))
        body = Markup("<p>%s<br/>%s</p><ul>%s</ul>") % (
            self.env._("AI import finished. Files: %(files)s.", files=self.file_count),
            totals,
            items,
        )
        self.message_post(
            body=body,
            partner_ids=self.user_id.partner_id.ids,
            subtype_xmlid="mail.mt_note",
        )
