"""Provider-independent core of account_vendor_bill_ai_import.

Everything in this package is plain Python: it must never import ``odoo``.
It is shared by the Odoo module and by ``tools/compare_providers.py`` so the
JSON schema, the prompt, the provider adapters and the fiscal checks exist
in exactly one version. The price table lives in ``tools/pricing.py``: the
module shows tokens, not costs.
"""
