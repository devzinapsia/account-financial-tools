=========================================================
Edición de descripciones en facturas emitidas - Argentina
=========================================================

Glue module between **Edición de descripciones en facturas emitidas**
(``account_invoice_line_description_edit``) and the Argentinian localization.
It is installed automatically when both are installed.

Some ARCA web services report the description of each item: export invoices
(WSFEX) and electronic fiscal bonds (WSBFE). Changing the description of a
posted document of those types would leave the printed document different
from what was reported, so the **Edit descriptions** button is hidden and the
edition is rejected for:

* documents of journals with an export or fiscal bond point of sale
  (``FEERCEL``, ``FEEWS``, ``FEERCELP``, ``BFERCEL``, ``BFEWS``), and
* export document types (codes 19, 20 and 21: invoice, debit note and credit
  note E).

For those documents, issue a credit note and a new document as usual.
Domestic invoices (WSFE) do not report item descriptions and stay editable.

**Table of contents**

.. contents::
   :local:

Configuration
=============

No configuration is needed.

Usage
=====

Nothing to do: on export and fiscal bond documents the **Edit descriptions**
button is not shown.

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
