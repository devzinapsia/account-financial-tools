==================================
 Mejoras a traducciones contables
==================================

Odoo uses the same wording for customers and vendors in several places of
the Invoicing / Accounting app, which reads confusingly in Spanish: a
customer invoice shows a "Pagar" (pay) button, and the Customers menu has
a "Pagos" (payments) entry, exactly like the vendor side. On the vendor
side, the credit notes menu is called "Reembolsos" (refunds).

This module changes those texts, customer side and vendor credit notes
only:

* **Invoice form**: the "Pay" button of customer invoices, credit notes
  and receipts is replaced by a "Collect" button ("Cobrar"). Vendor
  bills, refunds and receipts keep "Pay" ("Pagar"). Both buttons run the
  same action; only one of them is shown on each document.
* **Customer invoice and credit note lists**: the "Pay" header button
  becomes "Collect" ("Cobrar").
* **Payment items list** (the list used, for example, by the "Customers
  Ledger" / "Vendors Ledger" menus of ingadhoc's ``account_ux``): the
  "Pay" header button becomes "Collect" ("Cobrar") when the action that
  opens the list has ``collect_payment_items`` in its context. This list
  is shared by customers and vendors and has no document type to tell
  them apart, so the opening action decides; anywhere else it keeps
  "Pay". The ``search_default_*`` keys an action uses to filter
  receivables can't be used for this: the web client's search model
  removes them from the context before the list sees them. The glue
  module ``account_translation_improvements_account_ux`` (installed
  automatically) sets the key on ``account_ux``'s Customers Ledger.
* **Gear (⚙) menu action of the invoice form**: renamed to "Pay / Collect"
  ("Pagar / Cobrar"), since Odoo can't show a different action name per
  document type.
* **Customers ‣ Payments** menu: renamed to "Collections" ("Cobros"), and
  its window title to "Customer Collections" ("Cobros de clientes").
* **Vendors ‣ Refunds** menu: renamed to "Credit Notes" ("Notas de
  crédito"), and its window title too.
* **Invoice and bill list titles**: "Invoices" and "Bills" both read
  "Facturas" in Spanish, so the window title / breadcrumb doesn't tell
  which list is open. The actions are renamed to "Customer Invoices"
  ("Facturas a clientes") and "Vendor Bills" ("Facturas de
  proveedores"). The menus keep "Facturas", since they're already under
  Customers / Vendors.

Everything else on the vendor side (Vendors ‣ Payments, the bill lists,
etc.) is left untouched.

Technical notes
===============

* The menu and action renames change records that belong to the
  ``account`` module. Their Spanish texts are written with
  ``update_field_translations()`` from this module's own po files on every
  install/upgrade, because a regular translation load never replaces the
  translation ``account`` already set on those records.
* Uninstalling the module restores the original names ("Pay", "Payments",
  "Customer Payments", "Refunds", "Invoices", "Bills") and their
  translations from ``account``'s po files.
* ``account_payment`` (installed automatically with ``account``) hides the
  "Pay" buttons while an invoice has an authorized online transaction. The
  glue module ``account_translation_improvements_account_payment``
  (installed automatically) applies the same rule to the "Collect"
  buttons.
* Modules that replace or hide the invoice's "Pay" buttons (for example
  third-party payment modules) may need a glue module to apply the same
  change to the "Collect" buttons.

This version of the module is for Odoo 20.0.

**Table of contents**

.. contents::
   :local:

Configuration
=============

No configuration is needed. The Spanish texts are loaded for every
installed Spanish language (es, es_AR, etc.) when the module is
installed, and when a Spanish language is activated later on.

Usage
=====

#. Open a posted customer invoice with an amount due: the button to
   register the payment reads **Cobrar**. On a vendor bill it still reads
   **Pagar**.
#. Go to **Facturación ‣ Clientes**: the payments menu reads **Cobros**.
#. In **Facturación ‣ Clientes ‣ Mayor de Clientes** (``account_ux``),
   select some lines: the header button reads **Cobrar**. In **Mayor de
   Proveedores** it still reads **Pagar**.
#. Go to **Facturación ‣ Proveedores**: the refunds menu reads **Notas de
   crédito**.
#. Open **Clientes ‣ Facturas** or **Proveedores ‣ Facturas**: the screen
   title reads **Facturas a clientes** or **Facturas de proveedores**.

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
