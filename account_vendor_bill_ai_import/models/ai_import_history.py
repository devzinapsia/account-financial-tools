"""What the vendor's previous bills teach: products, accounts, header values, analytics.

Everything here only fills the values of the bill before it is created: no
line is written after creation, so the tax amounts set from the invoice stay
as they are. Products are never created.
"""

from odoo import Command, models
from odoo.exceptions import AccessError

from ..ai_import_core import checks
from .ai_import_file import INFO, REVIEW

HISTORY_LINES = 300
SIMILARITY_THRESHOLD = 0.5
MAX_LISTED_LINES = 5
# Line fields copied from a matching previous line, only when the installed
# modules define them (analytic is core; vehicle comes with account_fleet).
SUGGESTED_FIELDS = ("analytic_distribution", "vehicle_id", "project_id")


def description_key(value):
    return checks.normalize_text(value)


def similarity(left, right):
    """Share of words in common between two normalized descriptions (Jaccard)."""
    left_words, right_words = set(left.split()), set(right.split())
    if not left_words or not right_words:
        return 0.0
    return len(left_words & right_words) / len(left_words | right_words)


class AccountAiImportFile(models.Model):
    _inherit = "account.ai.import.file"

    # -- history -----------------------------------------------------------------------

    def _vendor_history_lines(self, env, partner):
        """Product lines of the vendor's posted bills in the batch company, most recent first."""
        if not partner:
            return env["account.move.line"]
        return env["account.move.line"].search(
            [
                ("company_id", "=", self.company_id.id),
                ("move_id.commercial_partner_id", "=", partner.commercial_partner_id.id),
                ("move_id.move_type", "in", ("in_invoice", "in_refund")),
                ("move_id.state", "=", "posted"),
                ("display_type", "=", "product"),
            ],
            order="date desc, id desc",
            limit=HISTORY_LINES,
        )

    def _history_match(self, description, builder):
        """The previous line closest to a description: (line, exact) or (empty, False)."""
        key = description_key(description)
        empty = builder["env"]["account.move.line"]
        if not key:
            return empty, False
        best, best_score = empty, 0.0
        for line in builder["history_lines"]:
            line_key = description_key(line.name)
            if line_key == key:
                return line, True
            score = similarity(key, line_key)
            if score > best_score:
                best, best_score = line, score
        if best_score >= SIMILARITY_THRESHOLD:
            return best, False
        return empty, False

    def _history_header_values(self, data, builder):
        """Payment term and fiscal position of the last bill, when nothing else gives them."""
        partner = builder["partner"]
        last_move = builder["history_lines"][:1].move_id
        if not partner or not last_move:
            return {}
        env = builder["env"]
        warnings = builder["warnings"]
        values = {}
        commercial = partner.commercial_partner_id.with_company(self.company_id)
        term = last_move.invoice_payment_term_id
        if not data["document"].get("due_date") and not commercial.property_supplier_payment_term_id and term:
            values["invoice_payment_term_id"] = term.id
            warnings.append(
                (INFO, self.env._("Payment term %s taken from the vendor's last bill.", term.display_name))
            )
        position = last_move.fiscal_position_id
        own_position = env["account.fiscal.position"].with_company(self.company_id)._get_fiscal_position(partner)
        if position and not own_position and position.active:
            values["fiscal_position_id"] = position.id
            warnings.append(
                (INFO, self.env._("Fiscal position %s taken from the vendor's last bill.", position.display_name))
            )
        return values

    # -- products ----------------------------------------------------------------------

    def _identify_product(self, line, builder):
        """(product, how) from the vendor's product code, else an identical previous line."""
        env = builder["env"]
        partner = builder["partner"]
        empty = env["product.product"]
        if not partner:
            return empty, None
        code = (line.get("vendor_code") or "").strip()
        if code:
            sellers = env["product.supplierinfo"].search(
                [
                    ("partner_id", "child_of", partner.commercial_partner_id.id),
                    ("product_code", "=", code),
                    ("company_id", "in", (False, self.company_id.id)),
                ]
            )
            products = sellers.product_id | sellers.filtered(lambda s: not s.product_id).product_tmpl_id.product_variant_ids
            products = products.filtered(lambda p: p.active and p.purchase_ok)
            if len(products) == 1:
                return products, "code"
        key = description_key(line.get("description"))
        if key:
            products = builder["history_lines"].filtered(
                lambda h: h.product_id and description_key(h.name) == key
            ).product_id.filtered(lambda p: p.active)
            if len(products) == 1:
                return products, "history"
        return empty, None

    # -- configuration on the vendor (hooks) -----------------------------------------------

    def _configured_account(self, builder):
        """Expense account set on the vendor by another module: it comes before anything learned."""
        return builder["env"]["account.account"]

    def _configured_taxes(self, env, partner):
        """Purchase taxes set on the vendor by another module: preferred among the candidates."""
        return env["account.tax"]

    def _bill_journal(self, builder):
        """Journal of the bill: the one chosen in the import, unless the vendor has its own."""
        return self.batch_id.journal_id

    # -- accounts ----------------------------------------------------------------------

    def _predicted_account(self, description, builder):
        """Odoo's own prediction (Accounting app), when it is installed."""
        lines = builder["env"]["account.move.line"]
        if not description or not builder["partner"] or not hasattr(lines, "_predict_specific_account"):
            return builder["env"]["account.account"]
        move = builder["env"]["account.move"].new(
            {
                "move_type": builder["move_type"],
                "journal_id": builder["journal"].id,
                "company_id": self.company_id.id,
                "partner_id": builder["partner"].id,
            }
        )
        account_id = lines._predict_specific_account(move, description, builder["partner"])
        return builder["env"]["account.account"].browse(account_id or [])

    def _history_account(self, match, builder):
        """The account of the matching previous line, or the vendor's only account."""
        if match and match.account_id.active:
            return match.account_id
        accounts = builder["history_lines"].account_id
        if len(accounts) == 1 and len(builder["history_lines"]) >= 2 and accounts.active:
            return accounts
        return builder["env"]["account.account"]

    # -- analytics, vehicle, project ------------------------------------------------------

    def _suggested_values(self, line_vals, match, builder):
        """Analytic, vehicle and project of a previous line that matches this one."""
        history = builder["history_lines"]
        previous = history.browse()
        if line_vals.get("product_id"):
            previous = history.filtered(lambda h: h.product_id.id == line_vals["product_id"])[:1]
        if not previous and match and description_key(match.name) == description_key(line_vals.get("name")):
            previous = match
        if not previous and line_vals.get("account_id"):
            previous = history.filtered(lambda h: h.account_id.id == line_vals["account_id"])[:1]
        if not previous:
            return {}, []
        fields_ = previous._fields
        values, labels = {}, []
        # A value the batch user cannot read (no analytic or fleet rights) is simply not suggested.
        if "analytic_distribution" in fields_ and previous.analytic_distribution:
            ids = {int(i) for key in previous.analytic_distribution for i in str(key).split(",") if i.strip().isdigit()}
            try:
                accounts = builder["env"]["account.analytic.account"].browse(ids).exists()
                if accounts and len(accounts) == len(ids) and all(accounts.mapped("active")):
                    labels.append(self.env._("analytic %s", ", ".join(accounts.mapped("display_name"))))
                    values["analytic_distribution"] = dict(previous.analytic_distribution)
            except AccessError:
                pass
        for name in ("vehicle_id", "project_id"):
            if name not in fields_ or fields_[name].type != "many2one":
                continue
            try:
                record = previous[name]
                if record and ("active" not in record._fields or record.active):
                    label = "%s %s" % (fields_[name].get_description(self.env)["string"].lower(), record.display_name)
                    values[name] = record.id
                    labels.append(label)
            except AccessError:
                continue
        return values, labels

    # -- putting it together ----------------------------------------------------------------

    def _learn_from_history(self, data, builder, line_vals):
        """Products, accounts and suggestions for the line values, with their warnings."""
        warnings = builder["warnings"]
        products_by, learned, defaults, suggestions = [], [], [], []
        for vals, info in zip(line_vals, builder["line_info"], strict=True):
            if vals.get("purchase_line_id"):
                continue
            match = info["history_match"]
            if not vals.get("product_id"):
                account, source = self._configured_account(builder), "configured"
                if not account:
                    account = self._predicted_account(vals["name"], builder)
                    # Without previous bills, Odoo can only match the description to account names.
                    source = "odoo" if builder["history_lines"] else "odoo_names"
                if not account:
                    account, source = self._history_account(match, builder), "history"
                if account:
                    vals["account_id"] = account.id
                    learned.append((vals["name"], account, source, match))
                else:
                    defaults.append(vals["name"])
            elif info.get("product_how"):
                products_by.append((vals["name"], info["product"], info["product_how"]))
            values, labels = self._suggested_values(vals, match, builder)
            if values:
                vals.update(values)
                suggestions.append((vals["name"], labels))

        for name, product, how in products_by:
            text = (
                self.env._("Product %(product)s identified by the vendor's product code (line \"%(line)s\").",
                           product=product.display_name, line=name)
                if how == "code"
                else self.env._("Product %(product)s identified by an identical line on a previous bill (line \"%(line)s\").",
                                product=product.display_name, line=name)
            )
            warnings.append((INFO, text))
        for name, account, source, match in learned:
            if source == "configured":
                warnings.append(
                    (
                        INFO,
                        self.env._(
                            "Account %(account)s for line \"%(line)s\": the vendor's default expense account.",
                            account=account.display_name,
                            line=name,
                        ),
                    )
                )
                continue
            if source == "odoo_names":
                warnings.append(
                    (
                        REVIEW,
                        self.env._(
                            "Account %(account)s for line \"%(line)s\": suggested by Odoo from the account names, "
                            "because the vendor has no previous bills; check it.",
                            account=account.display_name,
                            line=name,
                        ),
                    )
                )
                continue
            if source == "odoo":
                text = self.env._("Account %(account)s for line \"%(line)s\": predicted by Odoo from previous bills.",
                                  account=account.display_name, line=name)
            elif match:
                text = self.env._(
                    "Account %(account)s for line \"%(line)s\": taken from a similar line on a previous bill (\"%(previous)s\").",
                    account=account.display_name, line=name, previous=match.name,
                )
            else:
                text = self.env._(
                    "Account %(account)s for line \"%(line)s\": the only account used on the vendor's previous bills.",
                    account=account.display_name, line=name,
                )
            warnings.append((INFO, text))
        if defaults:
            warnings.append(
                (
                    REVIEW,
                    self.env._(
                        "No account could be learned for: %s. The journal's default account was used; check it.",
                        ", ".join('"%s"' % name for name in defaults[:MAX_LISTED_LINES]),
                    ),
                )
            )
        for name, labels in suggestions:
            warnings.append(
                (
                    REVIEW,
                    self.env._(
                        "Suggested from the vendor's previous bills for line \"%(line)s\": %(values)s. Check it.",
                        line=name,
                        values="; ".join(labels),
                    ),
                )
            )

    def _match_purchase_order(self, data, builder, line_vals):
        """Hook for the purchase bridge: bill values and warnings for the printed purchase orders.

        Without the bridge the bill is never linked to a purchase order; a printed
        order reference requires review.
        """
        orders = self._clean_references((data.get("references") or {}).get("purchase_order_refs"))
        if not orders:
            return {}, []
        return {}, [
            (
                REVIEW,
                self.env._(
                    "Purchase order on the document: %s. The bill is not linked to it; check it by hand.",
                    ", ".join(orders),
                ),
            )
        ]

    def _line_commands(self, data, builder):
        """Line values from the invoice, completed with the history and the purchase order."""
        line_vals = self._line_values(data, builder)
        for vals, info in zip(line_vals, builder["line_info"], strict=True):
            product, how = self._identify_product(info["line"], builder)
            if product:
                vals["product_id"] = product.id
                info.update(product=product, product_how=how)
        move_vals, warnings = self._match_purchase_order(data, builder, line_vals)
        builder["warnings"] += warnings
        builder["move_extra_vals"] = move_vals
        self._learn_from_history(data, builder, line_vals)
        return [Command.create(vals) for vals in line_vals]

