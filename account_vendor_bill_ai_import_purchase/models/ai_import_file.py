from odoo import models
from odoo.exceptions import AccessError
from odoo.tools import float_compare

from odoo.addons.account_vendor_bill_ai_import.models.ai_import_file import INFO, REVIEW
from odoo.addons.account_vendor_bill_ai_import.models.ai_import_history import description_key

MAX_ORDER_LINES = 500
MAX_BILL_LINES = 50
MAX_LISTED_ORDERS = 10
MIN_NAME_LENGTH = 5


class AccountAiImportFile(models.Model):
    _inherit = "account.ai.import.file"

    def _match_purchase_order(self, data, builder, line_vals):
        """Link the bill to the only pending purchase order that matches its items and quantities.

        Candidates are the vendor's confirmed orders with quantities ordered and
        not billed yet; an order printed on the invoice narrows them. Every bill
        line has to match its own order line (same product, the vendor's product
        code, or the same description) with a quantity within the tolerance.
        Exactly one matching order links the lines; otherwise nothing is linked
        and the bill requires review.
        """
        printed = self._clean_references((data.get("references") or {}).get("purchase_order_refs"))
        partner = builder["partner"]
        if builder["move_type"] != "in_invoice" or not partner:
            return super()._match_purchase_order(data, builder, line_vals)
        env = builder["env"]
        printed_text = ", ".join(printed)
        try:
            env["purchase.order.line"].check_access("read")
        except AccessError:
            if not printed:
                return {}, []
            return {}, [
                (
                    REVIEW,
                    self.env._(
                        "Purchase order on the document: %s. You are not allowed to see purchase orders, "
                        "so the bill was not linked; check it by hand.",
                        printed_text,
                    ),
                )
            ]

        order_lines = env["purchase.order.line"].search(
            [
                ("order_id.state", "=", "purchase"),
                ("order_id.company_id", "=", self.company_id.id),
                ("order_id.partner_id", "child_of", partner.commercial_partner_id.id),
                ("display_type", "=", False),
            ],
            order="order_id desc, sequence, id",
            limit=MAX_ORDER_LINES,
        ).filtered(lambda line: self._po_line_pending(line) > 0)
        orders = order_lines.order_id
        printed_keys = {description_key(reference) for reference in printed}
        by_reference = orders.filtered(
            lambda order: description_key(order.name) in printed_keys
            or (order.partner_ref and description_key(order.partner_ref) in printed_keys)
        )
        candidates = by_reference or orders
        if not candidates:
            if not printed:
                return {}, []
            return {}, [
                (
                    REVIEW,
                    self.env._(
                        "Purchase order on the document: %s. The vendor has no confirmed purchase order with "
                        "quantities left to bill, so the bill was not linked; check it by hand.",
                        printed_text,
                    ),
                )
            ]

        tolerance = self.company_id.ai_import_po_tolerance
        matches = []
        for order in candidates:
            assignment = self._po_assignment(line_vals, builder, order_lines.filtered(lambda l: l.order_id == order), tolerance)
            if assignment is not None:
                matches.append((order, assignment))

        searched = ", ".join(candidates[:MAX_LISTED_ORDERS].mapped("name"))
        printed_note = (
            self.env._(" Purchase order printed on the document: %s.", printed_text) if printed else ""
        )
        if len(matches) == 1:
            order, assignment = matches[0]
            by_description = False
            for vals, (order_line, how) in zip(line_vals, assignment, strict=True):
                vals["purchase_line_id"] = order_line.id
                if not vals.get("product_id") and order_line.product_id:
                    vals["product_id"] = order_line.product_id.id
                    vals["product_uom_id"] = order_line.product_uom_id.id
                by_description = by_description or how == "description"
            if printed and order not in by_reference:
                warning = (
                    REVIEW,
                    self.env._(
                        "Linked to purchase order %(order)s, which is not the purchase order printed on the document "
                        "(%(printed)s); check it.",
                        order=order.name,
                        printed=printed_text,
                    ),
                )
            elif by_description:
                warning = (
                    REVIEW,
                    self.env._(
                        "Linked to purchase order %(order)s, but some lines matched only by their description; "
                        "check the lines against the order.",
                        order=order.name,
                    ),
                )
            else:
                warning = (
                    INFO,
                    self.env._("Linked to purchase order %(order)s (%(count)s lines).", order=order.name, count=len(assignment)),
                )
            return {"invoice_origin": order.name}, [warning]
        if matches:
            text = self.env._(
                "Several purchase orders of the vendor match the items and quantities of the bill (%(orders)s), "
                "so it was not linked; link it by hand.%(printed)s",
                orders=", ".join(order.name for order, _assignment in matches[:MAX_LISTED_ORDERS]),
                printed=printed_note,
            )
        else:
            text = self.env._(
                "No purchase order of the vendor matches the items and quantities of the bill "
                "(orders checked: %(orders)s), so it was not linked; check it by hand.%(printed)s",
                orders=searched,
                printed=printed_note,
            )
        return {}, [(REVIEW, text)]

    def _po_line_pending(self, order_line):
        """Quantity ordered and not billed yet."""
        return order_line.product_qty - order_line.qty_invoiced

    def _po_line_match(self, vals, line, order_line, builder):
        """How a bill line matches an order line: product, code, description, or None."""
        if vals.get("product_id"):
            return "product" if order_line.product_id.id == vals["product_id"] else None
        product = order_line.product_id
        code = (line.get("vendor_code") or "").strip()
        if code and product:
            partner = builder["partner"].commercial_partner_id
            sellers = (product.seller_ids | product.product_tmpl_id.seller_ids).filtered(
                lambda seller: seller.partner_id.commercial_partner_id == partner and seller.product_code == code
            )
            if sellers:
                return "code"
        key = description_key(vals.get("name"))
        if not key:
            return None
        names = {description_key(order_line.name), description_key(product.name) if product else ""}
        names.discard("")
        if key in names or any(len(name) >= MIN_NAME_LENGTH and name in key for name in names):
            return "description"
        return None

    def _po_assignment(self, line_vals, builder, order_lines, tolerance):
        """One distinct order line per bill line, or None. Matches by product or code are tried first."""
        if not line_vals or len(line_vals) > MAX_BILL_LINES:
            return None
        options = []
        for vals, info in zip(line_vals, builder["line_info"], strict=True):
            quantity = vals.get("quantity") or 0.0
            choices = []
            for order_line in order_lines:
                how = self._po_line_match(vals, info["line"], order_line, builder)
                if not how or quantity <= 0:
                    continue
                limit = self._po_line_pending(order_line) * (1 + tolerance / 100.0)
                rounding = order_line.product_uom_id.rounding or 0.01
                if float_compare(quantity, limit, precision_rounding=rounding) <= 0:
                    choices.append((order_line, how))
            if not choices:
                return None
            choices.sort(key=lambda choice: choice[1] == "description")
            options.append(choices)

        used = set()
        result = []

        def assign(index):
            if index == len(options):
                return True
            for order_line, how in options[index]:
                if order_line.id in used:
                    continue
                used.add(order_line.id)
                result.append((order_line, how))
                if assign(index + 1):
                    return True
                used.discard(order_line.id)
                result.pop()
            return False

        return list(result) if assign(0) else None
