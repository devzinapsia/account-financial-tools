from odoo import fields, models

from .ai_import_file import LOG_RESULTS
from .res_company import PROVIDER_SELECTION


class AccountAiImportLog(models.Model):
    """One row per AI call: usage and outcome only, never keys or document content."""

    _name = "account.ai.import.log"
    _description = "AI vendor bill import call log"
    _order = "id desc"
    _rec_name = "file_id"

    company_id = fields.Many2one("res.company", required=True, readonly=True, index=True)
    user_id = fields.Many2one("res.users", string="Batch created by", readonly=True)
    file_id = fields.Many2one("account.ai.import.file", string="File", readonly=True, ondelete="set null", index=True)
    batch_id = fields.Many2one(related="file_id.batch_id", store=True, string="Batch")
    provider = fields.Selection(PROVIDER_SELECTION, string="AI provider", readonly=True)
    model = fields.Char(string="AI model", readonly=True)
    date = fields.Datetime(default=fields.Datetime.now, readonly=True, index=True)
    input_tokens = fields.Integer(string="Input tokens", readonly=True)
    output_tokens = fields.Integer(string="Output tokens", readonly=True)
    cost = fields.Float(string="Cost (USD)", readonly=True, digits=(16, 4))
    duration = fields.Float(string="Duration (s)", readonly=True, digits=(16, 1), aggregator="avg")
    result = fields.Selection(LOG_RESULTS, string="Result", readonly=True, index=True)
    error = fields.Char(string="Error", readonly=True)
