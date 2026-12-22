============================================================
Importación de facturas de proveedor con IA - padrón de ARCA
============================================================

Bridge between *AI vendor bill import* (``account_vendor_bill_ai_import``) and
ADHOC's ``l10n_ar_edi_ux``: when the AI import creates a new vendor, it is
completed with the ARCA tax registry (padrón): company name, address, AFIP
responsibility and the other data ADHOC's lookup returns.

* It installs itself when both modules are present.
* The vendor is first created with the data printed on the invoice, then
  updated from the registry, always before the bill is created.
* A vendor completed from the registry is only *for your information* on the
  bill. If the lookup fails (no ARCA certificate, CUIT not found, network),
  the vendor keeps the invoice data and the bill shows a *requires review*
  warning with the reason.

This version of the module is for Odoo 20.0.

**Table of contents**

.. contents::
   :local:

Configuration
=============

Configure a valid ARCA certificate in the company, as required by ADHOC's
registry lookup (``l10n_ar_edi_ux``). Users who import bills need the
*Contact creation* right so that new vendors can be created.

Usage
=====

Nothing to do: import vendor bills with *Import with AI* as usual. New
vendors are completed with the ARCA tax registry automatically, and the
bill's chatter says whether the lookup worked.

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
