"""What the vendor's previous bills teach: products, accounts, header values, analytics.

Everything here only fills the values of the bill before it is created: no
line is written after creation, so the tax amounts set from the invoice stay
as they are. Products are never created.
"""

import io
import json
import logging
import re

from odoo import Command, models
from odoo.exceptions import AccessError
from odoo.tools import SQL
from odoo.tools.pdf import PdfFileReader

from ..ai_import_core import checks
from .ai_import_file import INFO, MAX_REFERENCE_LENGTH, MAX_REFERENCES, REVIEW, line_description

_logger = logging.getLogger(__name__)

HISTORY_LINES = 300
SIMILARITY_THRESHOLD = 0.5
MAX_LISTED_LINES = 5
# Previous bills of the vendor searched for the identifiers of the new invoice.
MAX_REFERENCE_BILLS = 24
# Pages of a previous bill's PDF read when its text is not indexed.
MAX_REFERENCE_PAGES = 3
MIN_IDENTIFIER_LENGTH = 5
# Letters of Argentine documents: a document type learned from history must have the printed one.
LETTERS = ("A", "B", "C", "E", "M")
# Line fields copied from a matching previous line, only when the installed
# modules define them (analytic is core; vehicle comes with account_fleet).
SUGGESTED_FIELDS = ("analytic_distribution", "vehicle_id", "project_id")


def description_key(value):
    return checks.normalize_text(value)


def identifier_key(value):
    """Comparable form of a printed identifier or text: lowercase, single spaces, no spaces around separators."""
    text = " ".join(str(value or "").split()).lower()
    return re.sub(r" ?([/\\.:-]) ?", r"\1", text)


def text_contains(text_key, key):
    """Whether ``key`` appears in ``text_key`` as a whole value, not inside a longer number or word."""
    before = r"(?<!\d)" if key[0].isdigit() else r"(?<![^\W\d_])" if key[0].isalpha() else ""
    after = r"(?!\d)" if key[-1].isdigit() else r"(?![^\W\d_])" if key[-1].isalpha() else ""
    return re.search(before + re.escape(key) + after, text_key) is not None


def similarity(left, right):
    """Share of words in common between two normalized descriptions (Jaccard)."""
    left_words, right_words = set(left.split()), set(right.split())
    if not left_words or not right_words:
        return 0.0
    return len(left_words & right_words) / len(left_words | right_words)


class AccountAiImportFile(models.Model):
    _inherit = "account.ai.import.file"

    # -- history -----------------------------------------------------------------------

    def _vendor_history_lines(self, env, partner, until=None):
        """Product lines of the vendor's posted bills in the batch company, most recent first.

        With ``until`` (the invoice date), only the bills dated up to that day:
        an invoice loaded late does not learn from the bills that came after it.
        """
        if not partner:
            return env["account.move.line"]
        domain = [
            ("company_id", "=", self.company_id.id),
            ("move_id.commercial_partner_id", "=", partner.commercial_partner_id.id),
            ("move_id.move_type", "in", ("in_invoice", "in_refund")),
            ("move_id.state", "=", "posted"),
            ("display_type", "=", "product"),
        ]
        if until:
            domain.append(("move_id.invoice_date", "<=", until))
        return env["account.move.line"].search(domain, order="date desc, id desc", limit=HISTORY_LINES)

    def _history_document_type(self, document, move_type, builder):
        """The document type of the vendor's previous bills, when the invoice does not show one.

        Returns (document type, sure): sure when every previous bill of that
        kind used it; otherwise the most used one. Empty when there is none.
        """
        empty = builder["env"]["l10n_latam.document.type"]
        internal_type = "credit_note" if move_type == "in_refund" else "invoice"
        letter = document.get("letter")
        counts = {}
        for move in builder["history_lines"].move_id:
            doc_type = move.l10n_latam_document_type_id
            if move.move_type != move_type or not doc_type.active or doc_type.internal_type != internal_type:
                continue
            if letter in LETTERS and doc_type.l10n_ar_letter != letter:
                continue
            counts[doc_type] = counts.get(doc_type, 0) + 1
        if not counts:
            return empty, False
        # Most used first; on a tie, the one of the most recent bill (dict keeps that order).
        best = max(counts, key=counts.get)
        return best, len(counts) == 1

    def _history_match(self, description, builder):
        """The previous line closest to a description: (line, exact) or (empty, False)."""
        key = description_key(description)
        empty = builder["env"]["account.move.line"]
        if not key:
            return empty, False
        best, best_score = empty, 0.0
        for line in builder["history_lines"]:
            line_key = description_key(line_description(line))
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
        # Odoo gives the domestic position to every vendor of the country: that says nothing about this one.
        generic = own_position.is_domestic and not commercial.property_account_position_id
        if position and position.active and position != own_position and (not own_position or generic):
            values["fiscal_position_id"] = position.id
            warnings.append(
                (INFO, self.env._("Fiscal position %s taken from the vendor's last bill.", position.display_name))
            )
        return values

    # -- previous bills of the same service --------------------------------------------

    def _customer_identifiers(self, data):
        """Identifiers of the customer or service printed on the invoice: [(label, value, key)].

        They come from the document (untrusted): short values, values without
        digits and the invoice's own CUITs, number and CAE are left out.
        """
        document = data.get("document") or {}
        excluded = {
            re.sub(r"\D", "", str(value or "")).lstrip("0")
            for value in (
                (data.get("issuer") or {}).get("vat"),
                (data.get("receiver") or {}).get("vat"),
                self.company_id.vat,
                document.get("auth_code"),
                document.get("number"),
                "%s%s" % (document.get("point_of_sale") or "", document.get("number") or ""),
            )
        } - {""}
        result, keys = [], set()
        for item in (data.get("references") or {}).get("customer_identifiers") or []:
            if not isinstance(item, dict):
                continue
            value = " ".join(str(item.get("value") or "").split())[:MAX_REFERENCE_LENGTH]
            key = identifier_key(value)
            digits = re.sub(r"\D", "", key)
            if len(key) < MIN_IDENTIFIER_LENGTH or not digits or digits.lstrip("0") in excluded or key in keys:
                continue
            keys.add(key)
            label = " ".join(str(item.get("label") or "").split())[:MAX_REFERENCE_LENGTH]
            result.append((label, value, key))
        return result[:MAX_REFERENCES]

    def _attachment_text(self, attachment):
        """Text of a previous bill's PDF: the indexed content, else read from the file. Empty when unreadable."""
        try:
            text = attachment.index_content or ""
            if not text.strip() and attachment.mimetype == "application/pdf":
                reader = PdfFileReader(io.BytesIO(bytes(attachment.raw or b"")), strict=False)
                text = "\n".join(page.extract_text() or "" for page in reader.pages[:MAX_REFERENCE_PAGES])
        except AccessError:
            return ""
        except Exception:  # noqa: BLE001 - an unreadable PDF only means the bill is not compared
            _logger.info("AI import: the text of attachment %s could not be read", attachment.id)
            return ""
        return identifier_key(text)

    def _previous_bill_identifiers(self, moves, keys, builder):
        """Per previous bill, the identifier keys found on it, as ``{move: set}``.

        A bill this module created is read from its saved AI answer; any bill
        also from the text of its PDF. Bills with nothing to read are left out.
        """
        found = {}
        files = self.env["account.ai.import.file"].sudo().search(
            [("move_id", "in", moves.ids), ("raw_json", "!=", False)]
        )
        for file in files:
            try:
                saved = json.loads(file.raw_json)
                items = saved["references"]["customer_identifiers"]
            except (ValueError, KeyError, TypeError):
                continue
            printed = {identifier_key(item.get("value")) for item in items if isinstance(item, dict)}
            found.setdefault(file.move_id, set()).update(key for key in keys if key in printed)
        attachments = builder["env"]["ir.attachment"].search(
            [
                ("res_model", "=", "account.move"),
                ("res_id", "in", moves.ids),
                ("mimetype", "in", ("application/pdf", "text/plain", "text/xml")),
            ]
        )
        for attachment in attachments:
            text = self._attachment_text(attachment)
            if text:
                move = moves.browse(attachment.res_id)
                found.setdefault(move, set()).update(key for key in keys if text_contains(text, key))
        return found

    def _reference_series(self, data, builder):
        """The vendor's previous bills of the same service as the invoice: (bills, matched identifiers) or None.

        A vendor can bill several services each month (e.g. telephone and
        internet). The bills that share the most printed identifiers with the
        invoice (customer number, account, contract...) form its series, the
        most recent first. When every readable bill shares the same ones (e.g.
        only the customer number), they are a series only if they carry all the
        invoice's identifiers and the vendor's bills are all loaded alike: a new
        service, or a vendor with several, then learns as without identifiers.
        """
        identifiers = self._customer_identifiers(data)
        history = builder["history_lines"]
        if not identifiers or not history:
            return None
        moves = history.move_id[:MAX_REFERENCE_BILLS]
        found = self._previous_bill_identifiers(moves, [key for _label, _value, key in identifiers], builder)
        known = moves.filtered(lambda move: move in found)
        best = max((len(found[move]) for move in known), default=0)
        if not best:
            return None
        series = known.filtered(lambda move: len(found[move]) == best)
        if series == known:
            # Nothing told the bills apart: only a full match on a vendor whose bills are all alike is a series.
            shapes = {frozenset(history.filtered(lambda line: line.move_id == move).account_id.ids) for move in known}
            if best < len(identifiers) or len(shapes) > 1:
                return None
        matched = found[series[0]]
        return series, [(label, value) for label, value, key in identifiers if key in matched]

    def _apply_reference_series(self, data, builder):
        """Learn only from the previous bills of the same service, when they can be told apart."""
        reference = self._reference_series(data, builder)
        if not reference:
            return
        series, matched = reference
        history = builder["history_lines"]
        lines = history.filtered(lambda line: line.move_id in series)
        builder.update(
            history_lines=lines,
            reference_move=series[0],
            tax_history=lines.tax_ids | builder["tax_history"],
        )
        builder["warnings"].append(
            (
                INFO,
                self.env._(
                    "Learned from the vendor's previous bills of the same service (%(identifiers)s); the last one "
                    "is %(bill)s.",
                    identifiers=", ".join(" ".join(part for part in pair if part) for pair in matched),
                    bill=series[0].display_name,
                ),
            )
        )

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
                lambda h: h.product_id and description_key(line_description(h)) == key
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
        """The account Odoo's history of the vendor suggests, when the Accounting app is installed.

        Odoo's own ``_get_predicted_values`` always answers with the closest line, even
        when nothing matches, and no longer looks at the account names. A bill can be
        confirmed without a person seeing it, so here a doubtful answer is no answer:
        the best account must be 10% better than the second one.
        """
        lines = builder["env"]["account.move.line"]
        if not description or not builder["partner"] or not hasattr(lines, "_build_predictive_query"):
            return builder["env"]["account.account"]
        move = builder["env"]["account.move"].new(
            {
                "move_type": builder["move_type"],
                "journal_id": builder["journal"].id,
                "company_id": self.company_id.id,
                "partner_id": builder["partner"].id,
            }
        )
        accounts = builder["env"]["account.account"]
        # The extra words are in every previous line, so those come before the account names.
        words = re.findall(r"\w+", description) + ["account_move_line"]
        lang = lines._get_predict_postgres_dictionary()
        candidates = accounts._search(
            [
                *accounts._check_company_domain(self.company_id),
                ("internal_group", "not in", ("income", "off")),
                ("account_type", "not in", ("liability_payable", "asset_receivable")),
            ],
            bypass_access=True,
        )
        history = lines._build_predictive_query(move, (("account_id", "in", candidates),))
        from_history = history.select(
            SQL("%s AS prediction", history.table.account_id),
            SQL(
                "setweight(to_tsvector(%(lang)s, CONCAT_WS(' ', %(product)s, %(name)s)), 'B')"
                " || setweight(to_tsvector('simple', 'account_move_line'), 'A') AS document",
                lang=lang,
                product=history.table.product_id.name,
                name=history.table.name,
            ),
        )
        from_names = candidates.select(
            SQL("%s AS prediction", candidates.table.id),
            SQL("setweight(to_tsvector(%s, %s), 'B') AS document", lang, candidates.table.name),
        )
        rows = self.env.execute_query(
            SQL(
                """
                WITH source AS ((%(from_history)s) UNION ALL (%(from_names)s)),
                     ranking AS (
                         SELECT prediction, ts_rank(document, words) AS rank
                           FROM source, to_tsquery(%(lang)s, %(words)s) words
                          WHERE document @@ words
                     )
              SELECT prediction, MAX(rank) AS best, COUNT(*) AS uses
                FROM ranking
            GROUP BY prediction
            ORDER BY best DESC, uses DESC
               LIMIT 2
                """,
                from_history=from_history,
                from_names=from_names,
                lang=lang,
                words=" | ".join(words),
            )
        )
        if not rows or (len(rows) > 1 and rows[0][1] < 1.1 * rows[1][1]):
            return accounts
        return accounts.browse(rows[0][0])

    def _history_account(self, match, builder):
        """The account of the matching previous line, or the vendor's only account."""
        if match and match.account_id.active:
            return match.account_id
        lines = builder["history_lines"]
        accounts = lines.account_id
        # Without a series, one previous line is too little to call it the vendor's account.
        if len(accounts) == 1 and accounts.active and (builder.get("reference_move") or len(lines) >= 2):
            return accounts
        return builder["env"]["account.account"]

    # -- analytics, vehicle, project ------------------------------------------------------

    def _usual_line(self, lines):
        """The most recent of the lines whose analytic is the one most bills used (none counts too).

        Each bill counts once per analytic, so a bill with many lines does not
        outweigh the others; on a tie the most recent bill wins.
        """
        votes = {}
        for line in lines:
            key = json.dumps(line.analytic_distribution or {}, sort_keys=True)
            entry = votes.setdefault(key, {"moves": set(), "line": line})
            entry["moves"].add(line.move_id.id)
        best = max(votes.values(), key=lambda entry: len(entry["moves"]))
        return best["line"]

    def _suggested_values(self, line_vals, match, builder):
        """Analytic, vehicle and project of the previous lines that match this one, as most bills had them."""
        history = builder["history_lines"]
        previous = history.browse()
        if line_vals.get("product_id"):
            previous = history.filtered(lambda h: h.product_id.id == line_vals["product_id"])
        if not previous and match and description_key(line_description(match)) == description_key(line_vals.get("name")):
            key = description_key(line_description(match))
            previous = history.filtered(lambda h: description_key(line_description(h)) == key)
        if not previous and line_vals.get("account_id"):
            previous = history.filtered(lambda h: h.account_id.id == line_vals["account_id"])
        if not previous:
            return {}, []
        previous = self._usual_line(previous)
        fields_ = previous._fields
        # labels: (field name, text); a vehicle or project requires review, the analytic as the company set it.
        values, labels = {}, []
        # A value the batch user cannot read (no analytic or fleet rights) is simply not suggested.
        if "analytic_distribution" in fields_ and previous.analytic_distribution:
            ids = {int(i) for key in previous.analytic_distribution for i in str(key).split(",") if i.strip().isdigit()}
            try:
                accounts = builder["env"]["account.analytic.account"].browse(ids).exists()
                if accounts and len(accounts) == len(ids) and all(accounts.mapped("active")):
                    labels.append(("analytic_distribution", ", ".join(accounts.mapped("display_name"))))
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
                    labels.append((name, label))
            except AccessError:
                continue
        return values, labels

    # -- putting it together ----------------------------------------------------------------

    def _learn_from_history(self, data, builder, line_vals):
        """Products, accounts and suggestions for the line values, with their warnings."""
        warnings = builder["warnings"]
        reference = builder.get("reference_move")
        products_by, learned, defaults, suggestions = [], [], [], []
        for vals, info in zip(line_vals, builder["line_info"], strict=True):
            if vals.get("purchase_line_id"):
                continue
            match = info["history_match"]
            if info.get("product_how"):
                products_by.append((vals["name"], info["product"], info["product_how"]))
            # With a series, a product found on it keeps the account the series used with it.
            if not vals.get("product_id") or (reference and info.get("product_how") == "history"):
                account, source = self._configured_account(builder), "configured"
                if not account and reference:
                    # The series comes first: Odoo's prediction mixes all the vendor's services.
                    account, source = self._history_account(match, builder), "series"
                if not account:
                    account = self._predicted_account(vals["name"], builder)
                    # Without previous bills, Odoo can only match the description to account names.
                    source = "odoo" if builder["history_lines"] else "odoo_names"
                if not account and not reference:
                    account, source = self._history_account(match, builder), "history"
                if account:
                    vals["account_id"] = account.id
                    learned.append((vals["name"], account, source, match))
                elif not vals.get("product_id"):
                    defaults.append(vals["name"])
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
            if source == "series" and match:
                text = self.env._(
                    "Account %(account)s for line \"%(line)s\": taken from a similar line on a previous bill of the "
                    "same service (\"%(previous)s\").",
                    account=account.display_name, line=name, previous=line_description(match),
                )
            elif source == "series":
                text = self.env._(
                    "Account %(account)s for line \"%(line)s\": the account used on the vendor's previous bills of "
                    "the same service.",
                    account=account.display_name, line=name,
                )
            elif source == "odoo":
                text = self.env._("Account %(account)s for line \"%(line)s\": predicted by Odoo from previous bills.",
                                  account=account.display_name, line=name)
            elif match:
                text = self.env._(
                    "Account %(account)s for line \"%(line)s\": taken from a similar line on a previous bill (\"%(previous)s\").",
                    account=account.display_name, line=name, previous=line_description(match),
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
            analytic = [text for field, text in labels if field == "analytic_distribution"]
            others = [text for field, text in labels if field != "analytic_distribution"]
            if analytic:
                warnings.append(
                    (
                        REVIEW if self.company_id.ai_import_review_analytic else INFO,
                        self.env._(
                            "Analytic %(analytic)s for line \"%(line)s\": as on most of the vendor's previous bills.",
                            analytic=analytic[0],
                            line=name,
                        ),
                    )
                )
            if others:
                warnings.append(
                    (
                        REVIEW,
                        self.env._(
                            "Suggested from the vendor's previous bills for line \"%(line)s\": %(values)s. Check it.",
                            line=name,
                            values="; ".join(others),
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
        lines_by_rate = self._lines_by_vat_rate(data, builder)
        if lines_by_rate:
            data = dict(data, lines=lines_by_rate)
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

