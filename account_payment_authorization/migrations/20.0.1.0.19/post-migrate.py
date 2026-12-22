import logging

from odoo import SUPERUSER_ID, api
from odoo.tools.safe_eval import safe_eval

_logger = logging.getLogger(__name__)

# Odoo 20.0 renamed two payment statuses: "In process" (in_process) is now
# "Paid" (paid), and the former "Paid" (paid) is now "Reconciled" (reconciled).
RENAMED_STATES = {"in_process": "paid", "paid": "reconciled"}


def _rename_states(domain):
    """Return the domain with the payment statuses of 20.0. A policy left with
    the old names would silently stop matching the payments it controls."""
    result = []
    for item in domain:
        if isinstance(item, (list, tuple)) and len(item) == 3 and item[0] == "state":
            field, operator, value = item
            if isinstance(value, (list, tuple)):
                value = [RENAMED_STATES.get(state, state) for state in value]
            else:
                value = RENAMED_STATES.get(value, value)
            item = (field, operator, value)
        result.append(item)
    return result


def migrate(cr, version):
    # From 20.0 on the conditions already use the new names.
    if not version or not version.startswith("19.0."):
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    schemes = env["account.payment.authorization.scheme"].with_context(active_test=False).search([])
    for scheme in schemes:
        try:
            domain = safe_eval(scheme.domain or "[]")
        except Exception:  # noqa: BLE001 - a broken condition must not stop the upgrade
            _logger.warning("Policy %s: its conditions can't be read, check them by hand", scheme.display_name)
            continue
        new_domain = _rename_states(domain)
        if new_domain != list(domain):
            scheme.domain = str(new_domain)
            _logger.info("Policy %s: payment statuses renamed in its conditions", scheme.display_name)
