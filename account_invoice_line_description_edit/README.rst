=============================================
Edición de descripciones en facturas emitidas
=============================================

Once a customer invoice is posted, Odoo locks its whole lines table: to fix a
typo or add a purchase order number to a line description, the invoice has to
be reset to draft or cancelled with a credit note and issued again.

This module adds an **Edit descriptions** button on posted customer invoices,
credit notes and receipts. It opens a window with the document lines
(products, sections and notes) where only the description can be changed.
On lines with a product, the product name always stays at the start of the
label, as in the invoice form: only the additional description below it is
edited.
Amounts, products, quantities, taxes and the accounting entry stay exactly as
they are, the same way the document reference can be edited on a posted
document.

Each change is logged in the chatter with the previous and the new text, the
analytic items of the line take the new description, and the stored invoice
PDF is detached (kept as an attachment) so the next send or download
generates it again with the new descriptions.

**Table of contents**

.. contents::
   :local:

Configuration
=============

No configuration is needed. The button is available to users with the
**Invoicing** access (``account.group_account_invoice``).

Usage
=====

**Edit the descriptions of a posted invoice**

#. Open a posted customer invoice, credit note or receipt.
#. Click **Edit descriptions**.
#. Change the descriptions you need and click **Save**.

The chatter shows which descriptions changed. The **Print** button always
renders the invoice again; the PDF used by **Send** and by the customer
portal is regenerated the next time it is needed, and the previous one stays
in the attachments marked as detached.

**Limitations**

* Only posted customer documents. Drafts are edited as usual; vendor bills
  are not covered.
* Documents protected by a hash (journals with the *Lock posted entries with
  hash* option, once locked) cannot be edited, because the line description
  is part of the hash.
* The descriptions are not part of the data sent to tax authorities by the
  standard electronic invoicing services for domestic invoices, but some
  services (for example export invoices in some countries) do include them.
  On those documents the description sent and the one printed may differ;
  use credit notes instead.
* The change is also allowed on documents inside a locked period, as for the
  reference: the description is not an accounting field.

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
