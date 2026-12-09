from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .res_company import KEY_FIELDS

NUMBER_LIMITS = (
    "ai_import_max_files_per_batch",
    "ai_import_max_file_size_mb",
    "ai_import_max_pages",
    "ai_import_files_per_cron",
    "ai_import_concurrency",
)


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ai_import_provider = fields.Selection(related="company_id.ai_import_provider", readonly=False)
    ai_import_anthropic_model = fields.Char(related="company_id.ai_import_anthropic_model", readonly=False)
    ai_import_openai_model = fields.Char(related="company_id.ai_import_openai_model", readonly=False)
    ai_import_gemini_model = fields.Char(related="company_id.ai_import_gemini_model", readonly=False)
    ai_import_gemini_free_tier = fields.Boolean(related="company_id.ai_import_gemini_free_tier", readonly=False)
    ai_import_max_files_per_batch = fields.Integer(
        related="company_id.ai_import_max_files_per_batch", readonly=False
    )
    ai_import_max_file_size_mb = fields.Integer(related="company_id.ai_import_max_file_size_mb", readonly=False)
    ai_import_max_pages = fields.Integer(related="company_id.ai_import_max_pages", readonly=False)
    ai_import_files_per_cron = fields.Integer(related="company_id.ai_import_files_per_cron", readonly=False)
    ai_import_concurrency = fields.Integer(related="company_id.ai_import_concurrency", readonly=False)
    ai_import_cost_threshold = fields.Float(related="company_id.ai_import_cost_threshold", readonly=False)
    ai_import_bill_state = fields.Selection(related="company_id.ai_import_bill_state", readonly=False)
    ai_import_total_tolerance = fields.Float(related="company_id.ai_import_total_tolerance", readonly=False)

    # Write-only key inputs: always empty when the form opens; a value typed
    # here replaces the stored key on save. The stored keys are never sent
    # to the browser.
    ai_import_anthropic_key_input = fields.Char(
        string="New Anthropic API key", compute="_compute_ai_import_key_input", inverse="_inverse_ai_import_key_input"
    )
    ai_import_openai_key_input = fields.Char(
        string="New OpenAI API key", compute="_compute_ai_import_key_input", inverse="_inverse_ai_import_key_input"
    )
    ai_import_gemini_key_input = fields.Char(
        string="New Gemini API key", compute="_compute_ai_import_key_input", inverse="_inverse_ai_import_key_input"
    )
    ai_import_anthropic_key_set = fields.Boolean(string="Anthropic key saved", compute="_compute_ai_import_key_set")
    ai_import_openai_key_set = fields.Boolean(string="OpenAI key saved", compute="_compute_ai_import_key_set")
    ai_import_gemini_key_set = fields.Boolean(string="Gemini key saved", compute="_compute_ai_import_key_set")

    def _compute_ai_import_key_input(self):
        for settings in self:
            for provider in KEY_FIELDS:
                settings["ai_import_%s_key_input" % provider] = False

    def _inverse_ai_import_key_input(self):
        for settings in self:
            new_keys = {}
            for provider, key_field in KEY_FIELDS.items():
                value = (settings["ai_import_%s_key_input" % provider] or "").strip()
                if value:
                    new_keys[key_field] = value
            if new_keys:
                settings.company_id.sudo().write(new_keys)

    @api.depends("company_id")
    def _compute_ai_import_key_set(self):
        for settings in self:
            for provider in KEY_FIELDS:
                settings["ai_import_%s_key_set" % provider] = settings.company_id._ai_import_key(provider)[0] == "ok"

    def set_values(self):
        for settings in self:
            if any(settings[name] < 1 for name in NUMBER_LIMITS):
                raise ValidationError(self.env._("The AI import limits must be at least 1."))
            if settings.ai_import_cost_threshold < 0:
                raise ValidationError(self.env._("The cost confirmation threshold cannot be negative."))
            if settings.ai_import_total_tolerance < 0:
                raise ValidationError(self.env._("The amount tolerance cannot be negative."))
        super().set_values()

    def _ai_import_clear_key(self, provider):
        self.ensure_one()
        self.company_id.sudo().write({KEY_FIELDS[provider]: False})

    def action_ai_import_clear_anthropic_key(self):
        self._ai_import_clear_key("anthropic")

    def action_ai_import_clear_openai_key(self):
        self._ai_import_clear_key("openai")

    def action_ai_import_clear_gemini_key(self):
        self._ai_import_clear_key("gemini")
