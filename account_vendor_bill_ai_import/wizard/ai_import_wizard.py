import hashlib

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.pdf import PdfFileReader

from ..ai_import_core import archive, estimate, files

PARAM_ZIP_MAX_TOTAL_MB = "account_vendor_bill_ai_import.zip_max_total_mb"
DEFAULT_ZIP_MAX_TOTAL_MB = 1024
ZIP_MAX_ENTRIES = 5000


class AccountAiImportWizard(models.TransientModel):
    _name = "account.ai.import.wizard"
    _description = "Import vendor bills with AI"

    state = fields.Selection([("upload", "Upload"), ("review", "Review")], default="upload", required=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    journal_id = fields.Many2one(
        "account.journal",
        string="Purchase journal",
        required=True,
        check_company=True,
        domain="[('type', '=', 'purchase'), ('company_id', '=', company_id)]",
        default=lambda self: self._default_journal(),
    )
    attachment_ids = fields.Many2many(
        "ir.attachment", string="Files", help="Vendor invoices as PDF, JPG or PNG, or ZIP files containing them."
    )
    line_ids = fields.One2many("account.ai.import.wizard.line", "wizard_id", string="Files to import")
    provider_name = fields.Char(string="AI provider and model", compute="_compute_provider_name")
    file_count = fields.Integer(string="Files to read", compute="_compute_summary")
    duplicate_count = fields.Integer(string="Already imported", compute="_compute_summary")
    skipped_count = fields.Integer(string="Ignored", compute="_compute_summary")
    page_count = fields.Integer(string="Pages", compute="_compute_summary")
    estimated_minutes = fields.Integer(string="Estimated time (minutes)", readonly=True)
    estimated_seconds = fields.Integer(
        string="Estimated time (seconds)",
        readonly=True,
        help="Time the progress bar takes when the files are read right away.",
    )
    batch_count = fields.Integer(string="Batches", compute="_compute_summary")
    over_limit = fields.Boolean(string="Over the batch limit", compute="_compute_summary")
    direct_max_files = fields.Integer(string="Files read right away", compute="_compute_summary")
    direct = fields.Boolean(string="Read right away", compute="_compute_summary")

    @api.model
    def _default_journal(self):
        return self.env["account.journal"].search(
            [("type", "=", "purchase"), ("company_id", "=", self.env.company.id)], limit=1
        )

    @api.depends("company_id")
    def _compute_provider_name(self):
        labels = dict(self.env["res.company"]._fields["ai_import_provider"]._description_selection(self.env))
        for wizard in self:
            company = wizard.company_id
            wizard.provider_name = "%s / %s" % (
                labels.get(company.ai_import_provider, ""),
                company._ai_import_model() or "",
            )

    @api.depends("line_ids.status", "line_ids.page_count", "company_id")
    def _compute_summary(self):
        for wizard in self:
            ok_lines = wizard.line_ids.filtered(lambda line: line.status == "ok")
            wizard.file_count = len(ok_lines)
            wizard.duplicate_count = len(wizard.line_ids.filtered(lambda line: line.status == "duplicate"))
            wizard.skipped_count = len(wizard.line_ids.filtered(lambda line: line.status == "skipped"))
            wizard.page_count = sum(ok_lines.mapped("page_count"))
            maximum = max(wizard.company_id.ai_import_max_files_per_batch, 1)
            wizard.batch_count = -(-len(ok_lines) // maximum) if ok_lines else 0
            wizard.over_limit = len(ok_lines) > maximum
            wizard.direct_max_files = wizard._direct_max_files()
            wizard.direct = 0 < len(ok_lines) <= wizard.direct_max_files

    def _direct_max_files(self):
        """Uploads with up to this many files to read are imported right away, not queued."""
        return self.env["account.ai.import.file"]._ai_import_params()["direct_max_files"]

    # -- helpers -------------------------------------------------------------------

    def _check_ready(self):
        """Fail early, at upload time, on what would otherwise fail hours later in the cron."""
        self.ensure_one()
        company = self.company_id
        if not company.ai_import_provider:
            raise UserError(self.env._("Choose an AI provider in the accounting settings first."))
        key_error = company._ai_import_key_error()
        if key_error:
            raise UserError(key_error)
        self.env["account.move"].check_access("create")
        if not self.attachment_ids:
            raise UserError(self.env._("Add at least one file."))

    def _iter_uploaded_files(self):
        """Yield (name, content, mime_type, source_attachment, zip_index) and skipped (name, reason) items."""
        company = self.company_id
        max_size = company.ai_import_max_file_size_mb * 1024 * 1024
        get_str = self.env["ir.config_parameter"].sudo().get_str
        try:
            max_total = int(get_str(PARAM_ZIP_MAX_TOTAL_MB) or DEFAULT_ZIP_MAX_TOTAL_MB) * 1024 * 1024
        except ValueError:
            max_total = DEFAULT_ZIP_MAX_TOTAL_MB * 1024 * 1024
        reasons = self._skip_reasons()
        for attachment in self.attachment_ids:
            content = bytes(attachment.raw or b"")
            if archive.is_zip(content):
                try:
                    members, skipped = archive.extract_zip(
                        content, max_entries=ZIP_MAX_ENTRIES, max_entry_size=max_size, max_total_size=max_total
                    )
                except archive.ArchiveError as error:
                    yield ("skipped", attachment.name, reasons.get(error.code, error.code))
                    continue
                for name, reason in skipped:
                    yield ("skipped", "%s / %s" % (attachment.name, name), reasons.get(reason, reason))
                for index, (name, member, mime_type) in enumerate(members):
                    yield ("file", name, member, mime_type, attachment, index)
                continue
            mime_type = files.sniff_mime_type(content)
            if not mime_type:
                yield ("skipped", attachment.name, reasons[archive.SKIP_UNSUPPORTED])
            elif len(content) > max_size:
                yield ("skipped", attachment.name, reasons[archive.SKIP_TOO_LARGE])
            else:
                yield ("file", attachment.name, content, mime_type, attachment, -1)

    def _skip_reasons(self):
        _ = self.env._
        return {
            archive.SKIP_HIDDEN: _("Hidden or system file."),
            archive.SKIP_UNSAFE_PATH: _("Unsafe path inside the ZIP file."),
            archive.SKIP_ENCRYPTED: _("Password-protected file."),
            archive.SKIP_TOO_LARGE: _("File larger than the configured maximum size."),
            archive.SKIP_NESTED_ZIP: _("ZIP files inside a ZIP file are not supported."),
            archive.SKIP_UNSUPPORTED: _("Only PDF, JPG and PNG files are supported."),
            archive.SKIP_CORRUPT: _("Damaged file."),
            "invalid": _("The ZIP file is damaged."),
            "too_many_entries": _("The ZIP file has too many entries."),
            "total_too_large": _("The ZIP file expands to more than the allowed total size."),
            "too_many_pages": _("More pages than the configured maximum."),
            "repeated": _("The same file appears more than once in this upload."),
        }

    def _scan(self):
        """Classify every uploaded file. Returns a list of dicts (with content)."""
        self.ensure_one()
        reasons = self._skip_reasons()
        file_model = self.env["account.ai.import.file"]
        seen, result = set(), []
        for item in self._iter_uploaded_files():
            if item[0] == "skipped":
                result.append({"name": item[1], "status": "skipped", "reason": item[2]})
                continue
            _kind, name, content, mime_type, attachment, index = item
            sha256 = hashlib.sha256(content).hexdigest()
            entry = {
                "name": name,
                "content": content,
                "mime_type": mime_type,
                "file_size": len(content),
                "sha256": sha256,
                "sha1": hashlib.sha1(content).hexdigest(),
                "source_attachment_id": attachment.id,
                "zip_index": index,
                "status": "ok",
            }
            if sha256 in seen:
                entry.update(status="skipped", reason=reasons["repeated"])
                result.append(entry)
                continue
            seen.add(sha256)
            entry["page_count"] = files.count_pages(content, mime_type, pdf_reader_class=PdfFileReader) or 1
            if entry["page_count"] > self.company_id.ai_import_max_pages:
                entry.update(status="skipped", reason=reasons["too_many_pages"])
            else:
                duplicate = file_model._find_duplicate_move(self.company_id, sha256, entry["sha1"])
                if duplicate:
                    entry.update(status="duplicate", move_id=duplicate.id, reason=duplicate.display_name)
            result.append(entry)
        return result

    # -- buttons ---------------------------------------------------------------------

    def action_review(self):
        self.ensure_one()
        self._check_ready()
        entries = self._scan()
        company = self.company_id
        self.line_ids = [
            fields.Command.clear(),
            *[
                fields.Command.create({k: v for k, v in entry.items() if k not in ("content", "sha1")})
                for entry in entries
            ],
        ]
        ok_pages = [entry["page_count"] for entry in entries if entry["status"] == "ok"]
        self.write(
            {
                "state": "review",
                "estimated_minutes": -(-estimate.estimate_seconds(len(ok_pages), company.ai_import_concurrency) // 60),
                "estimated_seconds": estimate.direct_seconds(ok_pages),
            }
        )
        return self._reopen()

    def action_back(self):
        self.write({"state": "upload", "line_ids": [fields.Command.clear()]})
        return self._reopen()

    def _reopen(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_confirm(self):
        self.ensure_one()
        self._check_ready()
        entries = self._scan()
        ok_entries = [entry for entry in entries if entry["status"] == "ok"]
        duplicates = [entry for entry in entries if entry["status"] == "duplicate"]
        skipped = [entry for entry in entries if entry["status"] == "skipped"]
        if not ok_entries:
            if duplicates:
                raise UserError(
                    self.env._(
                        "All the files already exist in Odoo, nothing to import:\n%s",
                        "\n".join("%s: %s" % (entry["name"], entry["reason"]) for entry in duplicates),
                    )
                )
            raise UserError(self.env._("None of the files can be imported."))

        company = self.company_id
        maximum = max(company.ai_import_max_files_per_batch, 1)
        chunks = [ok_entries[i : i + maximum] for i in range(0, len(ok_entries), maximum)] or [[]]
        chunks[0] = duplicates + chunks[0]
        batches = self.env["account.ai.import.batch"]
        for number, chunk in enumerate(chunks):
            pages = [entry["page_count"] for entry in chunk if entry["status"] == "ok"]
            batch = batches.create(
                {
                    "company_id": company.id,
                    "journal_id": self.journal_id.id,
                    "provider": company.ai_import_provider,
                    "model": company._ai_import_model(),
                    "estimated_pages": sum(pages),
                    "skipped_files": "\n".join("%s: %s" % (e["name"], e["reason"]) for e in skipped)
                    if number == 0 and skipped
                    else False,
                }
            )
            batch._add_files(chunk)
            batches |= batch
        for batch in batches:
            batch.message_post(
                body=self.env._(
                    "Batch created. Files: %(files)s, pages to read: %(pages)s. "
                    "The files are sent to %(provider)s to be read.",
                    files=len(batch.file_ids),
                    pages=batch.estimated_pages,
                    provider=self.provider_name,
                ),
                subtype_xmlid="mail.mt_note",
            )
        self.attachment_ids.sudo().unlink()
        if len(batches) == 1 and len(ok_entries) <= self._direct_max_files():
            batches.sudo().state = "queued"
            batches.file_ids.filtered(lambda file: file.state == "pending")._process_now()
            return batches._direct_result_action()
        batches.action_queue()
        action = self.env["ir.actions.act_window"]._for_xml_id("account_vendor_bill_ai_import.action_ai_import_batch")
        if len(batches) == 1:
            action.update(res_id=batches.id, view_mode="form", views=[(False, "form")])
        else:
            action["domain"] = [("id", "in", batches.ids)]
        return action


class AccountAiImportWizardLine(models.TransientModel):
    _name = "account.ai.import.wizard.line"
    _description = "Import vendor bills with AI: file"

    wizard_id = fields.Many2one("account.ai.import.wizard", required=True, ondelete="cascade")
    name = fields.Char(string="File name")
    mime_type = fields.Char(string="File type")
    file_size = fields.Integer(string="Size (bytes)")
    page_count = fields.Integer(string="Pages")
    sha256 = fields.Char(string="SHA-256")
    source_attachment_id = fields.Many2one("ir.attachment", string="Uploaded file")
    zip_index = fields.Integer(string="Position in the ZIP file")
    status = fields.Selection(
        [("ok", "To read"), ("duplicate", "Already imported"), ("skipped", "Ignored")], required=True
    )
    move_id = fields.Many2one("account.move", string="Existing vendor bill")
    reason = fields.Char(string="Reason")
