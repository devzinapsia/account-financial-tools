Bridge between *AI vendor bill import* (``account_vendor_bill_ai_import``) and
*Purchase*: each imported vendor bill is linked to the vendor's purchase order
that matches its items and quantities.

* It installs itself when both modules are present.
* Candidates: the vendor's confirmed purchase orders, in the batch company,
  with quantities ordered and not billed yet. A purchase order number printed
  on the invoice (order reference or vendor reference) narrows them.
* An order matches when every bill line finds its own pending order line: the
  same product, the vendor's product code of the order line's product, or the
  same description; and a quantity not above the pending one plus the
  tolerance.
* Exactly one matching order: the bill lines are linked to its lines (Odoo
  then counts them as billed on the order) and the bill gets the order as
  origin. Linked by product or vendor code it is *for your information*;
  with lines matched only by description, or to another order than the one
  printed on the invoice, it *requires review*.
* No matching order, several, or a user who cannot see purchase orders: the
  bill is not linked and *requires review*, saying which orders were checked
  and why. A vendor without pending orders and no order printed on the
  invoice gets no warning.
* Credit notes are never linked to purchase orders.

This version of the module is for Odoo 20.0.
