from collections import defaultdict

from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import float_is_zero, float_round

LEDGER_ACCOUNT_TYPES = ("asset_receivable", "liability_payable")
PL_GROUPS = ("income", "expense")


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    ledger_project_analytic = fields.Char(
        string="Projects",
        compute="_compute_ledger_analytic",
        store=True,
        help="Analytic accounts of the project plan used on the lines of this "
        "document, with the share of each one when there is more than one. "
        "Only set on receivable and payable lines, so it shows in the "
        "customers and vendors ledgers.",
    )
    ledger_other_analytic = fields.Char(
        string="Other analytics",
        compute="_compute_ledger_analytic",
        store=True,
        help="Analytic accounts of the other plans (for example cost centers) "
        "used on the lines of this document, with the share of each one when "
        "there is more than one in the same plan. Only set on receivable and "
        "payable lines.",
    )
    ledger_project_ids = fields.Many2many(
        comodel_name="account.analytic.account",
        string="Document project",
        compute="_compute_ledger_analytic_account_ids",
        search="_search_ledger_project_ids",
        help="Search the journal items whose document uses this project.",
    )
    ledger_other_analytic_ids = fields.Many2many(
        comodel_name="account.analytic.account",
        string="Document analytic account",
        compute="_compute_ledger_analytic_account_ids",
        search="_search_ledger_other_analytic_ids",
        help="Search the journal items whose document uses this analytic "
        "account of a plan other than the project one (for example a cost "
        "center).",
    )

    ledger_pl_accounts = fields.Char(
        string="Income/expense accounts",
        compute="_compute_ledger_pl_accounts",
        store=True,
        help="Income and expense accounts used on the lines of this document, "
        "largest amount first, as a hint of its concept. Only set on "
        "receivable and payable lines.",
    )
    ledger_pl_account_ids = fields.Many2many(
        comodel_name="account.account",
        string="Document income/expense account",
        compute="_compute_ledger_pl_account_ids",
        search="_search_ledger_pl_account_ids",
        help="Search the journal items whose document uses this income or "
        "expense account.",
    )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @api.model
    def _ledger_project_plan(self):
        """Project plan as configured in Odoo (``analytic.project_plan``);
        an empty recordset when it is not set."""
        plan_id = self.env["ir.config_parameter"].sudo().get_param("analytic.project_plan")
        plan = self.env["account.analytic.plan"].sudo().browse(int(plan_id or 0)).exists()
        return plan

    def _ledger_source_lines(self):
        """Lines of the same document that carry the analytic distribution."""
        self.ensure_one()
        return self.move_id.line_ids.filtered(
            lambda line: line.analytic_distribution
            and line.account_id.account_type not in LEDGER_ACCOUNT_TYPES
        )

    @api.model
    def _ledger_format(self, amounts):
        """``amounts`` maps analytic account -> weight (amount, or percentage
        when the amounts are all zero). Returns 'A (60%) | B (40%)', or just
        'A' when there is a single account."""
        total = sum(amounts.values())
        items = sorted(amounts.items(), key=lambda item: (-item[1], item[0].id))
        if len(items) == 1:
            return items[0][0]._ledger_label()
        parts = []
        for account, weight in items:
            share = weight / total * 100 if total else 0.0
            percent = "<1%" if 0 < share < 0.5 else f"{float_round(share, 0, rounding_method='HALF-UP'):.0f}%"
            parts.append(f"{account._ledger_label()} ({percent})")
        return " | ".join(parts)

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------

    @api.depends(
        "account_id.account_type",
        "move_id.line_ids.analytic_distribution",
        "move_id.line_ids.balance",
    )
    def _compute_ledger_analytic(self):
        project_plan = self._ledger_project_plan()
        precision = self.env["decimal.precision"].precision_get("Account")
        Account = self.env["account.analytic.account"].sudo()
        cache = {}
        for line in self:
            line.ledger_project_analytic = False
            line.ledger_other_analytic = False
            if line.account_id.account_type not in LEDGER_ACCOUNT_TYPES or not line.move_id:
                continue
            move = line.move_id
            if move.id not in cache:
                cache[move.id] = line._ledger_compute_texts(project_plan, precision, Account)
            line.ledger_project_analytic, line.ledger_other_analytic = cache[move.id]

    def _ledger_compute_texts(self, project_plan, precision, Account):
        """Return (projects text, other analytics text) for the document of
        this line. Weights are the line amounts times the distribution
        percentage; when every amount is zero the percentages are used."""
        source_lines = self._ledger_source_lines()
        if not source_lines:
            return False, False
        all_zero = all(
            float_is_zero(line.balance, precision_digits=precision) for line in source_lines
        )
        # plan -> account -> weight
        weights = defaultdict(lambda: defaultdict(float))
        for line in source_lines:
            base = 1.0 if all_zero else abs(line.balance)
            for key, percentage in line.analytic_distribution.items():
                for account_id in str(key).split(","):
                    if not account_id.isdigit():
                        continue
                    account = Account.browse(int(account_id)).exists()
                    if account:
                        weights[account.root_plan_id][account] += base * (percentage or 0.0) / 100
        project_text = False
        other_texts = []
        for plan in sorted(weights, key=lambda p: (p != project_plan, p.sequence, p.id)):
            amounts = {acc: w for acc, w in weights[plan].items() if w}
            if not amounts:
                continue
            text = self._ledger_format(amounts)
            if plan == project_plan:
                project_text = text
            else:
                other_texts.append(text)
        return project_text, " | ".join(other_texts) or False

    def _ledger_pl_lines(self):
        """Income and expense lines of the same document."""
        self.ensure_one()
        return self.move_id.line_ids.filtered(
            lambda line: line.account_id.internal_group in PL_GROUPS
        )

    @api.depends(
        "account_id.account_type",
        "move_id.line_ids.account_id",
        "move_id.line_ids.balance",
    )
    def _compute_ledger_pl_accounts(self):
        cache = {}
        for line in self:
            line.ledger_pl_accounts = False
            if line.account_id.account_type not in LEDGER_ACCOUNT_TYPES or not line.move_id:
                continue
            move = line.move_id
            if move.id not in cache:
                weights = defaultdict(float)
                for pl_line in line._ledger_pl_lines():
                    weights[pl_line.account_id] += abs(pl_line.balance)
                accounts = sorted(weights, key=lambda acc: (-weights[acc], acc.id))
                # Stored text: always in the company language, whoever (or
                # whatever upgrade script) triggers the computation.
                lang = move.company_id.partner_id.lang or self.env.lang
                cache[move.id] = " | ".join(
                    acc.with_company(move.company_id).with_context(lang=lang)._ledger_label()
                    for acc in accounts
                ) or False
            line.ledger_pl_accounts = cache[move.id]

    @api.depends("move_id.line_ids.account_id")
    def _compute_ledger_pl_account_ids(self):
        for line in self:
            line.ledger_pl_account_ids = line.move_id.line_ids.account_id.filtered(
                lambda acc: acc.internal_group in PL_GROUPS
            )

    @api.depends("move_id.line_ids.analytic_distribution")
    def _compute_ledger_analytic_account_ids(self):
        project_plan = self._ledger_project_plan()
        Account = self.env["account.analytic.account"]
        for line in self:
            accounts = Account.browse(
                self._get_analytic_account_ids_from_distributions(
                    line.move_id.line_ids.mapped("analytic_distribution")
                )
            ).exists()
            line.ledger_project_ids = accounts.filtered(lambda a: a.root_plan_id == project_plan)
            line.ledger_other_analytic_ids = accounts - line.ledger_project_ids

    # ------------------------------------------------------------------
    # Searches
    # ------------------------------------------------------------------

    @api.model
    def _ledger_resolve_search(self, model, operator, value, scope_domain):
        """Turn a search on one of the "document ..." relational fields into
        (record ids of ``model`` within ``scope_domain``, negative). Returns
        None for values that cannot be handled."""
        negative = operator in ("not in", "not ilike", "!=", "not any", "not any!")
        if value is False or value is None:
            # "is set" / "is not set": any record of the scope
            record_domain = Domain.TRUE
            negative = not negative
        elif isinstance(value, Domain) or operator in ("any", "not any", "any!", "not any!"):
            record_domain = Domain(value)
        elif isinstance(value, str):
            record_domain = Domain("display_name", "ilike", value)
        elif isinstance(value, (list, tuple, set)):
            names = [v for v in value if isinstance(v, str)]
            ids = [v for v in value if isinstance(v, int)]
            record_domain = Domain("id", "in", ids)
            if names:
                record_domain |= Domain.OR(Domain("display_name", "=", name) for name in names)
        elif isinstance(value, int):
            record_domain = Domain("id", "=", value)
        else:
            return None
        return list(self.env[model]._search(record_domain & scope_domain)), negative

    def _ledger_search(self, operator, value, project):
        project_plan = self._ledger_project_plan()
        plan_domain = Domain("root_plan_id", "=" if project else "!=", project_plan.id or False)
        resolved = self._ledger_resolve_search("account.analytic.account", operator, value, plan_domain)
        if resolved is None:
            return NotImplemented
        account_ids, negative = resolved
        domain = Domain(
            "move_id",
            "any",
            Domain("line_ids", "any", Domain("analytic_distribution", "in", account_ids)),
        )
        return ~domain if negative else domain

    def _search_ledger_pl_account_ids(self, operator, value):
        resolved = self._ledger_resolve_search(
            "account.account", operator, value, Domain("internal_group", "in", list(PL_GROUPS))
        )
        if resolved is None:
            return NotImplemented
        account_ids, negative = resolved
        domain = Domain(
            "move_id",
            "any",
            Domain("line_ids", "any", Domain("account_id", "in", account_ids)),
        )
        return ~domain if negative else domain

    def _search_ledger_project_ids(self, operator, value):
        return self._ledger_search(operator, value, project=True)

    def _search_ledger_other_analytic_ids(self, operator, value):
        return self._ledger_search(operator, value, project=False)


class AccountAccount(models.Model):
    _inherit = "account.account"

    def _ledger_label(self):
        self.ensure_one()
        return f"{self.code} {self.name}" if self.code else self.name


class AccountAnalyticAccount(models.Model):
    _inherit = "account.analytic.account"

    def _ledger_label(self):
        self.ensure_one()
        return f"{self.code} {self.name}" if self.code else self.name
