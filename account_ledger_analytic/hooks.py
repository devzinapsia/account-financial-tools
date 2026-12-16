import logging

from odoo.tools.sql import column_exists, create_column

_logger = logging.getLogger(__name__)

LEDGER_FIELDS = ("ledger_project_analytic", "ledger_other_analytic")
BATCH_SIZE = 5000


def pre_init_hook(env):
    """Create the stored columns up front so the ORM does not compute them
    for every journal item at install time; post_init_hook fills only the
    receivable/payable lines, which are the only ones that get a value."""
    for column in LEDGER_FIELDS:
        if not column_exists(env.cr, "account_move_line", column):
            create_column(env.cr, "account_move_line", column, "varchar")


def post_init_hook(env):
    move_ids = env["account.move.line"].search(
        [("account_type", "in", ("asset_receivable", "liability_payable"))]
    ).move_id.ids
    _logger.info("account_ledger_analytic: computing ledger analytics for %s moves", len(move_ids))
    fields_to_compute = [env["account.move.line"]._fields[name] for name in LEDGER_FIELDS]
    for start in range(0, len(move_ids), BATCH_SIZE):
        lines = env["account.move"].browse(move_ids[start:start + BATCH_SIZE]).line_ids
        for field in fields_to_compute:
            env.add_to_compute(field, lines)
        env.flush_all()
        env.invalidate_all()
