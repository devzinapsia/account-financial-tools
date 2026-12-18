from odoo.addons.account_ledger_analytic.hooks import create_ledger_columns


def migrate(cr, version):
    create_ledger_columns(cr, ("ledger_pl_accounts",))
