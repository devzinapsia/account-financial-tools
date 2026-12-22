from odoo import Command, models

from ..ai_import_core import checks
from .ai_import_file import INFO, REVIEW, line_description

# ARCA VAT codes of the tax groups (l10n_ar_vat_afip_code).
VAT_RATE_CODES = {0.0: "3", 2.5: "9", 5.0: "8", 10.5: "4", 21.0: "5", 27.0: "6"}
VAT_TREATMENT_CODES = {"exempt": "2", "untaxed": "1", "not_applicable": "0"}
VAT_NOT_APPLICABLE = "0"

# ARCA tribute codes of the tax groups (l10n_ar_tribute_afip_code), by tax kind.
TRIBUTE_CODES = {
    "vat_perception": "06",
    "gross_income_perception": "07",
    "income_tax_perception": "09",
    "municipal_perception": "08",
    "internal_tax": "04",
}

# Gross income perceptions: province -> suffix of the l10n_ar tax group xmlid
# (account.<company id>_tax_group_percepcion_iibb_<suffix>), with the names and
# Convenio Multilateral codes an invoice may print. Longest names first.
PROVINCES = [
    (
        "caba",
        ("ciudad autonoma de buenos aires", "ciudad de buenos aires", "capital federal", "caba", "c a b a", "cf",
         "agip", "901"),
    ),
    ("se", ("santiago del estero", "922")),
    ("tf", ("tierra del fuego", "923")),
    ("ba", ("provincia de buenos aires", "buenos aires", "arba", "pba", "902")),
    ("ca", ("catamarca", "903")),
    ("co", ("cordoba", "904")),
    ("rr", ("corrientes", "905")),
    ("ha", ("chaco", "906")),
    ("ct", ("chubut", "907")),
    ("er", ("entre rios", "908")),
    ("fo", ("formosa", "909")),
    ("ju", ("jujuy", "910")),
    ("lp", ("la pampa", "911")),
    ("lr", ("la rioja", "912")),
    ("za", ("mendoza", "913")),
    ("mi", ("misiones", "914")),
    ("ne", ("neuquen", "915")),
    ("rn", ("rio negro", "916")),
    ("sa", ("salta", "917")),
    ("nn", ("san juan", "918")),
    ("sl", ("san luis", "919")),
    ("az", ("santa cruz", "920")),
    ("sf", ("santa fe", "921")),
    ("tn", ("tucuman", "924")),
]
IIBB_GROUP_XMLID = "account.%s_tax_group_percepcion_iibb_%s"


def province_suffix(jurisdiction):
    """l10n_ar tax group suffix of a province named on an invoice, or None."""
    text = " %s " % checks.normalize_text(jurisdiction)
    for suffix, names in PROVINCES:
        if any(" %s " % name in text for name in names):
            return suffix
    return None


class AccountAiImportFile(models.Model):
    _inherit = "account.ai.import.file"

    # -- helpers -----------------------------------------------------------------------

    def _purchase_taxes(self, env, group_domain):
        company = self.company_id
        return env["account.tax"].search(
            [
                ("company_id", "parent_of", company.id),
                ("type_tax_use", "=", "purchase"),
                *[("tax_group_id.%s" % field, operator, value) for field, operator, value in group_domain],
            ],
            order="sequence, id",
        )

    def _pick_tax(self, taxes, builder):
        """The tax the vendor used before, else a fixed-amount one, else the first."""
        if not taxes:
            return taxes
        for tax in builder.get("preferred_taxes") or []:
            if tax in taxes:
                return tax
        for tax in builder["tax_history"]:
            if tax in taxes:
                return tax
        fixed = taxes.filtered(lambda t: t.amount_type == "fixed" and not t.price_include)
        return (fixed or taxes.filtered(lambda t: not t.price_include) or taxes)[:1]

    def _vat_tax(self, code, builder):
        cache = builder.setdefault("vat_taxes", {})
        if code not in cache:
            taxes = self._purchase_taxes(builder["env"], [("l10n_ar_vat_afip_code", "=", code)])
            cache[code] = self._pick_tax(taxes, builder)
        return cache[code]

    # -- VAT on lines ------------------------------------------------------------------

    def _vat_not_applicable_only(self, data, builder):
        """Bills whose document type only accepts "VAT not applicable" (e.g. B and C)."""
        doc_type = builder["doc_type"]
        if doc_type:
            return doc_type.purchase_aliquots == "zero"
        return data["document"].get("letter") in ("B", "C")

    def _line_vat_taxes(self, data, builder, warnings):
        """One VAT tax (or an empty recordset) per extracted line, as l10n_ar requires."""
        env = builder["env"]
        lines = data["lines"]
        empty = env["account.tax"]
        if not self.company_id.l10n_ar_company_requires_vat:
            return [empty] * len(lines)
        if self._vat_not_applicable_only(data, builder):
            tax = self._vat_tax(VAT_NOT_APPLICABLE, builder)
            if not tax:
                warnings.append(
                    (REVIEW, self.env._("No purchase tax \"VAT not applicable\" is set up; load the VAT of the lines by hand."))
                )
            return [tax] * len(lines)

        invoice_rates = {
            round(tax["rate"], 2)
            for tax in data["taxes"]
            if tax.get("tax_kind") == "vat" and tax.get("rate") is not None and tax.get("amount")
        }
        single_rate = next(iter(invoice_rates)) if len(invoice_rates) == 1 else None
        result, unknown, missing, from_history, from_configuration = [], [], set(), [], []
        configured_vat = (builder.get("preferred_taxes") or env["account.tax"]).filtered(
            lambda t: t.tax_group_id.l10n_ar_vat_afip_code and t.active
        )
        configured_vat = configured_vat if len(configured_vat) == 1 else env["account.tax"]
        for line, info in zip(lines, builder["line_info"], strict=True):
            treatment = line.get("vat_treatment")
            rate = line.get("vat_rate")
            code = None
            if treatment in VAT_TREATMENT_CODES and treatment != "not_applicable":
                code = VAT_TREATMENT_CODES[treatment]
            else:
                if rate is None and treatment in ("taxed", "unknown", None):
                    rate = single_rate
                if rate is not None:
                    code = VAT_RATE_CODES.get(round(rate, 2))
            tax = self._vat_tax(code, builder) if code else empty
            if not code:
                configured = configured_vat
                previous = info["history_match"].tax_ids.filtered(lambda t: t.tax_group_id.l10n_ar_vat_afip_code)
                if configured:
                    tax = configured
                    from_configuration.append(line.get("description") or "-")
                elif len(previous) == 1 and previous.active:
                    tax = previous
                    from_history.append(line.get("description") or "-")
                else:
                    unknown.append(line.get("description") or "-")
            elif not tax:
                missing.add(code)
            result.append(tax)
        if unknown:
            warnings.append(
                (
                    REVIEW,
                    self.env._("The VAT rate could not be read for: %s. Load it on those lines.", ", ".join(unknown[:5])),
                )
            )
        if from_configuration:
            warnings.append(
                (
                    INFO,
                    self.env._(
                        "The VAT rate could not be read for: %(lines)s. The vendor's default VAT %(tax)s was used.",
                        lines=", ".join(from_configuration[:5]),
                        tax=configured_vat.display_name,
                    ),
                )
            )
        if from_history:
            warnings.append(
                (
                    REVIEW,
                    self.env._(
                        "The VAT rate could not be read for: %s. The VAT of a similar line on a previous bill was used; "
                        "check it.",
                        ", ".join(from_history[:5]),
                    ),
                )
            )
        for code in sorted(missing):
            warnings.append(
                (REVIEW, self.env._("No purchase VAT tax with ARCA code %s is set up; load that VAT by hand.", code))
            )
        return result

    # -- one line per VAT rate --------------------------------------------------------

    def _lines_by_vat_rate(self, data, builder):
        """One line per VAT rate with its printed taxed amount, when the lines cannot carry the VAT.

        Some invoices print several VAT rates with the taxed amount of each, but
        lines (and discounts) without a rate, so the rates cannot be put on them.
        The bill then gets one line per rate (plus the untaxed and exempt
        amounts), as an accountant loads it by hand. The lines are named as on
        the previous bill of the same service with that rate. Returns the new
        extracted lines, or None to keep the printed ones.
        """
        if not self.company_id.l10n_ar_company_requires_vat or self._vat_not_applicable_only(data, builder):
            return None
        lines = data["lines"]
        if not lines or any(
            line.get("vat_rate") is not None or line.get("vat_treatment") not in ("taxed", "unknown", None)
            for line in lines
        ):
            return None
        bases = {}
        for item in data["taxes"]:
            if item.get("tax_kind") != "vat" or not item.get("amount") or item.get("included_in_line_prices"):
                continue
            rate = round(item["rate"], 2) if item.get("rate") is not None else None
            if rate not in VAT_RATE_CODES or item.get("base") is None:
                return None
            bases[rate] = bases.get(rate, 0.0) + item["base"]
        if len(bases) < 2:
            return None
        totals = data.get("totals") or {}
        untaxed, exempt = totals.get("net_untaxed") or 0.0, totals.get("net_exempt") or 0.0
        on_top = sum(item.get("amount") or 0.0 for item in data["taxes"] if not item.get("included_in_line_prices"))
        if totals.get("total") is None or (
            abs(sum(bases.values()) + untaxed + exempt + on_top - totals["total"]) > self.company_id.ai_import_total_tolerance
        ):
            return None

        reference_lines = builder["history_lines"].filtered(
            lambda line: line.move_id == builder.get("reference_move")
        )
        new_lines = []

        def add(description, amount, rate, treatment):
            new_lines.append(
                {
                    "description": description,
                    "vendor_code": None,
                    "quantity": 1.0,
                    "uom": None,
                    "price_unit": amount,
                    "discount_percent": None,
                    "subtotal": amount,
                    "vat_rate": rate,
                    "vat_treatment": treatment,
                    "prices_include_vat": False,
                }
            )

        for rate, base in sorted(bases.items()):
            previous = reference_lines.filtered(
                lambda line, code=VAT_RATE_CODES[rate]: code in line.tax_ids.tax_group_id.mapped("l10n_ar_vat_afip_code")
            )[:1]
            add(line_description(previous) or self.env._("Taxed amount at VAT %s%%", "%g" % rate), round(base, 2), rate, "taxed")
        if untaxed:
            add(self.env._("Untaxed amount"), untaxed, None, "untaxed")
        if exempt:
            add(self.env._("Exempt amount"), exempt, None, "exempt")
        builder["warnings"].append(
            (
                INFO,
                self.env._(
                    "The invoice shows the taxed amount of each VAT rate but not the rate of each line: one line per "
                    "VAT rate was loaded instead of the printed lines (%s).",
                    ", ".join('"%s"' % (line.get("description") or "-") for line in lines[:5]),
                ),
            )
        )
        return new_lines

    # -- perceptions and other taxes ---------------------------------------------------

    def _other_tax_candidates(self, item, builder):
        """Purchase taxes that can hold an invoice tax that is not VAT."""
        env = builder["env"]
        kind = item.get("tax_kind")
        code = TRIBUTE_CODES.get(kind)
        if kind == "gross_income_perception":
            suffix = province_suffix(item.get("jurisdiction") or item.get("label"))
            if suffix:
                groups = env["account.tax.group"]
                for company in (self.company_id, self.company_id.root_id):
                    group = self.env.ref(IIBB_GROUP_XMLID % (company.id, suffix), raise_if_not_found=False)
                    if group:
                        groups |= group
                if groups:
                    return self._purchase_taxes(env, [("id", "in", groups.ids)]), True
            # Unknown province: only the vendor's own previous IIBB perception is a safe guess.
            taxes = self._purchase_taxes(env, [("l10n_ar_tribute_afip_code", "=", "07")])
            used = taxes & builder["tax_history"]
            return (used if len(used.tax_group_id) == 1 else env["account.tax"]), False
        if code:
            taxes = self._purchase_taxes(env, [("l10n_ar_tribute_afip_code", "=", code)])
            if not taxes and kind == "internal_tax":
                taxes = self._purchase_taxes(env, [("l10n_ar_tribute_afip_code", "!=", False)]).filtered(
                    lambda t: "intern" in checks.normalize_text(t.name)
                )
            return taxes, True
        return env["account.tax"], True

    def _other_taxes_plan(self, data, builder, warnings):
        """Taxes that are not VAT, as ``[(tax, amount)]``; the rest becomes warnings."""
        plan = []
        for item in data["taxes"]:
            amount = item.get("amount")
            if not amount or item.get("tax_kind") == "vat":
                continue
            label = item.get("label") or item.get("tax_kind")
            if item.get("included_in_line_prices"):
                warnings.append(
                    (
                        INFO,
                        self.env._("%(label)s of %(amount)s is included in the line prices and was not split out.",
                                   label=label, amount=amount),
                    )
                )
                continue
            taxes, sure = self._other_tax_candidates(item, builder)
            tax = self._pick_tax(taxes, builder)
            if not tax:
                warnings.append((REVIEW, self._tax_not_loaded_text(item, self.env._("in the tax summary at the bottom of the bill"))))
                continue
            if not sure:
                warnings.append(
                    (
                        REVIEW,
                        self.env._(
                            "The province of %(label)s could not be read; %(tax)s was used, as on the vendor's "
                            "previous bills. Check it.",
                            label=label,
                            tax=tax.name,
                        ),
                    )
                )
            plan.append((tax, amount))
        return plan

    def _tax_not_loaded_text(self, item, location):
        return self.env._(
            "Tax not loaded: %(label)s%(jurisdiction)s, amount %(amount)s, base %(base)s. Load it %(location)s.",
            label=item.get("label") or item.get("tax_kind"),
            jurisdiction=" (%s)" % item["jurisdiction"] if item.get("jurisdiction") else "",
            amount=item["amount"],
            base=item.get("base") if item.get("base") is not None else "-",
            location=location,
        )

    # -- amounts -----------------------------------------------------------------------

    def _printed_vat_by_code(self, data):
        printed = {}
        for item in data["taxes"]:
            if item.get("tax_kind") != "vat" or not item.get("amount") or item.get("included_in_line_prices"):
                continue
            code = VAT_RATE_CODES.get(round(item["rate"], 2)) if item.get("rate") is not None else None
            printed.setdefault(code, []).append(item)
        return printed

    def _load_tax_amounts(self, move, data, builder, other_plan):
        """Add the perceptions and make every tax group match the invoice. Last write on the bill.

        Perceptions are added to every line and their amount is set in the
        tax summary (as a user does by hand). A VAT group computed within the
        tolerance of the printed amount is set to the printed amount, so the bill
        matches the vendor's invoice to the cent.
        """
        warnings = []
        currency = move.currency_id
        tolerance = self.company_id.ai_import_total_tolerance
        product_lines = move.invoice_line_ids.filtered(lambda line: line.display_type == "product")
        if other_plan and product_lines:
            product_lines.tax_ids = [Command.link(tax.id) for tax, _amount in other_plan]

        targets = {}
        for tax, amount in other_plan:
            targets[tax.tax_group_id.id] = targets.get(tax.tax_group_id.id, 0.0) + amount

        computed = self._tax_group_amounts(move)
        vat_groups = {}
        for line in product_lines:
            for tax in line.tax_ids.filtered(lambda t: t.tax_group_id.l10n_ar_vat_afip_code):
                vat_groups.setdefault(tax.tax_group_id.l10n_ar_vat_afip_code, tax.tax_group_id)
        if self.company_id.l10n_ar_company_requires_vat and not self._vat_not_applicable_only(data, builder):
            for code, items in self._printed_vat_by_code(data).items():
                printed = sum(item["amount"] for item in items)
                group = vat_groups.get(code)
                if not group:
                    warnings.append(
                        (REVIEW, self._tax_not_loaded_text(items[0], self.env._("on the invoice lines")))
                    )
                    continue
                difference = computed.get(group.id, 0.0) - printed
                if abs(difference) <= tolerance:
                    targets[group.id] = printed
                else:
                    warnings.append(
                        (
                            REVIEW,
                            self.env._(
                                "%(group)s: the bill computes %(bill)s and the invoice shows %(invoice)s; check the "
                                "lines and their VAT.",
                                group=group.name,
                                bill=computed.get(group.id, 0.0),
                                invoice=printed,
                            ),
                        )
                    )

        if any(not currency.is_zero(computed.get(group_id, 0.0) - amount) for group_id, amount in targets.items()):
            totals = move.tax_totals
            for subtotal in totals["subtotals"]:
                for group in subtotal["tax_groups"]:
                    if group["id"] in targets:
                        group["tax_amount_currency"] = targets[group["id"]]
            move.tax_totals = totals
        actual = self._tax_group_amounts(move)
        for group_id, amount in targets.items():
            if not currency.is_zero(actual.get(group_id, 0.0) - amount):
                warnings.append(
                    (
                        REVIEW,
                        self.env._(
                            "The amount of %(group)s could not be set to %(amount)s; set it in the tax summary.",
                            group=self.env["account.tax.group"].browse(group_id).name,
                            amount=amount,
                        ),
                    )
                )
        return warnings

    def _tax_group_amounts(self, move):
        totals = move.tax_totals or {}
        return {
            group["id"]: group["tax_amount_currency"]
            for subtotal in totals.get("subtotals", [])
            for group in subtotal["tax_groups"]
        }
