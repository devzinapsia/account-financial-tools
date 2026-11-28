from odoo import api, models


class ArcaServiceStatus(models.Model):
    _inherit = "arca.service.status"

    @api.model
    def _get_status_group_xmlids(self):
        return super()._get_status_group_xmlids() + ["point_of_sale.group_pos_user"]
