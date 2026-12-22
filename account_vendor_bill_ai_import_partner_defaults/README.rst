==============================================================================
Importación de facturas de proveedor con IA - valores por defecto del contacto
==============================================================================

Bridge between *AI vendor bill import* (``account_vendor_bill_ai_import``) and
*Partner Financial Defaults* (``account_partner_defaults``): the defaults set
on each vendor are used on the bills imported with AI.

* It installs itself when both modules are present.
* **Default expense account**: lines without product take it before anything
  learned from previous bills (Odoo's prediction, similar lines). Noted in the
  chatter, *for your information*.
* **Default purchase taxes**: preferred whenever the invoice shows a tax of
  their kind: the vendor's default VAT 21 % for VAT 21 % lines, its default
  gross income perception for that province, and so on. When the VAT rate of a
  line cannot be read, the vendor's only default VAT is used (*for your
  information*; the total check still compares the bill with the invoice).
  A default tax that the invoice does not show is never added.
* **Default purchase journal**: the bill goes to it instead of the journal
  chosen in the import, when it is a purchase journal of the batch company.
  Noted in the chatter, *for your information*.
* When the vendor itself has no default, those of its company (commercial
  partner) are used.

This version of the module is for Odoo 20.0.

**Table of contents**

.. contents::
   :local:

Configuration
=============

Set the defaults on each vendor, as *Partner Financial Defaults* allows:
default expense account, default purchase taxes and default purchase journal.
Nothing else to configure.

Usage
=====

Import vendor bills with *Import with AI* as usual. The chatter of each bill
says which of the vendor's defaults were used.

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
