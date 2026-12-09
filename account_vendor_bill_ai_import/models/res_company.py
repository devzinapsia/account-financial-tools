import base64
import logging
import os

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from odoo import api, fields, models
from odoo.tools import config as odoo_config

from ..ai_import_core import pricing

_logger = logging.getLogger(__name__)

# Master secret for the API key encryption: a server option (odoo.conf or
# environment variable) when available, so that a database backup alone does
# not reveal the keys; otherwise the database secret (odoo.sh, where neither
# can be set), which still keeps the keys out of plain sight in the column,
# exports and SQL queries.
CONFIG_MASTER_KEY = "ai_import_encryption_key"
ENV_MASTER_KEY = "ODOO_AI_IMPORT_ENCRYPTION_KEY"
ENCRYPTED_PREFIX = "enc1:"
KEY_OK, KEY_MISSING, KEY_UNREADABLE = "ok", "missing", "unreadable"

PROVIDER_SELECTION = [
    ("anthropic", "Anthropic (Claude)"),
    ("openai", "OpenAI"),
    ("gemini", "Google Gemini"),
]
KEY_FIELDS = {
    "anthropic": "ai_import_anthropic_key",
    "openai": "ai_import_openai_key",
    "gemini": "ai_import_gemini_key",
}
MODEL_FIELDS = {
    "anthropic": "ai_import_anthropic_model",
    "openai": "ai_import_openai_model",
    "gemini": "ai_import_gemini_model",
}


class ResCompany(models.Model):
    _inherit = "res.company"

    ai_import_provider = fields.Selection(
        PROVIDER_SELECTION,
        string="AI provider",
        help="Service that reads the vendor invoices. The invoice files are sent to this "
        "third-party service.",
    )
    # API keys: write-only. Only the system group can read these columns, no view
    # shows them, and the module reads them with sudo() right before a call.
    ai_import_anthropic_key = fields.Char(string="Anthropic API key", groups="base.group_system", copy=False)
    ai_import_openai_key = fields.Char(string="OpenAI API key", groups="base.group_system", copy=False)
    ai_import_gemini_key = fields.Char(string="Gemini API key", groups="base.group_system", copy=False)
    ai_import_anthropic_model = fields.Char(
        string="Anthropic model", default=pricing.DEFAULT_MODELS["anthropic"]
    )
    ai_import_openai_model = fields.Char(string="OpenAI model", default=pricing.DEFAULT_MODELS["openai"])
    ai_import_gemini_model = fields.Char(string="Gemini model", default=pricing.DEFAULT_MODELS["gemini"])
    ai_import_gemini_free_tier = fields.Boolean(
        string="Gemini free tier",
        help="The Gemini key belongs to the free tier: costs are shown as zero. Google uses "
        "the content sent on the free tier to improve its products.",
    )
    ai_import_max_files_per_batch = fields.Integer(string="Maximum files per batch", default=1000)
    ai_import_max_file_size_mb = fields.Integer(string="Maximum file size (MB)", default=20)
    ai_import_max_pages = fields.Integer(string="Maximum pages per file", default=20)
    ai_import_files_per_cron = fields.Integer(string="Files per scheduled run", default=10)
    ai_import_concurrency = fields.Integer(string="Parallel AI calls", default=4)
    ai_import_cost_threshold = fields.Float(
        string="Cost confirmation threshold (USD)",
        default=5.0,
        help="Batches whose estimated cost is above this amount ask for an explicit "
        "confirmation before they start.",
    )

    ai_import_bill_state = fields.Selection(
        [("draft", "Leave in draft"), ("post", "Confirm when nothing requires review")],
        string="Imported bills",
        default="draft",
        required=True,
        help="Leave in draft: every imported bill waits for a person to check and confirm it. "
        "Confirm when nothing requires review: bills without any warning of the \"requires review\" "
        "severity are confirmed automatically; the others, or any bill that fails to confirm, stay in draft.",
    )
    ai_import_total_tolerance = fields.Float(
        string="Amount tolerance",
        default=1.0,
        help="Largest difference accepted between the amounts of the bill and those printed on the invoice "
        "(total, VAT). Within it, the VAT is adjusted to the printed amount; beyond it, the bill requires review.",
    )

    def _ai_import_model(self):
        self.ensure_one()
        return self[MODEL_FIELDS[self.ai_import_provider]] if self.ai_import_provider else False

    # -- API key encryption ---------------------------------------------------------

    @api.model
    def _ai_import_fernet(self):
        master = odoo_config.get(CONFIG_MASTER_KEY) or os.environ.get(ENV_MASTER_KEY)
        if not master:
            master = self.env["ir.config_parameter"].sudo().get_param("database.secret")
        derived = HKDF(
            algorithm=hashes.SHA256(), length=32, salt=None, info=b"account_vendor_bill_ai_import api keys"
        ).derive(str(master).encode())
        return Fernet(base64.urlsafe_b64encode(derived))

    @api.model
    def _ai_import_encrypt(self, value):
        if not value or str(value).startswith(ENCRYPTED_PREFIX):
            return value
        return ENCRYPTED_PREFIX + self._ai_import_fernet().encrypt(str(value).strip().encode()).decode()

    def _ai_import_encrypt_vals(self, vals):
        for key_field in KEY_FIELDS.values():
            if vals.get(key_field):
                vals[key_field] = self._ai_import_encrypt(vals[key_field])
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._ai_import_encrypt_vals(dict(vals)) for vals in vals_list])

    def write(self, vals):
        if any(vals.get(key_field) for key_field in KEY_FIELDS.values()):
            vals = self._ai_import_encrypt_vals(dict(vals))
        return super().write(vals)

    def _ai_import_key(self, provider=None):
        """Return ``(status, key)``: status is ok, missing or unreadable (the secret changed)."""
        self.ensure_one()
        provider = provider or self.ai_import_provider
        stored = provider and self.sudo()[KEY_FIELDS[provider]]
        if not stored:
            return KEY_MISSING, False
        if not stored.startswith(ENCRYPTED_PREFIX):
            return KEY_UNREADABLE, False
        try:
            return KEY_OK, self._ai_import_fernet().decrypt(stored[len(ENCRYPTED_PREFIX) :].encode()).decode()
        except (InvalidToken, ValueError):
            _logger.warning("AI import: the %s API key of company %s cannot be decrypted", provider, self.id)
            return KEY_UNREADABLE, False

    def _ai_import_has_key(self, provider=None):
        """A key is saved (it may still be unreadable, see ``_ai_import_key``)."""
        self.ensure_one()
        provider = provider or self.ai_import_provider
        return bool(provider and self.sudo()[KEY_FIELDS[provider]])

    def _ai_import_get_key(self):
        """Return the decrypted API key of the configured provider, or False. Never log it."""
        self.ensure_one()
        if not self.ai_import_provider:
            return False
        return self._ai_import_key()[1]

    def _ai_import_key_error(self):
        """Translated reason why no usable key is available, or False."""
        self.ensure_one()
        status = self._ai_import_key()[0] if self.ai_import_provider else KEY_MISSING
        if status == KEY_UNREADABLE:
            return self.env._(
                "The saved API key of the AI provider cannot be read (the encryption secret changed, "
                "for example in a copied database). Type it again in the accounting settings."
            )
        if status == KEY_MISSING:
            return self.env._("Save the API key of the AI provider in the accounting settings first.")
        return False
