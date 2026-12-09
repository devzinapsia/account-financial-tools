from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.account_vendor_bill_ai_import.tests.common import AiImportCommon, pdf_bytes


@tagged("post_install", "-at_install")
class TestAiImportPurchaseMatch(AiImportCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.steel = cls.env["product.product"].create(
            {
                "name": "Steel bar 12 mm",
                "purchase_ok": True,
                "seller_ids": [Command.create({"partner_id": cls.vendor.id, "product_code": "SB-12"})],
            }
        )
        cls.bolts = cls.env["product.product"].create(
            {
                "name": "Hex bolts M8",
                "purchase_ok": True,
                "seller_ids": [Command.create({"partner_id": cls.vendor.id, "product_code": "HB-8"})],
            }
        )

    def _order(self, steel_qty=10.0, bolts_qty=100.0):
        order = self.env["purchase.order"].create(
            {
                "partner_id": self.vendor.id,
                "company_id": self.company.id,
                "order_line": [
                    Command.create({"product_id": self.steel.id, "product_qty": steel_qty, "price_unit": 50.0}),
                    Command.create({"product_id": self.bolts.id, "product_qty": bolts_qty, "price_unit": 5.0}),
                ],
            }
        )
        order.button_confirm()
        return order

    def _data(self, number, steel_qty=10.0, bolts_qty=100.0, codes=True, printed=None):
        data = self.invoice_data(number=number)
        template = data["lines"][0]
        data["lines"] = [
            dict(template, description="Barra de acero 12 mm" if codes else "Steel bar 12 mm",
                 vendor_code="SB-12" if codes else None, quantity=steel_qty, price_unit=50.0,
                 subtotal=50.0 * steel_qty),
            dict(template, description="Bulones hexagonales M8" if codes else "Hex bolts M8",
                 vendor_code="HB-8" if codes else None, quantity=bolts_qty, price_unit=5.0,
                 subtotal=5.0 * bolts_qty),
        ]  # fmt: skip
        net = 50.0 * steel_qty + 5.0 * bolts_qty
        data["taxes"][0].update(base=net, amount=round(net * 0.21, 2))
        data["totals"].update(net_taxed=net, taxes_total=round(net * 0.21, 2), total=round(net * 1.21, 2))
        data["references"]["purchase_order_refs"] = printed or []
        return data

    def _run(self, tag, data):
        self.answers[tag] = data
        batch = self.make_batch([("%s.pdf" % tag, pdf_bytes(tag))])
        self.run_cron()
        return batch.file_ids

    def test_single_order_matched_by_product_code_is_linked(self):
        order = self._order()
        file = self._run("unique", self._data("00000301"))
        move = file.move_id
        self.assertEqual(move.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertEqual(move.invoice_origin, order.name)
        self.assertIn("Linked to purchase order %s (2 lines)." % order.name, file.warning_message)
        self.assertNotIn(order.name, "\n".join(self.review_items(file)))
        self.assertEqual(order.order_line.mapped("qty_invoiced"), [10.0, 100.0])
        self.assertEqual(move.invoice_line_ids.mapped("tax_ids"), self.vat_21, "the invoice VAT is kept")

    def test_match_by_description_only_requires_review(self):
        order = self._order()
        file = self._run("bydesc", self._data("00000302", codes=False))
        self.assertEqual(file.move_id.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertIn("some lines matched only by their description", "\n".join(self.review_items(file)))

    def test_several_matching_orders_are_not_linked(self):
        first, second = self._order(), self._order()
        file = self._run("several", self._data("00000303"))
        self.assertFalse(file.move_id.invoice_line_ids.purchase_line_id)
        review = "\n".join(self.review_items(file))
        self.assertIn("Several purchase orders of the vendor match", review)
        self.assertIn(first.name, review)
        self.assertIn(second.name, review)

    def test_printed_order_narrows_the_candidates(self):
        self._order()
        second = self._order()
        file = self._run("printed", self._data("00000304", printed=[second.name]))
        self.assertEqual(file.move_id.invoice_line_ids.purchase_line_id.order_id, second)

    def test_link_to_another_order_than_the_printed_one_requires_review(self):
        order = self._order()
        self._order(steel_qty=3.0, bolts_qty=3.0)
        file = self._run("otherorder", self._data("00000311", printed=["OC-999"]))
        self.assertEqual(file.move_id.invoice_line_ids.purchase_line_id.order_id, order)
        self.assertIn(
            "Linked to purchase order %s, which is not the purchase order printed on the document (OC-999)" % order.name,
            "\n".join(self.review_items(file)),
        )

    def test_no_order_matches_the_quantities(self):
        order = self._order(steel_qty=5.0)
        file = self._run("none", self._data("00000305", steel_qty=10.0))
        self.assertFalse(file.move_id.invoice_line_ids.purchase_line_id)
        self.assertIn("No purchase order of the vendor matches the items and quantities of the bill (orders checked: %s)"
                      % order.name, "\n".join(self.review_items(file)))  # fmt: skip

    def test_quantity_tolerance(self):
        self.company.ai_import_po_tolerance = 5.0
        order = self._order()
        file = self._run("within", self._data("00000306", steel_qty=10.4))
        self.assertEqual(file.move_id.invoice_line_ids.purchase_line_id, order.order_line)
        self.company.ai_import_po_tolerance = 0.0
        other = self._run("beyond", self._data("00000307", steel_qty=10.4, bolts_qty=50.0))
        self.assertFalse(other.move_id.invoice_line_ids.purchase_line_id, "the steel line has nothing left to bill")

    def test_vendor_without_pending_orders_is_not_flagged(self):
        file = self._run("noorders", self._data("00000308"))
        self.assertNotIn("purchase order", (file.warning_message or "").lower())

    def test_user_who_cannot_see_orders(self):
        self._order()

        def deny(records, operation):
            raise AccessError("no access")

        self.patch(type(self.env["purchase.order.line"]), "check_access", deny)
        file = self._run("noaccess", self._data("00000309", printed=["OC-77"]))
        self.assertFalse(file.move_id.invoice_line_ids.purchase_line_id)
        self.assertIn("You are not allowed to see purchase orders", "\n".join(self.review_items(file)))

    def test_credit_note_is_not_matched(self):
        self._order()
        data = self._data("00000310", printed=["OC-12"])
        data["document"].update(doc_type_code="3", internal_type="credit_note")
        file = self._run("refund", data)
        self.assertEqual(file.move_id.move_type, "in_refund")
        self.assertFalse(file.move_id.invoice_line_ids.purchase_line_id)
        self.assertIn("Purchase order on the document: OC-12.", "\n".join(self.review_items(file)))
