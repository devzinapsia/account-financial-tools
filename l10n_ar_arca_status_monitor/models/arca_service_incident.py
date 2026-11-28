from odoo import api, fields, models

from .arca_service_status import ORIGIN_SELECTION, STATE_SELECTION


class ArcaServiceIncident(models.Model):
    _name = "arca.service.incident"
    _description = "ARCA service incident"
    _order = "date_start desc, id desc"
    _rec_name = "service"

    status_id = fields.Many2one(
        "arca.service.status",
        string="Service status",
        required=True,
        readonly=True,
        ondelete="cascade",
        index=True,
    )
    service = fields.Selection(related="status_id.service", store=True)
    environment = fields.Selection(related="status_id.environment", store=True)
    state_reached = fields.Selection(
        selection=[(key, label) for key, label in STATE_SELECTION if key in ("degraded", "down")],
        string="Worst state",
        required=True,
        readonly=True,
    )
    date_start = fields.Datetime(string="Start", required=True, readonly=True)
    date_end = fields.Datetime(string="End", readonly=True)
    duration = fields.Float(
        string="Duration (hours)",
        compute="_compute_duration",
        help="Up to now when the incident is still open.",
    )
    is_open = fields.Boolean(string="Ongoing", compute="_compute_is_open", search="_search_is_open")
    origin = fields.Selection(
        selection=ORIGIN_SELECTION,
        string="Detected by",
        readonly=True,
    )

    @api.depends("date_start", "date_end")
    def _compute_duration(self):
        now = fields.Datetime.now()
        for incident in self:
            if incident.date_start:
                end = incident.date_end or now
                incident.duration = (end - incident.date_start).total_seconds() / 3600.0
            else:
                incident.duration = 0.0

    @api.depends("date_end")
    def _compute_is_open(self):
        for incident in self:
            incident.is_open = not incident.date_end

    def _search_is_open(self, operator, value):
        if operator not in ("=", "!="):
            return NotImplemented
        is_open = (operator == "=") == bool(value)
        return [("date_end", "=" if is_open else "!=", False)]
