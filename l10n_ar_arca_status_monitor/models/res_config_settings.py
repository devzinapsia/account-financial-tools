from odoo import fields, models
from odoo.exceptions import ValidationError

from .arca_service_status import CRON_CHECK_XMLID, PARAM_PREFIX


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    l10n_ar_arca_status_enabled = fields.Boolean(
        string="ARCA server status monitor",
        config_parameter=PARAM_PREFIX + "enabled",
        help="Periodically check the ARCA web services in use and show their status "
        "in the top bar, on draft customer invoices and in the point of sale.",
    )
    l10n_ar_arca_status_interval = fields.Integer(
        string="Check interval (min)",
        config_parameter=PARAM_PREFIX + "interval",
        default=10,
    )
    l10n_ar_arca_status_recovery_interval = fields.Integer(
        string="Check interval while ARCA has problems (min)",
        config_parameter=PARAM_PREFIX + "recovery_interval",
        default=2,
    )
    l10n_ar_arca_status_timeout = fields.Integer(
        string="Timeout per check (s)",
        config_parameter=PARAM_PREFIX + "timeout",
        default=10,
    )
    l10n_ar_arca_status_slow_threshold = fields.Integer(
        string="Slow response threshold (s)",
        config_parameter=PARAM_PREFIX + "slow_threshold",
        default=5,
    )
    # Only "warn" exists today. Kept as a selection so "ask for
    # confirmation" and "block" can be added later without a data change.
    l10n_ar_arca_status_outage_behavior = fields.Selection(
        selection=[("warn", "Warn only")],
        string="Behavior when ARCA is not responding",
        config_parameter=PARAM_PREFIX + "outage_behavior",
        default="warn",
    )

    def set_values(self):
        for settings in self:
            if settings.l10n_ar_arca_status_enabled and min(
                settings.l10n_ar_arca_status_interval,
                settings.l10n_ar_arca_status_recovery_interval,
                settings.l10n_ar_arca_status_timeout,
                settings.l10n_ar_arca_status_slow_threshold,
            ) < 1:
                raise ValidationError(
                    self.env._("The ARCA status monitor intervals, timeout and threshold must be at least 1.")
                )
        super().set_values()
        cron = self.env.ref(CRON_CHECK_XMLID, raise_if_not_found=False)
        if cron:
            cron.sudo().write(
                {
                    "active": self.l10n_ar_arca_status_enabled,
                    "interval_number": max(self.l10n_ar_arca_status_interval, 1),
                    "interval_type": "minutes",
                }
            )
