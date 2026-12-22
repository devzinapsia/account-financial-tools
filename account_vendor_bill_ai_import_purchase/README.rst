===============================================================
Importación de facturas de proveedor con IA - órdenes de compra
===============================================================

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

**Table of contents**

.. contents::
   :local:

Configuration
=============

In *Accounting ‣ Configuration ‣ Settings*, section *AI vendor bill import*,
**Purchase orders**: the **purchase order quantity tolerance**, in percent
(default 5): how much the billed quantity may exceed the quantity still to
bill on an order line.

Users who import bills need read access to purchase orders (accounting users
have it).

Usage
=====

Import vendor bills with *Import with AI* as usual. A bill linked to a
purchase order shows it as origin and in its *Purchase* smart button; its
chatter says which order it was linked to, or which orders were checked and
why none was linked.

Bug Tracker
===========

Bugs are tracked on
`GitHub Issues <https://github.com/devzinapsia/account-financial-tools/issues>`_.
In case of trouble, please check there if your issue has already been
reported.

Credits
=======

Authors
-------

* Zinapsia

Maintainers
-----------

This module is maintained by Zinapsia.

This module is part of the
`account-financial-tools <https://github.com/devzinapsia/account-financial-tools>`_
project.
