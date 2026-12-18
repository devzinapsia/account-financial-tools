from odoo import SUPERUSER_ID, api

from odoo.addons.account_ledger_analytic.hooks import fill_ledger_columns


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    fill_ledger_columns(env, ("ledger_pl_accounts",))
