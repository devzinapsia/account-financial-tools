=======================================
Estado servidores ARCA - Punto de Venta
=======================================

Point of sale part of **Estado servidores ARCA**
(``l10n_ar_arca_status_monitor``). It shows the status of the ARCA servers
in the point of sale, so cashiers know when an invoiced sale fails because
of ARCA and not because of the point of sale.

* **Top bar indicator** with the same colors and texts as the backend one
  ("ARCA · Operational", "ARCA · Slow", "ARCA · Not responding", "ARCA ·
  No data"). Tapping it opens the detail per service, with the time of the
  last check.
* **One warning on the payment screen**, only when the order is going to
  be invoiced and the ARCA service of the point of sale's invoice journal
  (or WSAA) is slow or not responding. It never blocks the validation.

How the point of sale really behaves when ARCA does not answer: the CAE is
requested while the paid order is saved on the server, in the same
request. When ARCA does not answer, that request fails: the order goes
back to the payment screen and **the sale is not registered** until ARCA
answers (it is not "charged now, invoiced later"). The warning says so.
If Adhoc's ``pos_ux`` module is installed, the warning also mentions its
invoicing contingency, which lets a session register sales without
invoice and invoice them later.

There is no extra banner: the indicator and the payment screen warning are
the only two elements.

**Table of contents**

.. contents::
   :local:

Configuration
=============

Nothing to configure here: everything (on/off switch, intervals, timeout,
threshold) is set in **Accounting ‣ Configuration ‣ Settings ‣
Argentinean Localization ‣ ARCA server status**, provided by
``l10n_ar_arca_status_monitor``.

The module is not installed automatically: install it on the databases
that use the point of sale.

Point of sale users (**Point of Sale ‣ User**) see the indicator. The
**Check now** button in its detail is only offered to accounting
administrators.

Usage
=====

Open a point of sale session. The ARCA indicator is in the top bar, next
to the cashier name. Its initial value comes with the session data, and it
is updated in real time when a check ends on the server.

On the payment screen, when the order is going to be invoiced:

* **ARCA not responding** (red): "ARCA is not responding (this is not a
  point of sale problem). If you validate this sale with an electronic
  invoice, it cannot be registered until ARCA responds. Try again in a few
  minutes or ask your supervisor."
* **ARCA slow** (yellow): "ARCA is responding slowly: the invoice may take a
  few more seconds to be issued. If it fails, try again in a few minutes."

The warning is informative only: **Validate** keeps working as usual.

Offline mode: when the point of sale loses its connection, the indicator
keeps the last known status (with the time of its last check) and nothing
else changes; it is refreshed when the connection comes back and the server
sends a new status.

Known limitations
-----------------

* **No blocking** and **no CAEA**: when ARCA is not responding, invoiced
  sales cannot be registered until it answers.
* On large screens Odoo 19 puts **Validate** at the bottom of the left
  column, so the warning is shown at the bottom of the main column (next to
  the total and the payments); on small screens it is right above the
  buttons.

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
